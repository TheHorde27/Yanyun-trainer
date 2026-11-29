# Phase 1 / Sprint 1.3 阶段交付报告

> - **复审基线**：`3505d84`（Sprint 1.2 通过外部复审） → **Sprint 1.3 完整交付（未提交本地工作区）**
> - **本次授权范围**：仅限 **Phase 1 / Sprint 1.3**（版本化规则包加载、零外部依赖确定性面板快照评估、转律资格/冷却/历史/结果池与玩家单步报价门禁、全空间精确与束搜索配装优化、完整状态转移单步资源规划与作用域受限止损，以及可运行的本地手录 CLI 与横刀/会意合成闭环样例）。**Sprint 1.4（被动截图 OCR、FastAPI 接口、React 业务 UI 与 Playwright E2E）以及 `git commit` / `git push` 均不在本轮授权范围内。**
> - **真实样本放行声明**：横刀（`裂石·钧`）与会意（`鸣金·影/虹`）真实国服 115 阶游戏样本状态仍诚实标记为 **`PENDING_REAL_DATA_CAPTURE`**；生产规则包 `rules/cn/2.9.5B/core-mechanics.json` 保持 8 项待实测数值参数为 `null`（未写入任何未核验数值），**真实游戏材料消耗建议仍以实机样本验收为放行条件**。

---

## 1. 交付文件清单

### 1.1 版本化规则包加载层（`src/yanyun_optimizer/rules/`）
- [loader.py](../../src/yanyun_optimizer/rules/loader.py)：`RulePack`、`MartialPathSpec`、`MartialArtSpec`、`PendingParamStatus` 与 `load_rule_pack()`；按 `(server, game_version)` 加载已通过 Schema 校验的 `martial-paths.json` 与 `core-mechanics.json`，解析全部 12 大国服正式流派、合法自定义跨系武学双持组合、冷却天数、验证分级状态与 8 项待实测参数状态。
- [__init__.py](../../src/yanyun_optimizer/rules/__init__.py)：导出 `load_rule_pack` 及规则数据模型。

### 1.2 纯标准库确定性面板快照计算层（`src/yanyun_optimizer/calculator/`，零外部依赖）
- [models.py](../../src/yanyun_optimizer/calculator/models.py)：`EvaluationTier`、`CombatParameters`（含显式 `is_synthetic` 标注）、`EffectivePanel`、`SnapshotEvaluation`、`LoadoutDeltaComparison`、`FIVE_STAT_IDS`。
- [combat_math.py](../../src/yanyun_optimizer/calculator/combat_math.py)：确定性战斗数学内核（`RULE-010` 分段抗性/穿透乘区、`RULE-011` 三率精准/会心/会意与直接率换算、`RULE-012` 四结果互斥与 100% 满率会意挤占会心、`RULE-013` 透明代理期望伤害评分）。
- [snapshot.py](../../src/yanyun_optimizer/calculator/snapshot.py)：完整配装快照评估与差值比较引擎：
  - 仅计入当前生效配装槽位的 `IN_INVENTORY` 装备（未穿戴已毕业件贡献严格为 0，`AC-003`）；
  - `DERIVED_BASE` 反推无装备底板防观测面板与装备词条重复叠加（回代误差 `< 0.01`），负残差自动阻断并降级至 `DELTA_ONLY`（`AC-009`）；
  - `PARTIAL_BASELINE` 覆盖 **`AC-052` 截断精准边界**：仅录得截断后的 `100%` 实际精准率且缺少截断前白字精准值时，自动标注 `CLAMPED_EFFECTIVE_PRECISION_CANNOT_PROVE_OVERFLOW` 并暂停「精准溢出/减精准后仍达标」结论，补录白字精准后可精确区分安全（`106.5% -> 103.5%`）与跌破（`100.5% -> 97.5%`）；
  - `DELTA_ONLY` 保留确定性属性差值与套装激活变化并显式说明暂停三率上限结论的原因（`AC-048`）；
  - 全 12 大正式流派与合法自定义武学按规则包验证状态诚实输出 `EvaluationTier`，绝不伪装为 `TIER_1_VERIFIED_DPS`（`AC-039`）。
