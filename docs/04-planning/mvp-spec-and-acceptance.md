# MVP 规格说明（Spec）与验收标准（Phase 0 v3 修订版）

> **核心聚焦**：保留**全 12 官方流派 + 玩家自定义合法武学组合**的数据驱动架构，将首个可验收闭环精准收敛为 **一组横刀样例（`裂石·钧` · 会心体系）+ 一组会意流派样例（`鸣金·影` 或 `鸣金·虹` · 会意体系）**，通过完全同一套状态、规则、数据门禁、持久化本轮预算与规划契约端到端运行。

---

## 1. MVP 首个可验收闭环范围（Phase 1）

### 1.1 必达核心闭环
围绕最核心的玩家工作流打通端到端本地闭环：
1. **数据录入与确认**：支持手动录入或主动截图粘贴（`Ctrl+V` / 本地上传）→ 本地 OCR 解析 + 人工校对 + 软指纹三选一身份消歧，严格区分「确认从未转律」与「历史未录全」；
2. **完整资产、基准与预算会话建立**：建立当前生效配装、多套配装与槽位级已解锁套装选择、已毕业/显式保留/锁定装备、基准面板（`DERIVED_BASE` / `PARTIAL_BASELINE` / 显式降级 `DELTA_ONLY`）、库存与最低保留量、**持久化本轮培养会话（`CultivationSession`）**，以及匹配版本/等阶/品质/槽位的单步成本报价（`VERIFIED_RULE_TABLE` 或 `PLAYER_CONFIRMED_QUOTE`）；
3. **全局计算与规划建议**：基于完整配装、本轮剩余预算与数据门禁重算收益，检查转律三操作资格/历史完整性/冷却证据/排除池、成本门禁与作用域受限的止损上界，回答 **「先调哪件、花多少、什么情况下继续、什么时候停（或保留资源 HOLD）」**；
4. **实际结果反馈与失效重算**：玩家在游戏内自行操作后回填实际词条结果与真实消耗（强制 `idempotency_key` 单一事务同时更新装备、库存与本轮累计实耗），自动标记原计划 `STALE` 失效并在最新完整状态与**同一轮剩余预算**上重新规划。

### 1.2 流派范围、真实样例验收与合成契约验证的严格分离
- **架构全流派支持**：全部 12 官方流派与自定义双武学均通过版本化规则 Schema 可创建、可管理装备/已解锁套装/保护状态、可执行确定性属性差量与防重算面板诊断。
- **首个闭环双代表流派**：**横刀样例（`裂石·钧`）+ 会意流派样例（`鸣金·影` 或 `鸣金·虹`）**共用同一套领域与规划契约。
- **两类验证严格分离（严禁混淆或编造游戏数据）**：
  1. **合成契约验证（`synthetic: true`）**：存放在 `tests/fixtures/synthetic/`，仅用于在真实 115 阶样本齐备前验证状态机、数据门禁、成本/预算/保护/止损契约与数学逻辑正确性，**绝不可充当真实游戏数值证据或替代真实验收**；
  2. **真实样例验收（当前状态：`PENDING_REAL_DATA_CAPTURE` 待采集）**：必须按第 4 节真实单步验收模板与 [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) 第 4 节采样清单采自国服实机，真实数据补齐前**严禁宣称真实验收通过**；
  3. 其余 10 个流派的精确数值校准随独立实测证据逐步补齐（Phase 2 引入社区 `.xlsx` 本地导入器后也默认保留 `COMMUNITY_IMPORTED` 状态，仅经独立验证才升级为 Tier 1 已验证 DPS）。

---

## 2. MVP 核心接口契约摘要

- 领域核心纯 Python 无框架依赖，FastAPI 仅监听 `127.0.0.1`：
  - `POST/GET /api/v1/characters`, `PUT /api/v1/characters/{id}/base-snapshot`（支持 `DERIVED_BASE` / `PARTIAL_BASELINE` / `DELTA_ONLY` 显式模式）
  - `GET/POST/PATCH /api/v1/characters/{id}/equipments`（含 `origin_tier`、`unlocked_set_ids`、`graduated_for_paths`、`reserved_for_paths`、`transmute_status`、`transmute_history_completeness`、`transmuted_slot_index`、`in_game_preview_pool`、`last_transmute_at`、`cooldown_evidence`）
  - `POST /api/v1/ocr/parse-equipment`, `POST /api/v1/characters/{id}/equipments/match-candidates`
  - `POST/PUT /api/v1/characters/{id}/loadouts`（含槽位级 `selected_set_id` 校验与同配装防重复 `equipment_id`）
  - `POST/GET/PATCH /api/v1/characters/{id}/sessions`（持久化 `CultivationSession`：开启新一轮、查询 `ACTIVE` 会话剩余额度、显式调整本轮预算、结束轮次）
  - `POST/GET /api/v1/characters/{id}/cost-quotes`（录入并查询玩家游戏内确认的 `PLAYER_CONFIRMED_QUOTE`，**强制绑定具体 `equipment_id`、`applicable_equipment_revision_id`、服务器/版本、操作与目标槽位**；全局规则表匹配键独立保留）
  - `POST /api/v1/characters/{id}/optimize/loadout`（返回 `optimality_guarantee: EXACT | APPROXIMATE`）
  - `POST /api/v1/characters/{id}/plan`（只读；读取当前 `ACTIVE` 会话剩余预算，返回单步建议、成本来源、情景与条件分支、带证明范围的止损判定、阻塞/暂停原因与 `pending_verification_reasons`、`HOLD` 比较依据）
  - `POST /api/v1/characters/{id}/feedback`（强制 `idempotency_key` 与 `target_session_id` 归属校验；单一事务更新装备、库存与归属轮次的 `spent_in_session`；消耗受保护装备须显式 `force_record_protected_consumption: true`）
  - `GET /api/v1/backup/export`, `POST /api/v1/backup/restore`（需 `acknowledge_local_only: true`）

