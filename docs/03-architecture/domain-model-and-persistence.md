# 核心领域模型与数据持久化设计（Phase 0 v3 修订版）

> **设计核心**：准确维护唯一装备实体、原始等阶与转律状态/历史完整性、已解锁套装集合与配装级选用套装、正交保护状态与统一素材资格契约、防重算角色底子、持久化本轮培养预算会话、单步成本报价溯源以及幂等操作流水。

---

## 1. 核心领域实体关系图（ER）

```mermaid
erDiagram
    CHARACTER ||--o{ LOADOUT : owns
    CHARACTER ||--o{ EQUIPMENT : owns
    CHARACTER ||--o{ RESOURCE_BALANCE : holds
    CHARACTER ||--o{ CULTIVATION_SESSION : runs
    CHARACTER ||--o{ CULTIVATION_GOAL : sets
    CHARACTER ||--o{ AUDIT_EVENT : records
    CHARACTER ||--o{ BASE_STAT_SNAPSHOT : captures
    CHARACTER ||--o{ DECISION_PLAN : generates

    CULTIVATION_SESSION ||--o{ SESSION_BUDGET_CAP : allocates
    CULTIVATION_SESSION ||--o{ DECISION_PLAN : scopes
    CULTIVATION_SESSION ||--o{ ACTION_FEEDBACK : tracks

    LOADOUT ||--o{ LOADOUT_SLOT : references
    EQUIPMENT ||--o{ LOADOUT_SLOT : "referenced_by (0..N, with selected_set_id)"
    EQUIPMENT ||--o{ EQUIPMENT_AFFIX : has
    EQUIPMENT ||--o{ EQUIPMENT_TRANSMUTE_HISTORY : tracks
    EQUIPMENT ||--o{ EQUIPMENT_REVISION : evolves
    EQUIPMENT }o--o{ IMPORT_RECORD : "sourced_from"

    DECISION_PLAN ||--o{ ACTION_FEEDBACK : "executed_via"
    ACTION_FEEDBACK }o--o| EQUIPMENT : mutates
```

---

## 2. 核心领域实体与不变量（v2 关键修订）

### 2.1 角色档案（`Character`）
- `character_id` (UUIDv7)、`server` (`CN`)、`game_version`（如 `2.9.5B`）、`rule_tier`（如 `115`）、`season_phase`。
- `active_loadout_id`：指向当前游戏内**实际生效穿戴**的唯一激活配装方案。
- `state_version`（单调递增整型）：任何装备、配装、选用套装、底子快照、资源余额、目标或影响规划的角色属性（`server`/`game_version`/`rule_tier`/`season_phase`）变更均自增 +1，用于立即判定旧 `DecisionPlan` 过期（`STALE`）。
- **仓储所有权约束**：`state_version` 与 `active_loadout_id` 由仓储统一托管，普通角色编辑（`save_character`）严禁用调用方持有的旧对象覆盖上述两字段；仅修改展示名称不递增版本，修改影响规划字段须递增 `state_version` 并失效旧计划。

### 2.2 装备唯一实体（`Equipment`）—— 原始等阶、已解锁套装与转律溯源
每件真实装备在库中**有且仅有一条物理主记录**，多套配装通过 `equipment_id` 引用而不复制。

#### 核心物理与培养字段
- **身份与等阶溯源（解决承音转律资格反例）**：
  - `equipment_id` (UUIDv7)、`slot_type`（`weapon`/`ring`/`pendant`/`head`/`chest`/`leg`/`wrist`/`bow`/`thumb_ring`）、`weapon_subtype`（10 种武器之一或空）、`rarity`（`gold`/`purple`/`blue`）、`name`、`craft_score`。
  - **`origin_tier: int | None`（初始/原始等阶，可空）**：装备掉落/获取时的原始等阶。**关键业务规则（`RULE-009c`）**：若 `is_chengyin == True` 且 `origin_tier is None`，系统严禁按 `current_tier` 推断放行，必须判 `ELIGIBILITY_UNKNOWN` 并暂停转律付费推荐；若 `origin_tier < 110`（如 105 阶承音升至 115 阶），明确判 `INELIGIBLE`。
  - `current_tier: int`（当前等阶，如 `115`）、`is_chengyin: bool`（是否承音装）。
