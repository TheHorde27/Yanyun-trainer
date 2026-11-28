# Phase 1 / Sprint 1.2 阶段交付报告

> - **复审基线**：`91fa05d`（Sprint 1.1 通过） → `1dde046`（原始 11 列 v1 基线） → `d3258a8`（13 列 v1 基线） → `6475653`（两项 P1 修复） → **本轮双形态 v1 升级与恢复兼容修复（未提交本地工作区）**
> - **本次授权范围**：仅限 **Phase 1 / Sprint 1.2**（纯标准库领域核心模型、统一 8 条素材保护判定、独立 SQLite WAL 仓储/版本化迁移与迁移前快照/JSON 备份恢复、持久化本轮预算会话、单步报价实体与修订绑定存储、原子幂等操作反馈含延迟反馈轮次归属与 UTC 实际时刻顺序判定，以及 `1dde046`/`d3258a8` 两种实际 v1 结构的原地升级与逻辑 JSON 恢复兼容）。**Sprint 1.3（计算/优化/规划）与 Sprint 1.4（OCR/API/UI）另行审核放行；真实游戏材料消耗建议仍以实机样本验收为放行条件。**
> - **交付状态**：Sprint 1.2 含双形态 v1 兼容修复已在本地完成全部自动化校验，保留本地改动供外部复审（未执行 `git commit`、`git push` 或发布）。

---

## 1. 交付文件清单

### 1.1 纯标准库核心领域层（`src/yanyun_optimizer/domain/`，零外部依赖）
- [ids.py](../../src/yanyun_optimizer/domain/ids.py)：RFC 9562 UUIDv7 单调生成器、UTC ISO 时间戳及带时区 ISO-8601 严格解析与 UTC 归一化函数（`parse_utc_timestamp`、`format_utc_timestamp`）。
- [enums.py](../../src/yanyun_optimizer/domain/enums.py)：互斥生命周期、10 槽配装键与槽位映射、三态转律状态/历史完整性/冷却证据、基准模式、报价来源、会话状态、计划状态与延迟归属模式枚举。
- [errors.py](../../src/yanyun_optimizer/domain/errors.py)：结构化领域异常体系（`ProtectedAssetConsumptionError`、`SessionAttributionRequiredError`、`InsufficientResourceStockError`、`InvalidSetSelectionError`、`DuplicateLoadoutEquipmentError`、`QuoteBindingError`、`BackupRestoreAcknowledgementError`、`CrossCharacterOwnershipError`、`EquipmentStateConflictError`、`IdempotencyConflictError`、`InvalidTimestampError` 等）。
- [models.py](../../src/yanyun_optimizer/domain/models.py)：`Character`、`Equipment`（唯一 UUIDv7、`origin_tier`、`unlocked_set_ids`、转律完整性与冷却证据、保护标签）、`Loadout` / `LoadoutSlot`（槽位级 `selected_set_id`）、`BaseStatSnapshot`、`ResourceBalance`、`CultivationSession` / `SessionBudgetCap`、`ActionCostQuote`（保留 `equipment_id` 与 `applicable_equipment_revision_id` 绑定）、`DecisionPlanRecord`、`EquipmentRevision`、`AuditEvent`、`EquipmentMutation`（含 `expected_equipment_revision_id` 乐观并发检查）、`ActionFeedbackRequest` / `ActionFeedbackReceipt`。
- [policies.py](../../src/yanyun_optimizer/domain/policies.py)：单一事实来源 8 条统一素材保护判定（`evaluate_material_eligibility` / `is_eligible_material_candidate`）、受保护装备消费二次确认前检（`check_protected_consumption`）、配装槽位不变量（已解锁套装校验、单套防复用同一 `equipment_id`、禁穿已消耗装备）、生效穿戴集合筛选（`active_equipped_equipments`）、有效可用额度计算（`effective_available_resource`）、报价适用性契约（`validate_quote_binding_invariants` / `evaluate_quote_applicability`）、报价/预览敏感状态变更判定（`equipment_state_affects_quote_or_preview`）及操作反馈实质指纹计算（`compute_feedback_fingerprint`）。

