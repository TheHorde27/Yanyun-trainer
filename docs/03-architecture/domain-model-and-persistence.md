# 核心领域模型与数据持久化设计（Phase 0 v2 修订版）

> **设计核心**：准确维护唯一装备实体、原始等阶与转律历史、已解锁套装集合与配装级选用套装、正交保护状态与统一素材资格契约、防重算角色底子以及幂等操作流水。

---

## 1. 核心领域实体关系图（ER）

```mermaid
erDiagram
    CHARACTER ||--o{ LOADOUT : owns
    CHARACTER ||--o{ EQUIPMENT : owns
    CHARACTER ||--o{ RESOURCE_BALANCE : holds
    CHARACTER ||--o{ CULTIVATION_GOAL : sets
    CHARACTER ||--o{ AUDIT_EVENT : records
    CHARACTER ||--o{ BASE_STAT_SNAPSHOT : captures
    CHARACTER ||--o{ DECISION_PLAN : generates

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
- `state_version`（单调递增整型）：任何装备、配装、选用套装、底子快照、资源余额或目标变更均自增 +1，用于立即判定旧 `DecisionPlan` 过期（`STALE`）。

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
- **转律与冷却状态（对齐 `RULE-009a/b/c` 与 `RULE-014`）**：
  - `tuned_count`（0~4）、`is_fully_tuned: bool`。
  - `transmuted_slot_index: int | None`（已转律的副词条槽位索引；`None` 表示尚未首次转律）。
  - **`transmute_history: list[TransmuteRecord]`**：按时间记录每次首次转律/转律修正/承音后转律的操作类型、所选词库、转出词条、保留与否、执行时间戳。
  - **`historical_transmuted_stats: set[str]`**：已转出过的历史词条集合（**转律修正排除规则依赖此集合**）。
  - **`historical_transmute_vault: list[VaultStatEntry]`**：初始等阶 ≥ 110 阶装备的「历史转律储存库」（未启用词条同词条留更高数值，供后续切换）。
  - `last_transmute_at: datetime | None`（用于校验转律修正冷却期：CN ≥ 2.8.5 为 3 天）。
  - `last_reset_at: datetime | None`（用于校验调律重置冷却期：CN ≥ 2.8.5 为 3 天）、`reset_count: int`。
  - `dingyin_reforge_count: int`。

### 2.3 多配装引用与槽位级套装选用（`Loadout` & `LoadoutSlot`）
- `Loadout`：`loadout_id`、`name`、`path_id`（12 官方流派或 `custom`）、`sub_build_id`、`martial_art_main_id`、`martial_art_sub_id`、`scene`（`PVE_RAID`/`PVE_SOLO`/`PVP_ZHIGE`）、`role_priority`、`priority_weight`、`inner_ways`（4 槽+重数）、`bow_set_type`、`pinned_slots`。
- **`LoadoutSlot`**：`(loadout_id, slot_key, equipment_id, selected_set_id)`
  - **严格不变量**：
    1. `selected_set_id` 必须满足 **`selected_set_id in equipment.unlocked_set_ids`**（非弓诀套装槽位）；
    2. **同一件装备被多套配装引用时的存储与计算规则**：装备物理实体与 `unlocked_set_ids` 仅存一份于 `equipments`；配装 A 在其 `loadout_slots` 记录 `(loadout_A, ring, equip_1, "feisun")`，配装 B 在其 `loadout_slots` 记录 `(loadout_B, ring, equip_1, "hantian")`；计算配装 A 时读取 `equip_1` 全部词条 + 套装计入 `feisun`，计算配装 B 时读取 `equip_1` 全部词条 + 套装计入 `hantian`，互不覆盖且零切换成本！
    3. 同一 `loadout_id` 内，同一 `equipment_id` 最多出现 1 次（数据库联合唯一约束 `UNIQUE(loadout_id, equipment_id)`，彻底防止双枪等场景同一武器重复占位）。
    4. 仅 `character.active_loadout_id` 对应的 `loadout_slots` 计入角色当前实际生效面板。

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

## 4. 角色底子快照、资源余额与幂等事务

- **防重复计算双模式（`BaseStatSnapshot`）**：
  - `DERIVED_BASE`：导入角色总面板并绑定当时穿戴配装快照（含各槽 `selected_set_id`），反推 `base_panel = observed_panel − gear − static_inner_ways − static_set_2pc`；若出现负残差或显著异常立即拦截。
  - `DELTA_ONLY`：无底子快照或残差不可解释时自动降级为换装差量模式，并显式告知绝对面板仅供参考。
- **资源余额与素材独占（`ResourceBalance` & `ActionFeedback`）**：
  - `ResourceBalance` 记录 `(character_id, resource_code, tier_scope, quantity, safety_floor)`，新增明确区分 `chuanlv_stone`（传律石，用于承音传律与调律重置）与 `transmute_stone`（转律石，用于首次转律与转律修正）。
  - 所有反馈写入强制携带 `idempotency_key`（SQLite `UNIQUE` 约束），单一 `BEGIN IMMEDIATE` WAL 事务内完成：幂等检查 → 更新装备/摘除已消耗引用 → 扣减实际消耗资源 → 写 `equipment_revisions` 与 `audit_events` → `characters.state_version += 1`。

---

## 5. SQLite 持久化与恢复设计

- 单文件本地 SQLite（开启 `WAL` 与 `PRAGMA foreign_keys = ON`），核心表新增 `equipment_transmute_history` 与 `equipments.origin_tier` / `unlocked_set_ids_json` / `last_transmute_at` / `last_reset_at` 列，及 `loadout_slots.selected_set_id` 列与 `UNIQUE(loadout_id, equipment_id)` 约束。
- 迁移前自动生成 `backups/pre_migration_vX.db`；支持全量逻辑 JSON 导出与 `sqlite3.Connection.backup()` 热备份；恢复前强制校验 `acknowledge_local_only=true` 并提示无法撤销游戏内已发生操作。
