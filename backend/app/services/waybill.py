"""电子运单领域服务：承运商核发运单，管理装车时间和预计到达。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class WaybillService(BaseModuleService):
    MODULE = "waybill"
    ENTITY = "运单核发"
    OPERATION_TERM = "核发运单"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "调度单号", "业务编号", "运单编号", "送达回执号", "实际装车时间",
        "预计到达", "签收状态", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["调度单号", "实际装车时间", "预计到达"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"核发运单": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
