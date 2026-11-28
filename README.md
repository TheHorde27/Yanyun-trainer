# Yanyun Optimizer（燕云装备资源优化平台）

> 面向《燕云十六声》玩家的 Local-first 开源全流派装备资产管理与资源约束优化平台。

**当前状态**：`Phase 0 — 需求分析、游戏机制调研、开源项目审计与系统架构设计`（等待外部审核，尚未进入业务代码开发）。

## 项目愿景与核心目标

在有限培养资源约束下，结合玩家完整角色状态、当前生效装备、已毕业/受保护资产、备用胚子、多流派目标与库存材料，**最大化玩家实际角色强度提升，同时降低属性溢出、重复投入、无效培养与不可逆资源损失**。

## 产品定位声明

本项目是独立、完整、纯本地可运行的决策支持软件，**它不是**：
- ❌ 游戏外挂、自动调律脚本、自动扫包工具或模拟键鼠输入工具；
- ❌ 游戏进程内存读取器、注入工具或客户端拆包工具；
- ❌ 孤立的单件装备固定评分器或单纯的 OCR 截图工具；
- ❌ 必须依赖大模型 API Key 才能运行的 AI Agent（AI 仅作为后续可选增强层）。

## 文档导航（Phase 0 交付物）

| 模块 | 文档 | 核心内容 |
| :--- | :--- | :--- |
| 研发规范 | [AGENTS.md](./AGENTS.md) | 安全红线、SDD 流程、架构隔离与开源合规守则 |
| 产品需求 | [docs/01-product/prd.md](./docs/01-product/prd.md) | 产品目标、16 类核心场景、FR-001~FR-012、非功能需求与优先级 |
| 信息架构 | [docs/01-product/ia-and-user-flows.md](./docs/01-product/ia-and-user-flows.md) | 页面导航、MVP 视图范围、完整闭环与截图消歧流程 |
| 全流派调研 | [docs/02-research/martial-paths-matrix.md](./docs/02-research/martial-paths-matrix.md) | 国服 115 阶 12 大正式流派全景清单、心法/套装/共享与验证矩阵 |
| 游戏机制 | [docs/02-research/game-mechanics-report.md](./docs/02-research/game-mechanics-report.md) | 装备、调律/转律/定音/承音/传律/武库、三率与伤害公式机制报告 |
| 证据登记 | [docs/02-research/rules-evidence-registry.md](./docs/02-research/rules-evidence-registry.md) | 规则 ID、来源、验证等级、已知限制与社区贡献 Schema 规范 |
| 开源审计 | [docs/02-research/oss-audit-and-reuse.md](./docs/02-research/oss-audit-and-reuse.md) | 候选项目源码深度审计、功能复用矩阵与许可证/数据合规审计 |
| 系统架构 | [docs/03-architecture/system-architecture.md](./docs/03-architecture/system-architecture.md) | 模块化单体架构、技术栈选型、扩展体系与 Windows 分发方案 |
| 领域与存储 | [docs/03-architecture/domain-model-and-persistence.md](./docs/03-architecture/domain-model-and-persistence.md) | 领域实体模型、多配装唯一实体引用、状态机、SQLite 与恢复机制 |
| 计算与优化 | [docs/03-architecture/calculation-and-optimization.md](./docs/03-architecture/calculation-and-optimization.md) | 全局属性计算管线、组合优化基线与资源约束/随机培养决策模型 |
| MVP 规格 | [docs/04-planning/mvp-spec-and-acceptance.md](./docs/04-planning/mvp-spec-and-acceptance.md) | MVP 垂直闭环规格、流派验证策略与自动化验收标准 |
| 实施路线 | [docs/04-planning/roadmap-and-tasks.md](./docs/04-planning/roadmap-and-tasks.md) | 分阶段开发路线图、任务拆分、测试与审核门禁 |
| 架构决策 | [docs/05-adr/adr-index.md](./docs/05-adr/adr-index.md) | 关键架构决策记录（ADR-001 ~ ADR-008） |

## 许可证与免责声明

- **拟采用许可证**：MIT License（已完成第三方许可证兼容性审计，详见 [开源与许可证审计报告](./docs/02-research/oss-audit-and-reuse.md)；正式发布前将补充完整 `LICENSE` 与 `THIRD_PARTY_NOTICES.md`）。
- **免责声明**：本项目为非官方开源社区工具，与《燕云十六声》开发商及运营方无任何隶属或官方合作关系。软件不接触游戏客户端进程与内存，但仍不对任何第三方政策变化作出“绝对零风险”承诺；软件内本地备份与状态恢复仅作用于本地记录，无法撤销已在游戏内发生的装备培养或资源消耗操作。
