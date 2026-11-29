# Phase 1 / Sprint 1.3 阶段交付报告

> - **复审基线**：`3505d84`（Sprint 1.2 通过外部复审） → `a5c0688`（Sprint 1.3 初版） → `96f26c6`（外部复审 6 项修复） → `aca99a8`（共享预算与素材授权 P1 修复） → **本轮预算归属拆分与实际素材等阶匹配修复（未提交本地工作区）**
> - **本次授权范围**：仅限 **Phase 1 / Sprint 1.3**（版本化规则包加载与证据门禁、零外部依赖确定性面板快照评估、转律资格/冷却/历史/结果池与玩家单步报价门禁、全空间精确与束搜索配装优化、完整状态转移单步资源规划与可证明单调上界止损、原子初始化与稳定幂等本地手录 CLI、可读免费换装清单输出，以及横刀/会意合成闭环样例）。**Sprint 1.4（被动截图 OCR、FastAPI 接口、React 业务 UI 与 Playwright E2E）以及 `git commit` / `git push` 均不在本轮授权范围内。**
> - **真实样本放行声明**：横刀（`裂石·钧`）与会意（`鸣金·影/虹`）真实国服 115 阶游戏样本状态仍诚实标记为 **`PENDING_REAL_DATA_CAPTURE`**；生产规则包 `rules/cn/2.9.5B/core-mechanics.json` 保持 8 项待实测数值参数为 `null`（未写入任何未核验数值），**普通 `plan` 严格依据生产规则包来源/范围与实机验收状态门禁真实材料消耗建议，真实游戏材料消耗建议仍以实机样本验收为放行条件**。

---

## 1. 外部复审 6 项缺陷修复与反例回归记录（基于 `a5c0688`）

> 按 SDD 流程先在 [test_sprint13_review_regressions.py](../../tests/test_sprint13_review_regressions.py) 编写全部 6 项反例回归并在 `a5c0688` 基线复现失败（`6 failed`），随后完成核心规则/规划/止损/仓储/CLI 修复并全量转绿（`76 passed`）。

