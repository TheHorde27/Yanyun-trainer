# 分阶段开发计划与任务清单（Phase 1 · Sprint 1.4 实施中）

> - **开发纪律**：严格遵循 SDD 模式——每个 Phase/Sprint 结束均须通过自动化测试门禁、提交阶段总结报告并经外部复审确认后，方可进入下一阶段。
> - **审核与当前授权范围**：Phase 0 v3（`dc7e2c3`）已获有条件通过；Sprint 1.1（`91fa05d`）已通过外部复审；Sprint 1.2（`3505d84`）已通过外部复审；**Sprint 1.3（`139b94e`）已通过外部复审**；当前外部审核**授权实施 Phase 1 / Sprint 1.4**（被动装备截图粘贴/上传与本地 OCR 草稿确认、软指纹三选一消歧与修正留痕、`[转]` 保守解析、无 OCR 完整手录降级、仅监听 `127.0.0.1` 的本地 FastAPI 接口、React 桌面/副屏业务工作台、Windows 一键启动脚本 `start.bat` 及 Playwright 关键闭环 E2E 验收）。**真实国服 115 阶游戏样本未采集前保持 `PENDING_REAL_DATA_CAPTURE`，真实游戏材料消耗建议继续沿用实机验收门禁；`git commit` / `git push` 与公开仓库发布须待用户明确指令。**

---

## 阶段总览路线图

```mermaid
flowchart LR
    P0["Phase 0 v3（dc7e2c3）<br/>调研、需求与架构复审<br/>✅ 有条件通过"] --> P1A["Phase 1 / Sprint 1.1（91fa05d）<br/>工程骨架、规则 Schema、全流派配置骨架<br/>✅ 复审通过"]
    P1A --> P1B["Phase 1 / Sprint 1.2（3505d84）<br/>领域模型、保护契约、预算会话<br/>SQLite 持久化与原子幂等反馈<br/>✅ 复审通过"]
    P1B --> P1C["Phase 1 / Sprint 1.3（139b94e）<br/>确定性面板计算、转律/报价门禁<br/>配装搜索、状态转移规划与本地 CLI<br/>✅ 复审通过"]
    P1C --> P1D["Phase 1 / Sprint 1.4（当前授权）<br/>被动截图 OCR、本地 FastAPI<br/>React 工作台、start.bat 与 Playwright E2E"]
    P1D --> P2["Phase 2（证据补齐与分发）<br/>其余流派独立校准 + 社区轴本地导入（需独立验证升 Tier 1）<br/>+ 面板/材料 OCR + Windows 单包分发"]
    P2 --> P3["Phase 3（生态与可选扩展）<br/>决策复盘看板 + 国际化 + 可选只读 AI/MCP"]
```

---

## Phase 1：MVP 首个可验收闭环（4 个 Sprint）

### 进入 Phase 1 前置门禁与当前状态
1. ✅ Phase 0 v3（`dc7e2c3`）、Sprint 1.1（`91fa05d`）、Sprint 1.2（`3505d84`）与 **Sprint 1.3（`139b94e`）均已通过外部复审**，当前授权进入 **Sprint 1.4**；
2. ⚠️ 本地环境说明：当前研发机全局为 `Python 3.15.0`（内置 `sqlite3 3.53.4`）与 `Node v24.16.0`（`npm.cmd 11.13.0`）。经实测：`fastapi` / `uvicorn` / `pydantic` / `pillow` / `httpx` 均具备 `Python 3.15` 预编译 Wheel；`rapidocr-onnxruntime` 依赖的 `onnxruntime` 在 `Python 3.15` 尚无官方 Wheel（需 `Python 3.12` 启用）。Sprint 1.4 通过可插拔 `OcrProvider` 接口同时支持 `RapidOcrProvider`（Python 3.12 ONNX）、`WindowsOcrProvider`（Windows 内置离线 `zh-Hans-CN` `Windows.Media.Ocr`）与 `DisabledOcrProvider`（OCR 不可用时无缝降级为完整手录流程），且所有核心包（`domain`/`calculator`/`optimizer`/`planner`）继续维持纯标准库零外部依赖；
3. 明确区分两类验收测试启动节奏：**合成契约与浏览器 E2E 验证**使用独立测试夹具与 `examples/synthetic/` 合成示例（界面与 API 显式标注 `synthetic` 与 `PENDING_REAL_DATA_CAPTURE`，严禁冒充游戏数值证据）；**横刀与会意真实单步闭环验收**严格按 [mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md) 第 4 节模板与 [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) 第 4 节采样清单采集真实游戏数据，真实数据缺失前保持 `PENDING_REAL_DATA_CAPTURE`，**真实游戏材料消耗建议继续严格执行实机验收门禁**。

