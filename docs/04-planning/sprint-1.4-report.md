# Phase 1 / Sprint 1.4 阶段交付报告

> - **复审基线**：`139b94e`（Phase 1 / Sprint 1.3 已通过外部复审） → **Phase 1 / Sprint 1.4 本地工作区（未提交，供 Codex 复审）**
> - **本次授权范围**：仅限 **Phase 1 / Sprint 1.4**（被动装备截图上传/粘贴与本地 OCR 草稿确认、软指纹三选一消歧与人工修正留痕、`[转]` 保守解析、OCR 不可用时的完整手录降级、仅监听 `127.0.0.1` 的本地 FastAPI 接口与单进程离线静态托管、React 桌面/副屏业务工作台、Windows 一键启动脚本 `start.bat` 及 Playwright 端到端闭环验收）。**提交、推送与公开仓库发布等待用户明确指令。**
> - **真实样本状态声明**：国服 115 阶横刀（`裂石·钧`）与会意（`鸣金·影/虹`）真实游戏样本仍诚实标记为 **`PENDING_REAL_DATA_CAPTURE`**；生产规则包 `rules/cn/2.9.5B/*.json` 零改动；界面顶部与规划卡片明确区分合成演示（`SYNTHETIC DEMO`）与本地真实档案的证据状态，**真实档案的材料消耗建议继续严格沿用实机验收门禁（`BLOCKED_PENDING_REAL_DATA_CAPTURE`）**。

---

## 1. 交付能力与 SDD 契约对照

详见架构契约文档 [ocr-and-web-contracts.md](../03-architecture/ocr-and-web-contracts.md)。

### 1.1 被动截图导入、本地 OCR 与软指纹三选一消歧（`AC-004` ~ `AC-008`、`AC-045`）
- **零游戏自动化边界**：OCR 适配器（`src/yanyun_optimizer/adapters/ocr/`）仅接收用户主动上传或 `Ctrl+V` 剪贴板粘贴的单张图片字节流，零自动截屏、零窗口读取、零内存读写、零键鼠模拟。
- **可插拔本地离线 OCR**：
  - [providers.py](../../src/yanyun_optimizer/adapters/ocr/providers.py)：按优先级支持 `RapidOcrProvider`（Python 3.12 + `rapidocr-onnxruntime`）、`WindowsOcrProvider`（Windows 10/11 系统内置离线 `zh-Hans-CN` `Windows.Media.Ocr.OcrEngine`，已在当前 Windows + Python 3.15 环境实测离线识别中文词条与 `[转]`）与 `DisabledOcrProvider`（`--ocr-mode disabled` 或无可用引擎时返回 `ocr_available=false` 并保留完整手录流程，`AC-008`）。
  - [parser.py](../../src/yanyun_optimizer/adapters/ocr/parser.py)：独立实现斜拍文本框 DP 配对（`pair_oblique_text_boxes`）、Windows CJK 空格与全角标点归一（`normalize_ocr_line`）及原创中文词库保守编辑距离纠错（`fuzzy_match_stat_label`，并列歧义立即拒猜落入 `unparsed_lines`）；严格执行 **`[转]` 保守规则（`AC-045`）**——仅标记 `transmute_status=TRANSMUTED` 与转律槽位，强制保持 `transmute_history_completeness=PARTIAL_OR_UNKNOWN` 与 `cooldown_evidence=UNKNOWN`；未见 `[转]` 时保持 `transmute_status=UNKNOWN`。
- **纯领域软指纹消歧与修正留痕**：
  - [matching.py](../../src/yanyun_optimizer/domain/matching.py)（纯 stdlib 零外部依赖）：`match_equipment_candidates()` 识别 `EXACT_DUPLICATE`、`EVOLVED_SAME_ITEM` 与 `SIMILAR_CANDIDATE`；`compute_import_correction_diff()` 计算原始 OCR 草稿与用户修正结果的字段级 diff。
  - [repository.py](../../src/yanyun_optimizer/adapters/sqlite/repository.py)：`confirm_equipment_import()` 在单一 `BEGIN IMMEDIATE` 事务内执行 `CREATE_NEW`（独立 UUIDv7 共存，`AC-005`）、`UPDATE_EXISTING`（保留原 ID 并追加 `equipment_revision` 历史，`AC-006`）或 `IGNORE_DUPLICATE`（零状态改写，`AC-004`），并将原始 OCR 草稿与 `correction_diff` 写入不可变审计事件（`AC-007`），不破坏现有 SQLite v1/v2 迁移与备份结构。

