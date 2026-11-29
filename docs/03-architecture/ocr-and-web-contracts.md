# 被动截图导入、软指纹消歧与本地 Web API 契约（Sprint 1.4）

> - **基线**：Sprint 1.3 通过复审（`139b94e`） → Phase 1 / Sprint 1.4 SDD 契约与测试设计。
> - **安全红线**：本模块严禁任何游戏自动截图、屏幕轮询、进程内存读取、Hook、窗口句柄注入或键鼠模拟输入。OCR 仅接收用户主动上传或剪贴板粘贴（`Ctrl+V`）的单张图片字节流。
> - **架构隔离**：纯领域软指纹匹配位于 `src/yanyun_optimizer/domain/matching.py`（纯 stdlib，零外部依赖）；OCR 适配器位于 `src/yanyun_optimizer/adapters/ocr/`；本地 FastAPI 服务位于 `src/yanyun_optimizer/web/`（默认仅绑定 `127.0.0.1`）。

---

## 1. 被动截图导入与 OCR 草稿契约（`AC-004` ~ `AC-008`、`AC-045`）

### 1.1 可插拔本地 OCR 提供者（`OcrProvider`）
1. **`RapidOcrProvider`**：优先在 Python 3.12 + `rapidocr-onnxruntime` 安装时启用（纯 CPU 离线 ONNX 推理）；未安装时诚实返回 `available=False` 与原因（如 Python 3.15 缺少 `onnxruntime` Wheel）。
2. **`WindowsOcrProvider`**：在 Windows 10/11 本地检测到离线 `zh-Hans-CN` 语言包时，仅对用户提交的临时图片文件调用系统内置 `Windows.Media.Ocr.OcrEngine`（零网络、零外部模型下载、零屏幕捕获）。
3. **`DisabledOcrProvider`**：通过配置 `YANYUN_OCR_MODE=disabled` 或无可用本地 OCR 引擎时激活；返回 `ocr_available=False` 与空可编辑手录草稿模板，绝不阻断或报错中断纯手动录入闭环（`AC-008`）。

### 1.2 文本解析、斜拍配对与 `[转]` 保守边界
- **斜拍 DP 行配对**：对带坐标文本框按倾斜容忍带与水平左右关系做动态规划/确定性配对，将词条标签与右侧数值配对；无法可靠配对的行进入 `unparsed_lines` 与 `warnings`，严禁编造数值。
- **保守编辑距离纠错**：仅在原创中文字段词典内执行受限编辑距离匹配（短词最大距离 1，长词最大距离 2，存在并列歧义立即放弃自动替换并输出告警）。
- **`[转]` 标记硬边界（`AC-045`）**：
  - 检测到某调律槽位含 `[转]` / `【转】` / `(转)` 标记时，草稿仅填写可确认事实：`transmute_status = "TRANSMUTED"`、`transmuted_slot_index = <槽位>`；
  - **强制独立保持**：`transmute_history_completeness = "PARTIAL_OR_UNKNOWN"`、`cooldown_evidence = "UNKNOWN"`，并输出显式提示——单张截图无法证明历史转出池完整或 3 天冷却已结束；
  - 未检测到 `[转]` 时，草稿保持 `transmute_status = "UNKNOWN"`，绝不自动勾选 `CONFIRMED_NEVER_TRANSMUTED`。
- **草稿不落库**：`POST /api/v1/ocr/parse-equipment` 绝对只读，任何解析结果均须由用户在界面核对纠错并显式确认后才写入 SQLite。

### 1.3 软指纹三选一身份消歧与修正留痕（`AC-004` ~ `AC-007`）
- `match_equipment_candidates(draft, existing_equipments)` 位于 `domain/matching.py`，仅对 `lifecycle_status == IN_INVENTORY` 的已有装备计算确定性软指纹匹配：
  - `EXACT_DUPLICATE`：同部位、同品质、同套装/等阶且当前词条集合完全一致；
  - `EVOLVED_SAME_ITEM`：同部位、同品质、同初始套装且已有初始/前序调律词条是草稿词条的子集（典型场景：同一胚子新调律第 3/4 槽后再贴图，`AC-006`）；
  - `SIMILAR_CANDIDATE`：同部位与部分词条高度重合。