- **已解锁套装模型（对齐官方 2026-09-25 免费切换机制 `RULE-021`）**：
  - `initial_set_id: str | None`（装备初始掉落套装）；
  - **`unlocked_set_ids: list[str]`**（装备上**永久已解锁的套装集合**，至少包含 `initial_set_id`；承音后完整保留；在 `unlocked_set_ids` 内切换免费且不消耗次数/长鸣玉）。
- **词条集合（`EquipmentAffix`）**：
  - `position_kind`：`BASE_STAT` / `INITIAL`（最多 1 条）/ `TUNED`（槽位 1~4）/ `DINGYIN`（最多 1 条，区分普通定音与止戈定音）。
  - `stat_id`、`value`、`unit`、`is_transmuted`、`is_recommended`。
- **转律状态、历史完整性与冷却溯源（对齐 `RULE-009a/b/c` 与 `RULE-014`，v3 严格区分“确认从未转律”与“历史未录全”）**：
  - `tuned_count`（0~4）、`is_fully_tuned: bool`。
  - **`transmute_status`**（必选三态枚举，严禁仅凭 `transmute_history == []` 推断从未转律！）：
    - `CONFIRMED_NEVER_TRANSMUTED`：用户显式确认该装备从未转律（或尚未解锁任何调律词条且确认无转律记录）；仅此状态允许进入 `FIRST_TRANSMUTE` 资格判定；
    - `TRANSMUTED`：已确认转律过（包括 OCR 识别到词条带 `[转]` 标记、用户勾选已转律、或本地存在转律历史）；
    - `UNKNOWN`：快录、截图未清晰拍到标记或老装备初录时未确认转律状态。
  - **`transmute_history_completeness`**（历史完整性枚举）：
    - `NOT_APPLICABLE`（仅当 `transmute_status == CONFIRMED_NEVER_TRANSMUTED`）；
    - `COMPLETE`（用户确认当前装备的全部历史转出词条已完整录全，或全程由本系统连续跟踪记录）；
    - `PARTIAL_OR_UNKNOWN`（快录、截图导入或老装备补录默认态：`transmute_history == []` **仅代表本地无条目，绝不能证明从未转律或历史完整**）。
  - **`transmuted_slot_index: int | None`**：当前承载 `[转]` 标记的副词条槽位索引（1~4）；当 `transmute_status == TRANSMUTED` 但截图未指明槽位时可为 `None`（需核对）。
  - **`transmute_history: list[TransmuteRecord]`**：按时间记录每次首次转律/转律修正/承音后转律的操作类型、所选词库、转出词条、保留与否、执行时间戳。
  - **`historical_transmuted_stats: set[str]`**：本地已登记的历史转出词条集合（仅当 `transmute_history_completeness == COMPLETE` 时可直接用于完整扣除候选池）。
  - **`in_game_preview_pool: PreviewPoolSnapshot | None`**：玩家直接核对游戏内「转律结果预览」后录入的当前有效候选词条清单（绑定 `captured_at`、`equipment_revision_id` 与所选词库）；装备词条修订变化后自动失效。
  - **`historical_transmute_vault: list[VaultStatEntry]`**：初始等阶 ≥ 110 阶装备的「历史转律储存库」（未启用词条同词条留更高数值，供后续切换）。
  - **`last_transmute_at: datetime | None` 与 `cooldown_evidence`**：
    - `cooldown_evidence` 三态枚举：`KNOWN_TIMESTAMP`（存在精确 `last_transmute_at`，按版本冷却期如 3 天自动计算）｜`USER_CONFIRMED_READY`（玩家核对游戏内界面确认当前无冷却，附 `cooldown_confirmed_at`，仅在未发生新转律操作前有效）｜`UNKNOWN`（老装备补录或 OCR 见 `[转]` 且未录时间时的默认态，**严禁默认冷却已结束！**）。
  - `last_reset_at: datetime | None`（同口径附 `reset_cooldown_evidence`，用于校验调律重置冷却期：CN ≥ 2.8.5 为 3 天）、`reset_count: int`。
  - `dingyin_reforge_count: int`。