### 1.2 仅监听 `127.0.0.1` 的本地 FastAPI 与离线 React 工作台（`AC-010`、`AC-042`、`AC-044`）
- **后端服务**：[app.py](../../src/yanyun_optimizer/web/app.py)、[schemas.py](../../src/yanyun_optimizer/web/schemas.py)、[__main__.py](../../src/yanyun_optimizer/web/__main__.py)
  - 默认严格绑定 `127.0.0.1`，拒绝非环回地址（除非显式 `--allow-lan`），启动单进程同时托管 `/api/v1/*` 与打包后的离线前端静态资源 `frontend/dist`。
  - 直接复用 `domain/`、`rules/`、`calculator/`、`optimizer/`、`planner/`、`adapters/sqlite/` 全部既有契约，**纯核心 4 包继续通过 AST 零框架/零 SQLite/零 FastAPI/零 OCR 依赖隔离测试（`AC-041`）**。
  - 完整保留 Sprint 1.3 两条预算核心回归（通过 HTTP API 与 Playwright UI 双重验证）：
    1. `lvzhun_stone@ALL` 库存 `10` + `lvzhun_stone@115` 预算 `2`：建议卡显式输出库存来源 `lvzhun_stone@ALL` 与匹配额度 `lvzhun_stone@115`；反馈后 `ALL` 库存实扣至 `8`、`115` 预算归 `0`，同键重试 `replayed=true` 零重复扣减，次件 115 阶候选停推；
    2. `fodder_equipment` 按实际素材装备等阶（如 110 阶素材用于 115 阶目标）独立校验跨阶规则、本轮授权与实扣。
- **React 桌面/副屏工作台**：[App.tsx](../../frontend/src/App.tsx)、[PlannerWorkbench.tsx](../../frontend/src/components/PlannerWorkbench.tsx)、[ImportWorkbench.tsx](../../frontend/src/components/ImportWorkbench.tsx)、[InventoryLoadoutPanel.tsx](../../frontend/src/components/InventoryLoadoutPanel.tsx)、[ResourceSessionQuotePanel.tsx](../../frontend/src/components/ResourceSessionQuotePanel.tsx)、[BackupPanel.tsx](../../frontend/src/components/BackupPanel.tsx)
  - 零外部字体/CDN 请求，100% 纯本地离线运行；
  - 首页直达「粘贴/上传装备截图（全局 `Ctrl+V`）」与「纯手动录入装备」入口；
  - 顶部常驻证据状态条明确区分合成演示（`SYNTHETIC DEMO`）与真实档案（`PENDING_REAL_DATA_CAPTURE`）；
  - 决策建议卡展示目标装备、槽位、报价、实际库存来源、匹配预算额度、候选素材、条件分支、止损判定与只读免费换装明细；
  - 反馈表单支持实际消耗素材选择、延迟反馈所属轮次选择（含 `409 SESSION_ATTRIBUTION_REQUIRED` 弹窗）、受保护资产红色强二次确认弹窗（`409 PROTECTED_ASSET_CONFIRMATION_REQUIRED`）、稳定幂等键防重放（绑定原 `plan_id` 防重算后误冲突）与旧计划 `STALE` 展示；
  - 本地备份恢复界面强制勾选 `acknowledge_local_only` 并展示「仅还原本地软件记录，无法撤销游戏内操作」警示（`AC-010`）。

---

## 2. Windows 本地启动方式

1. **首次初始化（仅安装到项目本地 `.venv` 与 `frontend/node_modules`）**：
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
   # 若使用 Python 3.12，可额外安装 RapidOCR ONNX 本地引擎：
   # .\.venv\Scripts\python.exe -m pip install -e ".[ocr]"
   npm.cmd --prefix frontend install
   npm.cmd --prefix frontend run build
   ```
2. **一键启动本地网页工作台**（仓库根目录双击或运行 [start.bat](../../start.bat)）：
   ```powershell
   .\start.bat
   ```
   - 默认监听 `http://127.0.0.1:8765` 并自动打开本机浏览器；
   - 默认数据库存放在 `%LOCALAPPDATA%\YanyunOptimizer\yanyun.db`（与代码仓库隔离，严禁将 `.db` 放进 Git 仓库）；
   - 如需切换 OCR 模式（如关闭 OCR 仅手录），可直接运行：
     ```powershell
     .\.venv\Scripts\python.exe -m yanyun_optimizer.web --host 127.0.0.1 --port 8765 --db "$env:LOCALAPPDATA\YanyunOptimizer\yanyun.db" --ocr-mode disabled --open-browser
     ```