---

## 3. MVP 自动化验收标准矩阵（Phase 1 完整版，共 53 项：`AC-001` ~ `AC-053`）

> **状态说明**：截至 **Phase 1 / Sprint 1.4**，Sprint 1.1（`91fa05d`）、Sprint 1.2（`3505d84`）与 **Sprint 1.3（`139b94e`）均已通过外部复审**；本轮 Sprint 1.4 授权实施被动截图导入与本地 OCR 适配器（含无 OCR 完整手录降级）、软指纹三选一消歧与修正留痕、仅监听 `127.0.0.1` 的本地 FastAPI 接口、React 桌面/副屏业务工作台、Windows 启动脚本 `start.bat` 及 Playwright 关键闭环 E2E（覆盖 `AC-004~008`、`AC-010` UI/API 入口、`AC-042`、`AC-044`）。凡涉及合成数字的算例均显式标注 `synthetic`；**真实国服 115 阶样本保持 `PENDING_REAL_DATA_CAPTURE`，真实游戏材料消耗建议继续严格沿用实机验收门禁**。

### A. 角色状态、持久化与导入消歧（`AC-001` ~ `AC-010`）
| 编号 | 验收场景 | 初始状态与操作 | 期望结果 |
| :--- | :--- | :--- | :--- |
| `AC-001` | 重启恢复 | 写入角色、10 槽配装、资源、转律历史后重启 | 全部字段与 `state_version` 100% 完整恢复 |
| `AC-002` | 已毕业装备持续记忆 | 标记装备 E1 为 `裂石·钧` 已毕业并重启 | 重启后规划器仍以 E1 为该槽已成型基准 |
| `AC-003` | 已毕业未穿戴不计入生效面板 | 将已毕业装备 E1 从当前激活配装卸下 | 当前生效面板中 E1 全部属性贡献为 `0` |
| `AC-004` | 重复/相似截图防静默合并 | 连续粘贴相同图或同胚子新调律后的图 | 弹出三选一消歧弹窗，绝不静默覆盖 |
| `AC-005` | 同词条不同装备共存 | 录入两件词条数值完全一致的独立装备 | 分别分配独立 UUIDv7 共存 |
| `AC-006` | 同装备不同时间演进 | 选“更新已有装备 `#ID`”导入新调律第 3 槽截图 | 保留原 ID，新增 `equipment_revision` 历史记录 |
| `AC-007` | OCR 人工修正留痕 | 修改错识词条与数值后确认入库 | 入库值取用户修正值，`import_record` 保留原始识别与修正 diff |
| `AC-008` | 无 OCR 纯手动闭环 | 禁用 OCR 适配器，手动录入横刀与会意双样例 | 全流程分析、组合与规划反馈 100% 正常 |
| `AC-009` | 面板防重复计算与差量降级 | 导入总面板反推底子后再换装；另造负残差异常输入 | 正常反推回算误差 `< 0.01`；异常残差触发拦截并提示切入 `DELTA_ONLY` |
| `AC-010` | 备份恢复与本地限定提示 | 导出 JSON 备份并执行恢复（测试缺少与携带确认字段） | 缺 `acknowledge_local_only` 拒绝；确认后完整还原且提示无法撤销游戏内操作 |

