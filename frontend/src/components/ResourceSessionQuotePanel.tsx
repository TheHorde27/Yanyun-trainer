import { useState } from "react";
import { ApiClientError, api } from "../api";
import type { CharacterWorkspace } from "../types";

interface ResourceSessionQuotePanelProps {
  workspace: CharacterWorkspace;
  onMutated: (msg: string) => Promise<void>;
}

export function ResourceSessionQuotePanel({
  workspace,
  onMutated,
}: ResourceSessionQuotePanelProps) {
  const [resCode, setResCode] = useState("lvzhun_stone");
  const [resTier, setResTier] = useState("115");
  const [resQty, setResQty] = useState("10");
  const [resFloor, setResFloor] = useState("1");

  const [sessGoal, setSessGoal] = useState("新一轮培养预算");
  const [sessCapRes, setSessCapRes] = useState("lvzhun_stone");
  const [sessCapTier, setSessCapTier] = useState("115");
  const [sessCapAmt, setSessCapAmt] = useState("4");

  const [adjRes, setAdjRes] = useState("lvzhun_stone");
  const [adjTier, setAdjTier] = useState("115");
  const [adjAmt, setAdjAmt] = useState("4");

  const [quoteEqId, setQuoteEqId] = useState(
    workspace.equipments.find((e) => e.lifecycle_status === "IN_INVENTORY")?.equipment_id ?? "",
  );
  const [quoteOp, setQuoteOp] = useState("TUNE_NEXT_SLOT");
  const [quoteSlot, setQuoteSlot] = useState("3");
  const [quoteRes, setQuoteRes] = useState("lvzhun_stone");
  const [quoteAmt, setQuoteAmt] = useState("2");

  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const runAction = async (fn: () => Promise<void>, successText: string) => {
    setErr(null);
    setMsg(null);
    try {
      await fn();
      setMsg(successText);
      await onMutated(successText);
    } catch (e) {
      if (e instanceof ApiClientError) {
        setErr(`[${e.code}] ${e.message}`);
      } else {
        setErr(e instanceof Error ? e.message : String(e));
      }
    }
  };

  const activeEqs = workspace.equipments.filter((e) => e.lifecycle_status === "IN_INVENTORY");

  return (
    <div className="stack" data-testid="resource-session-quote-panel">
      {msg && <div className="alert alert-ok">{msg}</div>}
      {err && <div className="alert alert-danger">{err}</div>}

      <div className="grid-2">
        {/* Resource Stock & Safety Floor */}
        <div className="card">
          <h2 className="card-title" style={{ marginBottom: 10 }}>
            1. 材料库存与最低保留线（支持具体等阶与 ALL 通用库存）
          </h2>
          <div className="form-grid">
            <div className="field">
              <label>材料代码</label>
              <select value={resCode} onChange={(e) => setResCode(e.target.value)}>
                <option value="lvzhun_stone">律准石 (lvzhun_stone)</option>
                <option value="transmute_stone">转律石 (transmute_stone)</option>
                <option value="chuanlv_stone">传律石 (chuanlv_stone)</option>
                <option value="miaoyin_stone">妙音石 (miaoyin_stone)</option>
                <option value="tongbao">通宝 (tongbao)</option>
              </select>
            </div>
            <div className="field">
              <label>库存等阶桶</label>
              <select value={resTier} onChange={(e) => setResTier(e.target.value)}>
                <option value="115">115</option>
                <option value="110">110</option>
                <option value="ALL">ALL</option>
              </select>
            </div>
            <div className="field">
              <label>当前库存总量</label>
              <input type="number" min={0} value={resQty} onChange={(e) => setResQty(e.target.value)} />
            </div>
            <div className="field">
              <label>全局最低保留量</label>
              <input type="number" min={0} value={resFloor} onChange={(e) => setResFloor(e.target.value)} />
            </div>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            style={{ marginTop: 10 }}
            onClick={() =>
              void runAction(async () => {
                await api.putResource(workspace.character.character_id, {
                  resource_code: resCode,
                  tier_scope: resTier,
                  quantity: Number(resQty),
                  safety_floor: Number(resFloor),
                });
              }, `已保存库存 ${resCode}@${resTier} = ${resQty}（保留线 ${resFloor}）`)
            }
          >
            保存库存与保留线
          </button>

          <div className="table-wrap" style={{ marginTop: 12 }}>
            <table>
              <thead>
                <tr>
                  <th>材料</th>
                  <th>库存桶</th>
                  <th>总量</th>
                  <th>保留线</th>
                </tr>
              </thead>
              <tbody>
                {workspace.resource_balances.map((b) => (
                  <tr key={`${b.resource_code}@${b.tier_scope}`}>
                    <td className="mono">{b.resource_code}</td>
                    <td className="mono">{b.tier_scope}</td>
                    <td>{b.quantity}</td>
                    <td>{b.safety_floor}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Cultivation Session & Budget Caps */}
        <div className="card">
          <h2 className="card-title" style={{ marginBottom: 10 }}>
            2. 持久化本轮培养会话（含材料与素材装备等阶额度）
          </h2>

          {workspace.active_session && (
            <div className="alert alert-info" style={{ marginBottom: 10 }}>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong>当前 ACTIVE 轮次：{workspace.active_session.session_id}</strong>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() =>
                    void runAction(async () => {
                      await api.closeSession(
                        workspace.character.character_id,
                        workspace.active_session!.session_id,
                      );
                    }, "已结束当前培养轮次")
                  }
                >
                  结束当前轮次
                </button>
              </div>
              <div style={{ marginTop: 6 }}>
                {workspace.active_session.budget_caps.map((c) => (
                  <div key={`${c.resource_code}@${c.tier_scope}`} className="mono">
                    {c.resource_code}@{c.tier_scope}: 初始={c.initial_budget} | 已耗=
                    {c.spent_in_session} | 剩余={c.remaining_budget} | 超支={c.overspent_amount}
                  </div>
                ))}
              </div>
              <div className="form-grid" style={{ marginTop: 8 }}>
                <div className="field">
                  <label>调额资源</label>
                  <select value={adjRes} onChange={(e) => setAdjRes(e.target.value)}>
                    <option value="lvzhun_stone">lvzhun_stone</option>
                    <option value="transmute_stone">transmute_stone</option>
                    <option value="fodder_equipment">fodder_equipment（素材装备）</option>
                  </select>
                </div>
                <div className="field">
                  <label>等阶</label>
                  <select value={adjTier} onChange={(e) => setAdjTier(e.target.value)}>
                    <option value="115">115</option>
                    <option value="110">110</option>
                    <option value="ALL">ALL</option>
                  </select>
                </div>
                <div className="field">
                  <label>新初始额度（保留已耗）</label>
                  <input type="number" min={0} value={adjAmt} onChange={(e) => setAdjAmt(e.target.value)} />
                </div>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                style={{ marginTop: 8 }}
                onClick={() =>
                  void runAction(async () => {
                    await api.adjustBudget(
                      workspace.character.character_id,
                      workspace.active_session!.session_id,
                      {
                        resource_code: adjRes,
                        tier_scope: adjTier,
                        new_initial_budget: Number(adjAmt),
                      },
                    );
                  }, `已调整本轮额度 ${adjRes}@${adjTier} -> ${adjAmt}`)
                }
              >
                调整本轮预算
              </button>
            </div>
          )}

          <div className="form-grid">
            <div className="field">
              <label>新轮次目标说明</label>
              <input value={sessGoal} onChange={(e) => setSessGoal(e.target.value)} />
            </div>
            <div className="field">
              <label>初始授权资源</label>
              <select value={sessCapRes} onChange={(e) => setSessCapRes(e.target.value)}>
                <option value="lvzhun_stone">lvzhun_stone</option>
                <option value="transmute_stone">transmute_stone</option>
                <option value="fodder_equipment">fodder_equipment（素材装备）</option>
              </select>
            </div>
            <div className="field">
              <label>授权等阶</label>
              <select value={sessCapTier} onChange={(e) => setSessCapTier(e.target.value)}>
                <option value="115">115</option>
                <option value="110">110</option>
                <option value="ALL">ALL</option>
              </select>
            </div>
            <div className="field">
              <label>初始上限</label>
              <input
                type="number"
                min={0}
                value={sessCapAmt}
                onChange={(e) => setSessCapAmt(e.target.value)}
              />
            </div>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            style={{ marginTop: 10 }}
            onClick={() =>
              void runAction(async () => {
                await api.openSession(workspace.character.character_id, {
                  goal_summary: sessGoal,
                  close_existing_reason: workspace.active_session ? "USER_OPENED_NEW_ROUND" : null,
                  budget_caps: [
                    {
                      resource_code: sessCapRes,
                      tier_scope: sessCapTier,
                      initial_budget: Number(sessCapAmt),
                    },
                  ],
                });
              }, `已开启新一轮培养会话（${sessCapRes}@${sessCapTier}=${sessCapAmt}）`)
            }
          >
            {workspace.active_session ? "结束旧轮并开启新一轮" : "开启新一轮培养会话"}
          </button>
        </div>
      </div>

      {/* Player Confirmed Single-Step Cost Quotes (AC-053) */}
      <div className="card">
        <h2 className="card-title" style={{ marginBottom: 10 }}>
          3. 玩家游戏内单步成本报价（强制绑定具体装备与当前修订，AC-053）
        </h2>
        <div className="form-grid">
          <div className="field">
            <label>绑定装备</label>
            <select value={quoteEqId} onChange={(e) => setQuoteEqId(e.target.value)}>
              <option value="">请选择装备</option>
              {activeEqs.map((e) => (
                <option key={e.equipment_id} value={e.equipment_id}>
                  {e.name} ({e.equipment_id} · rev:{e.revision_id.slice(0, 8)})
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label>操作类型</label>
            <select value={quoteOp} onChange={(e) => setQuoteOp(e.target.value)}>
              <option value="TUNE_NEXT_SLOT">TUNE_NEXT_SLOT</option>
              <option value="FIRST_TRANSMUTE">FIRST_TRANSMUTE</option>
              <option value="TRANSMUTE_CORRECTION">TRANSMUTE_CORRECTION</option>
            </select>
          </div>
          <div className="field">
            <label>目标槽位</label>
            <input type="number" min={1} max={5} value={quoteSlot} onChange={(e) => setQuoteSlot(e.target.value)} />
          </div>
          <div className="field">
            <label>消耗资源</label>
            <select value={quoteRes} onChange={(e) => setQuoteRes(e.target.value)}>
              <option value="lvzhun_stone">lvzhun_stone</option>
              <option value="transmute_stone">transmute_stone</option>
              <option value="fodder_equipment">fodder_equipment</option>
            </select>
          </div>
          <div className="field">
            <label>消耗数量</label>
            <input type="number" min={1} value={quoteAmt} onChange={(e) => setQuoteAmt(e.target.value)} />
          </div>
        </div>
        <button
          type="button"
          className="btn btn-primary"
          style={{ marginTop: 10 }}
          disabled={!quoteEqId}
          onClick={() =>
            void runAction(async () => {
              await api.createQuote(workspace.character.character_id, {
                equipment_id: quoteEqId,
                operation_type: quoteOp,
                target_slot_index: Number(quoteSlot),
                costs: { [quoteRes]: Number(quoteAmt) },
              });
            }, `已为装备 ${quoteEqId} 当前修订录入单步报价`)
          }
        >
          录入当前修订单步报价
        </button>

        {workspace.cost_quotes.length > 0 && (
          <div className="table-wrap" style={{ marginTop: 12 }}>
            <table>
              <thead>
                <tr>
                  <th>报价 ID</th>
                  <th>绑定装备</th>
                  <th>适用修订</th>
                  <th>操作 / 槽位</th>
                  <th>单步消耗</th>
                </tr>
              </thead>
              <tbody>
                {workspace.cost_quotes.map((q) => (
                  <tr key={q.quote_id}>
                    <td className="mono">{q.quote_id.slice(0, 14)}</td>
                    <td className="mono">{q.equipment_id ?? "全局规则"}</td>
                    <td className="mono">{q.applicable_equipment_revision_id?.slice(0, 10) ?? "-"}</td>
                    <td className="mono">
                      {q.operation_type} / 槽位 {q.target_slot_index ?? "-"}
                    </td>
                    <td className="mono">{JSON.stringify(q.costs)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
