# 系统架构设计

> **架构哲学**：Local-first 模块化单体（Modular Monolith）；核心计算与优化引擎零外部框架依赖；优先可验证正确性与普通玩家零门槛运行，拒绝微服务、复杂 Agent 框架与过度抽象。

---

## 1. 本地开发环境审计结果与工程影响

对当前研发主机实测检查结果如下（2026-11-28，未安装任何系统级软件）：

| 检查项 | 实测结果 | 工程影响与对策 |
| :--- | :--- | :--- |
| 当前工作目录 | `D:\Coding\Yanyun-Optimizer`（Git 仓库 `main` 分支，Phase 0 第一版基线 `5bd7003`，当前 v2 修订保留在本地工作区供外部复审；`remote.origin` 指向 `TheHorde27/Yanyun-Optimizer.git`，本阶段禁止推送） | 目录洁净，仅包含 SDD 规范文档，未引入业务代码或依赖 |
| Git | `2.54.0.windows.1`（含 Git LFS 配置） | 可直接满足本地版本控制 |
| Python | `Python 3.15.0`（`C:\Users\mvpya\AppData\Local\Programs\Python\Python315\python.exe`），`pip 26.2.1`，内置 `sqlite3 3.53.4`；`py` 启动器未找到其它版本 | ⚠️ **关键环境风险**：经源码审计确认，`rapidocr-onnxruntime`、`onnxruntime` 等 ONNX 生态对 Python 版本高度敏感（如 `lvjiang` 实锤要求 `>=3.11,<3.13`），**Python 3.15.0 极可能缺少 `onnxruntime`/`opencv` 预编译 Wheel**！Phase 1 开发前需安装 `uv`（支持无侵入托管 Python 3.12 运行时）或独立 Python 3.12 虚拟环境 |
| uv | 未安装（`CommandNotFound`） | 建议在进入 Phase 1 经用户批准后安装 `uv` 以统一管理 Python 3.12 + 锁文件 |
| Node.js | `v24.16.0`（`D:\Program Files\nodejs\node.exe`） | 满足最新 React/Vite/TypeScript/Vitest 开发需求 |
| 前端包管理 | `npm.cmd 11.13.0` 可用；`npm.ps1` 因 PowerShell 默认 ExecutionPolicy 全部 `Undefined`（受限）报错；`pnpm`/`yarn`/`bun` 未安装 | 前端工具链默认选用 **`npm`（兼容零额外安装，脚本调用 `npm.cmd` 或由用户放开脚本策略）**，降低贡献者门槛 |
| `sqlite3` CLI / `gh` CLI | 未安装 | Python 标准库已自带 `sqlite3 3.53.4`，不依赖外部 CLI |

---

## 2. 总体架构：Local-first 模块化单体

```mermaid
flowchart TB
    subgraph Client["前端交互层（React + TypeScript + Vite + Tailwind）"]
        UI["桌面 / 副屏 Web UI<br/>（总览 / 仓库 / 粘贴导入 / 流派配装 / 资源 / 优化规划 / 历史）"]
    end

    subgraph Edge["本地接口层（FastAPI · 仅监听 127.0.0.1）"]
        API["REST API + Schema 契约（Pydantic v2）"]
        STATIC["内置静态资源托管（生产模式单进程启动）"]
    end

    subgraph App["应用编排层（Application Services）"]
        SVC_STATE["角色与装备资产服务（事务 + 幂等反馈）"]
        SVC_IMPORT["截图导入与身份消歧编排服务"]
        SVC_PLAN["规划与重算编排服务（state_version 失效控制）"]
        SVC_BACKUP["备份导出 / 恢复 / 迁移服务"]
    end

    subgraph Core["纯确定性领域核心（零 Web / SQLite / OCR / LLM 依赖）"]
        DOMAIN["领域模型（Character / Equipment / Loadout / Resource / Plan）"]
        RULES["版本化规则加载与 Schema 校验引擎"]
        CALC["全局属性聚合与防重算引擎 + 分级伤害/收益内核"]
        OPT["组合优化求解器 + 资源约束与随机培养决策器"]
    end

    subgraph Adapters["可插拔基础设施适配器"]
        DB["SQLite 仓储适配器（WAL + Alembic/轻量版本迁移 + 事件日志）"]
        OCR["本地 OCR 适配器（RapidOCR/ONNX + 斜拍 DP 配对 + 保守纠错）"]
        XLSX["社区轴导入适配器（Phase 2，用户本地导入，不入库原件）"]
        AI["可选 AI 解释/对话适配器（Phase 3，默认禁用，只读工具调用）"]
    end

    UI <-->|HTTP JSON / 仅本机环回| API
    API --> App
    App --> Core
    App --> Adapters
    Core -.->|仅依赖抽象 Protocol| Adapters
```