- [__init__.py](../../src/yanyun_optimizer/calculator/__init__.py)：导出计算器公开 API。

### 1.3 纯标准库全空间配装组合优化层（`src/yanyun_optimizer/optimizer/`，零外部依赖）
- [search.py](../../src/yanyun_optimizer/optimizer/search.py)：`LoadoutSearchRequest`、`LoadoutSearchResult`、`OptimalityGuarantee`、`optimize_loadout()`：
  - 完整枚举左 4 / 右 4 全部合法套装结构（`4` / `2+2` / `2+1+1` / `1+1+1+1`），不写死 `4+4`（`AC-030`）；
  - 支持单件多 `unlocked_set_ids` 配装级零消耗自由切换套装（`AC-029`、`AC-030`）；
  - 严格执行固定槽位锁定（`pinned_slots`）、武器武学匹配与同套双武器防复用同一 `equipment_id`（`AC-031`）；
  - 精确搜索内建**非单调属性保护的无损 Pareto 剪枝**：仅当候选在全套状态下的会心/会意/精准/五维完全相等且攻击与增伤严格支配时方允许剪枝，避免 `crit + affinity > 100%` 挤占区间误删最优解（`AC-032`）；
  - 组合规模超过精确上限时自动切换束搜索 + 1-opt 局部改进，显式标注 `APPROXIMATE`（`AC-033`）。
- [__init__.py](../../src/yanyun_optimizer/optimizer/__init__.py)：导出优化器公开 API。

### 1.4 纯标准库状态转移资源规划、门禁与止损层（`src/yanyun_optimizer/planner/`，零外部依赖）
- [gating.py](../../src/yanyun_optimizer/planner/gating.py)：
  - `assess_transmutation()`：覆盖 `FIRST_TRANSMUTE`、`TRANSMUTE_CORRECTION`、`POST_CHENGYIN_TRANSMUTE` 全部门禁（`AC-011`~`AC-016`、`AC-045`~`AC-046`）；严格区分 `CONFIRMED_NEVER_TRANSMUTED` 与 `transmute_history=[]` 但历史未知/`[转]` 缺失上下文；强制校对修订绑定 `in_game_preview_pool` 与 UTC 归一化 3 天冷却（`CN >= 2.8.5`）；禁止编造概率并附带确定性非概率声明；
  - `resolve_action_cost_quote()`：校验规则表成本或玩家当前修订单步报价，严格绑定 `(equipment_id, applicable_equipment_revision_id, operation_type, target_slot_index)`，拦截缺失报价（`BLOCKED_COST_UNKNOWN`）、同规格他件复用（`BLOCKED_COST_QUOTE_ENTITY_MISMATCH`）及装备变更后的旧修订过期报价（`BLOCKED_COST_QUOTE_STALE`）（`AC-047`、`AC-053`）。
- [models.py](../../src/yanyun_optimizer/planner/models.py)：`PlanningState`、`CandidateActionEvaluation`、`OutcomeScenario`、`StopLossProofScope`、`StopLossVerdict`、`DecisionPlanOutput`、`RecommendationKind`、`RiskProfile`、`StopLossStatus`。
- [stop_loss.py](../../src/yanyun_optimizer/planner/stop_loss.py)：
  - `evaluate_tuning_stop_loss()`：作用域受限可证明硬止损（`AC-034`~`AC-036`）；同时计算经验 95% 与 100% 合法上限，仅在已验证满值上限、精确搜索无漏解且 100% 合法上限仍 `<= baseline` 时输出 `HARD_STOP_LOSS`；缺上限、近似搜索或 95%/100% 跨阈值（如 `99.40 <= 100.00 < 100.80`）强制降级为 `CONDITIONAL_STOP_WARNING` 且严禁出现伪概率措辞；
  - `evaluate_transmute_correction_stop_loss()`：支持多步预算与冷却窗口内的 BFS 状态图展开（含空池重置策略），复现并防错判 `AC-050` 2 步反例（单步止步 `99.20`，第 2 步重置历史可达 `101.50`），单步近似模式强制降级为 `CONDITIONAL_STOP_WARNING` 且标注 `single_next_correction_only`。
