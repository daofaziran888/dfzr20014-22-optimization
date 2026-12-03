from pydantic import BaseModel, ConfigDict, Field


class Intake(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class ShipmentInput(Intake):
    '货主在运输需求中核对货物品名和要求到达日期，由负责人执行发布需求。'
    field_1: str = Field(
        alias='货物品名',
        min_length=1,
    )
    field_2: str = Field(
        alias='起运地',
        min_length=1,
    )
    field_3: str = Field(
        alias='目的地',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='要求到达日期',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class CarrierInput(Intake):
    '货主在承运商库中核对运力规模和信用评级，由负责人执行准入审核。'
    field_1: str = Field(
        alias='公司名称',
        min_length=1,
    )
    field_2: str = Field(
        alias='运力规模',
        min_length=1,
    )
    field_3: str = Field(
        alias='信用评级',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='合作状态',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class BidInput(Intake):
    '承运商在竞价报价中核对报价金额和承诺时效，由负责人执行提交报价。'
    field_1: str = Field(
        alias='承运商',
        min_length=1,
    )
    field_2: str = Field(
        alias='投标运单',
        min_length=1,
    )
    field_3: str = Field(
        alias='报价金额',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='承诺时效',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class MatchInput(Intake):
    '系统在智能匹配中对推荐承运商和综合评分，由负责人执行确认匹配。'
    field_1: str = Field(
        alias='推荐承运商',
        min_length=1,
    )
    field_2: str = Field(
        alias='综合评分',
        min_length=1,
    )
    field_3: str = Field(
        alias='报价排名',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='匹配时间',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class DispatchInput(Intake):
    '货主在调度指令中核对车辆编号和发车时间，由负责人执行下发调度。'
    field_1: str = Field(
        alias='承运商',
        min_length=1,
    )
    field_2: str = Field(
        alias='分配运单',
        min_length=1,
    )
    field_3: str = Field(
        alias='车辆编号',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='发车时间',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )
    field_9: str | None = Field(
        alias='业务编号',
        default=None,
        description='投递业务编号，用于把调度单绑定到实际下发的电子运单',
    )
    field_10: str | None = Field(
        alias='送达回执号',
        default=None,
        description='可追查送达回执，仓库据此核销签收',
    )


class WaybillInput(Intake):
    '承运商在电子运单中核对实际装车时间和预计到达，由负责人执行核发运单。'
    field_1: str = Field(
        alias='调度单号',
        min_length=1,
    )
    field_2: str = Field(
        alias='实际装车时间',
        min_length=1,
    )
    field_3: str = Field(
        alias='预计到达',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='签收状态',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )
    field_9: str | None = Field(
        alias='业务编号',
        default=None,
        description='由调度投递带入，采购员可据此追溯实际下发的运单',
    )
    field_10: str | None = Field(
        alias='运单编号',
        default=None,
        description='电子运单编号，例如 WAYB-0001',
    )
    field_11: str | None = Field(
        alias='送达回执号',
        default=None,
        description='绑定的可追查送达回执',
    )


class TrackingInput(Intake):
    '承运商在在途跟踪中核对当前坐标和到达时间，由负责人执行上报位置。'
    field_1: str = Field(
        alias='关联运单',
        min_length=1,
    )
    field_2: str = Field(
        alias='当前坐标',
        min_length=1,
    )
    field_3: str = Field(
        alias='到达时间',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='停留时长',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class ReceiptInput(Intake):
    '收货人在签收回执中核对收货人和签收时间，由负责人执行确认签收。'
    field_1: str = Field(
        alias='运单号',
        min_length=1,
    )
    field_2: str = Field(
        alias='收货人',
        min_length=1,
    )
    field_3: str = Field(
        alias='签收时间',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='异常备注',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )
    field_9: str | None = Field(
        alias='送达回执号',
        default=None,
        description='只能核销这张送达回执绑定的电子运单',
    )


class IncidentInput(Intake):
    '承运商在异常事件中对事件类型和处理措施，由负责人执行提交事件。'
    field_1: str = Field(
        alias='事件类型',
        min_length=1,
    )
    field_2: str = Field(
        alias='关联运单',
        min_length=1,
    )
    field_3: str = Field(
        alias='发生时间',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='处理措施',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class SettlementInput(Intake):
    '货主在运费结算中核对运费总额和对账状态，由负责人执行生成结算。'
    field_1: str = Field(
        alias='结算周期',
        min_length=1,
    )
    field_2: str = Field(
        alias='运单数量',
        min_length=1,
    )
    field_3: str = Field(
        alias='运费总额',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='对账状态',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class RatingInput(Intake):
    '货主在运力评分中核对准时率和完好率，由负责人执行更新评分。'
    field_1: str = Field(
        alias='承运商',
        min_length=1,
    )
    field_2: str = Field(
        alias='准时率',
        min_length=1,
    )
    field_3: str = Field(
        alias='完好率',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='服务评分',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class RouteInput(Intake):
    '货主在线路规划中核对标准里程和常规时效，由负责人执行维护线路。'
    field_1: str = Field(
        alias='起点城市',
        min_length=1,
    )
    field_2: str = Field(
        alias='终点城市',
        min_length=1,
    )
    field_3: str = Field(
        alias='标准里程',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='常规时效',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class CargoAuditInput(Intake):
    '承运商在货物核查中核对品名对照和数量核对，由负责人执行通过核查。'
    field_1: str = Field(
        alias='运单号',
        min_length=1,
    )
    field_2: str = Field(
        alias='品名对照',
        min_length=1,
    )
    field_3: str = Field(
        alias='数量核对',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='包装状况',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class InsuranceInput(Intake):
    '货主在货值保险中核对货值金额和保费费率，由负责人执行确认投保。'
    field_1: str = Field(
        alias='运单号',
        min_length=1,
    )
    field_2: str = Field(
        alias='货值金额',
        min_length=1,
    )
    field_3: str = Field(
        alias='保费费率',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='保单号',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class ContractShipInput(Intake):
    '货主在承运合同中核对运费单价和结算方式，由负责人执行签订合同。'
    field_1: str = Field(
        alias='承运商',
        min_length=1,
    )
    field_2: str = Field(
        alias='合同期限',
        min_length=1,
    )
    field_3: str = Field(
        alias='运费单价',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='结算方式',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class ReturnGoodsInput(Intake):
    '收货人在回单退回中核对退货原因和退货数量，由负责人执行处理退货。'
    field_1: str = Field(
        alias='原运单号',
        min_length=1,
    )
    field_2: str = Field(
        alias='退货原因',
        min_length=1,
    )
    field_3: str = Field(
        alias='退货数量',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='处理意见',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class PerformanceInput(Intake):
    '货主在履约考核中核对综合得分和奖惩建议，由负责人执行审定考核。'
    field_1: str = Field(
        alias='考核周期',
        min_length=1,
    )
    field_2: str = Field(
        alias='承运商',
        min_length=1,
    )
    field_3: str = Field(
        alias='综合得分',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='奖惩建议',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


class UrgeInput(Intake):
    '货主在催单提醒中核对催办原因和处置结果，由负责人执行发出催办。'
    field_1: str = Field(
        alias='被催运单',
        min_length=1,
    )
    field_2: str = Field(
        alias='催办原因',
        min_length=1,
    )
    field_3: str = Field(
        alias='催办次数',
        min_length=1,
    )
    field_4: str | None = Field(
        alias='处置结果',
        default=None,
    )
    field_5: str | None = Field(
        alias='登记编号',
        default=None,
    )
    field_6: str | None = Field(
        alias='负责人',
        default=None,
    )
    field_7: str | None = Field(
        alias='生效版本',
        default=None,
    )
    field_8: str | None = Field(
        alias='备注说明',
        default=None,
    )


PAYLOADS = {
    'shipment': ShipmentInput,
    'carrier': CarrierInput,
    'bid': BidInput,
    'match': MatchInput,
    'dispatch': DispatchInput,
    'waybill': WaybillInput,
    'tracking': TrackingInput,
    'receipt': ReceiptInput,
    'incident': IncidentInput,
    'settlement': SettlementInput,
    'rating': RatingInput,
    'route': RouteInput,
    'cargo_audit': CargoAuditInput,
    'insurance': InsuranceInput,
    'contract_ship': ContractShipInput,
    'return_goods': ReturnGoodsInput,
    'performance': PerformanceInput,
    'urge': UrgeInput,
}