### B. 转律资格、冷却、历史完整性与排除池（`AC-011` ~ `AC-016`、`AC-045` ~ `AC-046`）
| 编号 | 验收场景 | 初始状态与操作 | 期望结果 |
| :--- | :--- | :--- | :--- |
| `AC-011` | **承音装资格反例拒绝** | 装备 E：`is_chengyin=true, origin_tier=105, current_tier=115`，请求评估 `POST_CHENGYIN_TRANSMUTE` | 判定 `INELIGIBLE`（引用 `RULE-009c` 官方 2026-09-24 修复反例），拒绝推荐转律并说明原因 |
| `AC-012` | **转律资格未知暂停推荐** | 装备 E：`is_chengyin=true, origin_tier=None, current_tier=115`，预算含转律石 3 颗，运行规划 | 判定 `ELIGIBILITY_UNKNOWN`，**暂停推荐消耗转律石**，并提示用户核对「装备初始等阶」与「游戏内是否存在有效转律入口」 |
| `AC-013` | **转律修正冷却中拦截** | 非承音 115 阶装备 E 已转律，`cooldown_evidence=KNOWN_TIMESTAMP, last_transmute_at = now - 36h`（CN 2.8.5+ 冷却 3 天），运行规划 | 判定 `COOLDOWN_ACTIVE`，禁止立即推荐转律修正，展示剩余冷却时间（36h）与替代方案/HOLD |
| `AC-014` | **首次转律合法候选枚举（v3 修订）** | 非承音 115 阶满调律装备 E，**显式满足 `transmute_status=CONFIRMED_NEVER_TRANSMUTED`（`transmute_history_completeness=NOT_APPLICABLE`）**，已含其他 3 条库内词条，单步成本已确认，评估 `FIRST_TRANSMUTE`；另对照 `transmute_status=UNKNOWN` 且 `transmute_history=[]` 的快录装备 E2 | E 按 `RULE-009a` 6 词条库排除已占用词条，输出准确候选集合、情景收益与“候选占比仅代表集合构成非概率”标注；**E2 即使 `transmute_history=[]` 也禁止按首次转律放行，必须暂停付费建议并提示确认是否转律过** |
| `AC-015` | **转律修正历史词条排除** | 非承音 115 阶装备 E，`transmute_status=TRANSMUTED, transmute_history_completeness=COMPLETE`，冷却已证实就绪，当前保留副词条 `{大外, 敏, 劲}`、当前转律槽 `小外`、历史转出 `{大本属}`，评估 `TRANSMUTE_CORRECTION`（6 词条会心库） | 正确排除当前保留、当前转律槽与历史已转出词条，候选池精准收缩为 `{会心率}`（1 项） |
| `AC-016` | **转律候选集合为空暂停推荐** | 非承音 115 阶装备 E，已证实冷却就绪且历史完整，当前保留词条 + 当前转律槽 + `historical_transmuted_stats` 已覆盖全部 6 词条库成员，请求转律修正规划 | 候选集计算为 `∅`，判定 `CANDIDATE_POOL_EMPTY / UNKNOWN`，**暂停推荐消耗转律石**，提示用户核对游戏内「转律结果预览」及历史池重置规则 |
| `AC-045` | **已见 `[转]` 但历史为空且冷却未知（v3 新增）** | **初始**：通过截图/补录导入非承音 115 阶装备 E，第 4 条词条识别到 `[转]`（`transmute_status=TRANSMUTED, transmuted_slot_index=4`），但 `transmute_history=[]`（`transmute_history_completeness=PARTIAL_OR_UNKNOWN`）、`last_transmute_at=None`（`cooldown_evidence=UNKNOWN`）；本轮转律石预算为 2。<br>**操作**：请求规划与转律评估 | ① **禁止按 `FIRST_TRANSMUTE` 处理**；② **禁止默认冷却已结束**；③ **禁止按完整 6 词条库枚举结果池**；④ 暂停该装备转律付费建议，返回 `BLOCKED_HISTORY_INCOMPLETE` 与 `BLOCKED_COOLDOWN_UNKNOWN`，明确提示核对游戏内「转律结果预览」与剩余冷却信息；⑤ 不阻断该装备展示与其他部位免费/合法分析 |
| `AC-046` | **补齐转律预览与冷却信息后重新判定与恢复边界（v3 新增）** | **初始**：承接 `AC-045` 的装备 E。<br>**操作**：玩家核对游戏内界面后，提交冷却确认（`cooldown_evidence=USER_CONFIRMED_READY` 或填满 3 天的 `last_transmute_at`）并录入当前修订有效的「转律结果预览」候选集 `{会心率, 敏}`（或补全全部历史转出词条并标 `COMPLETE`），确认单步成本后重算规划 | ① 资格重新判定为 `ELIGIBLE`，候选池精准采用 `{会心率, 敏}`，**恢复当前一步 `TRANSMUTE_CORRECTION` 情景评估与单步建议**；② 明确声明**未恢复边界**：候选占比仅表示集合构成（非出货概率 `RULE-017`）、若仅提供当前一步预览且预算允许多步则仍禁止输出多步硬止损（`RULE-009b` 空池重置未验证） |

