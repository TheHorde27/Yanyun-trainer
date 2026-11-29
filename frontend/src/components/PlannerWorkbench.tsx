import { useEffect, useState } from "react";
import { ApiClientError, api } from "../api";
import type {
  CharacterWorkspace,
  FeedbackReceipt,
  PlanResponse,
} from "../types";

interface PlannerWorkbenchProps {
  workspace: CharacterWorkspace;
  plan: PlanResponse | null;
  loadingPlan: boolean;
  onRefreshPlan: () => Promise<void>;
  onFeedbackCommitted: (receipt: FeedbackReceipt) => Promise<void>;
  onGoImportManual: () => void;
  onScreenshotFile: (file: File | Blob, filename: string) => Promise<void>;
}

interface ProtectedPromptState {
  equipmentId: string;
  protectionReasons: string[];
  referencedLoadouts: string[];
  pendingPayload: Record<string, unknown>;
}

interface SessionPromptState {
  candidateSessionIds: string[];
  activeSessionId: string | null;
  pendingPayload: Record<string, unknown>;
}

function makeKey(): string {
  return `FB_${Date.now().toString(36).toUpperCase()}_${Math.random().toString(36).slice(2, 6).toUpperCase()}`;
}

export function PlannerWorkbench({
  workspace,
  plan,
  loadingPlan,
  onRefreshPlan,
  onFeedbackCommitted,
  onGoImportManual,
  onScreenshotFile,
}: PlannerWorkbenchProps) {
  const activeEquipments = workspace.equipments.filter((e) => e.lifecycle_status === "IN_INVENTORY");

  const [idempotencyKey, setIdempotencyKey] = useState(makeKey);
  const [boundPlanId, setBoundPlanId] = useState<string | null>(null);
  const [actionType, setActionType] = useState("TUNE_NEXT_SLOT");
  const [targetEqId, setTargetEqId] = useState("");
  const [affixStatId, setAffixStatId] = useState("precision_rate");
  const [affixValue, setAffixValue] = useState("12");
  const [affixUnit, setAffixUnit] = useState("percent");
  const [affixSlotIndex, setAffixSlotIndex] = useState("3");
  const [tunedCount, setTunedCount] = useState("3");

  const [spendResource, setSpendResource] = useState("lvzhun_stone");
  const [spendStockTier, setSpendStockTier] = useState("115");
  const [spendAmount, setSpendAmount] = useState("2");
  const [spendBudgetTier, setSpendBudgetTier] = useState("");

  const [consumedFodderId, setConsumedFodderId] = useState("");
  const [consumedLifecycle, setConsumedLifecycle] = useState<"CONSUMED_AS_MATERIAL" | "DISMANTLED">(
    "CONSUMED_AS_MATERIAL",
  );
  const [consumedBudgetTier, setConsumedBudgetTier] = useState("");

  const [sessionChoice, setSessionChoice] = useState<string>("");
  const [notes, setNotes] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [lastReceipt, setLastReceipt] = useState<FeedbackReceipt | null>(null);
  const [feedbackError, setFeedbackError] = useState<string | null>(null);
  const [protectedModal, setProtectedModal] = useState<ProtectedPromptState | null>(null);
  const [sessionModal, setSessionModal] = useState<SessionPromptState | null>(null);

  // Sync convenient defaults when plan or workspace updates
  useEffect(() => {
    if (workspace.active_session) {
      setSessionChoice(workspace.active_session.session_id);
    } else if (workspace.sessions.length > 0) {
      setSessionChoice(workspace.sessions[workspace.sessions.length - 1].session_id);
    } else {
      setSessionChoice("__OUT_OF_SESSION__");
    }
  }, [workspace.character.character_id, workspace.active_session?.session_id]);

  useEffect(() => {
    if (!plan?.primary_action) return;
    const act = plan.primary_action;
    setBoundPlanId(plan.plan_id ?? null);
    setActionType(act.action_type);
    setTargetEqId(act.target_equipment_id);
    if (act.target_slot_index !== null) {
      setAffixSlotIndex(String(act.target_slot_index));
      setTunedCount(String(act.target_slot_index));
    }
    if (act.scenarios.length > 0) {
      const topSc = act.scenarios[0];
      setAffixStatId(topSc.rolled_stat_id);
      const isPct =
        topSc.rolled_stat_id.includes("rate") || topSc.rolled_stat_id.includes("dmg");
      setAffixUnit(isPct ? "percent" : "flat");
      setAffixValue(
        isPct && topSc.rolled_value <= 1.0
          ? String(Number((topSc.rolled_value * 100).toFixed(2)))
          : String(topSc.rolled_value),
      );
    }
    const matAlloc = act.cost_allocations.find((a) => a.resource_code !== "fodder_equipment");
    if (matAlloc) {
      setSpendResource(matAlloc.resource_code);
      setSpendStockTier(matAlloc.stock_tier_scope ?? matAlloc.operation_tier_scope);
      setSpendAmount(String(matAlloc.required_amount));
      setSpendBudgetTier(matAlloc.matched_budget_tier_scope ?? "");
    }
    const fodderAlloc = act.cost_allocations.find((a) => a.resource_code === "fodder_equipment");
    if (fodderAlloc && fodderAlloc.eligible_fodder_ids.length > 0) {
      setConsumedFodderId(fodderAlloc.eligible_fodder_ids[0]);
      setConsumedBudgetTier(fodderAlloc.matched_budget_tier_scope ?? "");
      if (!matAlloc) setSpendAmount("0");
    }
  }, [plan?.plan_id]);

  const buildPayload = (overrides?: {
    forceProtected?: boolean;
    sessionChoiceOverride?: string;
  }): Record<string, unknown> => {
    const effSession = overrides?.sessionChoiceOverride ?? sessionChoice;
    let attributionMode = "EXPLICIT_SESSION";
    let targetSessionId: string | null = effSession || null;
    if (effSession === "__OUT_OF_SESSION__") {
      attributionMode = "OUT_OF_SESSION_BACKFILL";
      targetSessionId = null;
    } else if (effSession === "__AUTO__") {
      attributionMode = "EXPLICIT_SESSION";
      targetSessionId = null;
    }

    const amt = Number(spendAmount || 0);
    const spends =
      amt > 0
        ? [
            {
              resource_code: spendResource,
              tier_scope: spendStockTier,
              amount: amt,
              budget_tier_scope: spendBudgetTier || null,
            },
          ]
        : [];

    const consumed = consumedFodderId
      ? [
          {
            equipment_id: consumedFodderId,
            target_lifecycle: consumedLifecycle,
            force_record_protected_consumption: Boolean(overrides?.forceProtected),
            budget_tier_scope: consumedBudgetTier || null,
          },
        ]
      : [];

    const mutation =
      targetEqId && actionType !== "DISMANTLE_EQUIPMENT" && actionType !== "MANUAL_ADJUSTMENT"
        ? {
            equipment_id: targetEqId,
            append_affixes: affixStatId
              ? [
                  {
                    position_kind: "TUNED",
                    slot_index: Number(affixSlotIndex || 1),
                    stat_id: affixStatId,
                    value: Number(affixValue || 0),
                    unit: affixUnit,
                    is_transmuted: false,
                  },
                ]
              : [],
            tuned_count: tunedCount ? Number(tunedCount) : null,
          }
        : null;

    return {
      idempotency_key: idempotencyKey.trim(),
      action_type: actionType,
      attribution_mode: attributionMode,
      target_session_id: targetSessionId,
      plan_id: boundPlanId,
      target_equipment_mutation: mutation,
      consumed_equipments: consumed,
      resource_spends: spends,
      notes,
    };
  };

  const executeFeedback = async (payload: Record<string, unknown>) => {
    setSubmitting(true);
    setFeedbackError(null);
    try {
      const receipt = await api.submitFeedback(workspace.character.character_id, payload);
      setLastReceipt(receipt);
      setProtectedModal(null);
      setSessionModal(null);
      await onFeedbackCommitted(receipt);
    } catch (err) {
      if (err instanceof ApiClientError) {
        if (err.code === "PROTECTED_ASSET_CONFIRMATION_REQUIRED") {
          setProtectedModal({
            equipmentId: String(err.details.equipment_id ?? consumedFodderId),
            protectionReasons: (err.details.protection_reasons as string[]) ?? [],
            referencedLoadouts: (err.details.referenced_loadout_ids as string[]) ?? [],
            pendingPayload: payload,
          });
          return;
        }
        if (err.code === "SESSION_ATTRIBUTION_REQUIRED") {
          setSessionModal({
            candidateSessionIds: (err.details.candidate_session_ids as string[]) ?? [],
            activeSessionId: (err.details.active_session_id as string | null) ?? null,
            pendingPayload: payload,
          });
          return;
        }
        setFeedbackError(`[${err.code}] ${err.message}`);
      } else {
        setFeedbackError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setSubmitting(false);
    }
  };

  const breakdownEntries = plan ? Object.entries(plan.resource_budget_breakdown) : [];

  return (
    <div className="stack" data-testid="planner-workbench">
      {/* Home Quick Entry: Passive Screenshot Paste/Upload OR Pure Manual Entry */}
      <div className="dropzone" data-testid="home-quick-entry">
        <div>
          <strong>快速开始：贴图或手录装备 → 获取单步建议 → 回填游戏内实际结果</strong>
          <div className="muted">
            直接按 <code>Ctrl+V</code> 粘贴装备详情图、点击上传截图，或进入完整手录表单。
          </div>
        </div>
        <div className="row">
          <label className="btn btn-primary" style={{ cursor: "pointer" }}>
            粘贴 / 上传装备截图
            <input
              type="file"
              accept="image/*"
              data-testid="home-screenshot-input"
              style={{ display: "none" }}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) {
                  void onScreenshotFile(file, file.name);
                  e.target.value = "";
                }
              }}
            />
          </label>
          <button
            type="button"
            className="btn"
            data-testid="btn-home-manual-entry"
            onClick={onGoImportManual}
          >
            纯手动录入装备
          </button>
          <button
            type="button"
            className="btn btn-gold"
            disabled={loadingPlan}
            data-testid="btn-run-plan"
            onClick={() => void onRefreshPlan()}
          >
            {loadingPlan ? "正在计算..." : "重新生成单步建议"}
          </button>
        </div>
      </div>

      {/* Active Session & Separated 3-Column Resource Ledger */}
      <div className="card" data-testid="session-budget-ledger">
        <div className="card-header">
          <h2 className="card-title">当前本轮培养预算与三口径资源账目</h2>
          {workspace.active_session ? (
            <span className="pill pill-ok">
              ACTIVE 轮次：{workspace.active_session.session_id}（{workspace.active_session.goal_summary || "进行中"}）
            </span>
          ) : (
            <span className="pill pill-danger">无 ACTIVE 培养轮次（付费材料与素材建议已自动暂停）</span>
          )}
        </div>
        {breakdownEntries.length > 0 ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>资源@等阶</th>
                  <th>库存总量</th>
                  <th>最低保留量</th>
                  <th>可动用库存（来源）</th>
                  <th>匹配预算条目</th>
                  <th>本轮剩余额度</th>
                  <th>有效可用上限</th>
                </tr>
              </thead>
              <tbody>
                {breakdownEntries.map(([key, row]) => (
                  <tr key={key}>
                    <td className="mono">{key}</td>
                    <td>{row.stock_quantity}</td>
                    <td>{row.safety_floor}</td>
                    <td>
                      {row.stock_above_floor}{" "}
                      <span className="muted">({row.stock_tier_scope ?? "无"})</span>
                    </td>
                    <td className="mono">
                      {row.matched_budget_tier_scope ? `${key.split("@")[0]}@${row.matched_budget_tier_scope}` : "未授权"}
                    </td>
                    <td>{row.session_remaining_budget ?? "-"}</td>
                    <td>
                      <strong>{row.effective_available}</strong>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted" style={{ margin: 0 }}>
            暂未配置资源库存或本轮预算，请前往「库存、轮次与报价」标签配置。
          </p>
        )}
      </div>

      {/* Single-Step Recommendation Card */}
      {plan && (
        <div className="card" data-testid="recommendation-card">
          <div className="card-header">
            <div className="row">
              <h2 className="card-title">单步培养决策建议卡</h2>
              <span
                data-testid="recommendation-kind-badge"
                className={`pill ${
                  plan.recommendation_kind === "PAID_SINGLE_STEP"
                    ? "pill-ok"
                    : plan.recommendation_kind === "FREE_LOADOUT_SWAP"
                      ? "pill-info"
                      : "pill-warn"
                }`}
              >
                {plan.recommendation_kind}
              </span>
              <span className={`pill ${plan.is_synthetic_model ? "pill-warn" : "pill-info"}`}>
                {plan.is_synthetic_model
                  ? "SYNTHETIC 合成契约演示"
                  : `真实档案门禁（${plan.real_sample_status}）`}
              </span>
            </div>
            <span className="mono muted">
              plan_id={plan.plan_id?.slice(0, 13) ?? "-"} | state_version={plan.state_version}
            </span>
          </div>

          {/* Summary lines */}
          <div className="stack" style={{ marginBottom: 12 }}>
            {plan.summary_lines.map((line, i) => (
              <div key={i} className="alert alert-info">
                {line}
              </div>
            ))}
          </div>

          {/* PAID_SINGLE_STEP Concrete Details */}
          {plan.primary_action && (
            <div className="stack" data-testid="primary-action-details">
              <div className="grid-3">
                <div className="alert">
                  <div className="muted">目标装备与操作</div>
                  <strong>{plan.primary_action.target_equipment_name}</strong>
                  <div className="mono muted">
                    {plan.primary_action.target_equipment_id} · {plan.primary_action.action_type} · 槽位{" "}
                    {plan.primary_action.target_slot_index ?? "-"}
                  </div>
                </div>
                <div className="alert">
                  <div className="muted">单步成本与报价来源</div>
                  <strong className="mono">{JSON.stringify(plan.primary_action.costs)}</strong>
                  <div className="muted">
                    来源：{plan.primary_action.cost_source ?? "-"}（报价ID：
                    {plan.primary_action.cost_quote_id ?? "-"}）
                  </div>
                </div>
                <div className="alert">
                  <div className="muted">止损判定与覆盖范围</div>
                  <strong>
                    {plan.primary_action.stop_loss_verdict?.status ?? "无止损拦截"}
                  </strong>
                  <div className="muted">
                    {plan.primary_action.stop_loss_verdict?.explanation ?? ""}
                  </div>
                </div>
              </div>

              {/* Explicit Stock Source vs Matched Budget Entry */}
              {plan.primary_action.cost_allocations.length > 0 && (
                <div data-testid="cost-allocations-table">
                  <strong>扣减与预算归属明细（库存来源 / 操作等阶 / 匹配额度）</strong>
                  <div className="table-wrap" style={{ marginTop: 6 }}>
                    <table>
                      <thead>
                        <tr>
                          <th>资源</th>
                          <th>所需数量</th>
                          <th>操作适用等阶</th>
                          <th>实际库存来源</th>
                          <th>匹配本轮额度</th>
                          <th>可用未受保护素材</th>
                        </tr>
                      </thead>
                      <tbody>
                        {plan.primary_action.cost_allocations.map((al, idx) => (
                          <tr key={idx}>
                            <td className="mono">{al.resource_code}</td>
                            <td>{al.required_amount}</td>
                            <td className="mono">{al.operation_tier_scope}</td>
                            <td className="mono" data-testid={`alloc-stock-${idx}`}>
                              {al.stock_tier_scope
                                ? `${al.resource_code}@${al.stock_tier_scope}`
                                : "无"}
                            </td>
                            <td className="mono" data-testid={`alloc-budget-${idx}`}>
                              {al.matched_budget_tier_scope
                                ? `${al.resource_code}@${al.matched_budget_tier_scope}`
                                : "未授权"}
                            </td>
                            <td className="mono">
                              {al.eligible_fodder_ids.length > 0
                                ? al.eligible_fodder_ids.join(", ")
                                : "-"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Legal Outcome Scenarios */}
              {plan.primary_action.scenarios.length > 0 && (
                <div>
                  <strong>合法结果情景展开（{plan.primary_action.probability_disclaimer}）</strong>
                  <div className="table-wrap" style={{ marginTop: 6 }}>
                    <table>
                      <thead>
                        <tr>
                          <th>情景</th>
                          <th>新加权评分</th>
                          <th>净收益 Δ</th>
                          <th>条件分支建议</th>
                        </tr>
                      </thead>
                      <tbody>
                        {plan.primary_action.scenarios.map((sc, i) => (
                          <tr key={i}>
                            <td>{sc.label}</td>
                            <td>{sc.new_weighted_score.toFixed(2)}</td>
                            <td>{sc.delta_score >= 0 ? `+${sc.delta_score.toFixed(2)}` : sc.delta_score.toFixed(2)}</td>
                            <td>{sc.next_step_branch}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* FREE_LOADOUT_SWAP Concrete Read-Only Swap List */}
          {plan.free_swap_changes.length > 0 && (
            <div style={{ marginTop: 12 }} data-testid="free-swap-table">
              <div className="row" style={{ marginBottom: 6 }}>
                <strong>可执行零消耗换装/换套清单（只读建议，未改写当前配装）</strong>
                <span className="pill pill-info">
                  搜索保证：{plan.free_swap_optimality_guarantee ?? "-"} | 预计提升{" "}
                  {plan.free_swap_delta !== null ? `+${plan.free_swap_delta.toFixed(2)}` : "-"}
                </span>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>槽位</th>
                      <th>变更类型</th>
                      <th>当前穿戴 [套装]</th>
                      <th>建议换装 [选用套装]</th>
                    </tr>
                  </thead>
                  <tbody>
                    {plan.free_swap_changes.map((ch) => (
                      <tr key={ch.slot_key}>
                        <td className="mono">{ch.slot_key}</td>
                        <td>{ch.change_kind}</td>
                        <td>
                          {ch.current_equipment_name ?? "空槽"} ({ch.current_equipment_id ?? "-"}) [
                          {ch.current_selected_set_id ?? "无"}]
                        </td>
                        <td>
                          <strong>{ch.recommended_equipment_name}</strong> (
                          {ch.recommended_equipment_id}) [{ch.recommended_selected_set_id ?? "无"}]
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Blocked Actions & Verification Gate Prompts */}
          {plan.blocked_actions.length > 0 && (
            <div style={{ marginTop: 12 }} data-testid="blocked-actions-section">
              <strong>被门禁暂停 / 待核对的候选动作（{plan.blocked_actions.length}）</strong>
              <div className="table-wrap" style={{ marginTop: 6 }}>
                <table>
                  <thead>
                    <tr>
                      <th>候选装备</th>
                      <th>动作</th>
                      <th>暂停原因码</th>
                      <th>核对提示</th>
                    </tr>
                  </thead>
                  <tbody>
                    {plan.blocked_actions.map((blk) => (
                      <tr key={blk.action_id}>
                        <td>
                          {blk.target_equipment_name}
                          <div className="mono muted">{blk.target_equipment_id}</div>
                        </td>
                        <td className="mono">{blk.action_type}</td>
                        <td className="mono">{blk.blocking_reasons.join(", ")}</td>
                        <td>{blk.verification_prompts.join("；")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Action Feedback & Auto-Replan Panel */}
      <div className="grid-2">
        <div className="card" data-testid="feedback-panel">
          <div className="card-header">
            <h2 className="card-title">回填游戏内实际结果并自动重算</h2>
            <button
              type="button"
              className="btn btn-sm"
              data-testid="btn-new-idempotency-key"
              onClick={() => {
                setIdempotencyKey(makeKey());
                setBoundPlanId(plan?.plan_id ?? null);
              }}
            >
              生成新幂等键
            </button>
          </div>

          <div className="form-grid">
            <div className="field">
              <label htmlFor="fb-key">幂等键 (idempotency_key，同键重试只入账一次)</label>
              <input
                id="fb-key"
                data-testid="fb-idempotency-key"
                value={idempotencyKey}
                onChange={(e) => setIdempotencyKey(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="fb-action">实际执行动作</label>
              <select
                id="fb-action"
                data-testid="fb-action-type"
                value={actionType}
                onChange={(e) => setActionType(e.target.value)}
              >
                <option value="TUNE_NEXT_SLOT">TUNE_NEXT_SLOT（调律下一槽）</option>
                <option value="FIRST_TRANSMUTE">FIRST_TRANSMUTE（首次转律）</option>
                <option value="TRANSMUTE_CORRECTION">TRANSMUTE_CORRECTION（转律修正）</option>
                <option value="DISMANTLE_EQUIPMENT">DISMANTLE_EQUIPMENT（分解装备）</option>
                <option value="MANUAL_ADJUSTMENT">MANUAL_ADJUSTMENT（手动校准扣账）</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="fb-target-eq">实际培养装备</label>
              <select
                id="fb-target-eq"
                data-testid="fb-target-eq"
                value={targetEqId}
                onChange={(e) => setTargetEqId(e.target.value)}
              >
                <option value="">（无目标装备变更）</option>
                {activeEquipments.map((e) => (
                  <option key={e.equipment_id} value={e.equipment_id}>
                    {e.name} ({e.current_tier}阶 · {e.equipment_id})
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="fb-session">归属培养轮次（支持延迟归属）</label>
              <select
                id="fb-session"
                data-testid="fb-session-select"
                value={sessionChoice}
                onChange={(e) => setSessionChoice(e.target.value)}
              >
                {workspace.sessions.map((s) => (
                  <option key={s.session_id} value={s.session_id}>
                    [{s.status}] {s.session_id}（{s.goal_summary || "无说明"}）
                  </option>
                ))}
                <option value="__OUT_OF_SESSION__">轮次外历史补录 (OUT_OF_SESSION_BACKFILL)</option>
                <option value="__AUTO__">留空（触发自动归属校验）</option>
              </select>
            </div>
          </div>

          {/* Rolled Affix Inputs */}
          {actionType !== "DISMANTLE_EQUIPMENT" && actionType !== "MANUAL_ADJUSTMENT" && (
            <div className="form-grid" style={{ marginTop: 10 }}>
              <div className="field">
                <label htmlFor="fb-stat">实际新出词条</label>
                <input
                  id="fb-stat"
                  data-testid="fb-affix-stat"
                  value={affixStatId}
                  onChange={(e) => setAffixStatId(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="fb-val">实际词条数值</label>
                <input
                  id="fb-val"
                  data-testid="fb-affix-value"
                  type="number"
                  step="0.1"
                  value={affixValue}
                  onChange={(e) => setAffixValue(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="fb-unit">单位</label>
                <select id="fb-unit" value={affixUnit} onChange={(e) => setAffixUnit(e.target.value)}>
                  <option value="percent">percent</option>
                  <option value="flat">flat</option>
                  <option value="ratio">ratio</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="fb-slot">新槽位 / 调律总数</label>
                <div className="row">
                  <input
                    id="fb-slot"
                    type="number"
                    style={{ width: 70 }}
                    value={affixSlotIndex}
                    onChange={(e) => setAffixSlotIndex(e.target.value)}
                  />
                  <input
                    type="number"
                    style={{ width: 70 }}
                    data-testid="fb-tuned-count"
                    value={tunedCount}
                    onChange={(e) => setTunedCount(e.target.value)}
                  />
                </div>
              </div>
            </div>
          )}

          {/* Material Spend (Separated Stock Source vs Budget Tier) */}
          <div className="form-grid" style={{ marginTop: 10 }}>
            <div className="field">
              <label htmlFor="fb-res">实耗材料</label>
              <select
                id="fb-res"
                data-testid="fb-spend-resource"
                value={spendResource}
                onChange={(e) => setSpendResource(e.target.value)}
              >
                <option value="lvzhun_stone">律准石 (lvzhun_stone)</option>
                <option value="transmute_stone">转律石 (transmute_stone)</option>
                <option value="chuanlv_stone">传律石 (chuanlv_stone)</option>
                <option value="miaoyin_stone">妙音石 (miaoyin_stone)</option>
                <option value="tongbao">通宝 (tongbao)</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="fb-stock-tier">实扣库存来源等阶</label>
              <select
                id="fb-stock-tier"
                data-testid="fb-spend-stock-tier"
                value={spendStockTier}
                onChange={(e) => setSpendStockTier(e.target.value)}
              >
                <option value="115">115</option>
                <option value="110">110</option>
                <option value="ALL">ALL（通用库存）</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="fb-amt">实耗数量</label>
              <input
                id="fb-amt"
                data-testid="fb-spend-amount"
                type="number"
                min={0}
                value={spendAmount}
                onChange={(e) => setSpendAmount(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="fb-b-tier">归属预算条目（可选）</label>
              <select
                id="fb-b-tier"
                data-testid="fb-spend-budget-tier"
                value={spendBudgetTier}
                onChange={(e) => setSpendBudgetTier(e.target.value)}
              >
                <option value="">自动按操作等阶匹配</option>
                <option value="115">115</option>
                <option value="110">110</option>
                <option value="ALL">ALL</option>
              </select>
            </div>
          </div>

          {/* Concrete Consumed Fodder Equipment Selector */}
          <div className="form-grid" style={{ marginTop: 10 }}>
            <div className="field">
              <label htmlFor="fb-fodder">实际消耗/分解素材装备（可选）</label>
              <select
                id="fb-fodder"
                data-testid="fb-consumed-fodder"
                value={consumedFodderId}
                onChange={(e) => setConsumedFodderId(e.target.value)}
              >
                <option value="">（本次未消耗装备）</option>
                {activeEquipments.map((e) => (
                  <option key={e.equipment_id} value={e.equipment_id}>
                    {e.name} [{e.current_tier}阶]{" "}
                    {e.eligible_as_fodder ? "· 可用素材" : `· 受保护(${e.material_protection_reasons[0] ?? "保护"})`}
                  </option>
                ))}
              </select>
            </div>
            {consumedFodderId && (
              <>
                <div className="field">
                  <label htmlFor="fb-life">去向状态</label>
                  <select
                    id="fb-life"
                    value={consumedLifecycle}
                    onChange={(e) =>
                      setConsumedLifecycle(
                        e.target.value as "CONSUMED_AS_MATERIAL" | "DISMANTLED",
                      )
                    }
                  >
                    <option value="CONSUMED_AS_MATERIAL">作为素材消耗 (CONSUMED_AS_MATERIAL)</option>
                    <option value="DISMANTLED">游戏内已分解 (DISMANTLED)</option>
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="fb-f-btier">素材预算归属（按实际素材等阶）</label>
                  <select
                    id="fb-f-btier"
                    value={consumedBudgetTier}
                    onChange={(e) => setConsumedBudgetTier(e.target.value)}
                  >
                    <option value="">自动按实际素材等阶</option>
                    <option value="115">115</option>
                    <option value="110">110</option>
                    <option value="ALL">ALL</option>
                  </select>
                </div>
              </>
            )}
            <div className="field">
              <label htmlFor="fb-notes">备注</label>
              <input
                id="fb-notes"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="如：第3槽实出精准率"
              />
            </div>
          </div>

          <div className="row" style={{ marginTop: 12 }}>
            <button
              type="button"
              className="btn btn-primary"
              disabled={submitting}
              data-testid="btn-submit-feedback"
              onClick={() => void executeFeedback(buildPayload())}
            >
              {submitting ? "正在提交..." : "提交实际结果并重算"}
            </button>
          </div>

          {lastReceipt && (
            <div className="alert alert-ok" style={{ marginTop: 10 }} data-testid="feedback-receipt">
              <strong>
                {lastReceipt.replayed
                  ? "幂等重放回执（replayed=true，零重复扣减）"
                  : "反馈已原子入账并触发重算"}
              </strong>
              <div className="mono">
                feedback_id={lastReceipt.feedback_id} | new_state_version=
                {lastReceipt.new_state_version} | 失效旧计划数=
                {lastReceipt.invalidated_plan_ids.length}
              </div>
              {lastReceipt.overspent_warnings.length > 0 && (
                <div className="alert alert-warn" style={{ marginTop: 6 }}>
                  {lastReceipt.overspent_warnings.join("；")}
                </div>
              )}
            </div>
          )}
          {feedbackError && (
            <div className="alert alert-danger" style={{ marginTop: 10 }} data-testid="feedback-error">
              {feedbackError}
            </div>
          )}
        </div>

        {/* Plan History & STALE Invalidation Log */}
        <div className="card" data-testid="plan-history">
          <div className="card-header">
            <h2 className="card-title">规划历史与旧计划失效状态（STALE 联动）</h2>
            <span className="pill pill-muted">当前 state_version={workspace.character.state_version}</span>
          </div>
          {workspace.plans.length > 0 ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>状态</th>
                    <th>版本</th>
                    <th>计划 ID</th>
                    <th>摘要</th>
                  </tr>
                </thead>
                <tbody>
                  {workspace.plans.slice(0, 8).map((p) => (
                    <tr key={p.plan_id}>
                      <td>
                        <span
                          className={`pill ${
                            p.effective_status === "ACTIVE" ? "pill-ok" : "pill-warn"
                          }`}
                        >
                          {p.effective_status}
                        </span>
                      </td>
                      <td className="mono">v{p.state_version}</td>
                      <td className="mono">{p.plan_id.slice(0, 12)}</td>
                      <td>{p.summary}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted">尚未生成历史规划记录。</p>
          )}
        </div>
      </div>

      {/* Protected Asset Red Strong Confirmation Modal (AC-028) */}
      {protectedModal && (
        <div className="modal-backdrop" data-testid="protected-confirm-modal">
          <div className="modal-box">
            <h3 style={{ marginTop: 0, color: "var(--danger)" }}>
              高危资产保护强二次确认（AC-028）
            </h3>
            <p>
              装备 <code className="mono">{protectedModal.equipmentId}</code> 带有受保护标记或配装引用，
              系统绝不主动推荐消耗。请确认你<strong>已在游戏内实际分解/消耗了该装备</strong>：
            </p>
            <div className="alert alert-danger" style={{ marginBottom: 12 }}>
              <div>保护标签：{protectedModal.protectionReasons.join("、") || "受保护"}</div>
              <div>
                引用配装：{protectedModal.referencedLoadouts.join("、") || "无"}（确认后将自动摘除配装引用并留存不可变审计）
              </div>
            </div>
            <div className="row" style={{ justifyContent: "flex-end" }}>
              <button
                type="button"
                className="btn"
                onClick={() => setProtectedModal(null)}
              >
                取消（未消耗）
              </button>
              <button
                type="button"
                className="btn btn-danger"
                data-testid="btn-force-protected-confirm"
                onClick={() =>
                  void executeFeedback(buildPayload({ forceProtected: true }))
                }
              >
                确认游戏内已发生，如实记账
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Delayed Feedback Session Attribution Modal (AC-051) */}
      {sessionModal && (
        <div className="modal-backdrop" data-testid="session-attribution-modal">
          <div className="modal-box" style={{ borderTopColor: "var(--gold)" }}>
            <h3 style={{ marginTop: 0 }}>延迟反馈轮次归属确认（AC-051）</h3>
            <p>
              系统无法自动确定该笔消耗归属哪一轮培养会话。请明确选择所属轮次（保证库存只扣一次且其他轮次额度不受影响）：
            </p>
            <div className="stack" style={{ marginBottom: 12 }}>
              {sessionModal.candidateSessionIds.map((sid) => (
                <button
                  key={sid}
                  type="button"
                  className="btn"
                  data-testid={`btn-pick-session-${sid}`}
                  onClick={() => {
                    setSessionChoice(sid);
                    void executeFeedback(buildPayload({ sessionChoiceOverride: sid }));
                  }}
                >
                  记入培养轮次：{sid} {sid === sessionModal.activeSessionId ? "(当前 ACTIVE)" : "(历史轮次)"}
                </button>
              ))}
              <button
                type="button"
                className="btn"
                data-testid="btn-pick-out-of-session"
                onClick={() => {
                  setSessionChoice("__OUT_OF_SESSION__");
                  void executeFeedback(
                    buildPayload({ sessionChoiceOverride: "__OUT_OF_SESSION__" }),
                  );
                }}
              >
                记为轮次外历史补录 (OUT_OF_SESSION_BACKFILL)
              </button>
            </div>
            <div className="row" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="btn" onClick={() => setSessionModal(null)}>
                取消
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