- 确认入库接口 `POST /api/v1/characters/{character_id}/equipments/confirm-import` 必须显式传入 `resolution_action`：
  1. `CREATE_NEW`：分配全新 UUIDv7 独立装备实体，允许与已有装备词条完全相同并共存（`AC-005`）；
  2. `UPDATE_EXISTING`：保留 `target_equipment_id`，按新词条/调律状态更新并写入新的 `equipment_revision` 历史记录（`AC-006`），自动递增 `state_version` 并使旧计划 `STALE`；
  3. `IGNORE_DUPLICATE`：不修改装备与 `state_version`，仅记入导入审计事件（`AC-004`）。
- 无论新建或更新，均在同一 SQLite 事务中写入 `EQUIPMENT_IMPORT_CONFIRMED` 审计记录，保存 `raw_ocr_draft`、最终确认字段及字段级 `correction_diff`（`AC-007`）。

---

## 2. 本地 FastAPI 接口契约（仅监听 `127.0.0.1`）

| 方法与路径 | 用途 | 关键契约与错误码 |
| :--- | :--- | :--- |
| `GET /api/v1/health` | 健康检查与 OCR/证据状态 | 返回 `host_policy="127.0.0.1_local_only"`、`ocr` 状态、`real_sample_status="PENDING_REAL_DATA_CAPTURE"` |
| `GET /api/v1/rules/catalog` | 规则目录（12 流派/武学/部位/待采清单） | 读取 `rules/cn/2.9.5B/`，零未验证数值 |
| `GET/POST /api/v1/characters` | 查询/新建本地真实档案 | 真实档案始终标记 `is_synthetic_demo=false` |
| `POST /api/v1/demos/{example}/load` | 加载横刀/会意合成演示档案 | 幂等加载不覆写已有改动；可选 `reset=true` 仅允许重置演示样例 |
| `GET /api/v1/characters/{id}` | 角色完整工作区快照 | 含装备（附 8 条素材资格与引用配装）、配装、底子、库存、活跃与历史轮次、报价、计划（含 `effective_status`）与导入记录 |
| `PUT /api/v1/characters/{id}/base-snapshot` | 录入/更新基准面板 | 支持 `DERIVED_BASE` / `PARTIAL_BASELINE` / `DELTA_ONLY` |
| `POST /api/v1/ocr/parse-equipment` | 被动图片上传/粘贴 OCR 解析 | 只读返回待确认草稿 + 候选消歧匹配；OCR 不可用时返回可编辑手录草稿 |
| `POST /api/v1/characters/{id}/equipments/match-candidates` | 软指纹相似装备检索 | 返回排序后的候选列表与匹配原因 |
| `POST /api/v1/characters/{id}/equipments/confirm-import` | 确认草稿入库（三选一） | 原子新建/更新/忽略 + 留存原始 OCR 与修正 diff |
| `POST/PATCH /api/v1/characters/{id}/equipments` | 手动新建/编辑装备 | 遵循修订自动轮换与禁止绕过受保护消耗红线 |
| `POST/PUT /api/v1/characters/{id}/loadouts` & `PUT /active-loadout` | 多配装与槽位级已解锁套装 | 校验 `selected_set_id ∈ unlocked_set_ids` 与单套防复用 |
| `PUT /api/v1/characters/{id}/resources` | 维护材料库存与最低保留量 | 支持 `115`/`110`/`ALL` 等阶库存桶 |
| `POST/PATCH /api/v1/characters/{id}/sessions` | 培养轮次管理（开启/调额/结束） | 支持材料与 `fodder_equipment` 按具体等阶或 `ALL` 授权 |
| `POST/GET /api/v1/characters/{id}/cost-quotes` | 录入玩家单步报价 | 强制绑定 `equipment_id` 与当前 `applicable_equipment_revision_id` |
| `POST /api/v1/characters/{id}/plan` | 生成单步确定性规划 | 普通请求默认 `allow_synthetic_demo=false` 严格执行实机证据门禁；返回 `cost_allocations`（库存来源/匹配额度/候选素材）与 `free_swap_changes` |
| `POST /api/v1/characters/{id}/feedback` | 原子幂等反馈记账 | 完整执行 `ALL` 库存+115 预算拆分、素材实际等阶扣账、延迟归属、受保护二次确认与幂等重放；冲突返回结构化 409 JSON |
| `GET /api/v1/backup/export` & `POST /api/v1/backup/restore` | 一致读快照导出与强确认恢复 | 缺 `acknowledge_local_only=true` 返回 400；成功返回本地限定免责提示（`AC-010`） |