### 架构边界铁律
1. **领域核心（`Core`）完全纯函数化与框架无关**：可在无浏览器、无 FastAPI、无 SQLite、无 OCR 模型、无网络的纯 Python 单元测试环境下毫秒级运行全部属性计算、组合寻优与资源决策逻辑。
2. **业务规则不渗漏**：前端 UI 严禁复制任何伤害公式、三率上限或词条池判断；所有计算结果、合法选项与校验错误统一由核心引擎通过明确契约返回。
3. **单进程本地运行**：生产模式下由 FastAPI 直接托管打包好的前端静态文件并自动打开默认浏览器（仅绑定 `127.0.0.1`，杜绝局域网意外暴露，用户显式开启局域网模式才允许手机连入拍照上传）。

---

## 3. 技术栈选型与论证

| 层级 | 选定技术 | 选型理由 | 规避的风险 |
| :--- | :--- | :--- | :--- |
| **后端与核心引擎** | **Python 3.12**（`uv` 管理）+ **Pydantic v2** + **FastAPI** | ① 与本地 ONNX OCR 生态（`rapidocr-onnxruntime` / `opencv` / `pillow`）无缝同进程集成，免去跨语言进程通信复杂度；② Python 表达组合优化、数值计算与后续 `openpyxl` 社区轴读取极其高效；③ Pydantic v2 提供强类型领域校验与自动 OpenAPI 契约 | 锁定 **Python 3.12**（而非当前系统 3.15），确保所有原生 C/ONNX 依赖 100% 有官方 Windows 预编译 Wheel |
| **本地持久化** | **SQLite 3**（标准库 `sqlite3` + WAL 模式 + 显式 SQL 迁移脚本） | 零额外服务安装、单文件便于备份恢复、原生事务与外键约束、支持复杂历史流水与多配装外键引用 | 相比纯 JSON/`localStorage` 避免崩溃损毁、支持幂等键唯一约束与增量迁移 |
| **本地 OCR 适配器** | **RapidOCR (`rapidocr-onnxruntime`)** + 自研斜拍 DP 配对/HSV 筛选/保守纠错层 | 开源 Apache-2.0、纯 CPU 离线毫秒级识别中文游戏字体、精度远超浏览器 Tesseract.js；通过抽象 `OcrProvider` 接口隔离，OCR 不可用时可无损降级为纯手动录入 | 不接触游戏窗口、不依赖云端 OCR API |
| **前端界面** | **React 19 + TypeScript 5 + Vite + Tailwind CSS + TanStack Query** | 生态成熟、构建轻量、组件开发效率高；本地 `Node 24.16.0` + `npm` 开箱即用；相比 Next.js 免去 SSR 复杂度，打包为纯静态资源由本地后端单进程托管 | 规避 PyQt6 桌面开发维护成本高、样式僵化及多端扩展受限问题 |
| **测试体系** | **pytest**（核心引擎/穷举对比验证/API 契约）+ **Vitest**（前端交互状态）+ **Playwright**（关键端到端闭环） | 覆盖领域计算正确性、状态一致性与浏览器真实交互闭环 | 保障每次规则或引擎变更零回归 |
| **CI/CD** | **GitHub Actions**（规则 Schema 校验 + pytest + Ruff + Mypy + ESLint + Vitest + Build） | 自动化守住开源质量与社区规则 PR 门禁 | 防止错误规则或破坏性变更合入主干 |

