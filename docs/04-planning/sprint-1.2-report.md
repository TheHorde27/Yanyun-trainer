# Phase 1 / Sprint 1.2 阶段交付报告

> - **复审基线**：`91fa05d`（Phase 1 / Sprint 1.1 已通过外部复审）
> - **本次授权范围**：仅限 **Phase 1 / Sprint 1.2**（纯标准库领域核心模型、统一 8 条素材保护判定、独立 SQLite WAL 仓储/迁移前快照/JSON 备份恢复、持久化本轮预算会话、单步报价实体与修订绑定存储，以及原子幂等操作反馈含延迟反馈轮次归属）。**Sprint 1.3（计算/优化/规划）与 Sprint 1.4（OCR/API/UI）另行审核放行；真实游戏材料消耗建议仍以实机样本验收为放行条件。**
> - **交付状态**：Sprint 1.2 已在本地完成全部自动化校验，保留本地改动供外部复审（未执行 `git commit`、`git push` 或发布）。

---

## 1. 交付文件清单

### 1.1 纯标准库核心领域层（`src/yanyun_optimizer/domain/`，零外部依赖）
- [ids.py](../../src/yanyun_optimizer/domain/ids.py)：RFC 9562 UUIDv7 单调生成器与 UTC ISO 时间戳。
- [enums.py](../../src/yanyun_optimizer/domain/enums.py)：互斥生命周期、10 槽配装键与槽位映射、三态转律状态/历史完整性/冷却证据、基准模式、报价来源、会话状态、计划状态与延迟归属模式枚举。
- [errors.py](../../src/yanyun_optimizer/domain/errors.py)：结构化领域异常体系（`ProtectedAssetConsumptionError`、`SessionAttributionRequiredError`、`InsufficientResourceStockError`、`InvalidSetSelectionError`、`DuplicateLoadoutEquipmentError`、`QuoteBindingError`、`BackupRestoreAcknowledgementError` 等）。
- [models.py](../../src/yanyun_optimizer/domain/models.py)：`Character`、`Equipment`（唯一 UUIDv7、`origin_tier`、`unlocked_set_ids`、转律完整性与冷却证据、保护标签）、`Loadout` / `LoadoutSlot`（槽位级 `selected_set_id`）、`BaseStatSnapshot`、`ResourceBalance`、`CultivationSession` / `SessionBudgetCap`、`ActionCostQuote`（保留 `equipment_id` 与 `applicable_equipment_revision_id` 绑定）、`DecisionPlanRecord`、`EquipmentRevision`、`AuditEvent`、`ActionFeedbackRequest` / `ActionFeedbackReceipt`。
- [policies.py](../../src/yanyun_optimizer/domain/policies.py)：单一事实来源 8 条统一素材保护判定（`evaluate_material_eligibility` / `is_eligible_material_candidate`）、受保护装备消费二次确认前检（`check_protected_consumption`）、配装槽位不变量（已解锁套装校验、单套防复用同一 `equipment_id`、禁穿已消耗装备）、生效穿戴集合筛选（`active_equipped_equipments`）、有效可用额度计算（`effective_available_resource`）及报价适用性契约（`validate_quote_binding_invariants` / `evaluate_quote_applicability`）。

### 1.2 独立 SQLite 持久化适配器层（`src/yanyun_optimizer/adapters/sqlite/`）
- [connection.py](../../src/yanyun_optimizer/adapters/sqlite/connection.py)：强制开启 `WAL`、`foreign_keys = ON`、`busy_timeout = 5000` 及手动 `BEGIN IMMEDIATE` 原子事务管理器。
- [migrations.py](../../src/yanyun_optimizer/adapters/sqlite/migrations.py)：版本化 SQL 迁移引擎（v1 完整 15 张核心表 + 部分唯一索引保证单角色至多 1 个 `ACTIVE` 会话 + `loadout_slots` 双唯一约束），升级已有数据库前自动通过 `sqlite3.Connection.backup()` 创建 `backups/pre_migration_v{from}_to_v{to}_{ts}.db` 热快照。
- [backup.py](../../src/yanyun_optimizer/adapters/sqlite/backup.py)：SQLite 热备份、全量 15 表逻辑 JSON 导出与原子恢复（强制校验 `acknowledge_local_only=True`，覆盖前自动生成 `pre_restore_*.db` 保护快照，并返回本地限定提示）。
- [repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)：`SqliteCharacterRepository` 完整仓储、基于领域 8 条契约的素材候选池过滤、持久化 `CultivationSession` 生命周期（开轮/关轮/保留已耗调整额度）、报价存取与修订匹配查询，以及单一事务原子幂等 `submit_action_feedback()`（装备修订、库存实扣、所属轮次累计支出与超额记账、受保护装备摘除引用、审计日志、`state_version` 自增与旧计划自动标 `STALE` 一次提交，任一失败全部回滚）。

### 1.3 自动化验收测试与 SDD 文档同步
- [test_domain_core.py](../../tests/test_domain_core.py)：AST 架构零外部依赖隔离检查（`AC-041`）、UUIDv7、8 条素材保护契约（`AC-025`~`AC-027`）、受保护消费前检（`AC-028`）、已解锁套装/防复用/未穿戴排除（`AC-003`、`AC-029`）及预算与报价绑定契约（`AC-049`、`AC-053`）。
- [test_sqlite_persistence_and_backup.py](../../tests/test_sqlite_persistence_and_backup.py)：完整档案重启恢复（`AC-001`~`AC-003`、`AC-029`、`AC-053`）、仓储素材过滤（`AC-025`~`AC-027`）、升级迁移前热快照验证、全量逻辑 JSON 导出与本地确认恢复（`AC-010`）。
- [test_atomic_feedback_and_sessions.py](../../tests/test_atomic_feedback_and_sessions.py)：本轮剩余预算跨重启/刷新/重复提交/显式调整/偏离超额验证（`AC-024`、`AC-049`）、延迟反馈按所属 `session_id` 入账且 B 轮不动及模糊归属强制拦截（`AC-051`）、两套配装共享装备联动与旧计划/报价失效（`AC-020`、`AC-053`）、受保护装备分解二次确认与摘除引用（`AC-028`），以及事务中途异常与库存不足全回滚验证。
- SDD 文档同步：[roadmap-and-tasks.md](./roadmap-and-tasks.md)、[mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md)、[domain-model-and-persistence.md](../03-architecture/domain-model-and-persistence.md)、[README.md](../../README.md)。

---

## 2. 复现命令与实测结果

| 检查项 | 复现命令 | 实测结果 |
| :--- | :--- | :--- |
| **规则校验 CLI 回归** | `.\.venv\Scripts\python.exe -m yanyun_optimizer.rules --rules-dir rules --include-synthetic tests/fixtures/synthetic` | ✅ 通过（`OK: validated 6 file(s) with 0 errors.`） |
| **全量单元测试（pytest）** | `.\.venv\Scripts\pytest.exe` | ✅ 通过（`36 passed`：含 Sprint 1.1 全部 21 项回归 + Sprint 1.2 新增 15 项验收测试） |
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