### 1.2 独立 SQLite 持久化适配器层（`src/yanyun_optimizer/adapters/sqlite/`）
- [connection.py](../../src/yanyun_optimizer/adapters/sqlite/connection.py)：强制开启 `WAL`、`foreign_keys = ON`、`busy_timeout = 5000`，提供写事务 `immediate_transaction`（`BEGIN IMMEDIATE`）与单快照一致读事务 `read_snapshot_transaction`（`BEGIN DEFERRED` + 退出 `ROLLBACK`）。
- [migrations.py](../../src/yanyun_optimizer/adapters/sqlite/migrations.py)：版本化 SQL 迁移引擎。**`schema v1` 保持与 `1dde046` 完全一致**（15 张核心表，`action_feedbacks` 为原始 11 列）；独立 **`schema v2`** 迁移基于 `PRAGMA table_info(action_feedbacks)` 识别 `1dde046`（11 列）与 `d3258a8`（13 列）两种实际 v1 形态，按需补齐缺失字段、补建 `(character_id, target_equipment_id)` 索引并对空 `target_equipment_id` 执行回填，完整保留 `d3258a8` 已存在的 SHA-256 指纹与关联；升级已有数据库前自动创建 `backups/pre_migration_v{from}_to_v{to}_{ts}.db` 热快照。
- [backup.py](../../src/yanyun_optimizer/adapters/sqlite/backup.py)：SQLite 热备份、基于同一读快照（`read_snapshot_transaction`）导出 `schema_version` 与全部 15 张表的逻辑 JSON 导出，以及支持 `schema_version` 1（`1dde046` 11 列与 `d3258a8` 13 列两种已知形态）与 2 的严格校验原子恢复（拦截缺表、未知列、半残/混杂 v1 列形态、NOT NULL 与外键违例；在 `:memory:` 中按识别形态试恢复并演练升级至 v2；校验失败报错且不改动现网库；通过并确认 `acknowledge_local_only=True` 后生成 `pre_restore_*.db` 并恢复回填）。
- [repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)：`SqliteCharacterRepository` 完整仓储，强化角色 `state_version`/`active_loadout_id` 仓储托管、跨角色所有权隔离、`save_equipment` 终态生命周期防绕过与修订自动轮换、素材候选池过滤、持久化 `CultivationSession`、报价存取与修订匹配，以及单一事务原子幂等 `submit_action_feedback()`（含 v2 指纹 + v1 历史缺指纹兼容防重复扣减、基于真实 UTC 瞬时时刻的装备顺序/同刻冲突/时区归属校验与非法无时区输入拒绝）。

### 1.3 自动化验收测试与 SDD 文档同步
- [test_domain_core.py](../../tests/test_domain_core.py)：AST 架构零外部依赖隔离检查（`AC-041`）、UUIDv7、8 条素材保护契约（`AC-025`~`AC-027`）、受保护消费前检（`AC-028`）、已解锁套装/防复用/未穿戴排除（`AC-003`、`AC-029`）及预算与报价绑定契约（`AC-049`、`AC-053`）。
- [test_sqlite_persistence_and_backup.py](../../tests/test_sqlite_persistence_and_backup.py)：完整档案重启恢复（`AC-001`~`AC-003`、`AC-029`、`AC-053`）、仓储素材过滤（`AC-025`~`AC-027`）、升级迁移前热快照验证、全量逻辑 JSON 导出与本地确认恢复（`AC-010`），以及外部复审发现 1/2/3 回归（备份完整性校验与读快照一致、旧角色对象改名防覆盖 `state_version`/`active_loadout_id`、受保护装备直存已分解拦截与修订自动轮换失效旧报价）。
- [test_atomic_feedback_and_sessions.py](../../tests/test_atomic_feedback_and_sessions.py)：本轮剩余预算跨重启/刷新/重复提交/显式调整/偏离超额验证（`AC-024`、`AC-049`）、延迟反馈按所属 `session_id` 入账且 B 轮不动及模糊归属强制拦截（`AC-051`）、两套配装共享装备联动与旧计划/报价失效（`AC-020`、`AC-053`）、受保护装备分解二次确认与摘除引用（`AC-028`）、事务中途异常与库存不足全回滚，以及外部复审发现 4/5 回归（同一装备先新后旧延迟反馈冲突全回滚与仅补账放行、跨角色实体/配装隔离、幂等重试 vs 跨角色/异操作冲突）。
- SDD 文档同步：[roadmap-and-tasks.md](./roadmap-and-tasks.md)、[mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md)、[domain-model-and-persistence.md](../03-architecture/domain-model-and-persistence.md)、[README.md](../../README.md)。

