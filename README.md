# Yanyun Optimizer（燕云装备资源优化平台）

> 面向《燕云十六声》玩家的 Local-first 开源全流派装备资产管理与资源约束优化平台。

**当前状态**：`Phase 0 第二版修订完成（待外部复审）` — 已完成需求分析、官方公告与机制核查、开源源码/许可证逐项抽查、领域与算法规格修订；**尚未进入业务代码实现、依赖安装或远程推送**。

## 项目目标

帮助《燕云十六声》玩家根据手动录入或截图确认的装备、当前实际配装、已毕业和保留资产、材料库存与预算，决定 **「先调哪件、花多少、什么情况下继续、什么时候停」**。玩家在游戏内自行操作并录入实际结果后，由本地确定性引擎基于完整最新状态重新规划，在有限资源约束下最大化实际角色强度提升，降低属性溢出、重复投入、无效培养与不可逆资源损失。

## 产品定位与红线

本项目是独立、完整、纯本地运行的决策支持软件，**它不是**：
- ❌ 游戏外挂、自动调律、自动分解、自动扫包或模拟键鼠/触控输入工具；
- ❌ 游戏进程内存读写器、注入工具、协议抓包器或客户端解包工具；
- ❌ 孤立的单件固定词条评分器或单纯的 OCR 截图工具；
- ❌ 必须依赖大模型 API Key 的 AI Agent（AI 仅为后续可选只读增强层）。

## 文档导航（Phase 0 v2 交付物）

| 模块 | 文档 | 核心内容 |
| :--- | :--- | :--- |
| 研发规范 | [AGENTS.md](./AGENTS.md) | 安全红线、SDD 流程、架构隔离与开源合规守则 |
| **复审报告** | [docs/04-planning/phase0-v2-review-report.md](./docs/04-planning/phase0-v2-review-report.md) | **Phase 0 第二版复审摘要：5 项审核发现、修订位置、验收用例、自检结果与剩余证据缺口** |
| 产品需求 | [docs/01-product/prd.md](./docs/01-product/prd.md) | 产品目标、16 类场景、FR-001~FR-012、统一保护契约与 MVP 收敛口径 |
| 信息架构 | [docs/01-product/ia-and-user-flows.md](./docs/01-product/ia-and-user-flows.md) | 桌面/副屏视图、完整闭环、转律资格提示与保护资产反馈二次确认流程 |
| 全流派调研 | [docs/02-research/martial-paths-matrix.md](./docs/02-research/martial-paths-matrix.md) | 国服 115 阶 12 大正式流派矩阵、外服锚点边界与横刀+会意双代表闭环定位 |
| 游戏机制 | [docs/02-research/game-mechanics-report.md](./docs/02-research/game-mechanics-report.md) | 4 篇官方公告核验的转律三操作、已解锁套装免费切换、传律石重置与伤害数学机制 |
| 证据登记 | [docs/02-research/rules-evidence-registry.md](./docs/02-research/rules-evidence-registry.md) | 可定位规则证据账本、缺失参数三分边界与最小玩家实测采样清单 |
| 开源审计 | [docs/02-research/oss-audit-and-reuse.md](./docs/02-research/oss-audit-and-reuse.md) | 拟复用模块固定 SHA/路径/数据源抽查表、功能复用矩阵与 MIT 合规审计 |
| 系统架构 | [docs/03-architecture/system-architecture.md](./docs/03-architecture/system-architecture.md) | Local-first 模块化单体、技术栈、规则扩展体系与 Windows 分发方案 |
| 领域与存储 | [docs/03-architecture/domain-model-and-persistence.md](./docs/03-architecture/domain-model-and-persistence.md) | 唯一装备实体、`origin_tier`/已解锁套装建模、8 条统一素材契约与 SQLite 持久化 |
| 计算与优化 | [docs/03-architecture/calculation-and-optimization.md](./docs/03-architecture/calculation-and-optimization.md) | 完整状态转移重算、全空间配装搜索、确定性排序/`HOLD` 口径与可证明止损上界 |
| MVP 规格 | [docs/04-planning/mvp-spec-and-acceptance.md](./docs/04-planning/mvp-spec-and-acceptance.md) | 横刀+会意双代表同契约闭环规格与 44 项自动化验收标准（含 `synthetic` 隔离约定） |
| 实施路线 | [docs/04-planning/roadmap-and-tasks.md](./docs/04-planning/roadmap-and-tasks.md) | 分阶段开发路线图、前置采样/环境门禁与社区轴独立验证升级机制 |
| 架构决策 | [docs/05-adr/adr-index.md](./docs/05-adr/adr-index.md) | 关键架构决策记录（ADR-001 ~ ADR-010） |

## 许可证与免责声明

- **拟采用许可证**：MIT License（详见 [开源与许可证审计报告](./docs/02-research/oss-audit-and-reuse.md)；未经授权的上游配置、社区 `.xlsx`、游戏素材与闭源 WASM 严禁入库）。
- **免责声明**：本项目为非官方开源社区工具，与《燕云十六声》开发商及运营方无任何隶属关系。本地备份与状态恢复仅还原软件本地记录，无法撤销游戏内已发生的装备培养或材料消耗操作。
