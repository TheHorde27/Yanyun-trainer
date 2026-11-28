# Phase 0 第二版复审报告

> - **审核基线**：`main` 分支 `5bd7003`（第一版）
> - **修订日期**：2026-11-28
> - **阶段状态**：Phase 0 第二版修订完成，**保持待复审状态**（未编写业务代码、未安装依赖、未执行 `git push`）。

---

## 1. 五项外部审核发现与修订总览

| 审核项 | 核心审核发现 | 修订落地位置 | 对应计划验收用例 | 剩余证据缺口 |
| :--- | :--- | :--- | :--- | :--- |
| **1. 转律资格、结果池与证据** | v1 未区分首次转律、转律修正、承音后转律；遗漏原始等阶 105→115 承音反例与历史词条排除规则；误将调律重置消耗记为转律石 | • [game-mechanics-report.md](../02-research/game-mechanics-report.md) 第 3–4 节（核查 4 篇官网公告 + 10–11 月后续公告排查）<br>• [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) `RULE-009a/b/c`, `RULE-014`<br>• [domain-model-and-persistence.md](../03-architecture/domain-model-and-persistence.md) 第 2.2 节（增 `origin_tier`、转律历史与冷却时间）<br>• [calculation-and-optimization.md](../03-architecture/calculation-and-optimization.md) 第 3.2 节<br>• [adr-index.md](../05-adr/adr-index.md) `ADR-010` | `AC-011`（105→115 承音反例拒绝）、`AC-012`（资格未知暂停推荐）、`AC-013`（3 天冷却拦截）、`AC-014`（首次转律）、`AC-015`（历史词条排除）、`AC-016`（候选集为空暂停推荐） | ① 排除后候选集为空时的游戏重置行为未见官方文字细则；② 承音装是否允许多次转律修正待游戏内实测；③ 2026-10~11 月周常更新页纯图正文未逐图核对 |
| **2. 按完整配装重算投入收益** | v1 提出用多维背包直接相加单步收益，违背跨装备同类词条叠加与上限交互规律；缺少明确的状态转移、并列打破与 `HOLD` 比较口径 | • [calculation-and-optimization.md](../03-architecture/calculation-and-optimization.md) 第 3 节（废除线性背包，明确确定性序列状态转移重算 vs 随机只承诺当前一步、确定性 Tie-breaker、`HOLD` 门槛口径）<br>• [prd.md](../01-product/prd.md) FR-008/009<br>• [adr-index.md](../05-adr/adr-index.md) `ADR-010` | `AC-017`（双候选同补精准缺口重算）、`AC-018`（第一件不理想改养第二件）、`AC-019`（玩家未按建议改养）、`AC-020`（两套配装共用一件装备联动）、`AC-021~024` | 官方仍未公布调律词条概率分布（`RULE-017: UNKNOWN`），维持确定性风险规则，候选占比仅表示集合构成 |
| **3. 保护已毕业和保留资产** | v1 素材过滤 SQL 遗漏了 `graduated_for_paths` 与 `reserved_for_paths`，存在卸下/切流派/收益未知时被误推为狗粮的隐患；未显式区分主动推荐消耗与玩家反馈如实记账 | • [domain-model-and-persistence.md](../03-architecture/domain-model-and-persistence.md) 第 3 节（固化单一事实来源 **8 条统一素材资格契约** + 双场景对照表）<br>• [prd.md](../01-product/prd.md) FR-002<br>• [ia-and-user-flows.md](../01-product/ia-and-user-flows.md) 第 3.2 节<br>• [adr-index.md](../05-adr/adr-index.md) `ADR-005` | `AC-025`（已毕业卸下+切流派仍保护）、`AC-026`（显式保留且收益未知仍保护）、`AC-027`（锁定/保护/引用/非库存拦截）、`AC-028`（玩家自行消耗受保护装二次强确认后如实记账） | 规则闭环已无逻辑缺口（待 Phase 1 代码与单测实现） |
| **4. 修正配装搜索与止损保证** | v1 未建「已解锁套装免费切换」模型；穷举未显式覆盖 `2+1+1`/散件与双枪防复用；帕累托剪枝未写非单调属性前提；将 85%/95% 经验情景与硬止损混淆 | • [game-mechanics-report.md](../02-research/game-mechanics-report.md) 第 1.1 节 & `RULE-021`<br>• [domain-model-and-persistence.md](../03-architecture/domain-model-and-persistence.md) 第 2.2–2.3 节（`unlocked_set_ids` 与 `LoadoutSlot.selected_set_id`）<br>• [calculation-and-optimization.md](../03-architecture/calculation-and-optimization.md) 第 2 节 & 第 4 节（含 95% 情景 vs 100% 合法上限 `synthetic` 反例）<br>• [adr-index.md](../05-adr/adr-index.md) `ADR-007`, `ADR-009`, `ADR-010` | `AC-029`（已解锁套装多配装独立选用）、`AC-030`（穷举覆盖 `2+1+1`/散件）、`AC-031`（固定槽与双枪防复用）、`AC-032`（非单调属性防误剪）、`AC-033`（束搜索标 `APPROXIMATE`）、`AC-034`（95% 情景反例禁硬止损）、`AC-035~036` | 115 阶词条绝对硬上限（含 `[转]` 词条是否略超普通满值）尚待实测确认，确认前默认禁止硬止损而走条件止损提示 |
| **5. 对齐流派范围、数值证据与验收** | v1 部分 115 阶数值直接引用非商用 `lvjiang` 配置且缺乏独立溯源；MVP 一口承诺 5 流派深度校准超出已有证据；拟复用模块缺少逐项 SHA/路径/数据源抽查 | • [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) 第 2–4 节（精确条款与行号、缺失参数三分边界、6 项最小玩家实测采样清单）<br>• [oss-audit-and-reuse.md](../02-research/oss-audit-and-reuse.md) 第 1 节（完整 40 位 SHA/许可证/行号/数据源抽查表）<br>• [martial-paths-matrix.md](../02-research/martial-paths-matrix.md) 第 3 节<br>• [mvp-spec-and-acceptance.md](../04-planning/mvp-spec-and-acceptance.md)（收敛为横刀 `裂石·钧` + 会意 `鸣金·影/虹` 双代表同契约闭环 + 44 项验收标准）<br>• [roadmap-and-tasks.md](../04-planning/roadmap-and-tasks.md)、[system-architecture.md](../03-architecture/system-architecture.md)、[README.md](../../README.md) | `AC-037`（横刀闭环）、`AC-038`（会意同契约闭环）、`AC-039`（全 12 流派+自定义可配置）、`AC-040`（缺关键参数暂停付费推荐）、`AC-041~044` | 需按 [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) 第 4 节补采 6 项 115 阶实测样本（五维系数、抗性 $r$、满值/承音、转律预览边界、材料表、横刀与会意木桩基线）；`PhongPhong940253/wwm-damage-calculator` 拉取超时标待确认 |

