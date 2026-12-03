"""调度指令领域服务：货源匹配后下发调度，action完成后自动生成电子运单。

运单生成以业务编号（``业务编号``）为幂等键：同一条投递无论被重试、接管还是重投，
都只会绑定同一张电子运单，并携带可追查的送达回执号。
"""
from __future__ import annotations

from typing import Any

from app import delivery_ledger
from app.services.base import BaseModuleService


class DispatchService(BaseModuleService):
    MODULE = "dispatch"
    ENTITY = "调度单"
    OPERATION_TERM = "下发调度"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "承运商", "分配运单", "车辆编号", "发车时间", "登记编号",
        "业务编号", "运单编号", "送达回执号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["承运商", "分配运单", "车辆编号", "发车时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"下发调度": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _cross_module_side_effect(self, entry: dict[str, Any], action: str) -> None:
        if action == "下发调度" and entry.get("status") == "已确认":
            self._generate_waybill_and_tracking(entry)

    def _generate_waybill_and_tracking(self, dispatch_entry: dict[str, Any]) -> None:
        waybill = delivery_ledger.ensure_waybill_for_dispatch(dispatch_entry)
        if dispatch_entry.get("送达回执号") and not waybill.get("送达回执号"):
            waybill["送达回执号"] = dispatch_entry["送达回执号"]
