# 古树名木保护管理系统

古树保护工程师、巡护技师和养护专员共同管理古树名木保护信息，记录生长监测数据，制定养护方案后按规程编制保护档案。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台（缺素复查/领料模块含 L5 作业台）
│   ├── src/data/modules.ts              22个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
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
| 古树登记 | `tree_register` | 古树档案 | 古树编号、树种名称、树龄估算 |
| 生长监测 | `growth_monitor` | 监测记录 | 监测编号、古树编号、新梢长度 |
| 土壤检测 | `soil_test` | 检测记录 | 检测编号、古树编号、有机质含量 |
| 养护方案 | `conserve_plan` | 养护方案 | 方案编号、古树编号、养护类型 |
| 病虫害防治 | `pest_control` | 防治记录 | 防治编号、古树编号、害虫种类 |
| 空洞探测 | `cavity_detect` | 探测记录 | 探测编号、古树编号、探测方法 |
| 修剪记录 | `pruning_record` | 修剪记录 | 修剪编号、古树编号、修剪部位 |
| 支撑加固 | `support_install` | 加固记录 | 加固编号、古树编号、支撑类型 |
| 根系保护 | `root_protect` | 保护记录 | 记录编号、古树编号、根系裸露 |
| 树干测量 | `trunk_measure` | 测量记录 | 测量编号、古树编号、胸径CM |
| 叶片分析 | `leaf_analysis` | 分析记录 | 分析编号、古树编号、叶片含氮 |
| 缺素待复查单 | `deficiency_recheck` | 缺素待复查单 | 复查单号、叶样编号、待补指标、实际复核范围 |
| 灌溉记录 | `irrigation_log` | 灌溉记录 | 灌溉编号、古树编号、灌溉方式 |
| 铭牌管理 | `heritage_sign` | 铭牌档案 | 铭牌编号、古树编号、铭牌材质 |
| 光照条件 | `light_condition` | 光照记录 | 记录编号、古树编号、光照强度 |
| 风险评估 | `risk_assess` | 评估记录 | 评估编号、古树编号、倒伏风险 |
| 施肥方案 | `fertilizer_plan` | 施肥记录 | 施肥编号、古树编号、肥料类型 |
| 施肥领料 | `fertilizer_pickup` | 施肥领料单 | 领料编号、申请组、肥料成分、申请/实发/余量KG、实际可领人 |
| 周边环境 | `surround_env` | 环境记录 | 记录编号、古树编号、硬化面积 |
| 繁殖培育 | `propagation` | 繁殖记录 | 繁殖编号、母树编号、繁殖方式 |
| 应急救护 | `emergency_rescue` | 救护记录 | 救护编号、古树编号、受灾类型 |
| 保护档案 | `archive_report` | 档案记录 | 档案编号、古树编号、档案类型 |

## L5 缺素待复查场景

种子数据内置完整的 L5 业务链路（叶样 `L5` / `LEAF-L5` / 复查单 `QFC-L5-001`）：

- 叶片分析已确认氮低（含氮 1.06%），钾回执迟到，`叶片含钾` 为 `null`（未回）；
  复查单的指标台账中钾为 `待补 / 结果值=null`，与实测零值 `0` 严格区分。
- 仓库为 L5 备好 6kg 纯氮（批次 `BATCH-N-PURE-06`，领料单 `PICK-L5-01`），
  仅实发 2kg（发放明细 `ISS-L5-01`，纯氮，已用于首批 2 株），余 4kg 在库待原单续领；
  另一组 `PICK-G2-01`（G2 养护组，凭 `LEAF-0001` 氮低依据）申请同一批 4kg。
- 钾低结果（0.43%）经复查单正式录入后同步回叶片分析；核对原领用确认已发 2kg
  按真实成分为纯氮，禁止改记氮钾混合肥；已领记录锁定，重开/重复编号/违规改成分均被拒绝。
- 分配核对按“专属预留 + 原单接续”判定：4kg 的实际可领人为
  `秦施肥（L5养护组）` 所属的 `PICK-L5-01`；G2 申请依据合格但不承接本预留批次，转待调配。
- 续领只能在原领料单上追加新的发放明细（`POST /api/fertilizer_pickup/{id}/issue`），
  叶片分析通过追溯接口回查确实用掉的量与原依据。

场景专用接口（业务规则在 `app/services/deficiency_recheck.py` 与
`app/services/fertilizer_pickup.py`）：

| 方法与路径 | 作用 |
| --- | --- |
| `POST /api/deficiency_recheck/{id}/supplement` | 正式补录迟到指标（钾回执），断线重试幂等 |
| `POST /api/deficiency_recheck/{id}/check-pickup` | 沿原待办核对原领用数量与真实成分 |
| `GET  /api/deficiency_recheck/scenario/L5` | 叶片分析→复查单→领料→分配→施肥方案全链路追溯 |
| `GET  /api/fertilizer_pickup/allocation?sample=L5` | 刷新领料列表并核对批次余量实际可领人（结论写回） |
| `POST /api/fertilizer_pickup/{id}/issue` | 登记一笔新发放明细（额度/成分/编号防重校验） |
| `POST /api/fertilizer_pickup/{id}/correct-composition` | 尝试更正已发成分（恒拒绝，锁定真实成分） |

标准动作接口同样支持结构化参数：`POST /api/deficiency_recheck/{id}/actions`
与 `POST /api/fertilizer_pickup/{id}/actions` 的 body 可带 `"values": {...}`。
前端在“缺素待复查单”和“施肥领料”两个模块页内置 L5 作业台（`ScenarioPanel.vue`）。
场景回归测试见 `backend/tests/test_l5_recheck.py`（20 个用例）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