---

## 2. 外部复审发现修复与验证记录

### 2.1 外部复审缺陷修复清单（基于 `1dde046`）

> 按 SDD 流程先更新契约文档并新增 6 项回归测试（修前在 `1dde046` 基线复现结果：`6 failed, 36 passed`），随后完成领域层与 SQLite 适配器修复并全部转绿（`42 passed`）。

| 复审项 | 复现场景（修前问题） | 修复位置（文件与函数） | 回归测试与结果 |
| :--- | :--- | :--- | :--- |
| **1. 备份完整性与一致快照导出** | `restore_logical_json` 传入 `tables: {}`、缺必需表、未知表/列、缺必填 `NOT NULL` 列、非法 `schema_version`（`None`/`bool`/`0`/未来版本）或外键违规时未做全量校验或会清空现网数据；`export_logical_json` 未在同一读快照内读取 `schema_version` 与 15 张表。 | [connection.py](../../src/yanyun_optimizer/adapters/sqlite/connection.py)（`read_snapshot_transaction`）；[backup.py](../../src/yanyun_optimizer/adapters/sqlite/backup.py)（`export_logical_json`、`_validate_backup_payload`、`_load_rows_into_conn`、`restore_logical_json`、`REQUIRED_TABLES_BY_SCHEMA_VERSION`）。 | ✅ `test_restore_rejects_empty_missing_tables_bad_schema_and_preserves_live_db` 与既有 `test_ac010_logical_json_export_and_restore_requires_acknowledgement` 通过（含读快照并发写入隔离验证，非法载荷均报错且现网库保持完整）。 |
| **2. 角色 `state_version` 与 `active_loadout_id` 仓储托管** | 切换激活配装后，使用切换前持有的旧 `Character` 对象调用 `save_character()` 改名，会将 `state_version` 回退为旧值并清空 `active_loadout_id`；规划字段变更未自动递增版本并失效旧计划。 | [repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`SqliteCharacterRepository.save_character`）。 | ✅ `test_stale_character_rename_does_not_clobber_state_version_or_active_loadout` 通过（旧对象改名保留当前 `state_version` 与 `active_loadout_id` 且计划仍 `ACTIVE`；变更 `game_version` 等规划字段后版本自增并标旧计划 `STALE`）。 |
| **3. 装备生命周期保护与修订自动轮换** | 普通 `save_equipment()` 可将受保护且被配装引用的装备直接保存为 `DISMANTLED` 或 `CONSUMED_AS_MATERIAL`，绕过二次确认、摘除引用与审计；编辑影响报价/预览的词条或调律状态时未自动签发新 `revision_id`，导致旧玩家报价与旧预览池仍被误用。 | [policies.py](../../src/yanyun_optimizer/domain/policies.py)（`equipment_state_affects_quote_or_preview`）；[repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`SqliteCharacterRepository.save_equipment`）。 | ✅ `test_save_equipment_blocks_direct_dismantle_bypass_and_rotates_revision_invalidating_quote` 通过（直存已分解/已消耗抛出 `LIFECYCLE_CONSUMPTION_REQUIRES_FEEDBACK`；编辑词条/调律数自动生成新 `revision_id`、清除过期预览池并使旧报价失效）。 |
| **4. 延迟反馈乱序状态保护与原子回滚** | 同一装备已先记录较新时间点 `T2` 的确认词条后，若后续补录 `T1 < T2` 的旧结果并携带装备状态变更或过期 `expected_equipment_revision_id`，会覆盖已确认的新词条或造成部分记账。 | [errors.py](../../src/yanyun_optimizer/domain/errors.py)（`EquipmentStateConflictError`）；[models.py](../../src/yanyun_optimizer/domain/models.py)（`EquipmentMutation.expected_equipment_revision_id`）；[migrations.py](../../src/yanyun_optimizer/adapters/sqlite/migrations.py)（`action_feedbacks.target_equipment_id`）；[repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`submit_action_feedback` 冲突前检含 `DELAYED_EQUIPMENT_MUTATION_CONFLICT`、`STALE_EQUIPMENT_REVISION`、`EQUIPMENT_PROGRESS_REGRESSION`、`TERMINAL_EQUIPMENT_MUTATION_CONFLICT`）。 | ✅ `test_delayed_feedback_cannot_overwrite_newer_confirmed_affixes_and_rolls_back` 与既有 `test_ac051_delayed_feedback_books_to_historical_session_without_touching_round_b` 通过（冲突请求报错且库存/装备/预算零部分更新；可证明归属且不覆盖新词条的历史仅补账请求如实入 A 轮）。 |
| **5. 跨角色隔离与幂等键冲突语义** | 角色 B 传入角色 A 已存在的 `loadout_id`、`equipment_id` 等主键可能覆盖或引用角色 A 资产；`idempotency_key` 仅按主键查缓存回执，跨角色或同角色不同实质操作复用同键时会错误返回不相关回执或静默吞掉反馈。 | [errors.py](../../src/yanyun_optimizer/domain/errors.py)（`CrossCharacterOwnershipError`、`IdempotencyConflictError`）；[policies.py](../../src/yanyun_optimizer/domain/policies.py)（`compute_feedback_fingerprint`）；[migrations.py](../../src/yanyun_optimizer/adapters/sqlite/migrations.py)（`action_feedbacks.request_fingerprint`）；[repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`save_equipment`、`save_loadout`、`save_base_stat_snapshot`、`save_cost_quote`、`save_decision_plan`、`submit_action_feedback`）。 | ✅ `test_cross_character_loadout_and_equipment_isolation_enforced` 与 `test_idempotency_retry_vs_other_character_and_different_operation_conflict` 通过（角色 B 覆盖/引用角色 A 实体被拒；同角色同操作重试返回原回执不重复扣减，跨角色或异操作复用同键明确报 `IdempotencyConflictError`）。 |

### 2.2 剩余两项 P1 修复清单（基于 `d3258a8`，兼容基线 `1dde046`）

> 按 SDD 先更新契约并新增 3 项 P1 专项回归（修前在 `d3258a8` 复现结果：`3 failed, 42 passed`），修复后全量转绿（`45 passed`）。

| P1 项 | 复现场景（修前问题） | 修复位置（文件与函数） | 回归测试与结果 |
| :--- | :--- | :--- | :--- |
| **P1-1. 真实数据库升级路径（v1 → v2）、旧版 JSON 恢复与历史缺指纹幂等兼容** | `d3258a8` 直接修改了 `V1_INITIAL_SCHEMA_SQL`，导致已记录 `schema v1` 的 `1dde046` 真实旧库无法触发迁移、缺少 `request_fingerprint`/`target_equipment_id` 字段且不生成迁移前快照；缺少指纹的历史反馈在同键重试时被误判冲突；`schema_version: 1` 旧导出需兼容升级恢复。 | [migrations.py](../../src/yanyun_optimizer/adapters/sqlite/migrations.py)（恢复原始 `V1_INITIAL_SCHEMA_SQL`、新增独立 `v2` 迁移 `V2_ACTION_FEEDBACK_METADATA_SQL` + `V2_ACTION_FEEDBACK_BACKFILL_SQL` + `apply_post_restore_data_backfills`、`LATEST_SCHEMA_VERSION = 2`）；[backup.py](../../src/yanyun_optimizer/adapters/sqlite/backup.py)（`REQUIRED_TABLES_BY_SCHEMA_VERSION` 注册 v1/v2、`_validate_backup_payload` 内存试迁移验证、`restore_logical_json` 恢复后回填）；[repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`_check_legacy_idempotency_compatibility`：缺指纹历史行强制验 `character_id` 与全部保留字段及审计 `resource_spends`，匹配则原回执重试不重复扣减，冲突报 `IDEMPOTENCY_KEY_CONFLICT_LEGACY_MISMATCH`）。 | ✅ `test_real_v1_database_upgrade_to_v2_creates_snapshot_preserves_data_and_legacy_idempotency` 与 `test_restore_legacy_v1_logical_json_backup_into_v2_db_and_legacy_idempotency` 通过（验证 `pre_migration_v1_to_v2_*.db` 快照保留 v1 结构、装备/预算保留、历史 `target_equipment_id` 回填并拦截更早补录、旧幂等键安全重试不重复扣减、新反馈可提交、再次启动不重复迁移，以及旧版 `schema_version=1` JSON 恢复与篡改拦截）。 |
| **P1-2. 按真实 UTC 时刻判定反馈先后与轮次归属** | `d3258a8` 使用字符串字典序比较 `occurred_at` 与 `session.created_at`：先提交 `2026-11-29T00:30:00+00:00`，再补录更早的 `2026-11-29T08:00:00+08:00`（`00:00 UTC`）时因 `"08:00..." > "00:30..."` 被放行覆盖新词条；非法/无时区字符串与同一 UTC 时刻无法判序冲突未拦截。 | [errors.py](../../src/yanyun_optimizer/domain/errors.py)（`InvalidTimestampError`）；[ids.py](../../src/yanyun_optimizer/domain/ids.py)（`parse_utc_timestamp`、`format_utc_timestamp`）；[repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)（`submit_action_feedback` 入口严格校验并归一 UTC、装备顺序检查按解析后 UTC 时刻拦截 `<` 延迟冲突 `DELAYED_EQUIPMENT_MUTATION_CONFLICT` 与 `==` 同刻判序冲突 `AMBIGUOUS_FEEDBACK_ORDER_CONFLICT`，`_resolve_feedback_session` 双向按 UTC 时刻比较 `occurred_at` 与 `session.created_at`）。 | ✅ `test_utc_instant_ordering_blocks_older_tz_same_instant_and_invalid_timestamps` 通过（覆盖 `00:30+00:00` 先录后补 `08:00+08:00` 拦截与词条/库存/预算/版本全一致、非法与无时区输入拒绝、`08:30+08:00` 同刻冲突、相同请求幂等重试、`AC-051` 跨轮次补录，以及单轮时区归属双向校验）。 |

### 2.3 双形态 v1 升级与备份恢复兼容复验（基于 `6475653`，覆盖 `1dde046` 与 `d3258a8`）

> 按 SDD 先补充真实 `d3258a8` 13 列 v1 库与含反馈记录 JSON 备份回归（修前在 `6475653` 复现 `OperationalError: duplicate column name: request_fingerprint` 与 `UNKNOWN_BACKUP_COLUMN`：`3 failed, 44 passed`），修复后全量转绿（`47 passed`）。

| 历史 v1 形态 | 原地升级（v1 → v2）实测 | 逻辑 JSON 恢复（`schema_version=1` → v2）实测 | 修复位置（文件与函数） |
| :--- | :--- | :--- | :--- |
| **`1dde046` 原始 v1**（`action_feedbacks` 11 列，无指纹/装备列） | ✅ `test_real_v1_database_upgrade_to_v2_creates_snapshot_preserves_data_and_legacy_idempotency` 通过：生成 `pre_migration_v1_to_v2_*.db`（保留 11 列），补齐两列与索引并从 `receipt_json` 回填 `target_equipment_id`；装备/库存/预算保留；缺指纹旧键重试返原回执零重复扣减、异操作报 `IDEMPOTENCY_KEY_CONFLICT_LEGACY_MISMATCH`；新反馈可提交，重启不重复迁移。 | ✅ `test_restore_legacy_v1_logical_json_backup_into_v2_db_and_legacy_idempotency` 通过：11 列 v1 JSON 恢复并回填 `target_equipment_id`；旧键重试零重复扣减；拒绝未知列（`UNKNOWN_BACKUP_COLUMN`）与半残列形态（`INCONSISTENT_V1_BACKUP_SCHEMA`）。 | [migrations.py](../../src/yanyun_optimizer/adapters/sqlite/migrations.py)（`Migration.apply_fn`、`_apply_v2_action_feedback_metadata`、`apply_v1_shape_ddl`、`execute_migration_in_conn`）。 |
| **`d3258a8` 扩展 v1**（`action_feedbacks` 13 列，已含真实 SHA-256 指纹与装备列） | ✅ `test_real_d3258a8_v1_database_upgrade_to_v2_preserves_fingerprints_and_idempotency` 通过：按实际列检查跳过重复 `ALTER TABLE`，生成 `pre_migration_v1_to_v2_*.db`，补建索引并完整保留既有 SHA-256 指纹与 `target_equipment_id`；装备/库存/预算/回执保留；旧请求重试返原回执零重复扣减、同键异操作触发严格指纹冲突（`IDEMPOTENCY_KEY_CONFLICT_DIFFERENT_OPERATION`）；新反馈可提交，重启不重复迁移。 | ✅ `test_restore_d3258a8_v1_logical_json_backup_with_feedback_rows_and_reject_invalid` 通过：含 2 条真实反馈（含装备变更与纯支出 `target_equipment_id=None`）的 `d3258a8` v1 JSON 成功恢复并完整保留 SHA-256 指纹与关联；旧请求重试零重复扣减且可提交新反馈；仍严格拒绝缺表（`MISSING_BACKUP_TABLES`）、未知列（`UNKNOWN_BACKUP_COLUMN`）、混杂形态（`INCONSISTENT_V1_BACKUP_SCHEMA`）及 `request_fingerprint=None`（`INVALID_BACKUP_CONSTRAINTS`）。 | [backup.py](../../src/yanyun_optimizer/adapters/sqlite/backup.py)（`V1_D3258A8_EXTRA_FEEDBACK_COLS`、`_detect_v1_feedback_variant`、`_validate_backup_payload`）。 |

### 2.4 全量复现命令与实测结果

| 检查项 | 复现命令 | 实测结果 |
| :--- | :--- | :--- |
| **规则校验 CLI 回归** | `.\.venv\Scripts\python.exe -m yanyun_optimizer.rules --rules-dir rules --include-synthetic tests/fixtures/synthetic` | ✅ 通过（`OK: validated 6 file(s) with 0 errors.`） |
| **全量单元测试（pytest）** | `.\.venv\Scripts\pytest.exe` | ✅ 通过（`47 passed`：含 Sprint 1.1 全部 21 项 + Sprint 1.2 初版 15 项 + 首轮复审 6 项 + 两项 P1 3 项 + 本轮 `d3258a8` v1 专项 2 项回归，跨时区反馈回归完整保留） |
| **代码检查（Ruff）** | `.\.venv\Scripts\ruff.exe check src tests` | ✅ 通过（`All checks passed!`） |
| **类型检查（mypy strict）** | `.\.venv\Scripts\mypy.exe src tests` | ✅ 通过（`Success: no issues found in 25 source files`） |
| **Git 格式校验** | `git diff --check 91fa05d` | ✅ 退出码 `0`，无空白/格式错误（仅 Windows `LF → CRLF` 提示） |

### 环境说明与限制
- 本轮零新增第三方 Python 依赖（SQLite 使用 Python 标准库内置 `sqlite3 3.53.4`，领域核心纯标准库零框架依赖）。
- 研发主机全局仍为 `Python 3.15.0`（项目 `.venv` 内以 `ruff target-version = "py312"` 与 `mypy python_version = "3.12"` 保障 Python 3.12 兼容性）；Sprint 1.2 无环境阻塞，进入 Sprint 1.4 引入 RapidOCR/ONNX 前仍需切换至 Python 3.12 运行时。

---

## 3. Sprint 1.2 已验证范围 vs 明确未覆盖（留待后续 Sprint）

### 本轮已验证通过
- ✅ **全项通过**：`AC-001`、`AC-024`、`AC-025`、`AC-026`、`AC-027`、`AC-028`、`AC-029`、`AC-041`、**`AC-051`（延迟反馈归属全项）**；以及 Sprint 1.1 回归项 `AC-043`、`AC-039`（配置结构部分）。
- ✅ **领域事务与持久化部分通过（跨 Sprint 用例）**：
  - `AC-002` / `AC-003`：已毕业标记重启持久化、未穿戴已毕业件不进入激活生效装备集合（面板属性计算与规划器基线使用留待 Sprint 1.3）；
  - `AC-010`：SQLite 热备份与全量逻辑 JSON 导出/恢复及 `acknowledge_local_only` 强制校验（HTTP API / UI 交互入口留待 Sprint 1.4）；
  - `AC-020`：两套配装共享唯一装备实体、提交反馈后词条同步更新且两配装旧计划均标 `STALE`（双配装面板重算与多流派联合规划留待 Sprint 1.3）；
  - `AC-049`：库存 10 / 预算上限 2 / 首步实耗 2 后同一事务更新库存为 8、本轮余额为 0，重开连接（刷新/重启）与重复提交后额度仍为 0 且库存只扣一次，偏离超额如实记账（规划器读取零余额并停推留待 Sprint 1.3）；
  - `AC-053`：玩家单步报价绑定 `equipment_id` 与 `applicable_equipment_revision_id` 的持久化、同规格他件防复用与修订变更自动失效契约（规划器成本门禁集成留待 Sprint 1.3）。

### 明确未覆盖（待后续 Sprint 授权后实现与验收）
- **Sprint 1.3**：面板防重算与 `PARTIAL_BASELINE` 截断值边界（`AC-009`、`AC-052`）、转律资格/冷却/历史完整性/空池判定（`AC-011`~`AC-016`、`AC-045`~`AC-046`）、配装组合搜索与作用域受限硬止损（`AC-030`~`AC-036`、`AC-050`）、完整状态转移资源规划器与横刀/会意计算闭环（`AC-017`~`AC-023`、`AC-037`~`AC-040`、`AC-047`~`AC-048` 及 `AC-020`/`AC-049`/`AC-053` 规划部分）。
- **Sprint 1.4**：被动截图 OCR 与软指纹消歧（`AC-004`~`AC-008`）、FastAPI 本地接口、React 业务交互界面及 Playwright E2E（`AC-042`、`AC-044`）。
- **真实游戏样本**：横刀（`裂石·钧`）与会意（`鸣金·影/虹`）实机样本仍为 **`PENDING_REAL_DATA_CAPTURE`**，真实游戏材料消耗建议仍以实机样本验收为放行条件。
