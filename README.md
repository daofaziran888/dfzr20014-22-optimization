# 物流承运商招标调度服务

货主发布运输需求，承运商参与竞标报价，系统根据报价时效和运力评分自动匹配中标方并生成调度指令，衔接电子运单和签收对账。

运行 `make setup` 安装依赖，`make run` 启动服务。OpenAPI 规范位于 `/openapi.json`，交互式接口文档位于 `/docs`。运行 `make test` 检查服务契约。

```sh
curl http://127.0.0.1:8000/api/health
curl -X POST http://127.0.0.1:8000/api/dispatch/jobs -H 'Content-Type: application/json' -d '{"reference":"RADIO-017","message":"发送排期"}'
curl -X POST http://127.0.0.1:8000/api/dispatch/claim -H 'Content-Type: application/json' -d '{"worker":"node-01"}'
curl http://127.0.0.1:8000/api/dispatch/jobs
```

用领取响应中的 `id` 与 `token` 向 `POST /api/dispatch/jobs/{id}/ack` 发送完成回执。租约有效期为 60 秒，可按 `generation`/`token` 判断租约是否已被接替；`POST /api/dispatch/jobs/{id}/release` 可让未完成租约立即到期由接手人重投。重复投递相同编号及内容会返回原记录，编号冲突或租约失效返回 HTTP 409。数据保存在 `backend/runtime/`。`POST /api/intake/{模块}` 按各模块的字段契约登记资料。

### 送达一致性

一次投递确认后会同时写下三样东西：业务侧的调度单、实际下发的电子运单，以及可追查的送达回执（`POD-xxxx`，由投递 id 稳定派生）。

- 运单以投递的业务编号 `reference` 为幂等键；重试、接管或重投只会复用同一张运单，车辆不会重复下发。
- 队列的 `done` 标记在运单与回执都落库后才提交；若进程在运单写入后、确认提交前中断，运单仍然持久化，可由接手人继续。
- 投递状态区分 `completed`（队列确认）与 `delivered`（运单已实际生成），等待恢复时可据此判断是“实际送达”还是“仍可办理”。
- 采购员用 `GET /api/dispatch/trace?reference=...` 按原业务编号查到运单号和回执号。
- 仓库用 `POST /api/dispatch/receipts/{receipt_no}/sign` 核销签收；只能签这张回执绑定的运单，重复签收返回 409。
- `POST /api/dispatch/reconcile`（服务启动时也会自动执行）为历史“已送达”投递补建持久化运单。