### C. 完整配装重算、持久化本轮预算与多配装联动（`AC-017` ~ `AC-024`、`AC-049`、`AC-051`）
| 编号 | 验收场景 | 初始状态与操作 | 期望结果 |
| :--- | :--- | :--- | :--- |
| `AC-017` | **双候选同补精准缺口重算**（`synthetic`） | **初始**：角色有效精准 94%（缺口 6%），预算够做 2 次单步投入；候选头盔 H 与胸甲 C 各自单独补齐精准均可带来 `+4%` 收益。<br>**操作**：① 生成规划 P1（推荐先养 H）；② 玩家提交反馈 F1：H 实际摇出 `+12%` 白精准使有效精准达 100% 并扣减第 1 份材料；③ 重算规划 P2 | ① P1 自动标为 `STALE`；② P2 在完整新状态 $S_1$ 上重算，**C 的精准词条边际收益变为 `0`**，严禁沿用 $S_0$ 的旧 `+4%` 收益继续推荐为精准而养 C（转向其他短板或输出 `HOLD`） |
| `AC-018` | **第一件结果不理想改养另一件**（`synthetic`） | **初始**：同 `AC-017`，预算够 2 次，规划 P1 推荐先养 H。<br>**操作**：玩家提交反馈 F1：H 实际摇出废词条（如外防），导致 H 触及止损条件/收益大幅落后；重算规划 P2 | P1 标 `STALE`；H 的单步建议降级/止损，**P2 立即切换推荐优先培养另一件候选 C** |
| `AC-019` | **玩家未按建议改养另一件**（`synthetic`） | **初始**：规划 P1 推荐操作装备 H。<br>**操作**：玩家在游戏内未动 H，而是自行操作了装备 C 并提交实际结果与消耗反馈 F1；随后重算 P2 | 系统如实更新 C 的词条、按 C 的真实消耗扣减库存（不动 H），P1 标 `STALE`，P2 基于包含新 C 的完整状态重算下一步 |
| `AC-020` | **两套配装共用一件装备的联动** | **初始**：装备 R（环）同时被配装 L1（`裂石·钧` 横刀）与配装 L2（`鸣金·影` 会意）引用。<br>**操作**：对 R 提交实际转律/调律反馈更新其词条，再分别查询 L1 与 L2 的面板分析与规划 | L1 与 L2 自动同步反映 R 的新词条，两个配装的旧规划均标为 `STALE`；且 R 在多流派规划中以唯一实体参与联合评估 |
| `AC-021` | **预算、最低保留量与素材独占** | 余额转律石 2 颗、`safety_floor=1`（可用仅 1 颗）；素材金装仅 1 件 | 单步规划严禁消耗触及保留线的第 2 颗转律石；任何多步确定性序列绝不把同一素材装备分配两次 |
| `AC-022` | **随机操作仅承诺当前一步与确定性排序** | 存在 2 件高潜随机待调律胚子且初始得分相同，预算够 2 步 | 输出仅承诺当前最优第 1 步 + 条件分支预告（不锁定第 2 步随机投入）；相同输入多次运行受确定性 Tie-breaker 约束结果 100% 一致 |
| `AC-023` | **`HOLD_RESOURCES` 一等决策** | 所有合法付费操作单位成本风险收益均低于当前风险偏好门槛 $\theta_{\text{hold}}$（且无零成本换装提升） | 首要建议输出 `HOLD_RESOURCES`，明确展示对比基准与原因 |
| `AC-024` | **反馈幂等防重复扣减** | 以相同 `idempotency_key` 连续提交两次相同操作反馈 | 库存仅扣减 1 次、本轮累计支出仅累加 1 次、装备修订与流水仅写入 1 条、两次返回一致结果 |
| `AC-049` | **持久化本轮剩余预算延续、重启与超额记账（v3 新增）** | **初始**：某材料库存 `quantity=10`、`safety_floor=1`，开启 `ACTIVE` 培养会话设本轮预算上限 `initial_budget=2`（`spent_in_session=0, remaining_budget=2`）。<br>**操作**：① 第 1 步反馈（`idempotency_key=K1`）如实提交实耗 `2` 颗；② 立即重算规划；③ 模拟页面刷新并重启后端进程后再重算规划；④ 以相同 `idempotency_key=K1` 重复提交反馈；⑤ 另建子场景（本轮上限 `2` 颗），玩家偏离建议实耗 `3` 颗并提交反馈（`idempotency_key=K2`） | ① 第 1 步同一事务后库存为 `8`、`spent_in_session=2`、`remaining_budget=0`、`state_version + 1`；② 立即重算、刷新、重启后均继续读取 `remaining_budget=0`，**严禁恢复初始额度 2 或继续推荐消耗该材料**；③ 重复提交 `K1` 返回原回执，库存保持 `8`（只扣 1 次）、本轮已耗保持 `2`；④ 仅在玩家显式调整预算或开启新一轮后额度才变化；⑤ 偏离超额子场景中，如实记账库存 `7`、`spent_in_session=3`、`remaining_budget=0`、`overspent_amount=1` 并立即停止推荐继续消耗该材料 |
| `AC-051` | **延迟反馈按所属 `session_id` 归属记账（Sprint 1.2 实现）** | **初始**：库存 `10` 颗；A 轮（`session_A`，上限 `2` 颗）完成 1 次实耗 `2` 颗调律但尚未录入软件；玩家结束 A 轮并开启 B 轮（`session_B`，上限 `3` 颗，`spent=0, remaining=3`）。<br>**操作**：① 在 B 轮活跃期补录 A 轮的延迟反馈（绑定 `target_session_id=session_A`，`idempotency_key=K_DELAY`）；② 另提交一笔未指明归属且无法自动判定轮次的延迟反馈 | ① 库存仅扣 1 次变为 `8`，支出 `2` 颗记入 A 轮（`session_A.spent_in_session=2`），**B 轮额度保持 `spent=0, remaining=3` 完全不变**；② 轮次无法自动确认的反馈被拒绝自动记账，要求玩家明确指定归属轮次后方可入账 |