| 复审项 | 反例与修前缺陷（`a5c0688` 复现） | 修复位置（文件与函数） | 回归测试与实测结果 |
| :--- | :--- | :--- | :--- |
| **1. 真实建议的证据门禁** | 将横刀样例 JSON 改为 `synthetic: false` 与 `combat_params.is_synthetic: false` 后调用普通 `yanyun-cli plan --params ...`，引擎将用户 JSON 中的任意 `resistance_r`、词条池与满值表当作已验证数据，直接输出 `PAID_SINGLE_STEP` 推荐消耗真实材料（修前 `assert payload["recommendation_kind"] != "PAID_SINGLE_STEP"` 失败）。 | [loader.py](../../src/yanyun_optimizer/rules/loader.py)（`RulePack` 解析 `combat_math_scope_server/tier`、`chengyin_cap_scope_server/tier`、`real_capture_accepted_paths` 与 `evaluate_real_paid_recommendation_evidence`）；[models.py](../../src/yanyun_optimizer/planner/models.py)（`PlanningState.allow_synthetic_demo = False`）；[engine.py](../../src/yanyun_optimizer/planner/engine.py)（`_has_unverified_user_parameters`、`generate_single_step_plan` 真实建议证据与实机验收门禁、止损 `caps_verified` 传递）；[app.py](../../src/yanyun_optimizer/cli/app.py)（`plan --synthetic-demo` 显式开关与非合成夹具拒放行、`demo-loop` 显式启用合成演示）。 | ✅ `test_finding1_evidence_gate_pauses_real_paid_plan_when_synthetic_flags_turned_off` 通过：关闭样例标记后普通 `plan` 与核心引擎均暂停真实付费消耗，返回 `BLOCKED_PENDING_REAL_DATA_CAPTURE`、`BLOCKED_UNVERIFIED_COMBAT_MATH_SCOPE`、`BLOCKED_UNVERIFIED_USER_PARAMETERS` 且禁止 `HARD_STOP_LOSS`；对 `synthetic=false` 文件强传 `--synthetic-demo` 被拒；显式合成演示 `demo-loop` 正常保留。 |
| **2. 本轮预算门禁与分项计算** | 无 `ACTIVE` 培养轮次（`None` 或 `CLOSED`）、或轮次未授权对应资源/等阶范围（如仅授权 `transmute_stone@115` 或 `lvzhun_stone@105`）时，`_check_action_affordability` 将 `cap=None` 静默放行，`_resolve_effective_budgets` 将可用库存冒充有效可用预算，且早退 `continue` 混算库存与轮次。 | [models.py](../../src/yanyun_optimizer/planner/models.py)（`DecisionPlanOutput.resource_budget_breakdown`）；[engine.py](../../src/yanyun_optimizer/planner/engine.py)（`_resolve_resource_budgets` 独立输出 `stock_quantity`、`safety_floor`、`stock_above_floor`、`session_authorized`、`session_remaining_budget`、`effective_available`；`_check_action_affordability` 独立校验库存/保留线与 `ACTIVE` 轮次授权及等阶范围，输出 `BLOCKED_NO_ACTIVE_SESSION`、`BLOCKED_SESSION_RESOURCE_UNAUTHORIZED:{code}@{tier}`、`BLOCKED_SESSION_BUDGET_EXHAUSTED:{code}`、`BLOCKED_SAFETY_FLOOR_OR_STOCK:{code}`）。 | ✅ `test_finding2_session_budget_gate_and_separated_stock_floor_math` 通过：无轮次、`CLOSED` 轮次、资源未授权与等阶不匹配均暂停付费消耗并输出分项明细；库存不足与无轮次同时独立上报；免费换装、`HOLD` 及既有 `AC-049` 预算归零回归完整保留。 |
| **3. 初始化原子性与重复初始化防副作用** | `init_workspace_from_json` 拆成 7+ 个独立事务执行：在反馈将库存从 `10` 扣到 `8` 后重复 `init` 会把库存改回 `10` 并关闭现有轮次重置预算；新档案初始化中途失败会遗留部分已提交行。 | [repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`SqliteCharacterRepository.initialize_character_workspace`：单一 `BEGIN IMMEDIATE` 事务、首步无副作用拦截 `CHARACTER_ALREADY_EXISTS`、完整校验配装/槽位/报价/跨角色隔离、支持 `_on_stage_hook` 故障注入回滚验证）；[app.py](../../src/yanyun_optimizer/cli/app.py)（`init_workspace_from_json` 全量内存解析后调用原子初始化、`cli_main` 捕获 `DomainError` 返回非零退出码）。 | ✅ `test_finding3_init_rejects_duplicate_character_without_side_effects_and_rolls_back_mid_write` 通过：反馈扣至 `8` 后重复 `init` 被 `CHARACTER_ALREADY_EXISTS` 拒绝（CLI 退出码 `1`），装备、修订、库存 `8`、轮次实耗 `2`、报价与 `state_version` 零改写；`after_session` 中途注入崩溃后 11 张表全部回滚为 `0` 行。 |
| **4. CLI 反馈稳定幂等重试** | `cli/app.py` 每次执行 `feedback` 都读取已变更装备的 `eq.affixes` 追加词条并把当前 `eq.revision_id` 写入指纹，导致相同命令与相同 `idempotency_key` 重跑时重构出另一份请求而误报冲突。 | [models.py](../../src/yanyun_optimizer/domain/models.py)（`EquipmentMutation.append_affixes` 稳定增量字段）；[policies.py](../../src/yanyun_optimizer/domain/policies.py)（`compute_feedback_fingerprint` 保留历史 `d3258a8` 零变更兼容并纳入非空 `append_affixes`）；[repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`_apply_equipment_mutation` 支持 `append_affixes`、`submit_action_feedback` 新增 `enforce_expected_revision_id` 仅在首次提交执行修订校验）；[app.py](../../src/yanyun_optimizer/cli/app.py)（`feedback` 新增 `--expected-revision`，纯由 CLI 参数构造稳定 `EquipmentMutation` 且首次提交仍校验当前修订）。 | ✅ `test_finding4_cli_feedback_idempotent_retry_first_commit_revision_and_conflict` 通过：错误 `--expected-revision` 首次提交被拒且零改写；相同 CLI 命令与幂等键重跑返回 `replayed=True` 原回执，库存/预算/词条/修订/版本仅修改一次；同键改材料数（`2 -> 3`）或改词条（`precision_rate -> crit_rate`）明确报 `IDEMPOTENCY_KEY_CONFLICT` 且零改写。 |
| **5. 硬止损单调上界证明** | 枚举词条组合时直接用 100% 满值充当上界，未证明满值对评分构成上界：在合成反例「95% 与满值均 90、中间合法值 110、基准 100」下错误输出 `HARD_STOP_LOSS`；`engine.py` 还将 `None` 评分静默转为 `0.0`。 | [stop_loss.py](../../src/yanyun_optimizer/planner/stop_loss.py)（定义 `PROVABLY_MONOTONIC_COMBAT_MATH_STATS` 排除非单调 `affinity_rate`/五维；`evaluate_tuning_stop_loss` 与 `evaluate_transmute_correction_stop_loss` 强制要求 `monotonic_non_decreasing_stats` 证明或 `provable_upper_bound_fn` 安全上界，增加 0%/50%/95% 区间反例校验，缺失/`None`/非有限评分一律报 `SCORE_MISSING_OR_UNDEFINED` 降级 `CONDITIONAL_STOP_WARNING`）；[engine.py](../../src/yanyun_optimizer/planner/engine.py)（`_monotonic_stats_for_state`、`_score_eq_for_sl`/`_score_tr_eq` 返回 `float | None` 不再将 `None`  coerce 为 `0.0`）。 | ✅ `test_finding5_hard_stop_loss_interior_peak_counterexample_non_monotonic_and_missing_score` 通过：反例 `95%=90, 100%=90, mid=110, baseline=100`（无论未声明单调还是误声明单调、调律还是转律）均拒绝 `HARD_STOP_LOSS`；`None` 评分与非单调 `affinity_rate` 均降级 `CONDITIONAL_STOP_WARNING`；提供可证明安全上界函数时按上界精确判定；既有 `AC-034`~`036`、`AC-050` 单步/多步用例全部通过。 |
| **6. 免费换装可执行只读清单输出** | `FREE_LOADOUT_SWAP` 仅输出总分差值与套装形态，文本与 `--json` 均缺少具体槽位、当前装备、建议装备和选用套装，玩家无法按建议执行换装。 | [models.py](../../src/yanyun_optimizer/planner/models.py)（`FreeSwapSlotChange`、`DecisionPlanOutput.free_swap_changes`）；[engine.py](../../src/yanyun_optimizer/planner/engine.py)（`_compute_free_swap_changes` 按规范槽位顺序输出槽位/当前装/建议装/选用套装/变更类型，并在 `summary_lines` 输出只读可执行换装清单）；[app.py](../../src/yanyun_optimizer/cli/app.py)（`plan --json` 与 `demo-loop` 完整输出 `free_swap_changes`、`free_swap_delta`、`free_swap_optimality_guarantee`、`free_swap_read_only: true` 与 `resource_budget_breakdown`）。 | ✅ `test_finding6_normal_plan_outputs_actionable_readonly_free_swap_in_text_and_json` 通过：横刀反馈后从正常 `plan` 入口（文本与 `--json`）均输出槽位 `head`、当前 `eq-hd-head-worn`、建议 `eq-hd-cand-head`、选用套装 `shiyu` 及只读标识，且 SQLite 持久化配装未被改写。 |

### 1.2 剩余 P1 修复与公开 CLI 回归记录（基于 `96f26c6`）

> 按 SDD 先在 [test_sprint13_budget_and_fodder_p1.py](../../tests/test_sprint13_budget_and_fodder_p1.py) 补公开 CLI 回归并在 `96f26c6` 基线复现失败（`3 failed`），修复后全量转绿（`79 passed`）。

| P1 项 | 反例与修前缺陷（`96f26c6` 复现） | 修复位置（文件与函数） | 公开 CLI 回归与实测结果 |
| :--- | :--- | :--- | :--- |
| **P1-1 / P1-2. 规划、预算展示与反馈记账共享预算匹配规则统一（具体等阶 → `ALL`）** | 轮次设 `lvzhun_stone@ALL=2`、115 阶装备先消耗 2 颗并回填时，`submit_action_feedback` 仅按具体等阶 `115` 查询 `session_budget_caps`，导致新建一条 `115` 零预算超支行而 `ALL` 仍余 `2`，110 阶候选未被停推；预算展示未显式披露匹配等阶且 `ALL` 行未聚合走 `ALL` 的各阶库存。 | [policies.py](../../src/yanyun_optimizer/domain/policies.py)（单一事实来源 `resolve_session_budget_cap`：先具体等阶、找不到再回退 `ALL`）；[engine.py](../../src/yanyun_optimizer/planner/engine.py)（`_resolve_resource_budgets` 与 `_check_action_affordability` 统一调用 `resolve_session_budget_cap`，输出 `matched_budget_tier_scope` 与共享 `ALL` 有效额度）；[repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`_book_session_cap_spend` 对活跃与历史轮次统一按「具体等阶 → `ALL` → 未授权超支行」记账，库存实扣仍记真实等阶行）；[domain-model-and-persistence.md](../03-architecture/domain-model-and-persistence.md)（§4.3 同步契约）。 | ✅ `test_p1_shared_all_budget_cli_deducts_once_exhausts_all_and_stops_tier110` 与 `test_p1_specific_tier_takes_priority_over_all_and_historical_session_all_overspend` 通过：115 阶实耗 2 颗后 115 库存只扣一次（`10 -> 8`）、`ALL` 剩余 `0` 且重试不重复扣减，110 阶候选随之停推；共存 `115=2` 与 `ALL=4` 时 115 阶优先扣 `115`（归零停推），110 阶继续使用 `ALL=4`；历史关闭轮次的 `ALL` 超支回填与幂等重试如实记账且不影响新轮次。 |
| **P1-3. 仅消耗 `fodder_equipment` 建议的本轮授权检查** | `_check_action_affordability` 将 `fodder_equipment` 从 `has_positive_cost` 与轮次预算校验中豁免，导致无 `ACTIVE` 轮次、或轮次未授权素材额度时仍输出 `PAID_SINGLE_STEP`（修前无轮次公开 CLI 直接放行 `PAID_SINGLE_STEP`）；反馈消耗素材装备时亦未核减轮次素材额度。 | [engine.py](../../src/yanyun_optimizer/planner/engine.py)（移除 `fodder_equipment` 豁免：无 `ACTIVE` 轮次报 `BLOCKED_NO_ACTIVE_SESSION`；未授权资源或等阶不匹配报 `BLOCKED_SESSION_RESOURCE_UNAUTHORIZED:fodder_equipment@{tier}`；耗尽报 `BLOCKED_SESSION_BUDGET_EXHAUSTED:fodder_equipment`；同时保留 8 条受保护资产/候选题过滤 `BLOCKED_INSUFFICIENT_ELIGIBLE_FODDER`）；[repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`_resolve_feedback_session` 纳入 `CONSUMED_AS_MATERIAL` 归属检查，`submit_action_feedback` Step 4 经 `_book_session_cap_spend` 扣减 `fodder_equipment` 轮次额度）；[app.py](../../src/yanyun_optimizer/cli/app.py)（`feedback` 新增 `--consume-fodder` 参数）。 | ✅ `test_p1_fodder_equipment_only_requires_active_session_authorization_and_protection` 通过：无 `ACTIVE` 轮次、未授权（含仅授权他资源或错等阶 `105`）、及仅存已毕业受保护件均停推回落 `HOLD`；无轮次下免费换装仍正常输出；授权 `fodder_equipment@ALL=1` 且存在未受保护素材时正常推荐，通过 CLI `--consume-fodder` 消耗 1 件并幂等重试后额度归零，次步即使仍有第二件未受保护素材也立即停推。 |

### 1.3 预算归属拆分与实际素材等阶匹配修复（基于 `aca99a8`）

> 按 SDD 先在 [test_sprint13_budget_attribution_cli.py](../../tests/test_sprint13_budget_attribution_cli.py) 编写公开 CLI 回归并在 `aca99a8` 基线复现失败（`2 failed`：`KeyError: 'cost_allocations'` 与 `assert 'PAID_SINGLE_STEP' == 'HOLD_RESOURCES'`），随后完成领域、规划器、SQLite 反馈记账与 CLI 修复并全量转绿（`82 passed`）。

| 修复项 | 反例与修前缺陷（`aca99a8` 复现） | 修复位置（文件与函数） | 公开 CLI 回归与实测结果 |
| :--- | :--- | :--- | :--- |
| **1. 库存来源、操作适用等阶与最终预算条目拆分校验** | 当 `lvzhun_stone@ALL` 库存为 `10`、`lvzhun_stone@115` 预算为 `2` 时，规划未显式输出实际库存条目与匹配预算条目（修前缺 `cost_allocations` 报错）；反馈的 `ResourceSpendItem` 仅含单一 `tier_scope`，导致传 `115` 报库存不足、传 `ALL` 却新建零预算 `ALL` 超支行并使 `115` 预算保持 `2` 不变；无目标装备的 `ALL` 消耗回填也会静默错记。 | [errors.py](../../src/yanyun_optimizer/domain/errors.py)（新增 `BudgetAttributionRequiredError`）；[models.py](../../src/yanyun_optimizer/domain/models.py)（`ResourceSpendItem` 与 `ConsumedEquipmentRecord` 新增可选 `budget_tier_scope`）；[policies.py](../../src/yanyun_optimizer/domain/policies.py)（`resolve_feedback_budget_tier_scope` 统一校验库存来源/操作等阶/预算归属与具体等阶优先，`canonical_resource_spend_dict`/`compute_feedback_fingerprint` 保持历史 `1dde046`/`d3258a8` 指纹与审计完全兼容）；[models.py](../../src/yanyun_optimizer/planner/models.py) & [engine.py](../../src/yanyun_optimizer/planner/engine.py)（新增 `ActionCostAllocation` 并在 JSON 与文本规划输出 `operation_tier_scope`、`stock_tier_scope`、`matched_budget_tier_scope`）；[repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`_book_session_cap_spend` 与 `submit_action_feedback` 拆分实扣库存与预算归属校验并记录 `booked_budget_entries` 审计）；[app.py](../../src/yanyun_optimizer/cli/app.py)（`--spend` 支持 `code:stock_tier:amount[:budget_tier]`、`--consume-fodder` 支持 `eq_id[:budget_tier]`）。 | ✅ `test_cli_all_stock_with_tier115_budget_deducts_both_validates_attribution_and_stops_next` 与 `test_cli_all_stock_auto_binds_to_target_equipment_specific_budget_over_all` 通过：计划文本与 JSON 明确披露 `lvzhun_stone@ALL` 库存与 `lvzhun_stone@115` 预算；115 阶操作后 `ALL` 库存扣至 `8`、`115` 预算归 `0`，重试不重复扣减，次件 115 阶候选停推；不传 `:115` 时绑定 115 阶装备亦自动优先扣 `115` 而保 `ALL=4`；无装备且未指明预算的 `ALL` 回填报 `BUDGET_ATTRIBUTION_REQUIRED`，错配等阶报 `INVALID_BUDGET_ATTRIBUTION_MISMATCH`，显式 `ALL` 绕过具体等阶预算报 `BUDGET_PRIORITY_VIOLATION_SPECIFIC_TIER_EXISTS`。 |
| **2. 素材额度按实际素材装备等阶匹配与跨阶规则门禁** | 目标装备为 115 阶、仅有 110 阶未受保护素材且本轮仅授权 `fodder_equipment@115` 时，规划器误按目标装备等阶 `115` 查找预算并放行 `PAID_SINGLE_STEP`（修前断言 `HOLD_RESOURCES` 失败），而反馈按实际素材等阶 `110` 记账，造成规划与记账口径分裂；规则尚未证实跨阶素材可用时亦未暂停。 | [models.py](../../src/yanyun_optimizer/planner/models.py)（`PlanningState.fodder_allowed_tiers_by_target_tier`）；[engine.py](../../src/yanyun_optimizer/planner/engine.py)（`_resolve_resource_budgets` 按实际素材 `current_tier` 统计各阶与共享 `ALL` 素材数；`_check_action_affordability` 先按操作跨阶规则筛具体未受保护素材，规则未证实跨阶时输出 `BLOCKED_FODDER_OPERATION_RULE_UNVERIFIED`，真实非合成计划忽略未核验用户跨阶覆写；再按每个具体素材实际 `current_tier` 调用 `resolve_session_budget_cap` 匹配并输出 `stock_tier_scope`/`matched_budget_tier_scope`/`eligible_fodder_ids`）；[repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（Step 4 按被消耗素材的实际 `current_tier` 校验并入账）；[app.py](../../src/yanyun_optimizer/cli/app.py)（解析 `--params` 中的 `fodder_allowed_tiers_by_target_tier`）。 | ✅ `test_cli_fodder_budget_matches_actual_fodder_tier_and_pauses_when_cross_tier_rule_unverified` 通过：115 阶目标仅有 110 阶素材、本轮仅授权 `115` 时停推报 `BLOCKED_SESSION_RESOURCE_UNAUTHORIZED:fodder_equipment@110`；跨阶规则未证实（或真实非合成规划下即使用户 JSON 填写跨阶表）均暂停并报 `BLOCKED_FODDER_OPERATION_RULE_UNVERIFIED`；显式授权 `110` 或 `ALL` 且合成规则确认跨阶可用时放行，拒绝错指 `:115` 归属，通过 CLI `--consume-fodder` 消耗并重试后额度归 `0`，即使背包仍有第二件 110 阶素材也立即停推。 |

---

## 2. 交付文件清单

### 2.1 版本化规则包加载与证据门禁层（`src/yanyun_optimizer/rules/`）
- [loader.py](../../src/yanyun_optimizer/rules/loader.py)：`RulePack`、`MartialPathSpec`、`MartialArtSpec`、`PendingParamStatus`、`load_rule_pack()` 及 `evaluate_real_paid_recommendation_evidence()`。
- [__init__.py](../../src/yanyun_optimizer/rules/__init__.py)：导出规则包加载器与模型。

### 2.2 纯标准库核心领域、计算、优化与规划层（零外部依赖，AST 强制校验）
- `domain/`：[errors.py](../../src/yanyun_optimizer/domain/errors.py)（`BudgetAttributionRequiredError`）、[models.py](../../src/yanyun_optimizer/domain/models.py)（`EquipmentMutation.append_affixes`、`ResourceSpendItem.budget_tier_scope`、`ConsumedEquipmentRecord.budget_tier_scope`）、[policies.py](../../src/yanyun_optimizer/domain/policies.py)（`resolve_session_budget_cap`、`resolve_feedback_budget_tier_scope`、`canonical_resource_spend_dict` 与向后兼容指纹 `compute_feedback_fingerprint`）。
- `calculator/`：[models.py](../../src/yanyun_optimizer/calculator/models.py)、[combat_math.py](../../src/yanyun_optimizer/calculator/combat_math.py)、[snapshot.py](../../src/yanyun_optimizer/calculator/snapshot.py)、[__init__.py](../../src/yanyun_optimizer/calculator/__init__.py)。
- `optimizer/`：[search.py](../../src/yanyun_optimizer/optimizer/search.py)、[__init__.py](../../src/yanyun_optimizer/optimizer/__init__.py)。
- `planner/`：[gating.py](../../src/yanyun_optimizer/planner/gating.py)、[models.py](../../src/yanyun_optimizer/planner/models.py)（含 `ActionCostAllocation`）、[stop_loss.py](../../src/yanyun_optimizer/planner/stop_loss.py)、[engine.py](../../src/yanyun_optimizer/planner/engine.py)、[__init__.py](../../src/yanyun_optimizer/planner/__init__.py)。

### 2.3 SQLite 持久化、本地手录 CLI 与合成闭环样例（隔离于纯核心外）
- [repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)：单事务原子初始化 `initialize_character_workspace()`、增量词条应用与首次提交 `enforce_expected_revision_id` 校验、库存来源/操作等阶/预算归属三口径拆分校验与实际素材等阶记账。
- [app.py](../../src/yanyun_optimizer/cli/app.py)、[__init__.py](../../src/yanyun_optimizer/cli/__init__.py)、[__main__.py](../../src/yanyun_optimizer/cli/__main__.py)、[pyproject.toml](../../pyproject.toml)：提供 `init`、`plan`（含 `--synthetic-demo` 显式开关）、`feedback`（含 `--expected-revision`、`--spend code:stock_tier:amount[:budget_tier]`、`--consume-fodder eq_id[:budget_tier]`）、`add-quote`、`status`、`demo-loop` 6 个本地子命令。
- [hengdao_manual_entry.json](../../examples/synthetic/hengdao_manual_entry.json)、[huiyi_mingjin_manual_entry.json](../../examples/synthetic/huiyi_mingjin_manual_entry.json)：横刀（`裂石·钧`）与会意（`鸣金·影`）合成闭环样例（显式标注 `synthetic: true`、`real_sample_status: PENDING_REAL_DATA_CAPTURE`）。

### 2.4 自动化验收测试与 SDD 文档同步
- [test_calculator_snapshot.py](../../tests/test_calculator_snapshot.py)（6 项）、[test_transmute_and_quote_gating.py](../../tests/test_transmute_and_quote_gating.py)（6 项）、[test_optimizer_search.py](../../tests/test_optimizer_search.py)（4 项）、[test_planner_and_cli_loop.py](../../tests/test_planner_and_cli_loop.py)（7 项）、[test_sprint13_review_regressions.py](../../tests/test_sprint13_review_regressions.py)（6 项）、[test_sprint13_budget_and_fodder_p1.py](../../tests/test_sprint13_budget_and_fodder_p1.py)（3 项）、[test_sprint13_budget_attribution_cli.py](../../tests/test_sprint13_budget_attribution_cli.py)（本轮新增 3 项公开 CLI 回归）。
- SDD 文档同步：[domain-model-and-persistence.md](../03-architecture/domain-model-and-persistence.md)、[roadmap-and-tasks.md](./roadmap-and-tasks.md)、[mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md)、[README.md](../../README.md)、本报告。

---

## 3. Sprint 1.3 验收标准覆盖矩阵

> 明确区分 **[已验证事实]（自动化契约与合成数值验证通过）** 与 **[未知事项]（真实国服 115 阶实机样本仍为 `PENDING_REAL_DATA_CAPTURE`）**。

| AC 编号 | 本轮验证状态 | 对应测试与核心证据 | 说明 / 实机样本边界 |
| :--- | :--- | :--- | :--- |
| **`AC-002` / `AC-003`** | ✅ 已通过（契约） | `test_ac002_...`、`test_ac003_...` | 重启保留已毕业标记、默认规划跳过已毕业件并以已毕业件为同槽止损基准；未穿戴件对生效面板贡献严格为 0。 |
| **`AC-009` / `AC-052`** | ✅ 已通过（契约） | `test_ac009_...`、`test_ac052_...` | `DERIVED_BASE` 回代 `< 0.01`、负残差降级 `DELTA_ONLY`；截断 `100%` 精准禁判溢出直至补录白字精准。 |
| **`AC-011`~`016`、`AC-045`~`046`** | ✅ 已通过（契约） | `test_transmute_and_quote_gating.py`（6 项） | 承音反例拒绝、UTC 3 天冷却、区分确认从未转律与历史未录全、`[转]` 缺失上下文阻断与补录预览/冷却后恢复边界。 |
| **`AC-017`~`023`、`AC-024`** | ✅ 已通过（契约） | `test_planner_and_cli_loop.py`、`test_finding4_...` | 完整状态重算、歪词条/偏离重规划、双配装共享联动、安全保留线、5 步确定性排序、`HOLD_RESOURCES` 与 CLI 稳定幂等重试。 |
| **`AC-029`~`033`** | ✅ 已通过（契约） | `test_optimizer_search.py`、`test_finding6_...` | 自由换套、`2+1+1` 精确最优、固定槽/双武器防复用、`crit+affinity>100%` 防误剪枝、束搜索 `APPROXIMATE`、只读可执行换装清单。 |
| **`AC-034`~`036`、`AC-050`** | ✅ 已通过（契约） | `test_ac034_ac035_ac036_ac050_...`、`test_finding5_...` | 95% vs 100% 反例、2 步转律反例、95%=90/100%=90/中间值=110 非单调反例、`None` 评分与 `affinity_rate` 非单调自动降级。 |
| **`AC-037`~`038`** | 🟡 合成闭环通过 / 实机待采 | `test_cli_manual_entry_and_demo_loops_hengdao_and_huiyi`、`test_finding1_...` | 横刀与会意已跑通显式合成闭环；普通 `plan` 严格执行实机验收门禁，**真实国服 115 阶样本仍为 `PENDING_REAL_DATA_CAPTURE`**。 |
| **`AC-039`~`041`** | ✅ 已通过（契约/AST） | `test_ac039_...`、`test_ac040_...`、`test_ac041_...` | 12 正式流派与跨系自定义证据分级评估、`RULE-016` 五维缺失暂停、核心 4 包 AST 零外部框架依赖隔离。 |
| **`AC-047`~`049`、`AC-053`** | ✅ 已通过（契约） | `test_ac040_ac047_ac048_ac049_ac053_...`、`test_finding2_...` | 单步报价实体/修订绑定、无 `ACTIVE` 轮次或未授权资源/等阶拦截、库存/保留量/本轮预算分项计算、余额归零停推、`DELTA_ONLY` 降级。 |

---

## 4. 全量校验命令与实测结果

| 检查项 | 复现命令 | 实测结果 |
| :--- | :--- | :--- |
| **规则校验 CLI 回归** | `.\.venv\Scripts\python.exe -m yanyun_optimizer.rules --rules-dir rules --include-synthetic tests/fixtures/synthetic` | ✅ 通过（`OK: validated 6 file(s) with 0 errors.`） |
| **全量单元测试（pytest）** | `.\.venv\Scripts\pytest.exe` | ✅ 通过（`82 passed`：Sprint 1.1 21 项 + Sprint 1.2 26 项 + Sprint 1.3 23 项 + 外部复审 6 项 + 共享预算/素材 P1 3 项 + 本轮预算归属与实际素材等阶回归 3 项，含 AST 核心零外部依赖门禁） |
| **代码检查（Ruff）** | `.\.venv\Scripts\ruff.exe check src tests` | ✅ 通过（`All checks passed!`） |
| **类型检查（mypy strict）** | `.\.venv\Scripts\mypy.exe src tests` | ✅ 通过（`Success: no issues found in 44 source files`） |
| **横刀合成闭环实跑** | `.\.venv\Scripts\python.exe -m yanyun_optimizer.cli demo-loop --example hengdao --db <temp.db>` | ✅ 退出码 `0`（`ver=1 P1 PAID_SINGLE_STEP` → `Feedback STALE/rev轮换/ver=2` → `P2 FREE_LOADOUT_SWAP` 附槽位 `head` 完整可执行只读换装清单） |
| **会意合成闭环实跑** | `.\.venv\Scripts\python.exe -m yanyun_optimizer.cli demo-loop --example huiyi --db <temp.db>` | ✅ 退出码 `0`（`ver=1 P1 PAID_SINGLE_STEP` 诚实标注 `NON_MONOTONIC_INTERACTION_UNPROVEN:affinity_rate,shi` → `Feedback 预算归零/ver=2` → `P2 FREE_LOADOUT_SWAP` 附 `ring`/`pendant` 可执行只读换装清单） |
| **Git 格式校验** | `git diff --check 3505d84` | ✅ 退出码 `0`，无空白/格式错误（仓库零 `.db` 文件） |

---

## 5. 明确缺口、环境说明与后续边界

### 5.1 真实样本缺口（`PENDING_REAL_DATA_CAPTURE`，不得宣称已达标）
以下实机采集项（详见 [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) 与 [mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md) §4.1/4.2）尚未采集，普通 `plan` 对真实国服 115 阶材料消耗建议继续维持硬门禁暂停：
1. 国服 115 阶装备单条词条满值与承音满值上限表（`RULE-006`）；
2. 国服 115 阶实际精准/会心/会意换算抗性 `R`（`RULE-010`/`RULE-011`）；
3. 国服 115 阶调律/变音/承音/转律阶梯材料消耗表（`RULE-014`）；
4. 国服 115 阶五维换算系数（`RULE-016`）；
5. 国服 115 阶套装 2/4 件精确数值（`RULE-018`）、转律空池重置策略与承音后二次修正规则；
6. 真实脱敏横刀（`裂石·钧`）与会意（`鸣金·影/虹`）玩家档案单步实操样本（`AC-037` / `AC-038` 真实样本部分）。

### 5.2 未覆盖范围（留待 Sprint 1.4 外部审核批准后实施）
- 被动截图 OCR 与软指纹消歧（`AC-004`~`AC-008`）；
- FastAPI 本地接口与备份/恢复 HTTP 入口（`AC-010` API/UI 部分）；
- React 业务交互界面与 Playwright E2E（`AC-042`、`AC-044`）。

### 5.3 环境说明
- 本轮零新增第三方 Python 或前端依赖（全部核心与 CLI 仅依赖 Python 标准库及内置 `sqlite3 3.53.4`）。
- 研发主机全局为 `Python 3.15.0`（通过 `ruff target-version = "py312"` 与 `mypy python_version = "3.12"` 保障 Python 3.12 兼容）；进入 Sprint 1.4 引入 RapidOCR/ONNX 前需切换至 Python 3.12 运行时。