---

## 3. Sprint 1.4 验收标准覆盖矩阵

| AC 编号 | 本轮验证状态 | 对应自动化测试与实测证据 | 说明 |
| :--- | :---: | :--- | :--- |
| **`AC-004`** | ✅ 已通过 | `test_soft_fingerprint_matching_and_confirm_import_ac004_ac005_ac006_ac007` + Playwright Test 2 | 重复/相似截图触发三选一消歧，`IGNORE_DUPLICATE` 零状态改写并记录审计。 |
| **`AC-005`** | ✅ 已通过 | 同上 + Playwright Test 2 | 同词条不同物理装备选 `CREATE_NEW` 分别分配独立 UUIDv7 共存。 |
| **`AC-006`** | ✅ 已通过 | 同上 | 同胚子新增第 3 槽识别为 `EVOLVED_SAME_ITEM`，选 `UPDATE_EXISTING` 保留原 ID 并写入新 `equipment_revision`。 |
| **`AC-007`** | ✅ 已通过 | 同上 + Playwright Test 2 | 人工修正后入库取修正值，`EQUIPMENT_IMPORT_CONFIRMED` 保留原始 OCR 草稿与字段级 `correction_diff`。 |
| **`AC-008`** | ✅ 已通过 | `test_disabled_ocr_provider_degrades_gracefully_for_manual_entry_ac008` + `test_api_health_catalog_and_real_archive_evidence_gate` + Playwright Test 3 | OCR 不可用/禁用时零报错降级为完整手录确认与分析闭环。 |
| **`AC-010`（UI/API）** | ✅ 已通过 | `test_api_ocr_upload_disambiguation_backup_and_demo_loops` + Playwright Test 2 | 缺 `acknowledge_local_only` 返回 400 `ACKNOWLEDGE_LOCAL_ONLY_REQUIRED`；勾选确认后完整恢复并展示「无法撤销游戏内」提示。 |
| **`AC-042`** | ✅ 已通过 | 全量 `pytest` + Playwright Test 1（`page.route` 拦截并断言非 `127.0.0.1` 请求列表严格为空） | 无 AI Key、零外部网络请求、完全离线运行。 |
| **`AC-044`** | ✅ 已通过 | `npm.cmd --prefix frontend run test:e2e`（4 项真实 Chrome E2E 全部通过） | 跑通横刀/会意合成闭环、实图离线中文 OCR 含 `[转]` 消歧、无 OCR 手录+真实门禁、备份恢复确认与 `ALL` 库存+115 预算拆分 UI 回归。 |
| **`AC-045`（OCR 侧）** | ✅ 已通过 | `test_oblique_dp_pairing_conservative_fuzzy_and_transmute_marker_ac045` + Windows 实图 OCR 实测 + Playwright Test 2 | 识别到 `[转]` 仅设 `TRANSMUTED` 与槽位，独立保持 `PARTIAL_OR_UNKNOWN` 与 `UNKNOWN`。 |

---

## 4. 全量校验命令与实际测试结果

| 检查项 | 复现命令 | 实测结果 |
| :--- | :--- | :--- |
| **规则校验 CLI** | `.\.venv\Scripts\python.exe -m yanyun_optimizer.rules --rules-dir rules --include-synthetic tests/fixtures/synthetic` | ✅ 通过（`OK: validated 6 file(s) with 0 errors.`，生产规则零改动） |
| **全量单元测试与 API 集成测试（pytest）** | `.\.venv\Scripts\pytest.exe` | ✅ 通过（`90 passed`：Sprint 1.1 21 项 + Sprint 1.2 26 项 + Sprint 1.3 35 项 + Sprint 1.4 OCR/软指纹 4 项 + FastAPI 集成/预算回归/非环回拒绑 4 项，含 AST 核心零外部依赖门禁） |
| **代码检查（Ruff）** | `.\.venv\Scripts\ruff.exe check src tests` | ✅ 通过（`All checks passed!`） |
| **类型检查（mypy strict）** | `.\.venv\Scripts\mypy.exe src tests` | ✅ 通过（`Success: no issues found in 56 source files`） |
| **前端类型检查与离线构建** | `npm.cmd --prefix frontend run build` | ✅ 通过（`tsc --noEmit` 0 错误，`vite build` 430ms 产出 `frontend/dist`） |
| **Playwright 真实浏览器 E2E** | `npm.cmd --prefix frontend run test:e2e` | ✅ 通过（`4 passed (5.9s)`，实跑本机 Chrome + 127.0.0.1 FastAPI + 真实 Windows 离线中文 OCR + 零外网请求校验） |
| **Windows `start.bat` 冒烟验证** | `cmd /c "set YANYUN_NO_BROWSER=1 && start.bat --help"` | ✅ 退出码 `0`，正确解析本机 `.venv` 与参数入口 |
| **Git 格式与文档链接校验** | `git diff --check 139b94e` + 相对链接巡检 | ✅ 退出码 `0`，无空白/格式错误，零断链，仓库无 `.db`/`.sqlite` 文件 |

