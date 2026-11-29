import { useEffect, useState } from "react";
import { ApiClientError, api } from "../api";
import type {
  CharacterWorkspace,
  EquipmentAffix,
  EquipmentImportDraft,
  EquipmentMatchCandidate,
  HealthResponse,
} from "../types";

interface ImportWorkbenchProps {
  workspace: CharacterWorkspace;
  health: HealthResponse | null;
  pendingDraft: EquipmentImportDraft | null;
  pendingCandidates: EquipmentMatchCandidate[];
  onScreenshotFile: (file: File | Blob, filename: string) => Promise<void>;
  onImportCommitted: (message: string) => Promise<void>;
}

const STAT_OPTIONS: Array<{ id: string; label: string; unit: string }> = [
  { id: "min_phys_atk", label: "最小外功攻击 (min_phys_atk)", unit: "flat" },
  { id: "max_phys_atk", label: "最大外功攻击 (max_phys_atk)", unit: "flat" },
  { id: "precision_rate", label: "精准率 (precision_rate)", unit: "percent" },
  { id: "crit_rate", label: "会心率 (crit_rate)", unit: "percent" },
  { id: "affinity_rate", label: "会意率 (affinity_rate)", unit: "percent" },
  { id: "direct_crit_rate", label: "直接会心率 (direct_crit_rate)", unit: "percent" },
  { id: "direct_affinity_rate", label: "直接会意率 (direct_affinity_rate)", unit: "percent" },
  { id: "phys_pen", label: "外功穿透 (phys_pen)", unit: "flat" },
  { id: "jin", label: "劲 (jin)", unit: "flat" },
  { id: "min", label: "敏 (min)", unit: "flat" },
  { id: "shi", label: "势 (shi)", unit: "flat" },
  { id: "hp", label: "气血上限 (hp)", unit: "flat" },
  { id: "outer_def", label: "外功防御 (outer_def)", unit: "flat" },
  { id: "all_martial_dmg", label: "全武学增效 (all_martial_dmg)", unit: "percent" },
  { id: "boss_dmg", label: "首领增伤 (boss_dmg)", unit: "percent" },
  { id: "all_mystic_dmg_bonus", label: "全奇术增伤 (all_mystic_dmg_bonus)", unit: "percent" },
  { id: "weapon_dmg", label: "本武器武学增效 (weapon_dmg)", unit: "percent" },
  { id: "elem_atk", label: "属性攻击 (elem_atk)", unit: "flat" },
];

const SET_OPTIONS = [
  "",
  "shiyu",
  "duanyue",
  "feisun",
  "yudou",
  "hantian",
  "yanliu",
  "guiyue",
  "huanhua",
  "yishui",
  "liuyun",
  "caiyun",
  "qingshang",
  "hanmang",
  "yueshanqing",
];

