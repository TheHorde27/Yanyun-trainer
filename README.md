# Yanyun Optimizer（燕云装备资源优化平台）

> 面向《燕云十六声》玩家的 Local-first 开源全流派装备资产管理与资源约束优化平台。

**当前状态**：`Phase 0 v3（dc7e2c3）有条件通过` → `Sprint 1.1（91fa05d）复审通过` → `Sprint 1.2（3505d84）复审通过` → `Sprint 1.3（139b94e）复审通过` → **`Phase 1 / Sprint 1.4 实施完成（待外部复审）`** — 已完成被动装备截图粘贴/上传与本地 OCR 草稿确认（含无 OCR 完整手录降级、`[转]` 保守解析与软指纹三选一消歧）、仅监听 `127.0.0.1` 的本地 FastAPI 接口、React 桌面/副屏业务工作台、Windows 一键启动脚本 `start.bat` 及 Playwright 关键闭环 E2E；**真实国服 115 阶样本状态保持 `PENDING_REAL_DATA_CAPTURE`，真实游戏材料消耗建议继续严格沿用实机验收门禁。**

## 项目目标

帮助《燕云十六声》玩家根据手动录入或截图确认的装备、当前实际配装、已毕业和保留资产、材料库存与本轮预算，决定 **「先调哪件、花多少、什么情况下继续、什么时候停」**。玩家在游戏内自行操作并录入实际结果后，由本地确定性引擎基于完整最新状态重新规划，在有限资源约束下最大化实际角色强度提升，降低属性溢出、重复投入、无效培养与不可逆资源损失。

## 产品定位与红线

本项目是独立、完整、纯本地运行的决策支持软件，**它不是**：
- ❌ 游戏外挂、自动调律、自动分解、自动扫包或模拟键鼠/触控输入工具；
- ❌ 游戏进程内存读写器、注入工具、协议抓包器或客户端解包工具；
- ❌ 孤立的单件固定词条评分器或单纯的 OCR 截图工具；
- ❌ 必须依赖大模型 API Key 的 AI Agent（AI 仅为后续可选只读增强层）。

## 快速本地运行与校验（Sprint 1.1 ~ 1.4）

> 目标推荐运行时为 **Python 3.12**（用于启用 `rapidocr-onnxruntime` ONNX 本地 OCR）+ **Node.js 20+**。在当前 Windows + **Python 3.15** 环境下，FastAPI、Pillow、SQLite 与 Windows 内置离线中文 OCR（`Windows.Media.Ocr` `zh-Hans-CN`）可直接本地离线运行；OCR 不可用时亦可全程无损切换至纯手录模式。Windows PowerShell 默认脚本策略受限时请使用 `npm.cmd`。

### 1. 安装项目本地依赖（仅安装至 `.venv` 与 `frontend/node_modules`）
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
# 若本机使用 Python 3.12，可额外启用 RapidOCR ONNX 本地引擎：
# .\.venv\Scripts\python.exe -m pip install -e ".[ocr]"
npm.cmd --prefix frontend install
npm.cmd --prefix frontend run build
```

### 2. Windows 一键启动本地网页工作台（默认仅监听 `127.0.0.1:8765`）
```powershell
# 方式 A：双击或在命令行运行仓库根目录一键启动脚本（数据默认存放在 %LOCALAPPDATA%\YanyunOptimizer\yanyun.db）
.\start.bat