### Sprint 拆分与验收映射（总计 53 项：`AC-001` ~ `AC-053`）

| 迭代 | 模块 | 核心交付物 | 对应自动化验收门禁 | 当前授权状态 |
| :--- | :--- | :--- | :--- | :---: |
| **Sprint 1.1** | 工程骨架、规则 Schema、全流派配置骨架与合规声明 | • 初始化 Python 3.12 项目配置（`pyproject.toml`, `pytest`, `ruff`, `mypy`）+ React/Vite/TypeScript 最小可构建前端骨架<br>• 建立 `rules/schema/` 与本地/CI 可复用校验入口（含完整性、版本对齐与非法目录防护）<br>• 落地全 12 官方流派 + 合法自定义双武学配置骨架 + 已验证规则范围 + 横刀/会意合成样例<br>• 建立 MIT `LICENSE`、`THIRD_PARTY_NOTICES.md`、`README` 最短本地命令与 [sprint-1.1-report.md](./sprint-1.1-report.md) | `AC-043`（全项）、`AC-039`（**仅配置结构验证**，不含计算部分） | **✅ 已通过复审（`91fa05d`）** |
| **Sprint 1.2** | 领域模型、保护契约、预算会话与 SQLite 持久化 | • 纯 stdlib 零外部依赖领域核心（`domain/`）：角色、唯一装备实体（含 `origin_tier`、`unlocked_set_ids`、转律完整性与冷却证据）、多配装槽位级 `selected_set_id`、8 条统一素材保护判定、受保护消耗前检与报价绑定模型（`equipment_id` + 适用修订）<br>• 独立 SQLite WAL 适配器（`adapters/sqlite/`）：双形态 v1（`1dde046`/`d3258a8`）→ v2 迁移与迁移前热备份快照、一致读快照 JSON 导出与严格校验恢复、持久化 `CultivationSession` / `SessionBudgetCap`、`ActionCostQuote` 与审计日志<br>• 单一 `BEGIN IMMEDIATE` 原子幂等反馈事务（UTC 实际时刻顺序校验 + 延迟反馈归属 + 失败全回滚 + 跨角色隔离）与 [sprint-1.2-report.md](./sprint-1.2-report.md) | `AC-001~003`（持久化与生效引用集合）, `AC-010`（仓储备份恢复）, `AC-020`（领域事务与 `STALE` 联动）, `AC-024~029`, `AC-041`, `AC-049`（事务与重启持久化部分）, `AC-051`（全项）, `AC-053`（报价绑定存储与修订失效模型部分） | **✅ 已通过复审（`3505d84`）** |
| **Sprint 1.3** | 计算内核、全空间配装搜索、数据门禁、状态转移规划器与本地手录 CLI | • 防重算底子反推 / `PARTIAL_BASELINE`（含**截断值不足以证明溢出/降档门禁 `AC-052`**） / `DELTA_ONLY` 最小基准边界 + 确定性战斗伤害数学核 + 分级评估与缺失成本（含**玩家单步报价绑定 `equipment_id` 与修订 `AC-053`**）/基准/参数门禁<br>• 转律三操作资格、历史完整性、冷却证据、排除池、空池与恢复边界判定器<br>• 配装组合搜索（小规模全空间精确穷举含 `2+1+1`/散件/免费换套/防双枪复用 + 严格前提帕累托剪枝 + 标 `APPROXIMATE` 束搜索）<br>• 完整状态转移规划器（读取 `ACTIVE` 会话剩余预算、库存来源/操作等阶/预算归属三口径拆分、素材按实际装备等阶匹配与跨阶规则门禁、单步随机承诺 + 条件分支、确定性 Tie-breaker、`HOLD` 口径、作用域受限的可证明硬止损含双反例）<br>• 独立于核心计算的最小本地手录 CLI 入口、横刀/会意合成可运行示例与 [sprint-1.3-report.md](./sprint-1.3-report.md) | `AC-002~003`（面板与规划使用）, `AC-009`, `AC-011~023`（含 `AC-020` 重算部分）, `AC-030~038`, `AC-039`（计算部分）, `AC-040`, `AC-045~050`（含 `AC-049` 规划停推部分）, `AC-052`, `AC-053`（规划门禁集成部分） | **✅ 已通过复审（`139b94e`）** |
| **Sprint 1.4** | 被动 OCR、本地 FastAPI 与 React 桌面/副屏 UI 闭环 | • 被动截图上传/粘贴与可插拔本地 OCR 适配器（RapidOCR ONNX / Windows 内置离线 OCR / 禁用降级；斜拍 DP 配对与保守纠错；零模拟输入与零抓屏；`[转]` 保守解析不误设历史完整或冷却就绪）+ 领域软指纹三选一消歧与修正 diff 留痕<br>• 仅监听 `127.0.0.1` 的 FastAPI 本机接口与单进程离线静态托管（覆盖档案/装备/配装/库存/轮次/报价/规划/反馈/备份恢复，完整保留 `ALL` 库存+115 预算拆分与素材实际等阶扣账回归）<br>• React 桌面/副屏工作台（首页贴图/手录直达、合成演示与真实档案证据状态分明、建议卡含库存来源/匹配额度、免费换装明细、素材选择/延迟归属/受保护二次确认与备份本地限定确认）<br>• Windows 一键启动脚本 `start.bat`、Playwright 端到端闭环（横刀+会意+无 OCR 手录+备份恢复+纯离线）与 [sprint-1.4-report.md](./sprint-1.4-report.md) | `AC-004~008`, `AC-010`（UI/API 入口）, `AC-042`, `AC-044` → **提交 Phase 1 / Sprint 1.4 复审报告** | **✅ 本轮授权实施** |

