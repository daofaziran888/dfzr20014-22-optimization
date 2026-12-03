"""Durable handoff queue.

A delivery is a durable queue row. Completing it does two things in one ledger:
it writes the dispatch effect (a real electronic waybill) and issues a traceable
proof-of-delivery receipt bound to that waybill. The queue's ``done`` marker is
committed after both, and is guarded by the lease token and generation so a
superseded worker can never finish the successor's acquisition.

The queue and receipts live in ``DISPATCH_DB``; the waybill lives in the business
store. A crash between the two is recoverable: the waybill is unique per business
reference, so the successor reuses it instead of dispatching the vehicle twice.
"""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import time

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app import delivery_ledger as ledger

router = APIRouter(prefix="/api/dispatch", tags=["投递"])


class Delivery(BaseModel):
    reference: str = Field(min_length=1, max_length=100, pattern=r"\S")
    message: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    payload: dict | None = Field(
        default=None,
        description="派车下发参数：承运商、车辆编号、发车时间、负责人等；缺省时按投递内容生成",
    )


class Lease(BaseModel):
    worker: str = Field(min_length=1, max_length=100, pattern=r"\S")


class Receipt(BaseModel):
    token: str = Field(min_length=1, max_length=100)
    receipt_no: str | None = Field(default=None, max_length=100)
    waybill_no: str | None = Field(default=None, max_length=100)
    simulate_crash: bool = Field(
        default=False, description="测试用：在运单写入后、队列确认提交前模拟进程中断"
    )


class Settlement(BaseModel):
    waybill_no: str | None = Field(default=None, max_length=100)
    receiver: str | None = Field(default=None, max_length=100)
    signed_at: str | None = Field(default=None, max_length=100)
    abnormal_note: str | None = Field(default=None, max_length=1000)


# Backwards-compatible alias for callers that used the old helper.
def database():
    return ledger.database()


def public(row):
    return ledger.public(row)


def _conflict(message: str) -> HTTPException:
    return HTTPException(409, message)


@router.post("/jobs")
def enqueue(item: Delivery):
    try:
        return ledger.enqueue(item.reference, item.message, item.payload)
    except ledger.ReferenceConflict as exc:
        raise _conflict(str(exc))


@router.get("/jobs")
def jobs():
    return ledger.list_jobs()


@router.get("/jobs/{job_id}")
def job(job_id: int):
    view = ledger.find_delivery(job_id=job_id)
    if view is None:
        raise HTTPException(404, "投递不存在")
    return view


@router.post("/jobs/{job_id}/release")
def release(job_id: int):
    """Let a successor take over an unfinished lease immediately."""
    try:
        return ledger.expire_lease(job_id)
    except ledger.DeliveryNotFound as exc:
        raise HTTPException(404, str(exc))
    except ledger.LeaseConflict as exc:
        raise _conflict(str(exc))


@router.post("/claim")
def claim(item: Lease):
    try:
        return ledger.claim(item.worker)
    except ledger.NoClaimableJob as exc:
        raise _conflict(str(exc))


@router.post("/jobs/{job_id}/ack")
def acknowledge(job_id: int, receipt: Receipt):
    try:
        return ledger.acknowledge(
            job_id,
            receipt.token,
            receipt_no=receipt.receipt_no,
            waybill_no=receipt.waybill_no,
            simulate_crash=receipt.simulate_crash,
        )
    except ledger.DeliveryNotFound as exc:
        raise HTTPException(404, str(exc))
    except ledger.ReceiptConflict as exc:
        raise _conflict(str(exc))
    except ledger.LeaseConflict as exc:
        raise _conflict(str(exc))
    except ledger.DeliveryInterrupted as exc:
        raise HTTPException(503, f"{exc}；运单已持久化，可由接手人按业务编号重投")


@router.get("/receipts")
def receipts():
    return ledger.list_receipts()


@router.get("/receipts/{receipt_no}")
def receipt(receipt_no: str):
    found = ledger.get_receipt(receipt_no)
    if found is None:
        raise HTTPException(404, "送达回执不存在")
    return found


@router.post("/receipts/{receipt_no}/sign")
def sign(receipt_no: str, settlement: Settlement):
    """Warehouse confirms receipt against the waybill bound by this receipt."""
    try:
        return ledger.settle_receipt(
            receipt_no,
            waybill_no=settlement.waybill_no,
            receiver=settlement.receiver,
            signed_at=settlement.signed_at,
            abnormal_note=settlement.abnormal_note,
        )
    except ledger.DeliveryNotFound as exc:
        raise HTTPException(404, str(exc))
    except ledger.ReceiptConflict as exc:
        raise _conflict(str(exc))


@router.get("/trace")
def trace(reference: str = Query(min_length=1, max_length=100)):
    """Buyer lookup: original business reference -> delivered waybill + receipt."""
    found = ledger.lookup_by_reference(reference)
    if found is None:
        raise HTTPException(404, "该业务编号没有投递记录")
    return found


@router.post("/reconcile")
def reconcile():
    """Repair legacy 'delivered' rows that never persisted a waybill."""
    repaired = ledger.reconcile_delivered()
    return {"repaired": len(repaired), "items": repaired}