# 方式 B：手动指定端口、数据库路径与 OCR 模式启动（auto / rapidocr / windows / disabled）
.\.venv\Scripts\python.exe -m yanyun_optimizer.web --host 127.0.0.1 --port 8765 --db "$env:LOCALAPPDATA\YanyunOptimizer\yanyun.db" --open-browser
```

> 说明：服务默认拒绝监听非 `127.0.0.1` 地址（严防局域网意外暴露）；网页支持直接按 `Ctrl+V` 粘贴或上传装备详情图、人工纠错并三选一消歧入库、查看横刀/会意合成闭环或真实档案门禁状态、回填游戏内实际结果与受保护资产强确认、以及本地 JSON 备份恢复。

### 3. 规则 Schema 校验、后端测试、静态检查、前端构建与 Playwright E2E
```powershell
.\.venv\Scripts\python.exe -m yanyun_optimizer.rules --rules-dir rules --include-synthetic tests/fixtures/synthetic
.\.venv\Scripts\pytest.exe
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\mypy.exe src tests
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run test:e2e
```

### 4. 本地手录 CLI 首次试用与横刀/会意合成闭环演示（Sprint 1.3 兼容保留）

> 说明：以下两条示例文件位于 `examples/synthetic/`，均显式标注 `synthetic: true` 与 `real_sample_status: PENDING_REAL_DATA_CAPTURE`（仅用于验证同一套确定性规划/反馈/重算契约，**不代表已采集完成的真实国服 115 阶数值样本**）。本地试用数据库请存放在仓库外临时目录（如 `$env:TEMP`），严禁将 `.db` 提交至 Git。

**一键运行横刀（`裂石·钧`）与会意（`鸣金·影`）端到端单步规划 → 反馈 → 重算闭环**：
```powershell
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli demo-loop --example hengdao --db "$env:TEMP\yanyun_hengdao_demo.db"
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli demo-loop --example huiyi --db "$env:TEMP\yanyun_huiyi_demo.db"
```

**分步手动试用（原子初始化档案 → 显式合成演示生成第 1 步计划 → 原子幂等录入反馈 → 为新修订补充单步报价 → 普通 `plan` 获取只读免费换装清单 → 查看状态）**：
> 说明：普通 `plan`（不加 `--synthetic-demo`）严格依据生产规则包来源/范围与实机验收状态门禁真实材料消耗建议（当前国服 115 阶为 `PENDING_REAL_DATA_CAPTURE`，自动暂停真实付费消耗并保留只读免费换装清单与 `HOLD`）；仅在显式携带 `--synthetic-demo` 且加载 `synthetic: true` 合成夹具时才允许演示合成付费步骤。
```powershell
$db = "$env:TEMP\yanyun_manual_trial.db"
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli init --input examples/synthetic/hengdao_manual_entry.json --db $db
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli plan --db $db --character-id demo-char-hengdao-001 --params examples/synthetic/hengdao_manual_entry.json --synthetic-demo
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli feedback --db $db --character-id demo-char-hengdao-001 --idempotency-key MANUAL_STEP_1 --action-type TUNE_NEXT_SLOT --equipment-id eq-hd-cand-head --add-affix precision_rate:12:percent:3 --tuned-count 3 --spend lvzhun_stone:115:2 --session-id sess-hd-round-1
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli add-quote --db $db --character-id demo-char-hengdao-001 --equipment-id eq-hd-cand-head --operation TUNE_NEXT_SLOT --slot-index 4 --cost lvzhun_stone:2
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli plan --db $db --character-id demo-char-hengdao-001 --params examples/synthetic/hengdao_manual_entry.json
.\.venv\Scripts\python.exe -m yanyun_optimizer.cli status --db $db --character-id demo-char-hengdao-001
```

## 文档导航

| 模块 | 文档 | 核心内容 |
| :--- | :--- | :--- |
| 研发规范 | [AGENTS.md](./AGENTS.md) | 安全红线、SDD 流程、架构隔离与开源合规守则 |
| **Sprint 1.4 报告** | [docs/04-planning/sprint-1.4-report.md](./docs/04-planning/sprint-1.4-report.md) | **Sprint 1.4 阶段交付报告：被动截图 OCR、本地 127.0.0.1 FastAPI、React 工作台、`start.bat`、Playwright E2E 与横刀真实样本缺项** |
| Sprint 1.3 报告（已通过） | [docs/04-planning/sprint-1.3-report.md](./docs/04-planning/sprint-1.3-report.md) | Sprint 1.3 阶段交付与预算归属修复报告（基线 `139b94e` 已通过外部复审） |
| OCR 与 Web 契约 | [docs/03-architecture/ocr-and-web-contracts.md](./docs/03-architecture/ocr-and-web-contracts.md) | 被动截图 OCR、斜拍配对、`[转]` 保守边界、软指纹三选一消歧与 FastAPI REST 契约 |
| Sprint 1.2 报告（已通过） | [docs/04-planning/sprint-1.2-report.md](./docs/04-planning/sprint-1.2-report.md) | Sprint 1.2 阶段交付与双形态 v1 兼容报告（基线 `3505d84` 已通过外部复审） |
| Sprint 1.1 报告（已通过） | [docs/04-planning/sprint-1.1-report.md](./docs/04-planning/sprint-1.1-report.md) | Sprint 1.1 阶段交付与复审修复报告（基线 `91fa05d` 已通过外部复审） |
| v3 复审报告（历史） | [docs/04-planning/phase0-v3-review-report.md](./docs/04-planning/phase0-v3-review-report.md) | Phase 0 第三版复审报告（基线 `dc7e2c3` 已获有条件通过） |
| v2 复审报告（历史） | [docs/04-planning/phase0-v2-review-report.md](./docs/04-planning/phase0-v2-review-report.md) | Phase 0 第二版复审历史记录 |
| 产品需求 | [docs/01-product/prd.md](./docs/01-product/prd.md) | 产品目标、16 类场景、FR-001~FR-012、统一保护契约、持久化预算与数据门禁 |
| 信息架构 | [docs/01-product/ia-and-user-flows.md](./docs/01-product/ia-and-user-flows.md) | 桌面/副屏视图、渐进极速建账/真实闭环、转律/成本/预算会话与保护反馈交互 |
| 全流派调研 | [docs/02-research/martial-paths-matrix.md](./docs/02-research/martial-paths-matrix.md) | 国服 115 阶 12 大正式流派矩阵、外服锚点边界与横刀+会意双代表闭环定位 |
| 游戏机制 | [docs/02-research/game-mechanics-report.md](./docs/02-research/game-mechanics-report.md) | 4 篇官方公告核验的转律三操作、已解锁套装免费切换、传律石重置与伤害数学机制 |
| 证据登记 | [docs/02-research/rules-evidence-registry.md](./docs/02-research/rules-evidence-registry.md) | 可定位规则证据账本、缺失参数/成本/基准能力分级与最小玩家实测采样清单 |
| 开源审计 | [docs/02-research/oss-audit-and-reuse.md](./docs/02-research/oss-audit-and-reuse.md) | 拟复用模块固定 SHA/路径/数据源抽查表、功能复用矩阵与 MIT 合规审计 |
| 系统架构 | [docs/03-architecture/system-architecture.md](./docs/03-architecture/system-architecture.md) | Local-first 模块化单体、技术栈、规则扩展体系与 Windows 分发方案 |
| 领域与存储 | [docs/03-architecture/domain-model-and-persistence.md](./docs/03-architecture/domain-model-and-persistence.md) | 唯一装备实体、转律状态/历史完整性、8 条保护契约、单步成本报价与持久化本轮预算会话 |
| 计算与优化 | [docs/03-architecture/calculation-and-optimization.md](./docs/03-architecture/calculation-and-optimization.md) | 完整状态转移重算、动作最低输入门禁、全空间配装搜索与作用域受限的可证明硬止损 |
| MVP 规格 | [docs/04-planning/mvp-spec-and-acceptance.md](./docs/04-planning/mvp-spec-and-acceptance.md) | 横刀+会意真实单步验收模板、合成契约对照与 53 项自动化验收标准（`AC-001`~`AC-053`） |
| 实施路线 | [docs/04-planning/roadmap-and-tasks.md](./docs/04-planning/roadmap-and-tasks.md) | Phase 0 有条件通过记录、Sprint 1.1 授权边界与 `AC-001`~`AC-053` Sprint 映射 |
| 架构决策 | [docs/05-adr/adr-index.md](./docs/05-adr/adr-index.md) | 关键架构决策记录（ADR-001 ~ ADR-010） |

## 许可证与免责声明

- **许可证**：[MIT License](./LICENSE)（第三方依赖与调研隔离声明见 [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)；未经授权的上游配置、社区 `.xlsx`、游戏素材与闭源 WASM 严禁入库）。
- **免责声明**：本项目为非官方开源社区工具，与《燕云十六声》开发商及运营方无任何隶属关系。本地备份与状态恢复仅还原软件本地记录，无法撤销游戏内已发生的装备培养或材料消耗操作。