### D. 保护已毕业与保留资产一致性（`AC-025` ~ `AC-028`，对应审核项 3）
| 编号 | 验收场景 | 初始状态与操作 | 期望结果 |
| :--- | :--- | :--- | :--- |
| `AC-025` | **已毕业装备全场景保护** | 装备 G 标记 `graduated_for_paths=["mingjin_ying"]`，**已从全部配装卸下（无任何配装引用）**，且当前激活流派已切换为 `裂石·钧` | `is_eligible_material_candidate(G) == False`；无论仓库素材池还是规划器均**严禁推荐 G 作为狗粮/传律素材** |
| `AC-026` | **显式保留且收益未知装备保护** | 装备 K 标记 `reserved_for_paths=["qiansi_lin"]`（牵丝·霖纯奶定量公式为 `UNKNOWN`），已卸下、无配装引用，当前激活为 `裂石·钧` | `is_eligible_material_candidate(K) == False`；即使当前收益为 0 且目标流派定量收益未知，也**严禁推荐消耗 K** |
| `AC-027` | **锁定 / 保护 / 配装引用 / 非法生命周期拦截** | 分别构造 `is_locked=true`、`is_protected=true`、被非激活配装引用、`lifecycle_status=STORED_IN_ARMORY` / `CONSUMED_AS_MATERIAL` 的装备 | 全部被 8 条统一素材资格契约拦截，不可被推荐消耗，且已消耗件不可再次穿戴或规划 |
| `AC-028` | **玩家已消耗受保护装备的反馈如实记账** | 装备 G 为已毕业且被配装 L1 引用；玩家在游戏内已自行分解 G 并提交消耗反馈 | 首次提交缺 `force_record_protected_consumption=true` 时返回强确认警示并列出保护标签与 L1 引用；确认后如实将 G 标为 `DISMANTLED`、从 L1 摘除引用、留审计日志并递增 `state_version` |

### E. 已解锁套装、配装搜索与作用域受限的可证明止损（`AC-029` ~ `AC-036`、`AC-050`）
| 编号 | 验收场景 | 初始状态与操作 | 期望结果 |
| :--- | :--- | :--- | :--- |
| `AC-029` | **已解锁套装多配装独立选用** | 装备 R 拥有 `unlocked_set_ids=["feisun", "hantian"]`；配装 L1 选 `feisun`，配装 L2 选 `hantian` | 两套配装共享同一 `equipment_id` 且分别按所选套装正确计入 2/4 件套；若尝试在某配装选未解锁的 `"yudou"` 则被契约拒绝 |
| `AC-030` | **小规模穷举覆盖 `2+1+1` 与纯散件**（`synthetic`） | 构造小规模库存：最优组合为左 4 的 `2+1+1`（或纯散件 `1+1+1+1`）而非凑 4 件套或 `2+2` | 精确穷举器返回该 `2+1+1`/散件全局最优方案，且 `optimality_guarantee == "EXACT"` |
| `AC-031` | **精确穷举守卫固定槽与防单套复用** | 双枪流派（主副均需枪）仅有 1 把极品枪 W1 与 1 把普通枪 W2，并固定胸甲槽 | 绝不把 W1 同时放入主副双槽；胸甲槽严格保持固定件；结果与独立参考穷举器一致 |
| `AC-032` | **非单调属性禁止误剪枝**（`synthetic`） | 会心流派库存中存在装备 A（含会意率，触发百暴挤占）与装备 B（其余属性略低但无会意率，组合总收益更高） | 优化器不得因 A 单维数值更高而错误剪除 B，仍能找出正确最优组合 |
| `AC-033` | **大规模束搜索显式近似标识** | 输入超过穷举阈值的合成库存触发束搜索 | 输出结果强制携带 `optimality_guarantee == "APPROXIMATE"` |
| `AC-034` | **95% 情景无提升但 100% 合法上限可反超反例**（`synthetic`，v3 清理无依据概率措辞） | 按 [calculation-and-optimization.md](../03-architecture/calculation-and-optimization.md) 第 4.2 节构造当前胸甲 A (`100.00`) 与半成品 B（95% 情景 `99.40`，100% 合法满值 `100.80`） | **严禁输出 `HARD_STOP_LOSS`**；必须输出 `CONDITIONAL_STOP_WARNING`，明确写清 95% 情景值与 100% 合法上界差异及覆盖范围，且**不含任何无分布依据的“极小概率”等概率推断措辞** |
| `AC-035` | **合法上界证据或搜索覆盖不足降级条件判断** | 某装备涉及词条的绝对合法上限处于 `PENDING_INDEPENDENT_VERIFICATION` / `UNKNOWN`，或存在束宽度/深度截断未覆盖全可达空间 | 禁止输出 `HARD_STOP_LOSS`，自动降级为 `CONDITIONAL_STOP_WARNING` 并写清未验证前提与当前结论覆盖范围 |
| `AC-036` | **作用域受限的严格合法上界可证明硬止损**（`synthetic`） | 在已验证合法上界前提下，明确证明范围 $\Pi$（预算、时间/冷却、允许动作、目标配装、基准），半成品 B 在 $\Pi$ 内全部合法可达状态的安全上界重算仍 `<= 当前件 A` | 允许输出 **`HARD_STOP_LOSS(scope = Π)`**，附可追踪上界构造明细与显式声明的证明覆盖范围 $\Pi$ |
| `AC-050` | **多步合法转律修正可达反超反例（`synthetic`，v3 新增）** | 按 [calculation-and-optimization.md](../03-architecture/calculation-and-optimization.md) 第 4.3 节构造：证明范围 $\Pi$ 允许预算 `2` 颗转律石与 `4` 天时间窗口（冷却 `3` 天，允许 2 次合法修正）；第 1 次修正唯一合法上限 `99.20 <= 100.00` 无法反超基准 A，但第 2 次修正可达状态 `101.50 > 100.00` 能够反超 A | **严禁输出覆盖整件装备或覆盖 $\Pi$ 的 `HARD_STOP_LOSS`**；若仅检查单步须降级为 `CONDITIONAL_STOP_WARNING` 并标 `covered_scope="single_next_correction_only"`；若展开完整 2 步可达空间须识别上界 `101.50 > 100.00` 不触发硬止损 |