- [engine.py](../../src/yanyun_optimizer/planner/engine.py)：`generate_single_step_plan()` 完整状态转移规划引擎：
  - 直接复用 Sprint 1.2 的 8 条统一素材保护、库存安全保留线、`ACTIVE` 会话剩余预算与实体/修订绑定报价（`AC-021`、`AC-049`、`AC-053`）；
  - 持久化已毕业装备默认不发起无意义重复培养推荐，并作为同部位止损对比基准（`AC-002`）；
  - 在完整新配装状态上展开每个合法结果情景，自动消除精准缺口补齐后的重复投入（`AC-017`），歪词条/偏离实操后在完整新状态重算（`AC-018`、`AC-019`），共享装备跨双配装联合评估（`AC-020`）；
  - 零消耗换装/换套优先于付费操作，5 步确定性决胜与 `HOLD_RESOURCES` 显式比较（`AC-022`、`AC-023`），`RULE-016` 五维缺失或 `DELTA_ONLY` 时暂停对应付费推荐同时保留免费换装与素材保护输出（`AC-040`、`AC-048`）。
- [__init__.py](../../src/yanyun_optimizer/planner/__init__.py)：导出规划器公开 API。

### 1.5 本地手录 CLI 适配层与合成闭环样例（隔离于纯核心外）
- [app.py](../../src/yanyun_optimizer/cli/app.py)、[__init__.py](../../src/yanyun_optimizer/cli/__init__.py)、[__main__.py](../../src/yanyun_optimizer/cli/__main__.py)：提供 `init`、`plan`、`feedback`、`add-quote`、`status`、`demo-loop` 6 个本地子命令，桥接 `SqliteCharacterRepository` 与纯标准库规划内核；[pyproject.toml](../../pyproject.toml) 注册 `yanyun-cli` 入口。
- [hengdao_manual_entry.json](../../examples/synthetic/hengdao_manual_entry.json)：横刀（`裂石·钧`）合成手录闭环样例（显式标注 `synthetic: true`、`real_sample_status: PENDING_REAL_DATA_CAPTURE`）。
- [huiyi_mingjin_manual_entry.json](../../examples/synthetic/huiyi_mingjin_manual_entry.json)：会意（`鸣金·影`）合成手录闭环样例（显式标注 `synthetic: true`、`real_sample_status: PENDING_REAL_DATA_CAPTURE`，演示同套契约下的会意/势收益与本轮预算归零停推）。

### 1.6 Sprint 1.3 自动化验收测试与 SDD 文档同步
- [test_calculator_snapshot.py](../../tests/test_calculator_snapshot.py)（6 项测试）：战斗数学分段/满率挤占、`AC-009`、`AC-003`、`AC-052`、`AC-048`、`AC-039` 全 12 流派与跨系自定义评估。
- [test_transmute_and_quote_gating.py](../../tests/test_transmute_and_quote_gating.py)（6 项测试）：`AC-011`~`AC-016`、`AC-045`~`AC-046`、`AC-047`、`AC-053` 与 UTC 跨时区冷却边界。
- [test_optimizer_search.py](../../tests/test_optimizer_search.py)（4 项测试）：`AC-029`、`AC-030`、`AC-031`、`AC-032`（100% 满率会心/会意挤占防误剪枝）、`AC-033`（束搜索 `APPROXIMATE`）。
- [test_planner_and_cli_loop.py](../../tests/test_planner_and_cli_loop.py)（7 项测试）：`AC-002`（跨重启已毕业基准与防重复推荐）、`AC-017`~`AC-023`、`AC-034`~`AC-038`、`AC-040`、`AC-047`~`AC-050`、`AC-053` 及本地 CLI 手录子命令与横刀/会意闭环验证。
- SDD 文档同步：[roadmap-and-tasks.md](./roadmap-and-tasks.md)、[mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md)、[README.md](../../README.md)、本报告。

