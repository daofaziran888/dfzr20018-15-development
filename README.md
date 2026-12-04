# 中药材种植溯源管理平台

种植户、质检员和采购商协作管理中药材从种源选育、田间管理、采收加工到流通溯源的全链条数据，确保每批药材可追溯至具体地块与农事操作。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/PatrolView.vue         巡田验收汇单专用工作台（/patrol）
│   ├── src/data/modules.ts              19个业务模块配置
│   ├── src/api/              统一请求封装（含 patrol.ts 巡田接口）
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/patrol.py    巡田验收汇单专用工作流接口（/api/patrol/*）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/patrol.py   汇单领域服务（批量确认/回执幂等/凭据锁/争议/范围/快照）
│   ├── app/services/base.py     共享服务骨架
│   ├── app/patrol_seed.py       东/南/西巡田场景种子数据
│   └── app/store.py          SQLite 文档仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 种源管理 | `seed_source` | 种源档案 | 品种名称、种源产地、供应单位 |
| 地块台账 | `plot` | 种植地块 | 地块编号、面积亩数、土壤类型 |
| 农事记录 | `cultivation` | 农事台账 | 操作类型、操作日期、使用农资 |
| 农药施用 | `pesticide` | 施药记录 | 农药名称、稀释倍数、施用面积 |
| 施肥管理 | `fertilizer` | 施肥记录 | 肥料名称、施用量、施用方式 |
| 灌溉排涝 | `irrigation` | 灌溉记录 | 灌溉方式、用水量、灌溉时段 |
| 生长观测 | `growth` | 观测记录 | 观测日期、株高厘米、叶片数 |
| 采收记录 | `harvest` | 采收批次 | 采收日期、采收部位、鲜重公斤 |
| 产地加工 | `processing` | 加工记录 | 加工方法、加工日期、成品名称 |
| 质量检测 | `quality_test` | 检测报告 | 检测项目、检测标准、检测结果 |
| 仓储管理 | `warehouse` | 入库记录 | 批次编号、入库数量、仓储条件 |
| 溯源码 | `trace_code` | 溯源码 | 溯源码号、关联批次、生成日期 |
| 认证管理 | `certification` | 认证档案 | 认证类型、认证机构、发证日期 |
| 采购订单 | `purchase` | 订单 | 采购商、药材品种、订购数量 |
| 出库发运 | `shipment` | 发运单 | 发运批次、承运单位、发运日期 |
| 退货处理 | `return_order` | 退货单 | 退货原因、退货数量、申请日期 |
| 行情监测 | `price_trend` | 行情数据 | 药材品种、市场报价、报价日期 |
| 产量年报 | `annual_output` | 年报统计 | 统计年度、总产量公斤、平均亩产 |
| 巡田验收汇单 | `patrol_acceptance` + 专用路由 `/api/patrol/*` | 验收汇单/地块核对明细/验收回执 | 汇单编号、观测日期、巡田轮次、地块编号、核对状态、回执编号、批准范围 |

## 巡田验收汇单（批量成熟核对）

生长观测原本只能逐条登记/动作，缺少「按观测日期 + 地块 + 巡田轮次整组批量确认」。
新增 `patrol_acceptance` 聚合模块（`app/services/patrol.py` 领域服务、
`app/routers/patrol.py` 专用路由，前端专用工作台 `frontend/src/views/PatrolView.vue`，
导航入口「巡田验收汇单」→ `/patrol`）。

核心规则与接口（业务失败统一 HTTP 200 + `{ok:false,code,message}`）：

- **轮次化核对**：汇单按 `巡田日期 + 轮次编号` 组卷，每个地块的明细精确绑定本轮测量编号；
  同一地块同一天的两次测量按 `测量序号` 一并核对；传入其他轮次（含上周已确认）的观测
  会返回 `ROUND_MISMATCH`，不能拿上周确认顶替今天草稿。
- **整组批量确认**：`POST /api/patrol/sheets/{汇单编号}/batch-confirm`
  （或按日期入口 `POST /api/patrol/batch-confirm`）逐地块返回结果；
  部分地块出错时其余成功地块照常出具回执，错误地块更正后可重试。
- **回执幂等**：每地块每轮次唯一回执（`patrol_receipt`，编号 `RCP-…`）；
  相同批次键/逻辑键/同核对人重试只返回原回执（`replayed:true`），绝不多一份。
- **凭据互斥**：`POST /api/patrol/credentials/{凭据编号}/claim` 领取独占核对锁，
  两位核对人员同时核对同一东地合格凭据时，第二个领取/核对返回 `CREDENTIAL_LOCKED`；
  并发核对由 SQLite `BEGIN IMMEDIATE` 事务串行化，保证恰好一份回执。
- **样片归属争议**：`POST /api/patrol/corrections` 提交归属更正（在途 `更正中`），
  `POST /api/patrol/corrections/{编号}/resolve` 裁定、
  `POST /api/patrol/samples/{编号}/recheck` 补核。登记地块上的阻塞争议未裁定前
  该地块批量确认返回 `SAMPLE_DISPUTE_OPEN`；被主张地块（如东地）只把争议样片作为
  非阻塞挂账，基于无争议观测照常申请开工；南地等无争议地块可单独 `confirm`/放行。
- **批准范围闸门**：`POST /api/patrol/approvals` 发布批准地块清单；
  `POST /api/patrol/work-starts`（开工申请，返回「无争议观测 + 争议样片」核对范围）、
  `POST /api/patrol/work-starts/{编号}/approve`、一步式 `POST /api/patrol/release`
  都会校验地块在批准范围内，越界返回 `SCOPE_EXCEEDED`。
- **采收联动与快照审计**：采收登记 `POST /api/harvest` 时携带
  `关联巡田验收汇单`，服务端校验该地块本轮已有有效回执，登记后回写汇单明细；
  `POST /api/patrol/observations/{编号}/corrections`（或 `/data-corrections`）
  记录采收后数据更正，而回执中的 `核对快照` 永久保留核对当时实际值；
  `GET /api/patrol/verified-values?sheet=&plot=` 同时返回核对时快照、当前值与更正留痕。
- 通用外壳仍可用：`GET /api/patrol_acceptance`（列表/筛选/分页）、
  `GET /api/patrol_acceptance/{id}`、`POST /api/patrol_acceptance`、
  `POST /api/patrol_acceptance/{id}/actions`（动作 `批量确认` 分派到同一领域服务）。

种子数据在 `app/patrol_seed.py` 完整还原任务场景：2026-12-04 轮次的东/南/西三块相邻地、
东地当天两次测量与上周旧回执、西地样片 `SMP-20261204-XI-01` 归属东地的在途更正、
仅覆盖东/南的批准范围 `APV-HARV-20261204-01`。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