### F. 双代表流派同契约闭环、成本/基准门禁与系统质量（`AC-037` ~ `AC-044`、`AC-047` ~ `AC-048`、`AC-052` ~ `AC-053`）
| 编号 | 验收场景 | 初始状态与操作 | 期望结果 |
| :--- | :--- | :--- | :--- |
| `AC-037` | **横刀样例（`裂石·钧`）真实闭环模板 + 合成契约验证（v3 修订）** | ① **真实验收（`PENDING_REAL_DATA_CAPTURE`）**：按第 4.1 节横刀真实验收模板补齐实机采样后执行全流程；② **合成契约验证（`synthetic`）**：使用 `tests/fixtures/synthetic/hengdao_jue.json` 验证同契约闭环（含玩家确认单步成本报价、持久化本轮预算与反馈重算） | 合成夹具 100% 通过状态/成本/预算/失效重算契约（绝不标为真实验收通过）；待真实模板实采填入后方可执行真实单步闭环验收 |
| `AC-038` | **会意样例（`鸣金·影/虹`）真实闭环模板 + 合成契约验证（v3 修订）** | ① **真实验收（`PENDING_REAL_DATA_CAPTURE`）**：按第 4.2 节会意真实验收模板补齐实机采样后执行全流程；② **合成契约验证（`synthetic`）**：复用完全同一套状态/规则/数据门禁/规划接口跑通 `tests/fixtures/synthetic/huiyi_mingjin.json`，对照同一带会意+势装备在两流派下的边际差异 | 零引擎分支硬编码；合成夹具 100% 通过跨流派同契约差异验证；待真实模板实采填入后方可执行真实单步闭环验收 |
| `AC-039` | **12 流派 + 自定义合法双武学可配置** | 创建其余 10 流派与 1 组自定义跨属性双武学配装 | 全部成功创建与计算；未验证流派诚实标 `Tier 2 / Tier 3`，不伪装 Tier 1 DPS |
| `AC-040` | **缺失关键规则参数暂停对应付费推荐** | 规则集中 `RULE-016`（五维系数）标 `UNKNOWN`，构造仅靠五维微差驱动的不可逆转律建议 | 引擎暂停该付费推荐，提示需补采五维校准样本，同时不阻断其他确定性功能 |
| `AC-041` | **领域核心独立零框架运行** | 脱离 FastAPI、SQLite、OCR、AI 单独执行 `core` 单元测试 | 100% 通过 |
| `AC-042` | **无 AI 且完全离线运行** | 断网且无任何 API Key 配置运行全量测试 | 100% 通过 |
| `AC-043` | **规则 Schema 与证据隔离校验** | 运行 CI 规则校验脚本检查 `rules/` 与 `tests/fixtures/synthetic/` | 所有生产规则通过 Schema 校验、均绑定登记 `rule_id` 且无 `synthetic` 混入 |
| `AC-044` | **关键路径 Playwright E2E** | 浏览器实跑（合成夹具）：建角（横刀+会意）→ 录装备/消歧 → 设本轮预算与单步报价 → 拿单步建议 → 填结果 → 校验失效、剩余预算延续与重算 | 端到端通过 |
| `AC-047` | **单步成本未知暂停付费建议（v3 新增）** | **初始**：115 阶金装第 3 槽调律无已验证规则成本（`RULE-014` 待采），且玩家未录入匹配的 `PLAYER_CONFIRMED_QUOTE`（另造一个等阶/槽位不匹配的旧报价验证防串用）。<br>**操作**：请求单步培养规划、免费换装/切换已解锁套装、以及素材保护过滤 | ① 付费调律建议被暂停，返回 `BLOCKED_COST_UNKNOWN` 并列明需从游戏内界面确认的成本字段与适用范围，严禁编造「花多少」；② 误配槽位/等阶的旧报价不被静默复用；③ 零消耗换装、已解锁套装切换、属性差量与素材保护过滤 100% 正常执行 |
| `AC-048` | **`DELTA_ONLY` 基准面板缺失降级与暂停（v3 新增）** | **初始**：角色仅有当前穿戴 8 件与候选装备（无任何 `BaseStatSnapshot` 基准面板），预算与单步成本报价均已提供。<br>**操作**：请求属性对比、套装变化、素材保护检查，以及依赖有效精准 100% 上限与百暴挤占边际收益的付费调律排序 | ① 确定性属性差量（如 `Δ最大外功`、`Δ白精准`）、2/4 件套激活变化与 8 条素材保护过滤 100% 正常输出；② 所有依赖绝对精准上限/三率溢出/百暴挤占/绝对边际收益的判断返回结构化 `pending_verification_reasons`（如 `MISSING_BASELINE_PANEL_PRECISION`）并暂停受影响的付费排序建议，提示补录完整面板或「角色详情」局部实测基准 |
| `AC-052` | **局部面板截断值不足以证明溢出/降档反例（`synthetic`，Sprint 1.3 实现）** | 按 [calculation-and-optimization.md](../03-architecture/calculation-and-optimization.md) 第 1 节构造两套合成面板（`r=1.0`）：面板甲（白精准 `1.36`，上限前 `100.5%`）与面板乙（白精准 `1.48`，上限前 `106.5%`），二者在游戏内局部显示均为截断后的有效精准 **`100%`**。<br>**操作**：① 仅向引擎提供截断显示值 `100%`（无上限前白值），请求评估卸下/替换一条 `-6%` 白精准词条后是否仍达标；② 补齐白精准后对两面板分别重算 | ① 仅提供截断显示 `100%` 时，**禁止给出“减精准后仍达标/存在精准溢出”的降档建议**，返回 `pending_verification_reasons=["CLAMPED_EFFECTIVE_PRECISION_CANNOT_PROVE_OVERFLOW"]`；② 补齐上限前白精准后，准确区分面板甲降为 `97.5% < 100%`（不达标）而面板乙仍为截断 `100%`（达标） |
| `AC-053` | **玩家确认单步报价绑定装备实体与修订（Sprint 1.3 实现）** | **初始**：115 阶金装头盔 `E1`（`revision_id=rev_1`）与同等阶/同品质/同槽位头盔 `E2`（`revision_id=rev_a`），均待调第 3 槽；玩家仅为 `E1@rev_1` 录入了 `PLAYER_CONFIRMED_QUOTE`。<br>**操作**：① 请求对 `E2` 规划第 3 槽调律；② 对 `E1` 执行一次影响报价的状态变更（如调律第 3 槽或重置使修订变为 `rev_2`）后，再次请求对 `E1` 规划付费操作；③ 另验证 `VERIFIED_RULE_TABLE` 仍按全局规格键匹配 | ① `E2` **禁止沿用** `E1` 的玩家报价，返回 `BLOCKED_COST_UNKNOWN`；② `E1` 修订变更为 `rev_2` 后原 `rev_1` 报价自动失效（`BLOCKED_COST_QUOTE_STALE`），必须重新确认方可放行；③ 若存在对应版本已验证的 `VERIFIED_RULE_TABLE`，其全局规则匹配逻辑独立正常工作 |

