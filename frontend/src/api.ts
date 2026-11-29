import type {
  ApiErrorBody,
  CharacterSummary,
  CharacterWorkspace,
  EquipmentImportDraft,
  EquipmentMatchCandidate,
  FeedbackReceipt,
  HealthResponse,
  PlanResponse,
  RulesCatalogResponse,
} from "./types";

export class ApiClientError extends Error {
  status: number;
  code: string;
  details: Record<string, unknown>;

  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  const text = await res.text();
  const data = text ? JSON.parse(text) : {};
  if (!res.ok) {
    const errBody = data as Partial<ApiErrorBody>;
    if (errBody.error) {
      throw new ApiClientError(
        res.status,
        errBody.error.code,
        errBody.error.message,
        errBody.error.details ?? {},
      );
    }
    throw new ApiClientError(res.status, "HTTP_ERROR", text || `HTTP ${res.status}`);
  }
  return data as T;
}

export const api = {
  health: () => requestJson<HealthResponse>("/api/v1/health"),
  catalog: () => requestJson<RulesCatalogResponse>("/api/v1/rules/catalog"),
  listCharacters: () => requestJson<CharacterSummary[]>("/api/v1/characters"),
  createCharacter: (payload: { name: string; server?: string; game_version?: string }) =>
    requestJson<CharacterSummary>("/api/v1/characters", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  loadDemo: (example: "hengdao" | "huiyi", reset = false) =>
    requestJson<{ character_id: string; already_existed: boolean; synthetic_demo_profile: string }>(
      `/api/v1/demos/${example}/load`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reset }),
      },
    ),
  getWorkspace: (characterId: string) =>
    requestJson<CharacterWorkspace>(`/api/v1/characters/${encodeURIComponent(characterId)}`),
  parseScreenshot: (file: File | Blob, filename: string, characterId?: string) => {
    const form = new FormData();
    form.append("file", file, filename);
    if (characterId) form.append("character_id", characterId);
    return requestJson<{ draft: EquipmentImportDraft; candidates: EquipmentMatchCandidate[] }>(
      "/api/v1/ocr/parse-equipment",
      { method: "POST", body: form },
    );
  },
  matchCandidates: (characterId: string, draft: Record<string, unknown>) =>
    requestJson<{ candidates: EquipmentMatchCandidate[] }>(
      `/api/v1/characters/${encodeURIComponent(characterId)}/equipments/match-candidates`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ draft }),
      },
    ),
  confirmImport: (characterId: string, payload: Record<string, unknown>) =>
    requestJson<{
      resolution_action: string;
      equipment_id: string | null;
      revision_id: string | null;
      state_version: number;
      correction_diff: Record<string, { before: unknown; after: unknown }>;
      invalidated_plan_ids: string[];
    }>(`/api/v1/characters/${encodeURIComponent(characterId)}/equipments/confirm-import`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  patchEquipment: (characterId: string, equipmentId: string, payload: Record<string, unknown>) =>
    requestJson(`/api/v1/characters/${encodeURIComponent(characterId)}/equipments/${encodeURIComponent(equipmentId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  upsertLoadout: (characterId: string, payload: Record<string, unknown>) =>
    requestJson(`/api/v1/characters/${encodeURIComponent(characterId)}/loadouts`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  putBaseSnapshot: (characterId: string, payload: Record<string, unknown>) =>
    requestJson(`/api/v1/characters/${encodeURIComponent(characterId)}/base-snapshot`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  putResource: (characterId: string, payload: Record<string, unknown>) =>
    requestJson(`/api/v1/characters/${encodeURIComponent(characterId)}/resources`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  openSession: (characterId: string, payload: Record<string, unknown>) =>
    requestJson(`/api/v1/characters/${encodeURIComponent(characterId)}/sessions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  adjustBudget: (characterId: string, sessionId: string, payload: Record<string, unknown>) =>
    requestJson(
      `/api/v1/characters/${encodeURIComponent(characterId)}/sessions/${encodeURIComponent(sessionId)}/budget`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    ),
  closeSession: (characterId: string, sessionId: string, reason = "USER_CLOSED") =>
    requestJson(
      `/api/v1/characters/${encodeURIComponent(characterId)}/sessions/${encodeURIComponent(sessionId)}/close`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason }),
      },
    ),
  createQuote: (characterId: string, payload: Record<string, unknown>) =>
    requestJson(`/api/v1/characters/${encodeURIComponent(characterId)}/cost-quotes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  runPlan: (characterId: string, payload: Record<string, unknown>) =>
    requestJson<PlanResponse>(`/api/v1/characters/${encodeURIComponent(characterId)}/plan`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  submitFeedback: (characterId: string, payload: Record<string, unknown>) =>
    requestJson<FeedbackReceipt>(
      `/api/v1/characters/${encodeURIComponent(characterId)}/feedback`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    ),
  exportBackup: () => requestJson<Record<string, unknown>>("/api/v1/backup/export"),
  restoreBackup: (backup: Record<string, unknown>, acknowledgeLocalOnly: boolean) =>
    requestJson<{ restored_schema_version: number; warning: string }>("/api/v1/backup/restore", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ backup, acknowledge_local_only: acknowledgeLocalOnly }),
    }),
};