---

## 3. Sprint 1.4 自动化测试设计映射

1. **单元测试与 OCR/软指纹回归**（`tests/test_ocr_and_matching.py`）：
   - `AC-004` / `AC-005` / `AC-006`：完全重复、同胚子新调律第 3 槽演进、不同件同词条共存、三选一确认与修订历史；
   - `AC-007`：人工修正错识词条与数值后入库取修正值，审计 `import_record` 完整保留原始 OCR 与 `correction_diff`；
   - `AC-008`：`DisabledOcrProvider` 返回 `ocr_available=False` 与完整手录草稿，零异常阻断；
   - `AC-045`：含 `[转]` 截图仅设置 `transmute_status=TRANSMUTED` 与槽位，保持 `transmute_history_completeness=PARTIAL_OR_UNKNOWN`、`cooldown_evidence=UNKNOWN`；
   - 斜拍文本框 DP 配对与保守 Levenshtein 纠错回归（含歧义标签拒猜保护）。
2. **FastAPI 集成与预算回归**（`tests/test_web_api_sprint14.py`）：
   - 完整 API 契约验证：健康检查与 `127.0.0.1` 绑定校验、贴图上传 → 消歧 → 确认、无 OCR 手录、保护资产 409 二次确认、延迟反馈 409 归属选择、幂等重放 `replayed=true`；
   - 两条预算回归通过 HTTP API 完整复验：① `lvzhun_stone@ALL` 库存 10 + `lvzhun_stone@115` 预算 2（实扣 `ALL -> 8`、`115 -> 0`、次件停推、重试不重复扣减）；② 115 阶目标仅有 110 阶素材时按实际素材等阶授权与扣账；
   - `AC-010`：`GET /api/v1/backup/export` + `POST /api/v1/backup/restore`（缺确认拒绝，确认后完整还原并返本地限定提示）；
   - 真实档案普通 `POST /plan` 严格暂停真实材料消耗建议（`PENDING_REAL_DATA_CAPTURE`）。
3. **Playwright 真实浏览器 E2E**（`frontend/e2e/sprint14.spec.ts`，覆盖 `AC-042` & `AC-044`）：
   - 横刀合成闭环（加载 → `plan` P1 展示具体装备/槽位/成本/库存来源/匹配额度 → `feedback` → P1 变 `STALE` + 重算 P2 展示具体免费换装清单）；
   - 会意合成闭环（加载 → P1 展示条件止损边界 → `feedback` 预算归零 → P2 免费换装/停推）；
   - 贴图上传/粘贴 → OCR 草稿纠错 → 软指纹消歧三选一（含 `[转]` 保守提示）；
   - OCR 不可用模式下完整手录闭环（`AC-008`）；
   - 本地备份导出与恢复确认弹窗（`AC-010`）；
   - 拦截全部外部网络请求验证 100% 纯离线运行（`AC-042`）与真实档案 `PENDING_REAL_DATA_CAPTURE` 证据门禁展示。
