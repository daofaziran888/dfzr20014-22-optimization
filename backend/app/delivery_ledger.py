"""投递队列、派车效果与送达回执的持久化台账。

调度投递（``/api/dispatch``）原先只在自己的库里记一个 ``done`` 标记，而车辆下发
（电子运单）由业务模块另行生成，两个库之间没有绑定关系。执行人一旦在“运单已写、
回执未提交”之间断线，就会出现“队列显示待领取 / 业务侧已开单”或者反过来的不一致。

本台账把一次投递产生的派车下发抽象为以业务编号（``reference``）为幂等键的持久化
效果，并签发可追查的送达回执：

* 回执号由投递 id 稳定派生（``POD-0001``），重复领取、接管换人也不会换号；
* 电子运单按业务编号唯一绑定，重复执行只复用原运单，不会重复下发；
* 队列的 ``done`` 标记只在运单和回执都落库后才提交；
* 租约写入同时校验 ``token`` 与 ``generation``，被接替的旧租约无法完成新领取；
* 运单没有签发送达回执时，仓库侧不能核销签收；
* 所有查询都直接读 SQLite，进程重启后仍可按原业务编号查到同一张运单。

队列和回执保存在独立的 SQLite 文件（``DISPATCH_DB``），业务运单仍在
``WORKBENCH_DB``。两个库不能共享事务，因此效果写入采用“先查后建 + 业务编号唯一”
的幂等写法：即使进程在运单写入后、队列提交前中断，接替人重投时也会复用同一张运单。
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Iterator
from uuid import uuid4

from app.store import store


LEASE_SECONDS = 60.0
RECEIPT_PREFIX = "POD"


class DeliveryNotFound(Exception):
    """投递不存在。"""


class LeaseConflict(Exception):
    """租约已失效、已被接替，或投递已经完成。"""


class ReferenceConflict(Exception):
    """业务编号已经用于另一条投递内容。"""


class NoClaimableJob(Exception):
    """暂时没有可领取的投递。"""


class DeliveryInterrupted(RuntimeError):
    """模拟进程在下发效果写入后、队列确认提交前中断。"""


class ReceiptConflict(Exception):
    """送达回执不存在、尚未送达或已被签收。"""


DELIVERY_COLUMNS = {
    "worker": "TEXT",
    "token": "TEXT",
    "expires": "REAL",
    "done": "INTEGER NOT NULL DEFAULT 0",
    "generation": "INTEGER NOT NULL DEFAULT 0",
    "payload": "TEXT",
    "completed_at": "REAL",
    "waybill_id": "INTEGER",
    "waybill_no": "TEXT",
    "receipt_no": "TEXT",
    "effect_at": "REAL",
}

RECEIPT_COLUMNS = {
    "receipt_no": "TEXT PRIMARY KEY",
    "job_id": "INTEGER NOT NULL",
    "reference": "TEXT NOT NULL",
    "waybill_id": "INTEGER",
    "waybill_no": "TEXT",
    "status": "TEXT NOT NULL",
    "issued_worker": "TEXT",
    "issued_generation": "INTEGER",
    "issued_at": "REAL",
    "completed_worker": "TEXT",
    "completed_at": "REAL",
    "settled_at": "REAL",
    "settled_worker": "TEXT",
    "receiver": "TEXT",
    "signed_at": "TEXT",
    "abnormal_note": "TEXT",
}


def db_path() -> Path:
    path = Path(os.environ.get("DISPATCH_DB", "runtime/dispatch.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, ddl in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS deliveries ("
        "id INTEGER PRIMARY KEY, reference TEXT UNIQUE NOT NULL, message TEXT NOT NULL, "
        + ", ".join(f"{name} {ddl}" for name, ddl in DELIVERY_COLUMNS.items())
        + ")"
    )
    _ensure_columns(conn, "deliveries", DELIVERY_COLUMNS)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS receipts ("
        + ", ".join(f"{name} {ddl}" for name, ddl in RECEIPT_COLUMNS.items())
        + ")"
    )
    _ensure_columns(conn, "receipts", RECEIPT_COLUMNS)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_receipts_job ON receipts(job_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_receipts_waybill ON receipts(waybill_no)"
    )


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    """One committed write transaction against the delivery/receipt ledger."""
    conn = connect()
    try:
        with conn:
            _ensure_schema(conn)
            conn.execute("BEGIN IMMEDIATE")
            yield conn
    finally:
        conn.close()


@contextmanager
def reader() -> Iterator[sqlite3.Connection]:
    """Read-only access that never takes the writer lock.

    Business services may call into the ledger while already holding the
    business-store transaction; keeping reads lock-free avoids a lock-order
    inversion between the two databases.
    """
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def _read_receipts(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []


# ── serialization helpers ───────────────────────────────────────────────

def _decode_payload(row: sqlite3.Row) -> dict[str, Any]:
    raw = row["payload"] if "payload" in row.keys() else None
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def receipt_no_for_job(job_id: int) -> str:
    """Stable receipt number: retries and takeovers must not issue a new one."""
    return f"{RECEIPT_PREFIX}-{int(job_id):04d}"


def _find_business_waybill(reference: str) -> dict[str, Any] | None:
    if not reference:
        return None
    for row in store.rows("waybill"):
        if str(row.get("业务编号", "")) == str(reference):
            return row
    return None


def _business_waybill_by_number(identifier: Any) -> dict[str, Any] | None:
    if identifier in (None, ""):
        return None
    wanted = str(identifier)
    for row in store.rows("waybill"):
        candidates = {
            str(row.get("id", "")),
            str(row.get("登记编号", "")),
            str(row.get("运单编号", "")),
            str(row.get("送达回执号", "")),
        }
        if wanted in candidates:
            return row
    return None


def waybill_summary(row: dict[str, Any] | None, receipt_no: str | None = None) -> dict[str, Any] | None:
    if row is None:
        return None
    number = str(row.get("登记编号") or row.get("运单编号") or row.get("id"))
    return {
        "waybill_id": row.get("id"),
        "waybill_no": number,
        "waybill_number": number,
        "运单编号": number,
        "reference": row.get("业务编号"),
        "业务编号": row.get("业务编号"),
        "receipt_no": row.get("送达回执号") or receipt_no,
        "送达回执号": row.get("送达回执号") or receipt_no,
        "dispatch_no": row.get("调度单号"),
        "调度单号": row.get("调度单号"),
        "signed": row.get("签收状态") == "已签收",
        "签收状态": row.get("签收状态"),
        "status": row.get("status"),
        "vehicle": row.get("车辆编号"),
        "车辆编号": row.get("车辆编号"),
        "carrier": row.get("承运商"),
        "承运商": row.get("承运商"),
    }


def _receipt_summary(row: sqlite3.Row | None, waybill: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if row is None:
        return None
    summary = dict(row)
    summary["receipt_no"] = summary.get("receipt_no")
    summary["送达回执号"] = summary.get("receipt_no")
    summary["waybill_number"] = summary.get("waybill_no")
    summary["运单编号"] = summary.get("waybill_no")
    summary["traceable"] = bool(summary.get("waybill_no"))
    summary["delivered"] = summary.get("status") in ("已送达", "已签收")
    summary["settled"] = summary.get("status") == "已签收"
    summary["waybill"] = waybill_summary(waybill, summary.get("receipt_no")) if waybill else None
    return summary


def public(row: sqlite3.Row, *, now: float | None = None) -> dict[str, Any]:
    """Public view of one delivery.

    ``delivered`` means the dispatch effect was actually written to the business
    store (a waybill exists), independently of whether the queue acknowledgement
    has committed. ``completed`` is the queue-side marker. Keeping them separate
    is what lets a recovering caller tell “实际送达” from “仍可办理”.
    """
    now = time.time() if now is None else now
    reference = row["reference"]
    known_waybill = None
    if row["waybill_no"]:
        known_waybill = {
            "id": row["waybill_id"],
            "登记编号": row["waybill_no"],
            "业务编号": reference,
            "送达回执号": row["receipt_no"],
        }
    else:
        known_waybill = _find_business_waybill(reference)

    waybill_no = row["waybill_no"] or (known_waybill or {}).get("登记编号")
    receipt_no = row["receipt_no"] or (known_waybill or {}).get("送达回执号")
    done = bool(row["done"])
    effect_written = bool(waybill_no or known_waybill)
    if done and waybill_no:
        state = "已完成"
    elif done:
        state = "已完成待运单"
    elif effect_written:
        state = "已送达待回执"
    elif (row["expires"] or 0) > now:
        state = "执行中"
    else:
        state = "待领取"

    payload = _decode_payload(row)
    return {
        "id": row["id"],
        "reference": reference,
        "message": row["message"],
        "state": state,
        "worker": row["worker"],
        "generation": row["generation"] or 0,
        "expires": row["expires"],
        "completed": done,
        "done": done,
        "delivered": effect_written,
        "effect_written": effect_written,
        "recoverable": not done,
        "pending": not done,
        "waybill_id": row["waybill_id"] or (known_waybill or {}).get("id"),
        "waybill_no": waybill_no,
        "waybill_number": waybill_no,
        "运单编号": waybill_no,
        "receipt_no": receipt_no,
        "送达回执号": receipt_no,
        "业务编号": reference,
        "payload": payload,
    }


# ── queue operations ────────────────────────────────────────────────────

def enqueue(reference: str, message: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    with database() as conn:
        existing = conn.execute(
            "SELECT * FROM deliveries WHERE reference=?", (reference,)
        ).fetchone()
        if existing is not None:
            if existing["message"] != message:
                raise ReferenceConflict("该业务编号已用于另一条消息")
            return public(existing)
        encoded = json.dumps(payload or {}, ensure_ascii=False)
        conn.execute(
            "INSERT INTO deliveries(reference,message,payload) VALUES (?,?,?)",
            (reference, message, encoded),
        )
        row = conn.execute(
            "SELECT * FROM deliveries WHERE reference=?", (reference,)
        ).fetchone()
        return public(row)


def list_jobs(limit: int = 100, *, now: float | None = None) -> list[dict[str, Any]]:
    with reader() as conn:
        rows = _read_receipts(
            conn, "SELECT * FROM deliveries ORDER BY id DESC LIMIT ?", (limit,)
        )
        return [public(row, now=now) for row in rows]


def _claimable(conn: sqlite3.Connection, now: float) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM deliveries WHERE done=0 AND (expires IS NULL OR expires<=?) "
        "ORDER BY id LIMIT 1",
        (now,),
    ).fetchone()


def claim(worker: str, *, now: float | None = None, lease_seconds: float = LEASE_SECONDS) -> dict[str, Any]:
    now = time.time() if now is None else now
    with database() as conn:
        row = _claimable(conn, now)
        if row is None:
            raise NoClaimableJob("暂时没有可领取的投递")
        token = uuid4().hex
        generation = int(row["generation"] or 0) + 1
        expires = now + lease_seconds
        conn.execute(
            "UPDATE deliveries SET worker=?, token=?, expires=?, generation=? "
            "WHERE id=? AND done=0",
            (worker, token, expires, generation, row["id"]),
        )
        return {
            "id": row["id"],
            "reference": row["reference"],
            "message": row["message"],
            "worker": worker,
            "token": token,
            "expires": expires,
            "generation": generation,
            "state": "执行中",
            "delivered": bool(
                row["waybill_no"] or _find_business_waybill(row["reference"])
            ),
        }


def expire_lease(job_id: int, now: float | None = None) -> dict[str, Any]:
    """让一条未完成的租约立即到期，便于接手人重投（不改变 generation/token）。"""
    now = time.time() if now is None else now
    with database() as conn:
        row = conn.execute("SELECT * FROM deliveries WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise DeliveryNotFound("投递不存在")
        if row["done"]:
            raise LeaseConflict("投递已完成")
        conn.execute("UPDATE deliveries SET expires=? WHERE id=?", (now - 0.001, job_id))
        row = conn.execute("SELECT * FROM deliveries WHERE id=?", (job_id,)).fetchone()
        return public(row, now=now)


# ── dispatch effect (business side) ─────────────────────────────────────

def ensure_waybill_for_dispatch(dispatch_entry: dict[str, Any]) -> dict[str, Any]:
    """Idempotently create/reuse the waybill for one dispatch entry.

    The business reference is the idempotency key. A crash after this write but
    before the queue acknowledgement leaves the waybill durable; the successor
    finds it here and reuses it instead of dispatching the vehicle again.
    """
    reference = str(dispatch_entry.get("业务编号") or "")
    dispatch_id = str(dispatch_entry.get("id", ""))
    departure = dispatch_entry.get("发车时间") or datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        dep_dt = datetime.strptime(str(departure), "%Y-%m-%d %H:%M")
    except ValueError:
        dep_dt = datetime.now()
    eta = dep_dt + timedelta(hours=48)

    with store.edit("waybill"):
        rows = store.rows("waybill")
        for existing in rows:
            if reference and str(existing.get("业务编号", "")) == reference:
                return existing
            if str(existing.get("调度单号", "")) == dispatch_id:
                # A waybill already exists for this dispatch (possibly written
                # just before an interruption); adopt the business reference so
                # retries resolve to the same document.
                if reference and not existing.get("业务编号"):
                    existing["业务编号"] = reference
                return existing

        waybill_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        number = f"WAYB-{waybill_id:04d}"
        waybill = {
            "id": waybill_id,
            "调度单号": dispatch_id,
            "业务编号": reference or dispatch_entry.get("登记编号") or f"DISP-{dispatch_id}",
            "运单编号": number,
            "送达回执号": dispatch_entry.get("送达回执号"),
            "实际装车时间": departure,
            "预计到达": eta.strftime("%Y-%m-%d %H:%M"),
            "签收状态": "未签收",
            "承运商": dispatch_entry.get("承运商", ""),
            "车辆编号": dispatch_entry.get("车辆编号", ""),
            "登记编号": number,
            "负责人": dispatch_entry.get("负责人", ""),
            "生效版本": "v1",
            "备注说明": f"调度单{dispatch_id}自动生成",
            "status": "草稿",
            "pending": True,
            "abnormal": False,
        }
        rows.append(waybill)
        return waybill


def _dispatch_defaults(reference: str, message: str, payload: dict[str, Any], worker: str) -> dict[str, Any]:
    def pick(*names: str, default: str = "") -> str:
        for name in names:
            value = payload.get(name)
            if value not in (None, ""):
                return str(value)
        return default

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    return {
        "承运商": pick("承运商", "carrier", default="投递车队"),
        "分配运单": pick("分配运单", "shipment", "reference", default=reference),
        "车辆编号": pick("车辆编号", "vehicle", "plate", default="自动分配"),
        "发车时间": pick("发车时间", "departure", default=now),
        "负责人": pick("负责人", "owner", default=worker),
        "业务编号": reference,
        "备注说明": pick("备注说明", "remark", default=message),
    }


def materialize_effect(
    reference: str,
    message: str,
    payload: dict[str, Any],
    worker: str,
    receipt_no: str,
) -> dict[str, Any]:
    """Ensure exactly one dispatch + waybill exists for this business reference."""
    defaults = _dispatch_defaults(reference, message, payload, worker)

    with store.edit("dispatch"):
        rows = store.rows("dispatch")
        dispatch_entry = next(
            (r for r in rows if str(r.get("业务编号", "")) == reference), None
        )
        if dispatch_entry is None:
            dispatch_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
            dispatch_entry = {
                "id": dispatch_id,
                "承运商": defaults["承运商"],
                "分配运单": defaults["分配运单"],
                "车辆编号": defaults["车辆编号"],
                "发车时间": defaults["发车时间"],
                "登记编号": f"DISP-{dispatch_id:04d}",
                "负责人": defaults["负责人"],
                "生效版本": "v1",
                "备注说明": defaults["备注说明"],
                "业务编号": reference,
                "送达回执号": receipt_no,
                "status": "草稿",
                "pending": True,
                "abnormal": False,
            }
            rows.append(dispatch_entry)
        else:
            dispatch_entry["业务编号"] = reference
            dispatch_entry["送达回执号"] = receipt_no

    # Running the business action goes through the normal dispatch service,
    # whose waybill creation is itself idempotent on the business reference.
    from app.services.dispatch import DispatchService  # local import avoids cycles

    DispatchService().run_action(int(dispatch_entry["id"]), "下发调度")

    waybill = ensure_waybill_for_dispatch(dispatch_entry)

    with store.edit("dispatch"):
        for row in store.rows("dispatch"):
            if int(row.get("id", 0)) == int(dispatch_entry["id"]):
                row["送达回执号"] = receipt_no
                row["运单编号"] = waybill.get("运单编号") or waybill.get("登记编号")
                break
    with store.edit("waybill"):
        for row in store.rows("waybill"):
            if int(row.get("id", 0)) == int(waybill.get("id", 0)):
                row["送达回执号"] = receipt_no
                row["业务编号"] = reference
                break

    return {
        "dispatch": dispatch_entry,
        "dispatch_id": dispatch_entry["id"],
        "waybill": waybill,
        "waybill_id": waybill.get("id"),
        "waybill_no": waybill.get("运单编号") or waybill.get("登记编号"),
    }


# ── acknowledgement / receipt ──────────────────────────────────────────

def _upsert_receipt(
    conn: sqlite3.Connection,
    *,
    receipt_no: str,
    job_id: int,
    reference: str,
    waybill: dict[str, Any],
    worker: str,
    generation: int,
    now: float,
) -> None:
    conn.execute(
        "INSERT INTO receipts(receipt_no,job_id,reference,waybill_id,waybill_no,status,"
        "issued_worker,issued_generation,issued_at,completed_worker,completed_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(receipt_no) DO UPDATE SET "
        "job_id=excluded.job_id, reference=excluded.reference, "
        "waybill_id=excluded.waybill_id, waybill_no=excluded.waybill_no, "
        "status=CASE WHEN receipts.status='已签收' THEN receipts.status ELSE '已送达' END, "
        "completed_worker=excluded.completed_worker, completed_at=excluded.completed_at",
        (
            receipt_no,
            job_id,
            reference,
            waybill.get("id"),
            waybill.get("运单编号") or waybill.get("登记编号"),
            "已送达",
            worker,
            generation,
            now,
            worker,
            now,
        ),
    )


def acknowledge(
    job_id: int,
    token: str,
    *,
    receipt_no: str | None = None,
    waybill_no: str | None = None,
    simulate_crash: bool = False,
    now: float | None = None,
) -> dict[str, Any]:
    """Complete one delivery and atomically bind its dispatch effect and receipt.

    The business effect (waybill) is committed before the queue row commits so
    that an interruption between the two leaves a durable, discoverable waybill.
    The queue update is guarded by token + generation, so a superseded lease can
    never finish the new acquisition.
    """
    now = time.time() if now is None else now
    crash = simulate_crash or os.environ.get("DISPATCH_SIMULATE_CRASH", "") not in ("", "0")
    selected_receipt_no: str | None = None
    result: dict[str, Any] | None = None

    try:
        with database() as conn:
            row = conn.execute("SELECT * FROM deliveries WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise DeliveryNotFound("投递不存在")
            if row["done"]:
                if row["token"] == token:
                    # Same worker retrying a committed acknowledgement: reply
                    # with the original result instead of re-dispatching.
                    return public(row, now=now)
                raise LeaseConflict("投递已完成")
            if row["token"] != token:
                raise LeaseConflict("租约已失效，重新领取后确认")
            if (row["expires"] or 0) <= now:
                raise LeaseConflict("租约已失效，重新领取后确认")

            generation = int(row["generation"] or 0)
            selected_receipt_no = receipt_no or receipt_no_for_job(job_id)
            if row["receipt_no"]:
                selected_receipt_no = row["receipt_no"]

            payload = _decode_payload(row)
            effect = materialize_effect(
                row["reference"], row["message"], payload, row["worker"] or "", selected_receipt_no
            )
            actual_waybill_no = str(effect.get("waybill_no") or "")
            if waybill_no and str(waybill_no) != actual_waybill_no:
                raise ReceiptConflict("回执绑定的是另一张运单")

            _upsert_receipt(
                conn,
                receipt_no=selected_receipt_no,
                job_id=job_id,
                reference=row["reference"],
                waybill=effect["waybill"],
                worker=row["worker"] or "",
                generation=generation,
                now=now,
            )
            updated = conn.execute(
                "UPDATE deliveries SET done=1, completed_at=?, waybill_id=?, waybill_no=?, "
                "receipt_no=?, effect_at=? "
                "WHERE id=? AND done=0 AND token=? AND generation=?",
                (
                    now,
                    effect["waybill_id"],
                    actual_waybill_no,
                    selected_receipt_no,
                    now,
                    job_id,
                    token,
                    generation,
                ),
            )
            if updated.rowcount != 1:
                raise LeaseConflict("租约已失效，重新领取后确认")

            if crash:
                # The business effect above is already committed; this exception
                # rolls back only the queue + receipt transaction.
                raise DeliveryInterrupted("下发写入后、确认提交前模拟进程中断")

            result = {
                "id": job_id,
                "reference": row["reference"],
                "message": row["message"],
                "state": "已完成",
                "worker": row["worker"],
                "generation": generation,
                "completed": True,
                "done": True,
                "delivered": True,
                "effect_written": True,
                "recoverable": False,
                "waybill_id": effect["waybill_id"],
                "waybill_no": actual_waybill_no,
                "waybill_number": actual_waybill_no,
                "运单编号": actual_waybill_no,
                "receipt_no": selected_receipt_no,
                "送达回执号": selected_receipt_no,
                "业务编号": row["reference"],
            }
    except DeliveryInterrupted:
        _make_claimable(job_id, now)
        raise

    # Keep the receipt/waybill sides in sync after the queue commits.
    _bind_receipt_to_waybill(selected_receipt_no, str(result["waybill_no"]))
    with database() as conn:
        fresh = conn.execute("SELECT * FROM deliveries WHERE id=?", (job_id,)).fetchone()
        if fresh is not None:
            view = public(fresh, now=now)
            view.update(result)
            return view
    return result


def _make_claimable(job_id: int, now: float) -> None:
    """After a simulated process death, release the lease so a successor can retry."""
    try:
        with database() as conn:
            conn.execute(
                "UPDATE deliveries SET expires=? WHERE id=? AND done=0",
                (now - 0.001, job_id),
            )
    except sqlite3.Error:
        pass


def _bind_receipt_to_waybill(receipt_no: str, waybill_no: str) -> None:
    """Backfill the receipt number onto any business records created ahead of it."""
    with store.edit("waybill"):
        for row in store.rows("waybill"):
            if str(row.get("登记编号", "")) == waybill_no or str(row.get("运单编号", "")) == waybill_no:
                row["送达回执号"] = receipt_no
                break
    with store.edit("receipt"):
        for row in store.rows("receipt"):
            if str(row.get("运单号", "")) == waybill_no:
                row["送达回执号"] = receipt_no
                break


# ── lookup / warehouse settlement ─────────────────────────────────────

def find_delivery(reference: str | None = None, job_id: int | None = None, *, now: float | None = None) -> dict[str, Any] | None:
    now = time.time() if now is None else now
    with reader() as conn:
        if job_id is not None:
            rows = _read_receipts(conn, "SELECT * FROM deliveries WHERE id=?", (job_id,))
        else:
            rows = _read_receipts(
                conn, "SELECT * FROM deliveries WHERE reference=?", (reference,)
            )
        return public(rows[0], now=now) if rows else None


def lookup_by_reference(reference: str, *, now: float | None = None) -> dict[str, Any] | None:
    """采购员按原业务编号查到实际下发的电子运单与送达回执。"""
    view = find_delivery(reference, now=now)
    if view is None:
        return None
    waybill = _find_business_waybill(reference)
    receipt = _load_receipt(view.get("receipt_no"))
    view["waybill"] = waybill_summary(waybill, view.get("receipt_no"))
    view["receipt"] = _receipt_summary(receipt, waybill)
    if waybill is None:
        view["delivered"] = False
        view["effect_written"] = False
    return view


def _load_receipt(receipt_no: str | None, conn: sqlite3.Connection | None = None) -> sqlite3.Row | None:
    if not receipt_no:
        return None
    if conn is not None:
        rows = _read_receipts(
            conn, "SELECT * FROM receipts WHERE receipt_no=?", (receipt_no,)
        )
        return rows[0] if rows else None
    with reader() as own:
        rows = _read_receipts(
            own, "SELECT * FROM receipts WHERE receipt_no=?", (receipt_no,)
        )
        return rows[0] if rows else None


def list_receipts() -> list[dict[str, Any]]:
    with reader() as conn:
        rows = _read_receipts(
            conn, "SELECT * FROM receipts ORDER BY issued_at DESC, receipt_no"
        )
        return [
            _receipt_summary(row, _find_business_waybill(row["reference"]))
            for row in rows
        ]


def get_receipt(receipt_no: str) -> dict[str, Any] | None:
    with reader() as conn:
        rows = _read_receipts(
            conn, "SELECT * FROM receipts WHERE receipt_no=?", (receipt_no,)
        )
        if not rows:
            return None
        row = rows[0]
        waybill = _business_waybill_by_number(row["waybill_no"]) or _find_business_waybill(row["reference"])
        return _receipt_summary(row, waybill)


def locate_receipt(
    *,
    receipt_no: str | None = None,
    waybill_no: str | None = None,
) -> dict[str, Any] | None:
    """Resolve a traceable receipt by number, or by the waybill it bound."""
    if receipt_no:
        found = get_receipt(receipt_no)
        if found is not None:
            return found
        if not waybill_no:
            return None
    if waybill_no:
        matches = list_receipts()
        for row in matches:
            if str(row.get("waybill_no", "")) == str(waybill_no):
                return row
        for row in matches:
            if str(row.get("waybill_id", "")) == str(waybill_no):
                return row
        # The buyer can also hand the original business reference to the
        # warehouse; it resolves to the single waybill bound to that reference.
        for row in matches:
            if str(row.get("reference", "")) == str(waybill_no):
                return row
    return None


def settle_receipt(
    receipt_no: str,
    *,
    waybill_no: str | None = None,
    receiver: str | None = None,
    signed_at: str | None = None,
    abnormal_note: str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Warehouse confirms receipt against the waybill bound by the receipt."""
    now = time.time() if now is None else now
    with database() as conn:
        row = conn.execute(
            "SELECT * FROM receipts WHERE receipt_no=?", (receipt_no,)
        ).fetchone()
        if row is None:
            raise DeliveryNotFound("送达回执不存在")
        bound_waybill = str(row["waybill_no"] or "")
        if not bound_waybill:
            raise ReceiptConflict("送达回执尚未绑定运单")
        if waybill_no and str(waybill_no) != bound_waybill:
            raise ReceiptConflict("只能核销送达回执中绑定的这张运单")
        if row["status"] == "已签收":
            raise ReceiptConflict("该运单已签收")
        if row["status"] != "已送达":
            raise ReceiptConflict("送达回执尚未送达")

        waybill = _business_waybill_by_number(bound_waybill)
        if waybill is None:
            raise ReceiptConflict("送达回执对应的电子运单不存在")
        with store.edit("waybill"):
            for item in store.rows("waybill"):
                if int(item.get("id", 0)) == int(waybill.get("id", 0)):
                    item["签收状态"] = "已签收"
                    if abnormal_note:
                        item["异常备注"] = abnormal_note
                        item["abnormal"] = True
                    break
        conn.execute(
            "UPDATE receipts SET status='已签收', settled_at=?, settled_worker=?, receiver=?, "
            "signed_at=?, abnormal_note=COALESCE(?, abnormal_note) WHERE receipt_no=?",
            (now, receiver, receiver, signed_at, abnormal_note, receipt_no),
        )
        updated = conn.execute(
            "SELECT * FROM receipts WHERE receipt_no=?", (receipt_no,)
        ).fetchone()
        return _receipt_summary(updated, _business_waybill_by_number(bound_waybill))