---

## 2. Sprint 1.3 验收标准覆盖矩阵

> 明确区分 **[已验证事实]（自动化契约与合成数值验证通过）** 与 **[未知事项]（真实国服 115 阶实机样本仍为 `PENDING_REAL_DATA_CAPTURE`）**。

| AC 编号 | 本轮验证状态 | 对应测试与核心证据 | 说明 / 实机样本边界 |
| :--- | :--- | :--- | :--- |
| **`AC-002`** | ✅ 已通过（契约） | `test_ac002_graduated_item_persisted_across_restart_serves_as_planner_benchmark` | 重启后已毕业标签保留；默认规划跳过已毕业件不发起无意义推荐，并以 `已毕业基准件:...` 作为同部位止损比较基准。 |
| **`AC-003`** | ✅ 已通过（契约） | `test_ac003_unequipped_graduated_item_contributes_zero_to_active_panel` | 未穿戴已毕业件不进入激活装备集合，对生效面板贡献严格为 0。 |
| **`AC-009`** | ✅ 已通过（契约） | `test_ac009_derived_base_prevents_double_counting_and_rejects_negative_residuals` | `DERIVED_BASE` 反推与回代误差 `< 0.01`，无重复叠加；负残差自动阻断并降级 `DELTA_ONLY`。 |
| **`AC-011`~`016`** | ✅ 已通过（契约） | `test_transmute_and_quote_gating.py`（前 3 项测试） | 覆盖 4 词条前置、115 阶承音豁免（含未知二次修正拦截）、UTC 3 天冷却边界、首次锁定规则、历史/现存排除与空池 `CANDIDATE_POOL_EMPTY`。 |
| **`AC-017`~`023`** | ✅ 已通过（契约） | `test_planner_and_cli_loop.py`（前 3 项测试） | 完整新状态重算消除重复精准投入、歪词条自动转向、玩家偏离后重新评估、共享装备跨双配装联动、安全保留线拦截、5 步确定性决胜与 `HOLD_RESOURCES` 显式胜出。 |
| **`AC-029`~`033`** | ✅ 已通过（契约） | `test_optimizer_search.py`（全部 4 项测试） | 自由换套、`2+1+1` 散搭精确最优、固定槽位与双武器防复用、`crit+affinity>100%` 挤占防误剪枝、大规模切换 `APPROXIMATE` 束搜索。 |
| **`AC-034`~`036`、`AC-050`** | ✅ 已通过（契约） | `test_ac034_ac035_ac036_ac050_scoped_stop_loss_and_both_counterexamples` | 完整复现 95%（`99.40`）vs 100%（`100.80`）反例、缺上限/近似搜索强制降级、精确可证明 `HARD_STOP_LOSS`，以及转律 2 步反例（单步 `99.20` vs 2 步重置达 `101.50`）。 |
| **`AC-037`~`038`** | 🟡 合成闭环通过 / 实机待采 | `test_cli_manual_entry_and_demo_loops_hengdao_and_huiyi`、`test_ac020_ac038_...` | 横刀（`裂石·钧`）与会意（`鸣金·影`）已跑通同一套本地规划 → 反馈 → 旧计划 `STALE` → 修订轮换 → 重算闭环；**真实实机样本仍为 `PENDING_REAL_DATA_CAPTURE`**。 |
| **`AC-039`~`040`** | ✅ 已通过（契约） | `test_ac039_...`、`test_ac040_...` | 12 大正式流派与跨系自定义双持按证据分级诚实评估（绝不宣称 `TIER_1_VERIFIED_DPS`）；`RULE-016` 五维缺失时暂停仅由五维驱动的付费推荐。 |
| **`AC-041`** | ✅ 已通过（AST 门禁） | `tests/test_domain_core.py::test_ac041_core_packages_have_zero_external_framework_imports` | AST 扫描 `domain/`、`calculator/`、`optimizer/`、`planner/` 全部文件，零 SQLite/FastAPI/OCR/LLM/MCP 导入。 |
| **`AC-045`~`046`** | ✅ 已通过（契约） | `test_ac045_ac046_seen_transmuted_mark_blocks_until_preview_and_cooldown_confirmed` | `[转]` 标件即使 `transmute_history=[]` 也绝不按首次转律处理，缺失历史与冷却双拦截；补录当前修订预览池与冷却确认后精确恢复合法候选池。 |
| **`AC-047`、`AC-053`** | ✅ 已通过（契约） | `test_ac047_ac053_...`、`test_ac040_ac047_ac048_ac049_ac053_...` | 缺报价阻断、同规格他件禁复用、装备修订变更后旧报价自动失效报 `BLOCKED_COST_QUOTE_STALE`。 |
| **`AC-048`、`AC-049`** | ✅ 已通过（契约） | `test_ac048_...`、`test_ac040_...`、`run_demo_loop("huiyi")` | `DELTA_ONLY` 保留确定性属性差值/免费换装/素材过滤并暂停付费三率建议；本轮余额归零时即便库存充足仍拦截付费推荐（`BLOCKED_SESSION_BUDGET_EXHAUSTED`）。 |
| **`AC-052`** | ✅ 已通过（契约） | `test_ac052_clamped_effective_precision_blocks_overflow_proof` | 仅有截断后 `100%` 实际精准率时暂停减精准安全结论；补录截断前白字精准后准确区分 `97.5%`（不安全）与 `103.5%`（仍满精准）。 |

