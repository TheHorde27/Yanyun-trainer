# 核心领域模型与数据持久化设计

> **设计核心**：解决第一个核心问题——**如何准确、持续、无歧义地维护玩家所有装备、流派、培养状态和资源库存？**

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
    EQUIPMENT ||--o{ LOADOUT_SLOT : "referenced_by (0..N)"
    EQUIPMENT ||--o{ EQUIPMENT_AFFIX : has
    EQUIPMENT ||--o{ EQUIPMENT_REVISION : evolves
    EQUIPMENT }o--o{ IMPORT_RECORD : "sourced_from"

    DECISION_PLAN ||--o{ ACTION_FEEDBACK : "executed_via"
    ACTION_FEEDBACK }o--o| EQUIPMENT : mutates
```

---

## 2. 核心领域实体与不变量设计

### 2.1 角色档案（`Character`）
- `character_id` (UUIDv7)：稳定内部标识（本地自定义昵称，不要求输入游戏账号/UID）。
- `server` (`CN`)、`rule_tier` (`115` 等)、`season_phase` (`FIRST_HALF` / `SECOND_HALF`)。
- `active_loadout_id`：指向当前游戏内**实际穿戴生效**的配装方案（有且仅有一个激活方案）。
- `state_version` (单调递增整型)：任何装备、配装、底子快照、资源或目标发生变更时自增 +1，用于**瞬间识别过期规划建议（STALE）**。

### 2.2 装备唯一实体（`Equipment`）与非互斥状态机
每件真实装备在库中**有且仅有一条物理主记录**，绝不因多个配装引用而复制。

#### 核心字段
- **身份与元数据**：`equipment_id` (UUIDv7)、`slot_type`（`weapon`/`ring`/`pendant`/`head`/`chest`/`leg`/`wrist`/`bow`/`thumb_ring`）、`weapon_subtype`（10 种武器之一或空）、`tier`（如 `115`）、`rarity`（`gold`/`purple`/`blue`）、`set_id`（套装 ID）、`name`、`craft_score`（造诣）。
- **结构化词条集合（`EquipmentAffix`）**：
  - `position_kind`：`BASE_STAT`（白值） / `INITIAL`（初始首词条，最多 1 条） / `TUNED`（调律副词条，索引 1~4） / `DINGYIN`（定音词条，最多 1 条）。
  - `stat_id`（标准词条枚举 ID）、`value`、`unit`（`flat`/`percent`）、`is_transmuted`（带 `[转]` 标记）、`is_recommended`（带 `荐` 标记）。
- **培养进度元数据**：
  - `tuned_count`（0~4）、`is_fully_tuned`（布尔）、`reset_count`（已重置次数）、`transmute_count`（已转律次数）、`can_transmute`（根据阶数与规则推导/用户修正）、`dingyin_reforge_count`（变音累计次数，用于保底提醒）、`is_chengyin`（是否承音装）、`chengyin_source_tier`（承音源等阶）。
- **正交状态设计（彻底解耦互斥与非互斥状态）**：
  1. `lifecycle_status`（互斥）：
     - `IN_INVENTORY`：背包/仓库可用（可穿戴、可培养、可作为优化候选）；
     - `CONSUMED_AS_MATERIAL`：已作为调律狗粮或传律材料消耗（**永久不可再参与任何配装与规划**）；
     - `STORED_IN_ARMORY`：已入武库（不参与当前穿戴与狗粮消耗；若游戏支持取出则允许用户手动切回）；
     - `DISMANTLED`：已分解。
  2. `protection_flags`（非互斥组合）：
     - `is_locked`：游戏内已锁/用户锁定（**严禁默认推荐为素材**）；
     - `is_protected`：用户显式标记的保护胚子（**严禁默认推荐为素材**）；
     - `graduated_for_paths`（JSON 数组，如 `["mingjin_ying", "lie_shi_jun"]`）：按流派维度的已毕业标记；
     - `reserved_for_paths`（JSON 数组）：系统或用户标记的跨流派保留清单。

> **关键不变量检查**：
> - `graduated_for_paths` 非空 **不代表** 当前穿戴！只有出现在 `active_loadout_id` 对应 `loadout_slots` 中的装备才计入角色当前生效属性。
> - 一件 `IN_INVENTORY` 装备可同时被 `Loadout A`（破竹·鸢）和 `Loadout B`（裂石·钧）引用；但在同一 `Loadout` 内，同一 `equipment_id` 不能同时占用 `weapon_main` 与 `weapon_sub` 两个槽位。
> - 当装备进入 `CONSUMED_AS_MATERIAL` 或 `DISMANTLED` 时，事务内必须检查是否仍被任何配装方案引用——若被引用，强制拦截并要求先卸下或用户显式确认替换。

### 2.3 多配装方案（`Loadout` & `LoadoutSlot`）
- `loadout_id`、`name`（如“主修-裂石钧双切 PVE”、“副修-牵丝霖团本奶”、“止戈 3v3”）。
- `path_id`（12 官方流派之一，或 `custom` 自定义）、`sub_build_id`（如 `chuntang`/`shuangqie`/`feitian`/`zoudi`/`chunnai`）。
- `martial_art_main_id`、`martial_art_sub_id`（自定义流派时自由指定合法双武学）。
- `scene`（`PVE_RAID` / `PVE_SOLO` / `PVP_ZHIGE`）、`role_priority`（`PRIMARY` / `SECONDARY` / `EXPERIMENTAL` + 数值权重 `0.0~1.0`）。
- `inner_ways`（4 个心法槽及重数 `1~6`）、`bow_set_type`（`precision`/`crit`/`intent`）、`pinned_slots`（优化时用户要求固定不动的槽位集合）。
- `LoadoutSlot`：`(loadout_id, slot_key, equipment_id)`，其中 `slot_key` ∈ `{weapon_main, weapon_sub, ring, pendant, head, chest, leg, wrist, bow, thumb_ring}`。

### 2.4 角色底子快照与防重复计算模型（`BaseStatSnapshot`）
为彻底解决 FR-004“避免角色属性面板与装备属性重复计算”的难题，建立显式模式枚举：
- **`DERIVED_BASE`（推荐精确模式）**：
  - 记录玩家某次导入的角色总面板 `observed_panel` 及当时穿戴配装快照 `observed_loadout_snapshot`；
  - 系统按公式反推并固化 `base_panel = observed_panel − sum(observed_equipped_gear) − static_inner_ways − static_set_2pc`；
  - 后续无论怎么换装，总面板始终由 `base_panel + sum(candidate_equipped_gear) + candidate_inner_ways + candidate_set_2pc` 计算，彻底杜绝双重累加！
- **`DELTA_ONLY`（降级差量模式）**：
  - 当缺少面板截图或反推校验出现无法解释的残差（如玩家忘记录入奇遇/食物/临时 Buff）时，明确降级为**基准面板 + 换装差量（`candidate_gear − current_gear`）**计算，并在 UI 标明“当前为差量评估模式，绝对面板仅供参考”。

### 2.5 资源库存、预留与幂等事务模型
- **`ResourceBalance`**：`(character_id, resource_code, tier_scope, quantity, safety_floor, notes)`
  - `resource_code` 涵盖：`tuning_stone_gold`（金律准/妙音石）、`tuning_stone_purple`、`transmute_stone`（转律石）、`dingyin_stone`（定音石）、`bianyin_stone`（变音石）、`chengyin_stone`（承音石）、`chuanlv_stone`（传律石）、`dieyin_xiaoyu`（叠音啸玉）、`coin_tongbao`（通宝）等。
  - **素材装备池**不另造冗余数字字段，而是由查询引擎动态从 `Equipment` 表中筛选满足 `lifecycle_status='IN_INVENTORY' AND NOT is_locked AND NOT is_protected AND NOT referenced_by_any_loadout AND NOT cross_path_valuable` 的装备，按 `(tier, rarity, is_fully_tuned)` 实时统计可用狗粮与传律素材数量！**这样同一件素材装备绝不会被重复消耗！**
- **`ActionFeedback`（幂等执行反馈）**：
  - 必填 `idempotency_key`（UUID，数据库 `UNIQUE` 约束）；
  - 记录 `plan_id`（可空，支持用户未按建议执行自定义操作）、`action_type`、`target_equipment_id`、`consumed_resources_json`、`consumed_material_equipment_ids_json`、`before_snapshot_json`、`after_snapshot_json`、`executed_at`。
  - **幂等保证**：同一 `idempotency_key` 重复提交时，在 SQLite 事务内检测到已存在记录，直接返回首次执行结果，**绝不二次扣减库存或二次追加词条**。

### 2.6 截图导入与身份消歧记录（`ImportRecord`）
- `import_id`、`source_kind`（`clipboard_paste` / `file_upload` / `manual`）、`image_sha256`（仅用于检测“完全一模一样的原图文件重复粘贴”，**绝不单独作为装备身份判定依据**）、`ocr_engine_version`、`raw_ocr_json`、`parsed_draft_json`、`user_corrections_json`、`resolution_action`（`CREATED_NEW` / `UPDATED_EXISTING` / `IGNORED_DUPLICATE`）、`resolved_equipment_id`。
- **原图隐私策略**：默认仅在内存中完成 OCR 并保存结构化结果与裁剪缩略图/元数据；若用户开启“保留本地原始截图以供复核”，也仅存放在本地非 Git 目录且支持一键清理。

---

## 3. SQLite 持久化、迁移与备份恢复方案

### 3.1 数据库配置与事务规范
- 单文件本地 SQLite（默认 `%LOCALAPPDATA%\YanyunOptimizer\yanyun_optimizer.db`）。
- 启动连接强制开启：
  - `PRAGMA journal_mode = WAL;`（并发读写安全与崩溃恢复）；
  - `PRAGMA foreign_keys = ON;`（强制外键引用完整性）；
  - `PRAGMA synchronous = NORMAL;`。
- 所有写操作（导入确认、配装变更、反馈提交、资源调整）封装在单一 `BEGIN IMMEDIATE` 事务内，同时更新实体表、追加 `audit_events` 并递增 `characters.state_version`。

### 3.2 核心数据表概览
1. `schema_migrations`：记录已执行的版本号、校验和与时间戳。
2. `characters`：角色档案、`active_loadout_id`、`rule_tier`、`state_version`。
3. `base_stat_snapshots`：角色底子面板快照、模式（`DERIVED_BASE`/`DELTA_ONLY`）、关联穿戴快照。
4. `equipments`：唯一装备主表（物理属性、生命周期状态、保护/锁定标记、培养计数、软指纹索引列）。
5. `equipment_affixes`：装备词条明细表（按 `position_kind` 与 `slot_index` 严格约束）。
6. `equipment_revisions`：装备词条变更历史快照（每次调律/转律/定音/承音/修正自动留痕）。
7. `loadouts` & `loadout_slots`：多配装方案表与唯一装备引用关联表（联合唯一约束防同槽重复与同装备双持冲突）。
8. `resource_balances` & `resource_ledger`：当前库存（含 `safety_floor`）与不可变资源变动流水。
9. `cultivation_goals`：目标流派权重、预算上限、风险偏好（`CONSERVATIVE` / `BALANCED` / `AGGRESSIVE`）、目标阈值。
10. `decision_plans`：历史规划输出快照（绑定生成时的 `state_version` 与 `rule_version`；版本变化自动判定 `STALE`）。
11. `action_feedbacks`：操作反馈表（`idempotency_key UNIQUE`）。
12. `import_records`：导入与 OCR 校对溯源表。
13. `audit_events`：全局不可变审计事件日志（支持决策复盘与时间线回溯）。

### 3.3 迁移与备份恢复机制
- **安全迁移**：采用按序编号的幂等 SQL/Python 迁移脚本（`migrations/0001_init.sql`, `0002_...`）。每次启动检测 `current_version < target_version` 时，**先自动复制一份时间戳快照备份 `backups/pre_migration_vX.db`**，再在事务内执行迁移，失败自动回滚并保留原库。
- **用户备份与恢复**：
  - 支持两种导出：① **逻辑 JSON 导出包**（含完整 schema 版本号、校验和与所有表数据，跨版本可读/可手动审计）；② **SQLite 热备份副本**（通过 `sqlite3.Connection.backup()` API 在线一致备份）。
  - 恢复前强制校验 Schema 兼容性与数据完整性，自动对当前库做恢复前保护快照，并在确认框中明确声明：**“此操作仅还原本地软件档案记录，无法撤回游戏内已经发生的调律、转律或材料消耗。”**