export function ImportWorkbench({
  workspace,
  health,
  pendingDraft,
  pendingCandidates,
  onScreenshotFile,
  onImportCommitted,
}: ImportWorkbenchProps) {
  const [name, setName] = useState("手录新装备");
  const [slotType, setSlotType] = useState("head");
  const [weaponSubtype, setWeaponSubtype] = useState("");
  const [rarity, setRarity] = useState("gold");
  const [originTier, setOriginTier] = useState("115");
  const [currentTier, setCurrentTier] = useState(115);
  const [isChengyin, setIsChengyin] = useState(false);
  const [initialSetId, setInitialSetId] = useState("shiyu");
  const [unlockedSetsText, setUnlockedSetsText] = useState("shiyu");
  const [tunedCount, setTunedCount] = useState(0);
  const [isFullyTuned, setIsFullyTuned] = useState(false);
  const [transmuteStatus, setTransmuteStatus] = useState("UNKNOWN");
  const [transmuteHistoryComp, setTransmuteHistoryComp] = useState("PARTIAL_OR_UNKNOWN");
  const [transmutedSlotIndex, setTransmutedSlotIndex] = useState("");
  const [cooldownEvidence, setCooldownEvidence] = useState("UNKNOWN");
  const [isProtected, setIsProtected] = useState(false);
  const [graduatedPath, setGraduatedPath] = useState("");
  const [affixes, setAffixes] = useState<EquipmentAffix[]>([
    {
      position_kind: "INITIAL",
      slot_index: 0,
      stat_id: "min_phys_atk",
      value: 60,
      unit: "flat",
      is_transmuted: false,
    },
  ]);

  const [candidates, setCandidates] = useState<EquipmentMatchCandidate[]>(pendingCandidates);
  const [resolutionAction, setResolutionAction] = useState<
    "CREATE_NEW" | "UPDATE_EXISTING" | "IGNORE_DUPLICATE"
  >("CREATE_NEW");
  const [targetEquipmentId, setTargetEquipmentId] = useState("");
  const [rawDraftSnapshot, setRawDraftSnapshot] = useState<Record<string, unknown> | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!pendingDraft) return;
    setName(pendingDraft.name || "手录新装备");
    setSlotType(pendingDraft.slot_type || "head");
    setWeaponSubtype(pendingDraft.weapon_subtype ?? "");
    setRarity(pendingDraft.rarity || "gold");
    setOriginTier(pendingDraft.origin_tier !== null ? String(pendingDraft.origin_tier) : "");
    setCurrentTier(pendingDraft.current_tier || 115);
    setIsChengyin(pendingDraft.is_chengyin);
    setInitialSetId(pendingDraft.initial_set_id ?? "");
    setUnlockedSetsText(pendingDraft.unlocked_set_ids.join(","));
    setTunedCount(pendingDraft.tuned_count);
    setIsFullyTuned(pendingDraft.is_fully_tuned);
    setTransmuteStatus(pendingDraft.transmute_status);
    setTransmuteHistoryComp(pendingDraft.transmute_history_completeness);
    setTransmutedSlotIndex(
      pendingDraft.transmuted_slot_index !== null ? String(pendingDraft.transmuted_slot_index) : "",
    );
    setCooldownEvidence(pendingDraft.cooldown_evidence);
    setAffixes(
      pendingDraft.affixes.length > 0
        ? pendingDraft.affixes.map((a) => ({
            position_kind: a.position_kind,
            slot_index: a.slot_index,
            stat_id: a.stat_id,
            value: a.value,
            unit: a.unit,
            is_transmuted: a.is_transmuted,
          }))
        : [
            {
              position_kind: "INITIAL",
              slot_index: 0,
              stat_id: "min_phys_atk",
              value: 60,
              unit: "flat",
              is_transmuted: false,
            },
          ],
    );
    setRawDraftSnapshot({
      name: pendingDraft.name,
      slot_type: pendingDraft.slot_type,
      current_tier: pendingDraft.current_tier,
      tuned_count: pendingDraft.tuned_count,
      transmute_status: pendingDraft.transmute_status,
      transmute_history_completeness: pendingDraft.transmute_history_completeness,
      transmuted_slot_index: pendingDraft.transmuted_slot_index,
      cooldown_evidence: pendingDraft.cooldown_evidence,
      affixes: pendingDraft.affixes.map((a) => ({
        position_kind: a.position_kind,
        slot_index: a.slot_index,
        stat_id: a.stat_id,
        value: a.value,
        unit: a.unit,
        is_transmuted: a.is_transmuted,
      })),
    });
    setCandidates(pendingCandidates);
    if (pendingCandidates.length > 0) {
      setTargetEquipmentId(pendingCandidates[0].equipment_id);
    } else {
      setTargetEquipmentId("");
    }
    setResolutionAction("CREATE_NEW");
    setErrorMsg(null);
  }, [pendingDraft, pendingCandidates]);

  const buildEquipmentPayload = () => {
    const unlocked = unlockedSetsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (initialSetId && !unlocked.includes(initialSetId)) {
      unlocked.unshift(initialSetId);
    }
    return {
      name: name.trim() || "未命名装备",
      slot_type: slotType,
      weapon_subtype: slotType === "weapon" && weaponSubtype ? weaponSubtype : null,
      rarity,
      origin_tier: originTier.trim() ? Number(originTier) : null,
      current_tier: Number(currentTier),
      is_chengyin: isChengyin,
      initial_set_id: initialSetId || null,
      unlocked_set_ids: unlocked,
      affixes,
      tuned_count: Number(tunedCount),
      is_fully_tuned: isFullyTuned,
      transmute_status: transmuteStatus,
      transmute_history_completeness: transmuteHistoryComp,
      transmuted_slot_index: transmutedSlotIndex.trim() ? Number(transmutedSlotIndex) : null,
      cooldown_evidence: cooldownEvidence,
      is_protected: isProtected,
      graduated_for_paths: graduatedPath ? [graduatedPath] : [],
    };
  };

  const handleCheckDuplicates = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await api.matchCandidates(workspace.character.character_id, buildEquipmentPayload());
      setCandidates(res.candidates);
      if (res.candidates.length > 0) {
        setTargetEquipmentId(res.candidates[0].equipment_id);
        setStatusMsg(`软指纹检索完成：发现 ${res.candidates.length} 件相似或演进装备，请三选一确认。`);
      } else {
        setStatusMsg("软指纹检索完成：未发现重复装备，可直接新建。");
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleConfirm = async () => {
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const payload: Record<string, unknown> = {
        resolution_action: resolutionAction,
        target_equipment_id: targetEquipmentId || null,
        raw_ocr_draft: rawDraftSnapshot,
        equipment: resolutionAction === "IGNORE_DUPLICATE" ? null : buildEquipmentPayload(),
      };
      const res = await api.confirmImport(workspace.character.character_id, payload);
      const diffKeys = Object.keys(res.correction_diff ?? {});
      const diffText = diffKeys.length > 0 ? `（保留纠错 diff 字段: ${diffKeys.join(", ")}）` : "";
      const summary =
        res.resolution_action === "IGNORE_DUPLICATE"
          ? "已忽略重复草稿，未修改装备与状态版本（已记录导入审计）。"
          : `已确认入库（${res.resolution_action}），装备 ID: ${res.equipment_id}，state_version=${res.state_version}${diffText}`;
      setStatusMsg(summary);
      await onImportCommitted(summary);
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(`[${err.code}] ${err.message}`);
      } else {
        setErrorMsg(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setBusy(false);
    }
  };

  const updateAffix = (idx: number, patch: Partial<EquipmentAffix>) => {
    setAffixes((prev) => prev.map((row, i) => (i === idx ? { ...row, ...patch } : row)));
  };

  const addAffix = () => {
    setAffixes((prev) => [
      ...prev,
      {
        position_kind: "TUNED",
        slot_index: Math.max(1, prev.filter((a) => a.position_kind === "TUNED").length + 1),
        stat_id: "crit_rate",
        value: 10,
        unit: "percent",
        is_transmuted: false,
      },
    ]);
  };

  const removeAffix = (idx: number) => {
    setAffixes((prev) => prev.filter((_, i) => i !== idx));
  };

  const ocrUnavailable =
    (pendingDraft !== null && !pendingDraft.ocr_available) ||
    (health !== null && !health.ocr.available);

  return (
    <div className="stack" data-testid="import-workbench">
      {/* Passive Screenshot Upload / Paste Zone */}
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">1. 被动截图导入（手动上传或按 Ctrl+V 粘贴装备详情图）</h2>
          <span className={`pill ${ocrUnavailable ? "pill-warn" : "pill-ok"}`}>
            {health?.ocr.available
              ? `本地 OCR 就绪：${health.ocr.provider_name}`
              : `OCR 不可用（纯手录降级就绪）：${health?.ocr.reason || "disabled"}`}
          </span>
        </div>

        <div className="dropzone">
          <div>
            <strong>仅被动接收用户主动粘贴或上传的截图</strong>（零自动截屏、零进程读取、零模拟键鼠）。
            <div className="muted">
              识别结果仅输出待确认草稿，经你人工核对并三选一消歧后才会写入本地 SQLite。
            </div>
          </div>
          <label className="btn btn-primary" style={{ cursor: "pointer" }}>
            选择装备截图上传
            <input
              type="file"
              accept="image/*"
              data-testid="screenshot-file-input"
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
        </div>

        {ocrUnavailable && (
          <div className="alert alert-info" style={{ marginTop: 10 }} data-testid="ocr-fallback-banner">
            <strong>OCR 不可用降级提示（AC-008）：</strong>
            当前本地 OCR 不可用（{pendingDraft?.provider_reason || health?.ocr.reason}），已无缝保留下方完整手录表单与软指纹消歧入库流程。
          </div>
        )}

        {pendingDraft && pendingDraft.warnings.length > 0 && (
          <div className="alert alert-warn" style={{ marginTop: 10 }} data-testid="ocr-warnings">
            <strong>OCR 草稿核对提醒：</strong>
            <ul style={{ margin: "6px 0 0 18px", padding: 0 }}>
              {pendingDraft.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {/* Editable Draft / Manual Entry Form */}
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">2. 装备草稿校对 / 手动录入</h2>
          <button
            type="button"
            className="btn"
            onClick={handleCheckDuplicates}
            disabled={busy}
            data-testid="btn-match-candidates"
          >
            检索相似装备（软指纹）
          </button>
        </div>

        <div className="form-grid">
          <div className="field">
            <label htmlFor="imp-name">装备名称</label>
            <input
              id="imp-name"
              data-testid="imp-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="imp-slot">部位 (slot_type)</label>
            <select
              id="imp-slot"
              data-testid="imp-slot"
              value={slotType}
              onChange={(e) => setSlotType(e.target.value)}
            >
              <option value="weapon">武器 (weapon)</option>
              <option value="ring">环 (ring)</option>
              <option value="pendant">佩 (pendant)</option>
              <option value="head">冠胄 (head)</option>
              <option value="chest">胸甲 (chest)</option>
              <option value="leg">胫甲 (leg)</option>
              <option value="wrist">腕甲 (wrist)</option>
              <option value="bow">弓 (bow)</option>
              <option value="thumb_ring">射玦 (thumb_ring)</option>
            </select>
          </div>
          {slotType === "weapon" && (
            <div className="field">
              <label htmlFor="imp-wsub">武器品类</label>
              <select
                id="imp-wsub"
                value={weaponSubtype}
                onChange={(e) => setWeaponSubtype(e.target.value)}
              >
                <option value="">请选择</option>
                <option value="hengdao">横刀 (hengdao)</option>
                <option value="modao">陌刀 (modao)</option>
                <option value="sword">剑 (sword)</option>
                <option value="spear">枪 (spear)</option>
                <option value="fan">扇 (fan)</option>
                <option value="umbrella">伞 (umbrella)</option>
                <option value="dual_blades">双刀 (dual_blades)</option>
                <option value="rope_dart">绳镖 (rope_dart)</option>
                <option value="gauntlet">拳甲 (gauntlet)</option>
              </select>
            </div>
          )}
          <div className="field">
            <label htmlFor="imp-rarity">品质</label>
            <select id="imp-rarity" value={rarity} onChange={(e) => setRarity(e.target.value)}>
              <option value="gold">金装 (gold)</option>
              <option value="purple">紫装 (purple)</option>
              <option value="blue">蓝装 (blue)</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="imp-tier">当前等阶 (current_tier)</label>
            <input
              id="imp-tier"
              data-testid="imp-current-tier"
              type="number"
              value={currentTier}
              onChange={(e) => setCurrentTier(Number(e.target.value))}
            />
          </div>
          <div className="field">
            <label htmlFor="imp-origin-tier">初始等阶 (origin_tier，未知留空)</label>
            <input
              id="imp-origin-tier"
              value={originTier}
              onChange={(e) => setOriginTier(e.target.value)}
              placeholder="如 115 或留空"
            />
          </div>
          <div className="field">
            <label htmlFor="imp-set">初始套装</label>
            <select
              id="imp-set"
              value={initialSetId}
              onChange={(e) => {
                setInitialSetId(e.target.value);
                if (e.target.value && !unlockedSetsText.includes(e.target.value)) {
                  setUnlockedSetsText(
                    unlockedSetsText ? `${e.target.value},${unlockedSetsText}` : e.target.value,
                  );
                }
              }}
            >
              {SET_OPTIONS.map((s) => (
                <option key={s || "none"} value={s}>
                  {s || "无套装"}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="imp-unlocked">已解锁套装（逗号分隔）</label>
            <input
              id="imp-unlocked"
              value={unlockedSetsText}
              onChange={(e) => setUnlockedSetsText(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="imp-tuned">已调律数 (tuned_count)</label>
            <input
              id="imp-tuned"
              data-testid="imp-tuned-count"
              type="number"
              min={0}
              max={4}
              value={tunedCount}
              onChange={(e) => setTunedCount(Number(e.target.value))}
            />
          </div>
        </div>

        {/* Independent Transmute State & Protection Section */}
        <div
          className="form-grid"
          style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border)" }}
        >
          <div className="field">
            <label htmlFor="imp-tr-status">转律状态（独立确认）</label>
            <select
              id="imp-tr-status"
              data-testid="imp-transmute-status"
              value={transmuteStatus}
              onChange={(e) => setTransmuteStatus(e.target.value)}
            >
              <option value="UNKNOWN">UNKNOWN（未确认）</option>
              <option value="CONFIRMED_NEVER_TRANSMUTED">CONFIRMED_NEVER_TRANSMUTED（确认从未转律）</option>
              <option value="TRANSMUTED">TRANSMUTED（已转律 / 见 [转]）</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="imp-tr-hist">转律历史完整性（绝不因截图自动置完整）</label>
            <select
              id="imp-tr-hist"
              data-testid="imp-transmute-history"
              value={transmuteHistoryComp}
              onChange={(e) => setTransmuteHistoryComp(e.target.value)}
            >
              <option value="PARTIAL_OR_UNKNOWN">PARTIAL_OR_UNKNOWN（未录全/未知）</option>
              <option value="NOT_APPLICABLE">NOT_APPLICABLE（仅确认从未转律适用）</option>
              <option value="COMPLETE">COMPLETE（人工补全完整历史）</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="imp-tr-slot">转律槽位索引</label>
            <input
              id="imp-tr-slot"
              data-testid="imp-transmuted-slot"
              value={transmutedSlotIndex}
              onChange={(e) => setTransmutedSlotIndex(e.target.value)}
              placeholder="如 1~4"
            />
          </div>
          <div className="field">
            <label htmlFor="imp-cd">冷却证据（绝不因截图自动置就绪）</label>
            <select
              id="imp-cd"
              data-testid="imp-cooldown-evidence"
              value={cooldownEvidence}
              onChange={(e) => setCooldownEvidence(e.target.value)}
            >
              <option value="UNKNOWN">UNKNOWN（未知）</option>
              <option value="USER_CONFIRMED_READY">USER_CONFIRMED_READY（人工确认冷却就绪）</option>
              <option value="KNOWN_TIMESTAMP">KNOWN_TIMESTAMP（已记录时间戳）</option>
            </select>
          </div>
          <div className="field">
            <label>保护与承音标记</label>
            <div className="row">
              <label style={{ fontWeight: 500 }}>
                <input
                  type="checkbox"
                  checked={isFullyTuned}
                  onChange={(e) => setIsFullyTuned(e.target.checked)}
                />{" "}
                满调律
              </label>
              <label style={{ fontWeight: 500 }}>
                <input
                  type="checkbox"
                  checked={isChengyin}
                  onChange={(e) => setIsChengyin(e.target.checked)}
                />{" "}
                承音装
              </label>
              <label style={{ fontWeight: 500 }}>
                <input
                  type="checkbox"
                  checked={isProtected}
                  onChange={(e) => setIsProtected(e.target.checked)}
                />{" "}
                保护
              </label>
            </div>
          </div>
          <div className="field">
            <label htmlFor="imp-grad">已毕业流派（可选）</label>
            <input
              id="imp-grad"
              value={graduatedPath}
              onChange={(e) => setGraduatedPath(e.target.value)}
              placeholder="如 lieshi_jun / mingjin_ying"
            />
          </div>
        </div>

        {/* Affixes editor */}
        <div style={{ marginTop: 14 }}>
          <div className="card-header" style={{ marginBottom: 6 }}>
            <strong>词条明细（可逐行人工纠错）</strong>
            <button type="button" className="btn btn-sm" onClick={addAffix} data-testid="btn-add-affix">
              + 新增词条
            </button>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>类型</th>
                  <th>槽位</th>
                  <th>词条属性</th>
                  <th>数值</th>
                  <th>单位</th>
                  <th>[转]</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {affixes.map((af, idx) => (
                  <tr key={idx}>
                    <td>
                      <select
                        value={af.position_kind}
                        onChange={(e) =>
                          updateAffix(idx, {
                            position_kind: e.target.value as EquipmentAffix["position_kind"],
                          })
                        }
                      >
                        <option value="INITIAL">INITIAL</option>
                        <option value="TUNED">TUNED</option>
                        <option value="DINGYIN">DINGYIN</option>
                      </select>
                    </td>
                    <td>
                      <input
                        type="number"
                        style={{ width: 56 }}
                        value={af.slot_index}
                        onChange={(e) => updateAffix(idx, { slot_index: Number(e.target.value) })}
                      />
                    </td>
                    <td>
                      <select
                        value={af.stat_id}
                        onChange={(e) => {
                          const found = STAT_OPTIONS.find((s) => s.id === e.target.value);
                          updateAffix(idx, {
                            stat_id: e.target.value,
                            unit: found ? found.unit : af.unit,
                          });
                        }}
                      >
                        {STAT_OPTIONS.map((opt) => (
                          <option key={opt.id} value={opt.id}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <input
                        type="number"
                        step="0.1"
                        style={{ width: 88 }}
                        data-testid={`imp-affix-val-${idx}`}
                        value={af.value}
                        onChange={(e) => updateAffix(idx, { value: Number(e.target.value) })}
                      />
                    </td>
                    <td>
                      <select
                        value={af.unit}
                        onChange={(e) => updateAffix(idx, { unit: e.target.value })}
                      >
                        <option value="flat">flat</option>
                        <option value="percent">percent</option>
                        <option value="ratio">ratio</option>
                      </select>
                    </td>
                    <td>
                      <input
                        type="checkbox"
                        checked={af.is_transmuted}
                        onChange={(e) => updateAffix(idx, { is_transmuted: e.target.checked })}
                      />
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => removeAffix(idx)}
                      >
                        删除
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* 3-Way Soft-Fingerprint Disambiguation & Confirm */}
      <div className="card" data-testid="disambiguation-panel">
        <div className="card-header">
          <h2 className="card-title">3. 软指纹三选一身份消歧与确认入库（绝不静默覆盖）</h2>
        </div>

        {candidates.length > 0 ? (
          <div className="alert alert-warn" style={{ marginBottom: 12 }}>
            <strong>检测到 {candidates.length} 件相似或演进装备，请明确选择处理方式：</strong>
            <div className="table-wrap" style={{ marginTop: 8 }}>
              <table>
                <thead>
                  <tr>
                    <th>选择</th>
                    <th>装备名称与 ID</th>
                    <th>匹配类型</th>
                    <th>相似度</th>
                    <th>匹配依据</th>
                  </tr>
                </thead>
                <tbody>
                  {candidates.map((c) => (
                    <tr key={c.equipment_id}>
                      <td>
                        <input
                          type="radio"
                          name="match-target"
                          checked={targetEquipmentId === c.equipment_id}
                          onChange={() => setTargetEquipmentId(c.equipment_id)}
                        />
                      </td>
                      <td>
                        <strong>{c.equipment_name}</strong>
                        <div className="mono muted">{c.equipment_id}</div>
                      </td>
                      <td>
                        <span className="pill pill-warn">{c.match_kind}</span>
                      </td>
                      <td>{Math.round(c.similarity_score * 100)}%</td>
                      <td>{c.reasons.join("；")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : (
          <p className="muted" style={{ marginTop: 0 }}>
            当前未匹配到高相似重复件；如需检查，可先点击「检索相似装备（软指纹）」。
          </p>
        )}

        <div className="row" style={{ marginBottom: 12 }}>
          <label className="btn">
            <input
              type="radio"
              name="resolution-action"
              data-testid="res-create-new"
              checked={resolutionAction === "CREATE_NEW"}
              onChange={() => setResolutionAction("CREATE_NEW")}
            />
            作为全新装备新建（独立 UUIDv7）
          </label>
          <label className="btn">
            <input
              type="radio"
              name="resolution-action"
              data-testid="res-update-existing"
              checked={resolutionAction === "UPDATE_EXISTING"}
              onChange={() => {
                setResolutionAction("UPDATE_EXISTING");
                if (!targetEquipmentId && workspace.equipments.length > 0) {
                  setTargetEquipmentId(workspace.equipments[0].equipment_id);
                }
              }}
            />
            更新已有装备（保留 ID 并记录新修订）
          </label>
          <label className="btn">
            <input
              type="radio"
              name="resolution-action"
              data-testid="res-ignore-duplicate"
              checked={resolutionAction === "IGNORE_DUPLICATE"}
              onChange={() => setResolutionAction("IGNORE_DUPLICATE")}
            />
            忽略重复（不写入仓库）
          </label>
        </div>

        {resolutionAction === "UPDATE_EXISTING" && (
          <div className="field" style={{ maxWidth: 420, marginBottom: 12 }}>
            <label htmlFor="imp-target-eq">指定更新目标装备 ID</label>
            <select
              id="imp-target-eq"
              data-testid="imp-target-eq"
              value={targetEquipmentId}
              onChange={(e) => setTargetEquipmentId(e.target.value)}
            >
              <option value="">请选择已有装备</option>
              {workspace.equipments
                .filter((e) => e.lifecycle_status === "IN_INVENTORY")
                .map((e) => (
                  <option key={e.equipment_id} value={e.equipment_id}>
                    {e.name} ({e.equipment_id})
                  </option>
                ))}
            </select>
          </div>
        )}

        <div className="row">
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy}
            data-testid="btn-confirm-import"
            onClick={handleConfirm}
          >
            {busy ? "正在提交..." : "确认入库（保留原始识别与修正留痕）"}
          </button>
        </div>

        {statusMsg && (
          <div className="alert alert-ok" style={{ marginTop: 10 }} data-testid="import-success">
            {statusMsg}
          </div>
        )}
        {errorMsg && (
          <div className="alert alert-danger" style={{ marginTop: 10 }} data-testid="import-error">
            {errorMsg}
          </div>
        )}
      </div>

      {/* Recent Import Audit Trail */}
      {workspace.import_records.length > 0 && (
        <div className="card">
          <h3 className="card-title" style={{ marginBottom: 8 }}>
            最近导入与人工修正留痕（AC-007）
          </h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>时间</th>
                  <th>处理动作</th>
                  <th>装备 ID</th>
                  <th>人工修正字段 diff</th>
                </tr>
              </thead>
              <tbody>
                {workspace.import_records.slice(0, 6).map((rec) => {
                  const p = rec.payload;
                  const diff = (p.correction_diff as Record<string, unknown> | undefined) ?? {};
                  return (
                    <tr key={rec.event_id}>
                      <td className="mono">{rec.created_at.slice(0, 19)}</td>
                      <td>{String(p.resolution_action ?? rec.event_type)}</td>
                      <td className="mono">{String(p.equipment_id ?? p.target_equipment_id ?? "-")}</td>
                      <td className="mono">
                        {Object.keys(diff).length > 0 ? Object.keys(diff).join(", ") : "无字段改动"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