---

## 3. 本地手录 CLI 首次试用与合成闭环复现

### 3.1 一键复现横刀 & 会意合成闭环
```powershell
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli demo-loop --example hengdao --db "$env:TEMP\yy_hd_demo.db"
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli demo-loop --example huiyi --db "$env:TEMP\yy_hy_demo.db"
```
**实测闭环输出摘要**：
- **横刀（`hengdao`，`裂石·钧`）**：`Plan P1` 推荐先调 `eq-hd-cand-head` 第 3 槽（绑定当前修订报价 `lvzhun_stone: 2`，情景 `+63.76 / +80.32`，止损 `CONTINUE_POSSIBLE`） → 录入实出 `precision_rate +12%` 反馈后自动轮换 `revision_id`、递增 `state_version`（`12 -> 13`）、将 `P1` 标 `STALE`、本轮预算 `4 -> 2` → `Plan P2` 识别精准缺口已补齐，改推零消耗换装 `FREE_LOADOUT_SWAP`（`+63.76`，`EXACT`，`左4=2+1+1 / 右4=2+1+1`）而非继续消耗材料。
- **会意（`huiyi`，`鸣金·影`）**：`Plan P1` 推荐先调 `eq-hy-cand-ring` 第 3 槽（`affinity_rate / shi` 收益 `+106.50 / +171.72`） → 录入实出 `affinity_rate +14%` 反馈后 `P1` 标 `STALE`、本轮预算 `2 -> 0`（库存仍剩 8，安全保留线 1） → `Plan P2` 对全部付费动作触发 `BLOCKED_SESSION_BUDGET_EXHAUSTED` 停推，同时仍给出零消耗换装 `FREE_LOADOUT_SWAP`（`+171.72`，`EXACT`）。

### 3.2 分步本地手录试用命令
```powershell
$db = "$env:TEMP\yy_manual_trial.db"
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli init --input examples/synthetic/hengdao_manual_entry.json --db $db
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli plan --db $db --character-id demo-char-hengdao-001 --params examples/synthetic/hengdao_manual_entry.json
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli feedback --db $db --character-id demo-char-hengdao-001 --idempotency-key MANUAL_1 --action-type TUNE_NEXT_SLOT --equipment-id eq-hd-cand-head --add-affix outer_def:88:flat:3 --tuned-count 3 --spend lvzhun_stone:115:2 --session-id sess-hd-round-1
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli add-quote --db $db --character-id demo-char-hengdao-001 --equipment-id eq-hd-cand-head --operation TUNE_NEXT_SLOT --slot-index 4 --cost lvzhun_stone:2
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli plan --db $db --character-id demo-char-hengdao-001 --params examples/synthetic/hengdao_manual_entry.json
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli status --db $db --character-id demo-char-hengdao-001
```