def reconcile_delivered(*, now: float | None = None) -> list[dict[str, Any]]:
    """Repair legacy rows that show delivered but lack a durable waybill."""
    repaired: list[dict[str, Any]] = []
    with reader() as conn:
        rows = _read_receipts(conn, "SELECT * FROM deliveries WHERE done=1")
    for row in rows:
        if row["waybill_no"]:
            continue
        # A completed delivery must have written its effect; only crash-recovered
        # rows reach here, and re-running is idempotent per business reference.
        receipt_no = row["receipt_no"] or receipt_no_for_job(row["id"])
        effect = materialize_effect(
            row["reference"], row["message"], _decode_payload(row), row["worker"] or "", receipt_no
        )
        with database() as conn:
            conn.execute(
                "UPDATE deliveries SET waybill_id=?, waybill_no=?, receipt_no=? "
                "WHERE id=? AND waybill_no IS NULL",
                (
                    effect["waybill_id"],
                    effect.get("waybill_no"),
                    receipt_no,
                    row["id"],
                ),
            )
            _upsert_receipt(
                conn,
                receipt_no=receipt_no,
                job_id=row["id"],
                reference=row["reference"],
                waybill=effect["waybill"],
                worker=row["worker"] or "",
                generation=int(row["generation"] or 0),
                now=time.time() if now is None else now,
            )
        repaired.append(effect)
    return repaired