---

## 4. 横刀与会意真实单步调律闭环验收模板（`PENDING_REAL_DATA_CAPTURE`）与合成契约对照

> **诚实声明**：截至 Phase 0 v3，仓库尚无实机采集的国服 115 阶一手样本，**严禁在文档或测试中编造真实游戏数值或宣称真实验收通过**。以下模板定义了 `AC-037` 与 `AC-038` 的完整真实验收数据结构（`<待游戏内实采填写>` 占位字段须按 [rules-evidence-registry.md](../02-research/rules-evidence-registry.md) 第 4 节采样清单从国服实机脱敏采集后填入）；Phase 1 早期先以 `tests/fixtures/synthetic/` 独立合成夹具验证完全相同的流程契约。

### 4.1 真实验收模板 A：横刀代表（`裂石·钧` · 会心体系，对应 `AC-037`）
- **当前验收数据状态**：`PENDING_REAL_DATA_CAPTURE`（待实采）
- **固定验收字段清单**：
  1. **服务器与游戏版本**：`CN / 2.9.5B / 115 阶`（采集日期：`<YYYY-MM-DD>`）
  2. **基准面板（脱敏实采）**：角色详情页总小/大外攻、总属攻、白精准/会心/会意及官方展示的最终生效精准/会心/会意概率、外功穿透、五维实值（`<待游戏内实采填写>`，模式：`DERIVED_BASE` 或明确标注 `PARTIAL_BASELINE` 覆盖字段）
  3. **当前生效配装（10 槽）**：含横刀主武 + 副武、环、佩、冠/胸/胫/腕、弓诀各件 `origin_tier → current_tier`、已解锁套装 `unlocked_set_ids` 与本配装选用 `selected_set_id`、及已毕业/保留标记（`<待游戏内实采填写>`）
  4. **候选装备（至少 2 件以验证动态重算）**：标明部位、品质、等阶、当前已调词条、`transmute_status`、`transmute_history_completeness`、`cooldown_evidence` 与待调目标槽位（`<待游戏内实采填写>`）
  5. **资源库存、最低保留量与本轮预算**：律准石/妙音石、转律石、传律石、通宝与合法素材装备池的 `quantity`、`safety_floor`，以及当前 `ACTIVE` 会话的 `initial_budget`（`<待游戏内实采填写>`）
  6. **游戏内确认的单步成本报价（`PLAYER_CONFIRMED_QUOTE`）**：从游戏内调律/转律界面直接读取的本次实际消耗数量，显式标注 `source = "PLAYER_CONFIRMED_IN_GAME_QUOTE"` 与适用范围 `(CN, 2.9.5B, tier=115, rarity=gold, slot_type=<部位>, target_slot_index=<槽位>, operation_type=<操作>)`（`<待游戏内实采填写>`）
  7. **预期单步建议**：明确「先调哪件、花多少（与报价一致）、预期合法情景区间、止损判定（含证明覆盖范围）或 `HOLD`/缺失参数降级原因」
  8. **玩家游戏内实际结果**：操作后游戏内真实新出词条类型与数值（`<待实机操作后填写>`）
  9. **实际扣除记录**：携带唯一 `idempotency_key` 提交真实材料与素材消耗，核验库存 `quantity` 与本轮 `spent_in_session` 同步原子扣减、`remaining_budget` 精确递减
  10. **旧计划失效验证**：`characters.state_version` 递增 +1，原 `DecisionPlan` 自动标记 `STALE`
  11. **重算后的预期变化**：在新完整状态与同一轮 `remaining_budget` 上重算，验证目标词条边际收益已刷新（如补齐精准后不再继续追精准，或未达预期后转向候选 B，或剩余预算归零后停止推荐消耗该材料）