### 2.3 多配装引用与槽位级套装选用（`Loadout` & `LoadoutSlot`）
- `Loadout`：`loadout_id`、`name`、`path_id`（12 官方流派或 `custom`）、`sub_build_id`、`martial_art_main_id`、`martial_art_sub_id`、`scene`（`PVE_RAID`/`PVE_SOLO`/`PVP_ZHIGE`）、`role_priority`、`priority_weight`、`inner_ways`（4 槽+重数）、`bow_set_type`、`pinned_slots`。
- **`LoadoutSlot`**：`(loadout_id, slot_key, equipment_id, selected_set_id)`
  - **严格不变量**：
    1. `selected_set_id` 必须满足 **`selected_set_id in equipment.unlocked_set_ids`**（非弓诀套装槽位）；
    2. **同一件装备被多套配装引用时的存储与计算规则**：装备物理实体与 `unlocked_set_ids` 仅存一份于 `equipments`；配装 A 在其 `loadout_slots` 记录 `(loadout_A, ring, equip_1, "feisun")`，配装 B 在其 `loadout_slots` 记录 `(loadout_B, ring, equip_1, "hantian")`；计算配装 A 时读取 `equip_1` 全部词条 + 套装计入 `feisun`，计算配装 B 时读取 `equip_1` 全部词条 + 套装计入 `hantian`，互不覆盖且零切换成本！
    3. 同一 `loadout_id` 内，同一 `equipment_id` 最多出现 1 次（数据库联合唯一约束 `UNIQUE(loadout_id, equipment_id)`，彻底防止双枪等场景同一武器重复占位）。
    4. 仅 `character.active_loadout_id` 对应的 `loadout_slots` 计入角色当前实际生效面板。
    5. **角色归属隔离**：任一配装 `loadout_id` 与装备 `equipment_id` 均严格归属其创建角色；禁止以角色 B 身份覆盖角色 A 已有的配装或装备 ID，且配装槽位仅允许引用归属同一角色的装备。

---

## 3. 正交状态与统一素材资格契约（单一事实来源）

为彻底消除领域模型、候选过滤、执行反馈与验收测试之间的口径漂移，定义全系统唯一保护谓词 `is_eligible_material_candidate(e, character_state)`：

### 3.1 两个正交状态维度
1. **`lifecycle_status`（互斥物理生命周期）**：`IN_INVENTORY` / `CONSUMED_AS_MATERIAL` / `STORED_IN_ARMORY` / `DISMANTLED`。
2. **保护与归属标记（非互斥可组合）**：
   - `is_locked: bool`（锁定）；
   - `is_protected: bool`（用户显式保护）；
   - `graduated_for_paths: list[str]`（按流派/目标标记为已毕业）；
   - `reserved_for_paths: list[str]`（按流派/目标显式标记为保留）。

### 3.2 系统主动推荐消耗契约（8 条全部满足方可进入素材池）
装备 $e$ 仅当**同时满足以下全部 8 条条件**时，才允许被系统主动推荐为可消耗素材（调律狗粮、传律材料或分解回收）：
1. `e.lifecycle_status == IN_INVENTORY`；
2. `e.is_locked == False`；
3. `e.is_protected == False`；
4. **`len(e.graduated_for_paths) == 0`**（已毕业装备即使卸下、无配装引用、已切换其他流派或目标流派收益未知，也**严禁**推荐为消耗素材）；
5. **`len(e.reserved_for_paths) == 0`**（显式保留装备即使卸下、无配装引用、已切换流派或目标流派收益未知，也**严禁**推荐为消耗素材）；
6. **`referenced_loadout_ids(e)` 为空**（未被任何配装方案——无论激活还是非激活——引用）；
7. **未触发系统自动跨流派高潜保护**（在全部已启用关注流派中均未达到高潜力胚子标准）；
8. `e.slot_type not in {"bow", "thumb_ring"}`（弓诀不进入常规非弓诀金装传律石/调律素材池）。

### 3.3 明确区分两个独立场景：系统主动推荐 vs 玩家执行反馈如实记账