---

## Phase 2：全流派证据补齐、社区轴本地导入与普通玩家分发

1. **其余 10 流派数值校准**：随玩家/社区独立实测样本补齐 115 阶五维精确系数、14 组套装数值、其余直伤流派基线及牵丝·霖纯奶/裂石·威纯 T/止戈 PVP 专项模型。
2. **用户本地社区 `.xlsx` 技能轴导入器（100% 独立原创实现）**：不预置任何 `.xlsx` 原件，不复制无协议仓库代码；导入后强制保留原始来源与 **`COMMUNITY_IMPORTED`** 状态，**仅当通过本项目独立实测锚点验证后，才可升级为 `Tier 1 (VERIFIED_ROTATION_DPS)`**。
3. **导入与培养工具扩展**：角色面板与材料背包截图 OCR、定音互换与历史转律储存库启用规划、承音/传律跨阶保值计算器、武库造诣竞争评估。
4. **Windows 免环境一键发行包**：PyInstaller + 托盘启动器 + 便携 ZIP/安装包（程序与数据目录分离）。

---

## Phase 3：决策复盘、国际化与可选只读 AI 扩展

1. 历史决策复盘看板（建议采纳率、实际消耗与面板成长归因）。
2. 多语言国际化（简中 / 繁中 / 英文，兼容未来国际服规则包）。
3. 可选只读 AI 解释助手（默认关闭，仅只读调用确定性工具，严禁编造数值或直接写状态）。
4. 社区规则贡献治理模板与公开仓库发布（须经用户明确指令）。