---

## 2. 已完成的文档验证 vs 计划中的业务测试

为杜绝把规格文档误报为已通过的代码验证，严格区分如下：

### 已完成的 Phase 0 文档与证据验证（本次修订已实测执行）
- ✅ 逐篇拉取并核对 4 篇官网公告全文（`20260327/37780_1293508.html`、`20260629/37780_1305936.html`、`20260925/37780_1315086.html`、`20260929/40412_1315311.html`）及 2026-09-30 至 2026-11-27 官网在线修复与官方新闻索引排查；
- ✅ 逐项抽查 7 个已克隆开源仓库的完整 40 位 Commit SHA、根目录 `LICENSE`、关键源码路径与行号、及第三方数据来源（识别出 `yanyun-gradecalc` 爬取 `leoq7` 数据、`yysls-equip-exporter` 缺失 `models/` 与 `recognition.json`、`where-winds-meet-dps` 验证范围限于外服至 100 阶、以及 `PhongPhong940253/wwm-damage-calculator` 拉取超时）；
- ✅ 全仓文档口径一致性核对（README、PRD、IA、机制报告、规则证据、全流派矩阵、开源审计、系统架构、领域模型、算法设计、MVP Spec、路线图、ADR）；
- ✅ 自动化检查全部本地 Markdown 相对链接无断链，并执行 `git diff --check`、`git status --short`、`git diff --stat`。

### 计划中的 Phase 1 业务实现与自动化测试（当前尚未执行）
- ⏳ `AC-001` ~ `AC-044` 对应的 `pytest` / `Vitest` / `Playwright` 自动化测试套件、JSON Schema 校验 CI、以及 `tests/fixtures/synthetic/` 规格夹具（均待 Phase 0 复审批准进入 Phase 1 后实施）。
- ⏳ 真实 115 阶生产规则回归锚点测试（待完成 6 项最小玩家实测采样后建立）。
