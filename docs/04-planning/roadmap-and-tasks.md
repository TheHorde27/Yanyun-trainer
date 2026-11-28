# 分阶段开发计划与任务清单（Phase 1 · Sprint 1.1 实施中）

> - **开发纪律**：严格遵循 SDD 模式——每个 Phase/Sprint 结束均须通过自动化测试门禁、提交阶段总结报告并经外部复审确认后，方可进入下一阶段。
> - **Phase 0 审核结论与当前授权范围**：Phase 0 v3（基线 `dc7e2c3`）已获**有条件通过**；当前外部审核**仅授权实施 Phase 1 / Sprint 1.1**（工程骨架、版本化规则 Schema 与校验入口、全流派配置骨架、合成测试与开源声明，并随本轮补录 `AC-051` ~ `AC-053` 三条后续验收契约）。**Sprint 1.2 及之后的业务实现另行审核放行；真实游戏材料消耗建议仍以实机样本验收为放行条件。**

---

## 阶段总览路线图

```mermaid
flowchart LR
    P0["Phase 0 v3（dc7e2c3）<br/>调研、需求与架构复审<br/>✅ 有条件通过"] --> P1A["Phase 1 / Sprint 1.1（当前授权）<br/>工程骨架、规则 Schema、全流派配置骨架<br/>合成测试与开源声明"]
    P1A --> P1B["Phase 1 / Sprint 1.2–1.4（待审放行）<br/>领域持久化、计算与规划引擎、被动 OCR 与 UI 闭环"]
    P1B --> P2["Phase 2（证据补齐与分发）<br/>其余流派独立校准 + 社区轴本地导入（需独立验证升 Tier 1）<br/>+ 面板/材料 OCR + Windows 单包分发"]
    P2 --> P3["Phase 3（生态与可选扩展）<br/>决策复盘看板 + 国际化 + 可选只读 AI/MCP"]
```

---

## Phase 1：MVP 首个可验收闭环（4 个 Sprint）

### 进入 Phase 1 前置门禁与当前状态
1. ✅ Phase 0 v3（`dc7e2c3`）已获外部审核**有条件通过**，并授权进入 **Sprint 1.1**；
2. ⚠️ 本地环境说明：当前研发机全局为 `Python 3.15.0` 与 `Node v24.16.0`（`npm.cmd 11.13.0`），尚未全局安装 `Python 3.12` 或 `uv`。Sprint 1.1 零 SQLite/FastAPI/OCR/AI 依赖，可在项目本地虚拟环境完成验证；进入 Sprint 1.4（RapidOCR/ONNX）前须切换至 `Python 3.12` 运行时；
3. 明确区分两类验收测试启动节奏：**合成契约与配置验证**使用 `tests/fixtures/synthetic/`（显式标 `synthetic`，严禁冒充游戏数值证据）；**横刀与会意真实单步闭环验收**严格按 [mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md) 第 4 节模板与 [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) 第 4 节采样清单采集真实游戏数据，真实数据缺失前标为 `PENDING_REAL_DATA_CAPTURE`，**真实游戏材料消耗建议仍以实机样本验收为放行条件**。

### Sprint 拆分与验收映射（总计 53 项：`AC-001` ~ `AC-053`）

