"""签收回执领域服务：仓库按送达回执绑定的电子运单确认签收。

签收只核销送达回执中记录的那张运单：运单号可以按业务编号/登记编号/回执号解析，
但无法旁路回执去签另一张单。没有可追查送达回执的运单不允许核销。
"""
from __future__ import annotations

from typing import Any

from app import delivery_ledger
from app.services.base import BaseModuleService


class ReceiptService(BaseModuleService):
    MODULE = "receipt"
    ENTITY = "签收单"
    OPERATION_TERM = "确认签收"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "运单号", "送达回执号", "收货人", "签收时间", "异常备注",
        "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["运单号", "收货人", "签收时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认签收": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _pre_action_check(self, entry: dict[str, Any], action: str) -> str | None:
        if action != "确认签收":
            return None
        trace = self._resolve_trace(entry)
        if trace is None:
            return "该运单没有可追查的送达回执，不能核销签收"
        if not trace.get("traceable") or not trace.get("waybill_no"):
            return "该运单没有可追查的送达回执，不能核销签收"
        if trace.get("status") == "已签收":
            return "该运单已签收"
        if trace.get("status") != "已送达":
            return "该运单尚未送达，不能核销签收"
        provided = str(entry.get("运单号") or "")
        bound = {
            str(trace.get("receipt_no") or ""),
            str(trace.get("waybill_no") or ""),
            str(trace.get("waybill_id") or ""),
            str(trace.get("reference") or ""),
        }
        if not provided or (
            provided not in bound
            and provided != str((trace.get("waybill") or {}).get("waybill_no") or "")
        ):
            return "只能核销送达回执中绑定的这张运单"
        # Normalise so the receipt row and the waybill share the same number.
        entry["送达回执号"] = trace["receipt_no"]
        entry["运单号"] = trace["waybill_no"]
        return None

    def _resolve_trace(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        receipt_no = entry.get("送达回执号")
        waybill_no = entry.get("运单号")
        return delivery_ledger.locate_receipt(
            receipt_no=str(receipt_no) if receipt_no else None,
            waybill_no=str(waybill_no) if waybill_no else None,
        )

    def _cross_module_side_effect(self, entry: dict[str, Any], action: str) -> None:
        if action != "确认签收" or entry.get("status") != "已确认":
            return
        trace = self._resolve_trace(entry)
        if trace is None:
            return
        try:
            delivery_ledger.settle_receipt(
                trace["receipt_no"],
                waybill_no=entry.get("运单号"),
                receiver=entry.get("收货人"),
                signed_at=entry.get("签收时间"),
                abnormal_note=entry.get("异常备注"),
            )
        except (delivery_ledger.ReceiptConflict, delivery_ledger.DeliveryNotFound):
            # A concurrent settlement already won; the waybill side is already
            # consistent, so leave the receipt record as-is.
            return