### 4.2 真实验收模板 B：会意代表（`鸣金·影` 或 `鸣金·虹` · 会意体系，对应 `AC-038`）
- **当前验收数据状态**：`PENDING_REAL_DATA_CAPTURE`（待实采）
- **固定验收字段清单**：与 4.1 节完全一致的 11 项结构（版本、基准面板、当前 10 槽配装含已解锁套装选择、至少 2 件候选装备含可跨流派对照的共测词条件、库存/保留量/本轮预算、游戏内确认的单步成本报价 `PLAYER_CONFIRMED_QUOTE`、预期单步建议、游戏内实际结果、实扣与本轮余额更新、旧计划 `STALE` 失效、重算后的预期变化），并**额外核验**：
  - 复用与横刀样例**100% 相同的引擎接口、规则校验器、数据门禁与规划契约**（零流派硬编码分支）；
  - 同一件含「会意率 + 势」词条的装备在横刀样例与会意样例下按数据驱动规则产出可解释的差异边际收益（且不触发越界误剪枝）。

### 4.3 真实样例验收 vs 合成契约验证对照表
| 对比维度 | 合成契约验证（`tests/fixtures/synthetic/`） | 真实样例验收（4.1 / 4.2 实采模板） |
| :--- | :--- | :--- |
| **数据来源与标识** | 人工构造测试夹具，强制带 `"synthetic": true` | 玩家在国服 2.9.5B / 115 阶实机采集并脱敏登记 |
| **当前状态** | Phase 1 Sprint 1.3/1.4 立即自动化运行 | **`PENDING_REAL_DATA_CAPTURE`**（未采集前严禁宣称通过） |
| **验证目的** | 验证引擎状态机、成本/基准/转律门禁、本轮预算持久化、完整重算与止损证明契约 | 验证真实 115 阶游戏面板、套装、实机报价、词条结果与真实玩家体验闭环 |
| **禁止混用红线** | 严禁进入 `rules/` 生产规则库或充当真实游戏数值依据 | 严禁把未脱敏截图/角色 ID 提交至 Git |