| 维度 | 场景 A：系统主动推荐消耗（规划器 / 仓库建议） | 场景 B：玩家提交执行反馈（同步游戏内已发生的客观事实） |
| :--- | :--- | :--- |
| **适用谓词** | 强制执行上述 **8 条素材资格契约** | 不受“禁止记录”拦截，但触发**强二次确认检查** |
| **遇到已毕业/已保留/已锁定/被引用装备** | **绝对禁止推荐消耗**，并展示明确保护原因标签 | 若玩家在游戏内确已将该装备喂掉或分解，弹出强二次确认列出受影响保护标记与引用配装；玩家显式传入 `force_record_protected_consumption=true` 确认后，**如实将 `lifecycle_status` 更新为 `CONSUMED_AS_MATERIAL` / `DISMANTLED`**，同步从所有引用 `loadout_slots` 中安全摘除该引用、写入不可变审计事件并递增 `state_version` |
| **设计目的** | 防止算法误导玩家毁掉珍贵资产 | 防止本地软件账本与游戏真实库存永久脱节 |

---

## 4. 角色底子快照、单步成本报价、持久化本轮预算与幂等事务

### 4.1 防重复计算与基准输入分级（`BaseStatSnapshot`）
- **`DERIVED_BASE`（完整基准模式）**：导入角色完整总面板并绑定当时穿戴配装快照（含各槽 `selected_set_id`），反推 `base_panel = observed_panel − gear − static_inner_ways − static_set_2pc`；若出现负残差或显著异常立即拦截。
- **`PARTIAL_BASELINE`（局部基准模式）**：玩家未导全总面板，但从游戏内「角色详情」录入了关键实测基准（如当前最终生效精准/会心/会意概率与外功区间），仅解锁被已录入基准覆盖的上限/溢出判断，其余维度显式标待核对。**关键边界（Sprint 1.3 实施）**：仅有截断后显示的「有效精准 = `100%`」不足以判断减少精准后是否仍达标；凡涉及溢出判断或降档/卸下精准词条的建议，必须取得上限前数值（如白值精准与有效抗性 $r$，或足以推导上限前值的字段），否则返回待核对原因并暂停对应建议。
- **`DELTA_ONLY`（无基准面板差量模式）**：仅有当前穿戴配装与候选装备（最低输入），缺失基准面板时**仅输出可确定的属性差量、套装变化与资产保护状态**；凡涉及有效精准 100% 上限、会心/会意上限、百暴挤占、净穿透分段或绝对边际收益的判断，必须返回 `pending_verification_reasons` 并暂停受影响的付费建议。

### 4.2 单步操作成本报价溯源（`ActionCostQuote`）
回答「花多少」必须绑定可追踪的成本来源，严格区分两类匹配规则：
- `VERIFIED_RULE_TABLE`（全局已验证规则表）：来自 `rules/` 中对应 `rule_id` 已验证（`OFFICIAL` / `REPRODUCIBLE_TEST`）的精确材料表，按全局匹配键 `(server, game_version, current_tier, rarity, slot_type, target_slot_index, operation_type)` 复用；
- `PLAYER_CONFIRMED_QUOTE`（玩家游戏内单步确认报价，Sprint 1.3 实施）：在 115 阶等精确材料表尚未补齐时，允许玩家录入从游戏内界面直接确认的**本次实际报价**，记录 `source = "PLAYER_CONFIRMED_IN_GAME_QUOTE"` 与 `captured_at`，并**强制绑定到具体的 `(equipment_id, applicable_equipment_revision_id, server, game_version, operation_type, target_slot_index)`**：
  - 同等阶/同品质/同槽位的**另一件装备严禁沿用**该玩家报价；
  - 当该装备发生任何可能影响报价的状态变更（如调律新槽、承音、重置、转律导致 `equipment_revision_id` 变化）后，原玩家报价自动失效，必须重新确认；
  - 绝不伪装成已验证全局规则。
- 若上述两类来源均缺失、不匹配或已失效，成本判定为 `COST_UNKNOWN`，暂停对应付费动作建议。