| 迭代 | 模块 | 核心交付物 | 对应自动化验收门禁 | 当前授权状态 |
| :--- | :--- | :--- | :--- | :---: |
| **Sprint 1.1** | 工程骨架、规则 Schema、全流派配置骨架与合规声明 | • 初始化 Python 3.12 项目配置（`pyproject.toml`, `pytest`, `ruff`, `mypy`）+ React/Vite/TypeScript 最小可构建前端骨架<br>• 建立 `rules/schema/` 与本地/CI 可复用校验入口（强制 `_meta`、服务器、版本、`rule_id`、验证状态、来源与 `synthetic` 生产目录拦截）<br>• 落地全 12 官方流派 + 合法自定义双武学配置骨架 + 已验证规则范围（未验证国服 115 阶数值保持待验证占位）+ 横刀/会意合成样例（`tests/fixtures/synthetic/`，走同一 Schema）<br>• 建立 MIT `LICENSE`、`THIRD_PARTY_NOTICES.md`、`README` 最短本地命令与 [sprint-1.1-report.md](./sprint-1.1-report.md) | `AC-043`（全项）、`AC-039`（**仅配置结构验证**，不含计算部分） | **✅ 本轮授权实施** |
| **Sprint 1.2** | 领域模型、保护契约、预算会话与 SQLite 持久化 | • 唯一装备实体（含 `origin_tier`、`unlocked_set_ids`、`transmute_status`/`transmute_history_completeness`/`cooldown_evidence`/`in_game_preview_pool`）、槽位级 `selected_set_id`、8 条统一素材资格契约<br>• 持久化 `CultivationSession` / `SessionBudgetCap`（库存/保留量/本轮余额三分离）与 `ActionCostQuote`<br>• SQLite WAL 仓储、迁移脚本与迁移前快照、JSON 备份恢复<br>• 单一幂等反馈事务（`idempotency_key` + **`target_session_id` 延迟反馈归属** + 同步更新装备、库存、所属轮次累计实耗与超额记账 + 受保护装备已消耗二次强确认）与 `state_version` 失效机制 | `AC-001~003`, `AC-020`, `AC-024~029`, `AC-041`, `AC-049`（持久化与幂等记账）, **`AC-051`（延迟反馈归属）** | ⏳ 待 Sprint 1.1 复审后另行授权 |
| **Sprint 1.3** | 计算内核、全空间配装搜索、数据门禁与状态转移规划器 | • 防重算底子反推 / `PARTIAL_BASELINE`（含**截断值不足以证明溢出/降档门禁**） / `DELTA_ONLY` 最小基准边界 + MIT 移植确定性伤害数学核 + 分级评估与缺失成本（含**玩家单步报价绑定 `equipment_id` 与修订**）/基准/参数门禁<br>• 转律三操作资格、历史完整性、冷却证据、排除池、空池与恢复边界判定器<br>• 配装组合搜索（小规模全空间精确穷举含 `2+1+1`/散件/免费换套/防双枪复用 + 严格前提帕累托剪枝 + 标 `APPROXIMATE` 束搜索）<br>• 完整状态转移规划器（读取 `ACTIVE` 会话剩余预算、单步随机承诺 + 条件分支、确定性 Tie-breaker、`HOLD` 口径、作用域受限的可证明硬止损含双反例） | `AC-009`, `AC-011~023`, `AC-030~038`, `AC-039`（计算部分）, `AC-040`, `AC-045~050`, **`AC-052`（局部面板有效范围）**, **`AC-053`（玩家报价绑定实体与修订）** | ⏳ 待另行授权 |
| **Sprint 1.4** | 被动 OCR、Web API 与桌面/副屏 UI 闭环 | • 本地 RapidOCR 适配器（融合 MIT 斜拍 DP 配对与保守纠错思路；独立加载 Apache-2.0 模型与原创词库；零模拟输入；`[转]` 识别不误设历史完整）+ 软指纹消歧<br>• FastAPI 本机接口（含预算会话与单步报价接口）与 React/Tailwind 桌面/副屏 UI（极速建账/真实闭环分层引导、14 要素决策卡片、转律/成本/基准暂停提示、本轮预算面板与延迟归属选择、受保护消耗二次确认）<br>• 跑通横刀（`裂石·钧`）+ 会意（`鸣金·影/虹`）合成契约 E2E（及采集真实样本后的真实闭环验收）+ `start.bat` | `AC-004~008`, `AC-010`, `AC-042`, `AC-044` → **提交 Phase 1 审核报告** | ⏳ 待另行授权 |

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
