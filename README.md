# Yanyun Optimizer（燕云装备资源优化平台）

> 面向《燕云十六声》玩家的 Local-first 开源全流派装备资产管理与资源约束优化平台。

**当前状态**：`Phase 0 第三版修订完成（待外部复审）` — 已完成需求分析、官方公告与机制核查、开源源码/许可证逐项抽查、领域模型与算法规格（含转律历史完整性、单步成本/基准门禁、持久化本轮预算与作用域受限硬止损）三轮修订；**尚未进入业务代码实现、依赖安装、Git 提交或远程推送**。

## 项目目标

帮助《燕云十六声》玩家根据手动录入或截图确认的装备、当前实际配装、已毕业和保留资产、材料库存与预算，决定 **「先调哪件、花多少、什么情况下继续、什么时候停」**。玩家在游戏内自行操作并录入实际结果后，由本地确定性引擎基于完整最新状态重新规划，在有限资源约束下最大化实际角色强度提升，降低属性溢出、重复投入、无效培养与不可逆资源损失。

## 产品定位与红线

本项目是独立、完整、纯本地运行的决策支持软件，**它不是**：
- ❌ 游戏外挂、自动调律、自动分解、自动扫包或模拟键鼠/触控输入工具；
- ❌ 游戏进程内存读写器、注入工具、协议抓包器或客户端解包工具；
- ❌ 孤立的单件固定词条评分器或单纯的 OCR 截图工具；
- ❌ 必须依赖大模型 API Key 的 AI Agent（AI 仅为后续可选只读增强层）。

## 文档导航（Phase 0 v3 交付物）

| 模块 | 文档 | 核心内容 |
| :--- | :--- | :--- |
| 研发规范 | [AGENTS.md](./AGENTS.md) | 安全红线、SDD 流程、架构隔离与开源合规守则 |
| **v3 复审报告** | [docs/04-planning/phase0-v3-review-report.md](./docs/04-planning/phase0-v3-review-report.md) | **Phase 0 第三版复审摘要：4 项深化修订、改动位置、验收编号（`AC-001`~`AC-050`）、自检结果与待采集真实数据** |
| v2 复审报告（历史） | [docs/04-planning/phase0-v2-review-report.md](./docs/04-planning/phase0-v2-review-report.md) | Phase 0 第二版复审历史记录（保留未改） |
| 产品需求 | [docs/01-product/prd.md](./docs/01-product/prd.md) | 产品目标、16 类场景、FR-001~FR-012、统一保护契约、持久化预算与数据门禁 |
| 信息架构 | [docs/01-product/ia-and-user-flows.md](./docs/01-product/ia-and-user-flows.md) | 桌面/副屏视图、渐进极速建账/真实闭环、转律/成本/预算会话与保护反馈交互 |
| 全流派调研 | [docs/02-research/martial-paths-matrix.md](./docs/02-research/martial-paths-matrix.md) | 国服 115 阶 12 大正式流派矩阵、外服锚点边界与横刀+会意双代表闭环定位 |
| 游戏机制 | [docs/02-research/game-mechanics-report.md](./docs/02-research/game-mechanics-report.md) | 4 篇官方公告核验的转律三操作、已解锁套装免费切换、传律石重置与伤害数学机制 |
| 证据登记 | [docs/02-research/rules-evidence-registry.md](./docs/02-research/rules-evidence-registry.md) | 可定位规则证据账本、缺失参数/成本/基准能力分级与最小玩家实测采样清单 |
| 开源审计 | [docs/02-research/oss-audit-and-reuse.md](./docs/02-research/oss-audit-and-reuse.md) | 拟复用模块固定 SHA/路径/数据源抽查表、功能复用矩阵与 MIT 合规审计 |
| 系统架构 | [docs/03-architecture/system-architecture.md](./docs/03-architecture/system-architecture.md) | Local-first 模块化单体、技术栈、规则扩展体系与 Windows 分发方案 |
| 领域与存储 | [docs/03-architecture/domain-model-and-persistence.md](./docs/03-architecture/domain-model-and-persistence.md) | 唯一装备实体、转律状态/历史完整性、8 条保护契约、单步成本报价与持久化本轮预算会话 |
| 计算与优化 | [docs/03-architecture/calculation-and-optimization.md](./docs/03-architecture/calculation-and-optimization.md) | 完整状态转移重算、动作最低输入门禁、全空间配装搜索与作用域受限的可证明硬止损 |
| MVP 规格 | [docs/04-planning/mvp-spec-and-acceptance.md](./docs/04-planning/mvp-spec-and-acceptance.md) | 横刀+会意真实单步验收模板、合成契约对照与 50 项自动化验收标准（`AC-001`~`AC-050`） |
| 实施路线 | [docs/04-planning/roadmap-and-tasks.md](./docs/04-planning/roadmap-and-tasks.md) | 分阶段开发路线图、前置采样/环境门禁与 `AC-001`~`AC-050` Sprint 映射 |
| 架构决策 | [docs/05-adr/adr-index.md](./docs/05-adr/adr-index.md) | 关键架构决策记录（ADR-001 ~ ADR-010） |

## 许可证与免责声明

- **拟采用许可证**：MIT License（详见 [开源与许可证审计报告](./docs/02-research/oss-audit-and-reuse.md)；未经授权的上游配置、社区 `.xlsx`、游戏素材与闭源 WASM 严禁入库）。
- **免责声明**：本项目为非官方开源社区工具，与《燕云十六声》开发商及运营方无任何隶属关系。本地备份与状态恢复仅还原软件本地记录，无法撤销游戏内已发生的装备培养或材料消耗操作。