### 4.3 三维资源口径与持久化本轮培养会话（`ResourceBalance` & `CultivationSession`）
系统严格区分以下三个独立概念，绝不混用：
1. **资源库存（`ResourceBalance.quantity`）**：角色当前真实持有的材料总量；
2. **最低保留量（`ResourceBalance.safety_floor`）**：角色全局保护线，规划器严禁动用；
3. **本轮培养预算会话（`CultivationSession` & `SessionBudgetCap`）**：
   - **归属与持久化**：隶属 `character_id`（可关联培养目标与风险偏好），持久化于本地 SQLite，同一角色同时至多存在 1 个 `ACTIVE` 会话。
   - **核心账目字段（按 `(session_id, resource_code, tier_scope)` 记录）**：
     - `initial_budget`（本轮初始额度）；
     - `spent_in_session`（本轮累计实际支出，初始 `0`）；
     - `remaining_budget = max(0, initial_budget - spent_in_session)`（本轮剩余额度）；
     - `overspent_amount = max(0, spent_in_session - initial_budget)`（若玩家实际支出超出本轮额度，如实保留超支差额）。
   - **单步规划有效可用上限与三口径拆分**：对任意受控资源 $r$（含材料与素材装备额度 `fodder_equipment`），须存在处于 `ACTIVE` 状态的培养轮次及对应授权条目；规划、预算分项展示与反馈记账严格区分并校对三个独立口径：
     1. **库存来源（`stock_tier_scope`）**：真实扣减的本地库存桶（材料可取操作等阶库存或通用 `ALL` 库存；素材装备取具体未受保护素材的**实际 `current_tier`**）；
     2. **操作适用等阶（`operation_tier_scope`）**：目标培养装备当前等阶（如 `115`）；
     3. **最终匹配预算条目（`matched_budget_tier_scope`）**：共用同一优先级（`resolve_session_budget_cap` / `resolve_feedback_budget_tier_scope`）：**先匹配适用等阶的具体预算（材料按操作等阶、素材装备按实际素材等阶，如 `115` 或 `110`），找不到时再匹配同资源的共享 `ALL` 预算**；二者均不存在则判定未授权并暂停对应消耗建议。
     - 规划结果（JSON 与文本）显式输出 `cost_allocations`（含 `operation_tier_scope`、`stock_tier_scope`、`matched_budget_tier_scope` 及具体候选 `eligible_fodder_ids`）；
     - 对 `fodder_equipment`，规划器须从**符合该操作等阶规则且通过 8 条资产保护契约的具体素材**中按其**实际 `current_tier`** 匹配本轮额度；若规则尚不能证实跨阶素材可用（如 115 阶目标仅有 110 阶素材且生产规则未证实跨阶可用），必须以 `BLOCKED_FODDER_OPERATION_RULE_UNVERIFIED` 暂停建议（真实非合成规划忽略未核验用户 JSON 覆写）；
     - 规划可用额度恒为
       $$\text{effective\_available}(r) = \min\big(\max(0, \text{quantity}(r) - \text{safety\_floor}(r)),\; \text{remaining\_budget}(r)\big)$$
   - **跨反馈/刷新/重启持久化与结束条件**：反馈重算、页面刷新、应用重启以及重新生成规划（`POST /plan`）**必须继续读取当前 `ACTIVE` 会话的 `remaining_budget`**，**单纯重规划绝不恢复 `initial_budget`**！仅当玩家显式执行「调整本轮预算」（记录审计事件，保留 `spent_in_session` 并重算剩余额度）或「结束当前轮并开启新一轮会话」（原会话置 `CLOSED` 留档，新会话以新 `initial_budget` 与 `spent_in_session = 0` 启动）时，额度才发生变化。
   - 明确区分 `chuanlv_stone`（传律石，用于承音传律与调律重置）与 `transmute_stone`（转律石，用于首次转律与转律修正）。

### 4.4 单一幂等反馈事务、延迟反馈顺序/归属、角色隔离与幂等冲突
- **普通编辑与消费反馈边界**：普通 `save_equipment` 严禁将装备直接变更为 `CONSUMED_AS_MATERIAL` 或 `DISMANTLED`（禁止绕过受保护装备确认、配装引用摘除与审计）；任何影响报价或转律预览的装备状态变更（词条、调律数、等阶、承音、品质、部位、转律历史/冷却、重置/变音计数或已解锁套装变化）必须自动生成新 `revision_id` 并使旧修订绑定的报价与预览快照失效。
- **幂等键重试、冲突与 v1 历史兼容语义**：每条新反馈计算包含所属角色与全部实质操作字段的规范指纹 `request_fingerprint`：
  - **相同角色 + 相同实质操作重试**：返回原所属角色的缓存回执（`replayed=True`），库存、轮次支出、修订与审计均不重复写入；
  - **不同角色或不同实质操作复用同一 `idempotency_key`**：强制抛出 `IdempotencyConflictError`，严禁返回无关回执或静默吞掉反馈；
  - **历史 v1 迁移/恢复记录兼容（`request_fingerprint == ''`）**：仍优先强制校验 `character_id`（跨角色报 `IDEMPOTENCY_KEY_CONFLICT_OTHER_CHARACTER`），并核对所有保留字段（`action_type`、`attribution_mode`、`target_session_id`、`plan_id`、`updated_equipment_id`、`consumed_equipment_ids` 及关联 `ACTION_FEEDBACK_RECORDED` 审计中的 `resource_spends`）；若任一可校验字段冲突则报 `IDEMPOTENCY_KEY_CONFLICT_LEGACY_MISMATCH` 且零扣减，若全部可校验字段一致则返回原缓存回执（`replayed=True`），确保旧幂等键绝不造成重复扣减。
