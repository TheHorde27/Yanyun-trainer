import { useState } from "react";
import { api } from "../api";
import type { CharacterWorkspace, RulesCatalogResponse } from "../types";

interface InventoryLoadoutPanelProps {
  workspace: CharacterWorkspace;
  catalog: RulesCatalogResponse | null;
  onMutated: (msg: string) => Promise<void>;
}

export function InventoryLoadoutPanel({
  workspace,
  catalog,
  onMutated,
}: InventoryLoadoutPanelProps) {
  const [ldName, setLdName] = useState("新配装方案");
  const [ldPathId, setLdPathId] = useState("lieshi_jun");
  const [snapMode, setSnapMode] = useState<"DERIVED_BASE" | "PARTIAL_BASELINE" | "DELTA_ONLY">(
    workspace.base_snapshot?.mode ?? "DELTA_ONLY",
  );
  const [minPhys, setMinPhys] = useState(
    String(workspace.base_snapshot?.observed_panel.min_phys_atk ?? 1200),
  );
  const [maxPhys, setMaxPhys] = useState(
    String(workspace.base_snapshot?.observed_panel.max_phys_atk ?? 2200),
  );
  const [whitePrec, setWhitePrec] = useState(
    String(workspace.base_snapshot?.observed_panel.white_precision ?? 1.25),
  );
  const [whiteCrit, setWhiteCrit] = useState(
    String(workspace.base_snapshot?.observed_panel.white_crit ?? 1.0),
  );
  const [whiteAff, setWhiteAff] = useState(
    String(workspace.base_snapshot?.observed_panel.white_affinity ?? 0.2),
  );
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const toggleProtect = async (eqId: string, current: boolean) => {
    setErr(null);
    try {
      await api.patchEquipment(workspace.character.character_id, eqId, {
        is_protected: !current,
      });
      await onMutated(`已更新装备 ${eqId} 保护标记为 ${!current ? "受保护" : "取消保护"}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const handleCreateLoadout = async () => {
    setErr(null);
    const pathSpec = catalog?.martial_paths.find((p) => p.path_id === ldPathId);
    const mainArt = pathSpec?.main_martial_art_id ?? "zhanxue_hengdao";
    const subArt = pathSpec?.sub_martial_art_id ?? "shifang_modao";
    try {
      await api.upsertLoadout(workspace.character.character_id, {
        name: ldName.trim() || "新配装",
        path_id: ldPathId,
        martial_art_main_id: mainArt,
        martial_art_sub_id: subArt,
        slots: [],
        set_active: true,
      });
      setMsg(`已创建并激活配装「${ldName}」`);
      await onMutated(`已创建并激活配装「${ldName}」`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const handleSaveSnapshot = async () => {
    setErr(null);
    try {
      await api.putBaseSnapshot(workspace.character.character_id, {
        mode: snapMode,
        bound_loadout_id: workspace.character.active_loadout_id,
        observed_panel:
          snapMode === "DELTA_ONLY"
            ? {}
            : {
                min_phys_atk: Number(minPhys),
                max_phys_atk: Number(maxPhys),
                white_precision: Number(whitePrec),
                white_crit: Number(whiteCrit),
                white_affinity: Number(whiteAff),
              },
      });
      setMsg(`已更新基准面板模式：${snapMode}`);
      await onMutated(`已更新基准面板模式：${snapMode}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="stack" data-testid="inventory-loadout-panel">
      {msg && <div className="alert alert-ok">{msg}</div>}
      {err && <div className="alert alert-danger">{err}</div>}

      {/* Equipment Inventory Table */}
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">
            装备仓库（共 {workspace.equipments.length} 件，严格执行 8 条统一素材保护契约）
          </h2>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>装备名称 / ID</th>
                <th>部位 · 等阶</th>
                <th>已解锁套装</th>
                <th>词条</th>
                <th>转律状态</th>
                <th>资产保护 / 素材资格</th>
                <th>快捷操作</th>
              </tr>
            </thead>
            <tbody>
              {workspace.equipments.map((eq) => (
                <tr key={eq.equipment_id}>
                  <td>
                    <strong>{eq.name}</strong>
                    <div className="mono muted">
                      {eq.equipment_id} · rev:{eq.revision_id.slice(0, 8)}
                    </div>
                  </td>
                  <td>
                    {eq.slot_type} {eq.weapon_subtype ? `(${eq.weapon_subtype})` : ""}
                    <div className="muted">
                      {eq.origin_tier ?? "?"} → {eq.current_tier}阶 · {eq.rarity}
                    </div>
                  </td>
                  <td className="mono">{eq.unlocked_set_ids.join(", ") || "-"}</td>
                  <td>
                    {eq.affixes.map((a, idx) => (
                      <div key={idx} className="mono">
                        [{a.position_kind}#{a.slot_index}] {a.is_transmuted ? "[转]" : ""}
                        {a.stat_id}: {a.value}
                        {a.unit === "percent" ? "%" : ""}
                      </div>
                    ))}
                  </td>
                  <td className="mono">
                    {eq.transmute_status}
                    <div className="muted">{eq.transmute_history_completeness}</div>
                  </td>
                  <td>
                    <div className="badge-list">
                      <span className="pill pill-muted">{eq.lifecycle_status}</span>
                      {eq.eligible_as_fodder ? (
                        <span className="pill pill-ok">可用素材</span>
                      ) : (
                        <span className="pill pill-danger">受保护/不可推荐消耗</span>
                      )}
                      {eq.graduated_for_paths.map((p) => (
                        <span key={p} className="pill pill-warn">
                          已毕业:{p}
                        </span>
                      ))}
                      {eq.referenced_loadout_ids.length > 0 && (
                        <span className="pill pill-info">
                          配装引用:{eq.referenced_loadout_ids.length}
                        </span>
                      )}
                    </div>
                  </td>
                  <td>
                    {eq.lifecycle_status === "IN_INVENTORY" && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => void toggleProtect(eq.equipment_id, eq.is_protected)}
                      >
                        {eq.is_protected ? "取消保护" : "设为保护"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Loadouts & Base Snapshot */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">多流派配装与槽位级套装选用</h2>
          </div>
          {workspace.loadouts.map((ld) => (
            <div key={ld.loadout_id} className="alert" style={{ marginBottom: 10 }}>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong>
                  {ld.name} ({ld.path_id})
                </strong>
                {workspace.character.active_loadout_id === ld.loadout_id && (
                  <span className="pill pill-ok">当前生效</span>
                )}
              </div>
              <div className="muted mono">
                主武学:{ld.martial_art_main_id} | 副武学:{ld.martial_art_sub_id}
              </div>
              <div style={{ marginTop: 6 }}>
                {ld.slots.length > 0
                  ? ld.slots.map((s) => (
                      <div key={s.slot_key} className="mono">
                        {s.slot_key}: {s.equipment_id} [选用套装:{s.selected_set_id ?? "无"}]
                      </div>
                    ))
                  : "暂无已穿戴槽位"}
              </div>
            </div>
          ))}

          <div className="form-grid" style={{ marginTop: 10 }}>
            <div className="field">
              <label htmlFor="ld-name">新增配装名称</label>
              <input id="ld-name" value={ldName} onChange={(e) => setLdName(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="ld-path">官方流派（12 全流派数据驱动）</label>
              <select
                id="ld-path"
                value={ldPathId}
                onChange={(e) => setLdPathId(e.target.value)}
              >
                {(catalog?.martial_paths ?? []).map((p) => (
                  <option key={p.path_id} value={p.path_id}>
                    {p.name} ({p.path_id} · {p.validation_status})
                  </option>
                ))}
              </select>
            </div>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            style={{ marginTop: 10 }}
            onClick={() => void handleCreateLoadout()}
          >
            新建并激活配装
          </button>
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">角色基准面板快照（BaseStatSnapshot）</h2>
            <span className="pill pill-info">
              当前模式：{workspace.base_snapshot?.mode ?? "DELTA_ONLY"}
            </span>
          </div>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="snap-mode">基准模式</label>
              <select
                id="snap-mode"
                value={snapMode}
                onChange={(e) =>
                  setSnapMode(
                    e.target.value as "DERIVED_BASE" | "PARTIAL_BASELINE" | "DELTA_ONLY",
                  )
                }
              >
                <option value="DERIVED_BASE">DERIVED_BASE（完整面板反推底子）</option>
                <option value="PARTIAL_BASELINE">PARTIAL_BASELINE（局部实测基准）</option>
                <option value="DELTA_ONLY">DELTA_ONLY（无基准纯差量模式）</option>
              </select>
            </div>
            {snapMode !== "DELTA_ONLY" && (
              <>
                <div className="field">
                  <label>总最小外功</label>
                  <input value={minPhys} onChange={(e) => setMinPhys(e.target.value)} />
                </div>
                <div className="field">
                  <label>总最大外功</label>
                  <input value={maxPhys} onChange={(e) => setMaxPhys(e.target.value)} />
                </div>
                <div className="field">
                  <label>白字精准 (如 1.25)</label>
                  <input value={whitePrec} onChange={(e) => setWhitePrec(e.target.value)} />
                </div>
                <div className="field">
                  <label>白字会心 (如 1.10)</label>
                  <input value={whiteCrit} onChange={(e) => setWhiteCrit(e.target.value)} />
                </div>
                <div className="field">
                  <label>白字会意 (如 0.20)</label>
                  <input value={whiteAff} onChange={(e) => setWhiteAff(e.target.value)} />
                </div>
              </>
            )}
          </div>
          <button
            type="button"
            className="btn btn-primary"
            style={{ marginTop: 10 }}
            onClick={() => void handleSaveSnapshot()}
          >
            保存基准面板快照
          </button>
        </div>
      </div>
    </div>
  );
}