---

## 4. 游戏规则与全流派插件化扩展体系

为彻底满足“新增流派/新赛季阶数不改核心引擎”的需求，采用 **三层规则加载体系**：

1. **只读内置规则层（`rules/cn/`）**：随版本发布，包含经独立溯源审核的阶数规则、部位池、12 流派基础规则与已验证计算参数，全部附带 JSON Schema 校验与证据登记 ID；**严禁将非商用或无授权上游配置/表格直接入库**。
2. **用户本地导入层（`user_data/imported_rules/`，Phase 2）**：允许用户自行导入社区维护的 `.xlsx` 竞速轴表或规则补丁包，经独立实现的沙箱化解析器提取为标准化的 `RotationModel` JSON（**绝不执行 VBA/宏**，仅纯数据与安全表达式求值）。导入后强制保留原始来源与 **`COMMUNITY_IMPORTED`** 验证状态，**仅当通过本项目独立实测与回归锚点验证后，才允许升级为已验证 DPS（Tier 1）**。
3. **角色覆盖层（SQLite）**：支持玩家自定义合法双武学混搭、自定义心法组合、面板校准系数覆盖（例如用于按采样清单实测校准 115 阶五维换算系数）。

**加载优先级**：`角色显式校准覆盖 > 用户本地导入流派轴 > 内置已验证规则`，并在每次计算结果 `CalculationProvenance` 中完整回传所用规则版本号、来源与验证等级。

---

## 5. 可选 AI 集成隔离边界（Phase 3，首期非强制）

- **默认状态**：完全关闭，核心代码零 `openai`/`anthropic`/`mcp` 必选依赖。
- **架构位置**：位于应用层之外的独立只读适配器（`adapters/ai/`）。
- **严格权限控制**：
  - 允许：通过只读 Tool Call 调用确定性计算引擎（查询短板、对比两件装备、用通俗语言解释决策卡片、辅助梳理自然语言录入草稿）。
  - **绝对禁止**：AI 直接输出未经确定性引擎验算的伤害数字；AI 直接调用任何写库接口修改角色/装备/库存状态（所有写操作必须以“草稿建议”形式呈交前端由用户点击确认）。
  - **隐私门禁**：使用云端模型前必须由用户主动配置 API Endpoint/Key，并明确弹窗展示每次请求发送的脱敏 JSON 结构（绝不发送原始截图或本地路径，除非用户主动开启视觉辅助）。

---

## 6. Windows 普通玩家低门槛安装与分发方案

项目绝不仅是给开发者用的命令行工具，规划三层分发策略：

1. **MVP（Phase 1）**：提供 Windows 一键启动脚本（`start.bat`），配合 `uv` 引导，面向早期核心测试玩家与开发者。
2. **正式版（Phase 2 必选）**：使用 **PyInstaller（onedir 模式 + Inno Setup / 绿色便携 ZIP）** 打包为独立 Windows 发行包：
   - 内嵌精简 Python 3.12 运行时、FastAPI 后端、预构建前端静态页；
   - 双击 `YanyunOptimizer.exe` 自动在空闲本机端口启动服务并弹出默认浏览器，带系统托盘图标支持一键打开网页、打开本地数据目录与安全退出；
   - **OCR 模型按需懒下载（或提供“标准版含模型 / 轻量版无 OCR”双安装包）**，避免裸包体积膨胀同时确保离线环境开箱可用。
3. **用户数据与程序目录分离**：数据库与备份始终存放在 `%LOCALAPPDATA%\YanyunOptimizer\`（或便携模式下的 `./data/`），覆盖升级软件绝不丢失玩家装备档案。