- **按真实 UTC 时刻判定先后**：所有反馈 `occurred_at`（及会话 `created_at` 比较）均必须为带显式时区偏移（如 `Z`、`+00:00`、`+08:00`）的合法 ISO-8601 时间戳；非法格式或无时区输入一律拒绝（`InvalidTimestampError`），比较前统一归一到 UTC 瞬时时刻（禁止按字符串字典序比较）：
  - 装备反馈先后：若 `occurred_at_utc < latest_occurred_at_utc`，判定延迟覆盖冲突（`DELAYED_EQUIPMENT_MUTATION_CONFLICT`）；若不同请求对同一装备落在完全相同的 UTC 时刻（`occurred_at_utc == latest_occurred_at_utc`），因无法判定因果先后而报 `AMBIGUOUS_FEEDBACK_ORDER_CONFLICT` 并全事务回滚；相同请求的幂等重试先命中幂等缓存直接返回原回执。
  - 培养轮次归属：自动归属比较 `occurred_at_utc < session.created_at_utc` 同样按 UTC 实际时刻判定，防止跨时区偏移误把早于当前轮次开启的操作归入当前轮。
- 所有实际操作反馈强制携带 `idempotency_key`（SQLite `UNIQUE` 约束）与明确归属字段 `target_session_id`（Sprint 1.2 实施），并在**单一 `BEGIN IMMEDIATE` WAL 事务**内原子执行：
  1. 幂等查重与冲突校验：按上述重试/冲突语义处理；
  2. **延迟反馈轮次归属与装备顺序冲突校验**：实际支出按该操作实际发生时所属的 `target_session_id` 入账，而非一律记入当前最新 `ACTIVE` 轮次——例如在 A 轮完成调律、开启 B 轮后才补录该笔反馈时，仓库库存只扣减一次，支出记入 A 轮（更新 A 轮累计实耗与审计记录），**B 轮初始/已耗/剩余额度完全不变**；若系统无法自动确定操作归属轮次，**必须暂停提交并由玩家显式指定归属轮次**（A 轮 / B 轮 / 轮次外历史补录）。若同一装备**已录入更新的确认反馈**，后续补录的旧反馈**严禁覆盖当前已确认的新词条**（或携带过期 `expected_equipment_revision_id` / 回退调律进度）：可证明归属与顺序且不覆写现态的历史仅记账补录按规格入账，发生状态冲突时抛出 `EquipmentStateConflictError` 并全事务回滚，确保库存、装备与预算零部分更新；
  3. 更新装备状态（含玩家偏离建议改养其他装备、或二次强确认 `force_record_protected_consumption=true` 后如实记录受保护装备消耗并摘除配装引用）；
  4. 按游戏内真实消耗扣减 `resource_balances.quantity`（按 `spend.tier_scope` 从真实库存来源桶扣减，如 `ALL` 库存从 `ALL` 扣减；若本地库存登记偏低导致余额不足，返回需先校对真实库存的警示，绝不静默写成负库存）；
  5. **校验归属并同步累加目标归属会话 `target_session_id` 的 `session_budget_caps.spent_in_session += actual_spent`**（通过 `resolve_feedback_budget_tier_scope` 校验库存来源、操作等阶与可选显式 `budget_tier_scope` 归属一致：如 115 阶操作从 `ALL` 库存扣材时须扣 `115` 预算条目、素材消耗按被消耗装备的实际 `current_tier` 匹配并校验、禁止用错等阶或显式 `ALL` 绕过已存在的具体等阶预算；若 `ALL` 库存回填既未绑定目标装备也未显式指定预算等阶且会话存在具体等阶预算，强制抛出 `BudgetAttributionRequiredError` 拒绝静默错扣）；若该轮次 `spent_in_session > initial_budget`，**如实记账**（`remaining_budget = 0`、`overspent_amount = spent_in_session - initial_budget`），输出超额提示，若为当前 `ACTIVE` 轮次则在后续重算中**立即停止推荐继续消耗该材料**；
  6. 写入 `equipment_revisions` 与 `audit_events`，并递增 `characters.state_version += 1`（自动将旧 `DecisionPlan` 标为 `STALE`）。