---

## 4. 全量校验命令与实测结果

| 检查项 | 复现命令 | 实测结果 |
| :--- | :--- | :--- |
| **规则校验 CLI 回归** | `.\.venv\Scripts\python.exe -m yanyun_optimizer.rules --rules-dir rules --include-synthetic tests/fixtures/synthetic` | ✅ 通过（`OK: validated 6 file(s) with 0 errors.`） |
| **全量单元测试（pytest）** | `.\.venv\Scripts\pytest.exe` | ✅ 通过（`70 passed in 2.88s`：Sprint 1.1 21 项 + Sprint 1.2 26 项 + Sprint 1.3 新增 23 项，含 AST 核心零外部依赖门禁） |
| **代码检查（Ruff）** | `.\.venv\Scripts\ruff.exe check src tests` | ✅ 通过（`All checks passed!`） |
| **类型检查（mypy strict）** | `.\.venv\Scripts\mypy.exe src tests` | ✅ 通过（`Success: no issues found in 41 source files`） |
| **横刀 CLI 闭环实跑** | `.\.venv\Scripts\python.exe -m yanyun_optimizer.cli demo-loop --example hengdao --db <temp.db>` | ✅ 退出码 `0`（`P1 PAID_SINGLE_STEP` → `Feedback STALE/rev轮换` → `P2 FREE_LOADOUT_SWAP`） |
| **会意 CLI 闭环实跑** | `.\.venv\Scripts\python.exe -m yanyun_optimizer.cli demo-loop --example huiyi --db <temp.db>` | ✅ 退出码 `0`（`P1 PAID_SINGLE_STEP` → `Feedback 预算归零` → `P2 付费停推 + FREE_LOADOUT_SWAP`） |
| **Git 格式校验** | `git diff --check 3505d84` | ✅ 退出码 `0`，无空白/格式错误 |

---

## 5. 明确缺口、环境说明与后续边界

### 5.1 真实样本缺口（`PENDING_REAL_DATA_CAPTURE`，不得宣称已达标）
以下实机采集项（详见 [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) 与 [mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md) §4.1/4.2）尚未采集，真实国服 115 阶材料消耗建议继续维持门禁放行条件：
1. 国服 115 阶装备单条词条满值与承音满值上限表（`RULE-006`）；
2. 国服 115 阶实际精准/会心/会意换算抗性 `R`（`RULE-011`）；
3. 国服 115 阶调律/变音/承音/转律阶梯材料消耗表（`RULE-014`，当前运行期仅允许玩家确认的单步游戏内报价解锁）；
4. 国服 115 阶五维换算系数（`RULE-016`）；
5. 国服 115 阶套装 2/4 件精确数值（`RULE-002`）、转律空池重置策略与承音后二次修正规则；
6. 真实脱敏横刀（`裂石·钧`）与会意（`鸣金·影/虹`）玩家档案单步实操样本（`AC-037` / `AC-038` 真实样本部分）。

### 5.2 未覆盖范围（留待 Sprint 1.4 外部审核批准后实施）
- 被动截图 OCR 与软指纹消歧（`AC-004`~`AC-008`）；
- FastAPI 本地接口与备份/恢复 HTTP 入口（`AC-010` API/UI 部分）；
- React 业务交互界面（库存、配装、规划、反馈、预算条）与 Playwright E2E（`AC-042`、`AC-044`）。

### 5.3 环境说明
- 本轮零新增第三方 Python 或前端依赖（全部核心与 CLI 仅依赖 Python 标准库及内置 `sqlite3 3.53.4`）。
- 研发主机全局为 `Python 3.15.0`（通过 `ruff target-version = "py312"` 与 `mypy python_version = "3.12"` 保障 Python 3.12 兼容）；Sprint 1.3 无环境阻塞，进入 Sprint 1.4 引入 RapidOCR/ONNX 前需切换至 Python 3.12 运行时。