---

## 5. 环境限制记录（诚实披露）

1. **Python 3.15 与 `rapidocr-onnxruntime` 兼容边界**：当前研发机仅安装了全局 `Python 3.15.0`，经 `pip install --dry-run rapidocr-onnxruntime` 实测确认，上游 `onnxruntime` 尚未发布 `cp315` 官方 Wheel。本项目已在 `pyproject.toml` 将 `rapidocr-onnxruntime` 声明为可选依赖（`python_version < '3.14'`），并在 `adapters/ocr/providers.py` 中提供多提供者自动链路：Python 3.12 环境优先使用 `RapidOcrProvider`，当前 Windows + Python 3.15 环境自动无缝使用系统内置离线 `WindowsOcrProvider`（`zh-Hans-CN`），若用户所在机器无任一 OCR 语言包或手动禁用，则平滑降级为完整手录流程（`AC-008`）。
2. **Playwright 本地浏览器复用**：E2E 配置默认通过 `channel: "chrome"` 复用 Windows 本机已安装的 Chrome 浏览器，无需额外联网下载 200MB Chromium；如目标机仅装有 Microsoft Edge，可将 `playwright.config.ts` 中 `channel` 切为 `"msedge"` 或执行 `npx playwright install chromium`。
3. **PowerShell 执行策略与本机环回沙箱说明**：Windows 默认 PowerShell `ExecutionPolicy` 禁用 `npm.ps1`，命令行统一使用 `npm.cmd`；受限 AppContainer 沙箱中 `asyncio.ProactorEventLoop._make_self_pipe()` 无法建立环回 `socketpair`，FastAPI `TestClient`、本地服务器与 Playwright 须在允许本机 `127.0.0.1` 环回端口的普通 Windows 会话下运行。

---

## 6. 横刀（`裂石·钧`）真实样本采集缺项清单（`PENDING_REAL_DATA_CAPTURE`）

在补齐以下国服 2.9.5B / 115 阶脱敏实机采样并通过真实验收前，普通真实档案严禁解除 `BLOCKED_PENDING_REAL_DATA_CAPTURE` 门禁（完整采样规程见 [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) 第 4 节与 [mvp-spec-and-acceptance.md](./mvp-spec-and-acceptance.md) 第 4.1 节）：

| 缺项编号 | 对应规则 / 验收项 | 缺失内容与采集方式 |
| :--- | :--- | :--- |
| **缺项 1** | `RULE-010` / `RULE-011` | **国服 115 阶三率换算抗性系数 `R`**：从游戏内「角色详情」读取 2 组不同白值精准/会心/会意与官方展示的最终生效概率，反算并复验 `R`。 |
| **缺项 2** | `RULE-006` / `RULE-007` | **115 阶词条满值表与承音 `×0.94` 上限实测**：核实大小外、属攻、五维、三率、全武增、首领增、全奇术增、定音技能增伤的 115 阶原生上限与承音装系数。 |
| **缺项 3** | `RULE-014` | **115 阶调律/承音/重置/转律阶梯材料表**：记录 115 阶金/紫装各槽律准石、传律石、转律石与通宝消耗及重置返还数值。 |
| **缺项 4** | `RULE-016` | **115 阶五维（劲/敏/势/体/御）精确换算系数**：无临时 Buff 下穿脱单五维装备各采 2 组面板差值，线性反求并确认武学天赋阈值。 |
| **缺项 5** | `RULE-018` / `RULE-009b/c` | **断岳/时雨等 115 阶套装精确 2/4 件套数值与转律空池重置/承音后修正细则**：实机核对套装游戏内文本、木桩实测及转律结果预览边界。 |
| **缺项 6** | `AC-037`（真实闭环） | **脱敏横刀（`裂石·钧`）完整单步实机样本**：1 组脱敏角色详情面板 + 当前 10 槽配装 + 至少 2 件待调候选装备（含游戏内真实单步成本报价）+ 1 次实机调律前后截图/实际新出词条与消耗记录。 |