---

## 5. SQLite 持久化与恢复设计

- **物理架构隔离**：纯领域核心（`src/yanyun_optimizer/domain/`）零 `sqlite3`/Web/OCR/AI 依赖；SQLite 持久化、显式 SQL 迁移与热备份恢复全部收敛于独立适配器层（`src/yanyun_optimizer/adapters/sqlite/`）。
- 单文件本地 SQLite（每次连接强制开启 `PRAGMA journal_mode = WAL` 与 `PRAGMA foreign_keys = ON`），核心表包含：
  - `schema_migrations`（记录已应用版本号与应用时间）；
  - `characters`（含 `active_loadout_id` 与单调递增 `state_version`）；
  - `equipments`（含 `revision_id`、`origin_tier`、`unlocked_set_ids_json`、`transmute_status`、`transmute_history_completeness`、`transmuted_slot_index`、`in_game_preview_pool_json`、`last_transmute_at`、`cooldown_evidence`、`last_reset_at`、`reset_cooldown_evidence`、`graduated_for_paths_json`、`reserved_for_paths_json`、`auto_high_potential_paths_json` 列）；
  - `equipment_affixes`、`equipment_transmute_history`、`equipment_revisions`；
  - `loadouts` 与 `loadout_slots`（含 `selected_set_id`、`UNIQUE(loadout_id, slot_key)` 与 `UNIQUE(loadout_id, equipment_id)` 双唯一约束）；
  - `base_stat_snapshots`、`resource_balances`、`cultivation_sessions`（部分唯一索引保证每角色同时至多 1 个 `ACTIVE` 会话）、`session_budget_caps`；
  - `action_cost_quotes`（保留 `equipment_id` 与 `applicable_equipment_revision_id` 绑定列）、`decision_plans`（随 `state_version` 递增自动标 `STALE`）、`action_feedbacks`（`idempotency_key UNIQUE` + `request_fingerprint` + `target_equipment_id` + `target_session_id` + 缓存回执 `receipt_json`）、`audit_events`。
- **版本化向前迁移、迁移前快照与旧版备份恢复**：
  - 严格禁止就地修改已发布的旧版建表脚本：`schema v1` 永久保持与 `1dde046` 一致的原始结构；独立 `schema v2` 向前迁移按实际表结构自检兼容两种已发布的 v1 形态——`1dde046`（11 列 `action_feedbacks`，补齐 `request_fingerprint`/`target_equipment_id` 与回填）及 `d3258a8`（已含该两列的 13 列 `action_feedbacks`，不重复 `ALTER TABLE`、完整保留已有 SHA-256 指纹与 `target_equipment_id`、补齐索引与空值回填）；
  - 对已有旧版数据库执行 schema 升级前自动通过 `sqlite3.Connection.backup()` 生成 `backups/pre_migration_v{from}_to_v{to}_{ts}.db` 热快照；升级完成后再次启动幂等无操作且不重复生成快照；
  - 逻辑 JSON 导出必须在**同一读事务快照**内读取 `schema_version` 与全部 15 张表；恢复前按 `backup_format_version` 与 `schema_version`（支持两种已知 `v1` 形态 `1dde046`/`d3258a8` 与当前 `v2`）严格校验必需表清单、禁止未知表/未知列/半残或混杂 v1 列形态/缺必填列/缺表（含 `tables: {}`），并在 `:memory:` SQLite 中按识别形态建表试恢复、演练向前迁移至最新版并验外键与约束；校验任一失败立即报错且现有档案保持完整；通过校验并确认 `acknowledge_local_only=true` 后方才生成 `pre_restore_*.db`、原子恢复并执行旧版空值回填，返回“仅还原本地软件记录，无法撤销游戏内已发生操作”的显式提示。
