export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
  };
}

export interface HealthResponse {
  status: string;
  version: string;
  host_policy: string;
  offline_mode: boolean;
  telemetry_enabled: boolean;
  real_sample_status: string;
  db_path: string;
  ocr: {
    available: boolean;
    provider_name: string;
    reason: string;
  };
}

export interface MartialPathCatalogItem {
  path_id: string;
  name: string;
  element: string;
  archetype: string;
  validation_status: string;
  main_martial_art_id: string;
  sub_martial_art_id: string;
  transmute_tendency: string;
}

export interface MartialArtCatalogItem {
  martial_art_id: string;
  name: string;
  weapon_type: string;
  element: string;
}

export interface RulesCatalogResponse {
  server: string;
  game_version: string;
  tier: number;
  real_sample_status: string;
  real_capture_accepted_paths: string[];
  martial_paths: MartialPathCatalogItem[];
  martial_arts: MartialArtCatalogItem[];
  pending_params: Record<
    string,
    { param_key: string; rule_id: string; status: string; is_verified: boolean }
  >;
  slot_types: string[];
  loadout_slot_keys: string[];
  rarities: string[];
}

export interface CharacterSummary {
  character_id: string;
  name: string;
  server: string;
  game_version: string;
  rule_tier: number;
  season_phase: string;
  active_loadout_id: string | null;
  state_version: number;
  created_at: string;
  updated_at: string;
  is_synthetic_demo: boolean;
  synthetic_demo_profile: string | null;
  real_sample_status: string;
}

export interface EquipmentAffix {
  position_kind: "INITIAL" | "TUNED" | "DINGYIN";
  slot_index: number;
  stat_id: string;
  value: number;
  unit: string;
  is_transmuted: boolean;
  is_recommended?: boolean;
}

export interface EquipmentItem {
  equipment_id: string;
  character_id: string;
  revision_id: string;
  slot_type: string;
  weapon_subtype: string | null;
  rarity: string;
  name: string;
  craft_score: number;
  origin_tier: number | null;
  current_tier: number;
  is_chengyin: boolean;
  initial_set_id: string | null;
  unlocked_set_ids: string[];
  affixes: EquipmentAffix[];
  tuned_count: number;
  is_fully_tuned: boolean;
  transmute_status: string;
  transmute_history_completeness: string;
  transmuted_slot_index: number | null;
  historical_transmuted_stats: string[];
  cooldown_evidence: string;
  lifecycle_status: string;
  is_locked: boolean;
  is_protected: boolean;
  graduated_for_paths: string[];
  reserved_for_paths: string[];
  referenced_loadout_ids: string[];
  eligible_as_fodder: boolean;
  material_protection_reasons: string[];
}

export interface LoadoutSlot {
  loadout_id: string;
  slot_key: string;
  equipment_id: string;
  selected_set_id: string | null;
}

export interface LoadoutItem {
  loadout_id: string;
  character_id: string;
  name: string;
  path_id: string;
  martial_art_main_id: string;
  martial_art_sub_id: string;
  sub_build_id: string | null;
  scene: string;
  priority_weight: number;
  pinned_slots: string[];
  slots: LoadoutSlot[];
}

export interface BaseStatSnapshot {
  snapshot_id: string;
  character_id: string;
  mode: "DERIVED_BASE" | "PARTIAL_BASELINE" | "DELTA_ONLY";
  bound_loadout_id: string | null;
  observed_panel: Record<string, number>;
  derived_base_panel: Record<string, number>;
  captured_at: string;
}

export interface ResourceBalance {
  character_id: string;
  resource_code: string;
  tier_scope: string;
  quantity: number;
  safety_floor: number;
  updated_at: string;
}

export interface SessionBudgetCap {
  session_id: string;
  resource_code: string;
  tier_scope: string;
  initial_budget: number;
  spent_in_session: number;
  remaining_budget: number;
  overspent_amount: number;
}

export interface CultivationSession {
  session_id: string;
  character_id: string;
  status: "ACTIVE" | "CLOSED";
  goal_summary: string;
  created_at: string;
  closed_at: string | null;
  closed_reason: string | null;
  budget_caps: SessionBudgetCap[];
}

export interface CostQuoteItem {
  quote_id: string;
  character_id: string;
  source: string;
  equipment_id: string | null;
  applicable_equipment_revision_id: string | null;
  current_tier: number;
  rarity: string;
  slot_type: string;
  target_slot_index: number | null;
  operation_type: string;
  costs: Record<string, number>;
  captured_at: string;
}

export interface DecisionPlanRecord {
  plan_id: string;
  character_id: string;
  session_id: string | null;
  loadout_id: string | null;
  state_version: number;
  status: string;
  effective_status: string;
  summary: string;
  created_at: string;
}

export interface AuditRecord {
  event_id: string;
  character_id: string;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface CharacterWorkspace {
  character: CharacterSummary;
  equipments: EquipmentItem[];
  loadouts: LoadoutItem[];
  base_snapshot: BaseStatSnapshot | null;
  resource_balances: ResourceBalance[];
  active_session: CultivationSession | null;
  sessions: CultivationSession[];
  cost_quotes: CostQuoteItem[];
  plans: DecisionPlanRecord[];
  import_records: AuditRecord[];
}

export interface ParsedAffixDraft {
  position_kind: "INITIAL" | "TUNED" | "DINGYIN";
  slot_index: number;
  stat_id: string;
  value: number;
  unit: string;
  is_transmuted: boolean;
  raw_label: string;
  raw_text: string;
  confidence: number;
  corrected_from: string | null;
}

export interface EquipmentImportDraft {
  draft_id: string;
  image_sha256: string | null;
  filename: string | null;
  ocr_available: boolean;
  provider_name: string;
  provider_reason: string;
  name: string;
  slot_type: string;
  weapon_subtype: string | null;
  rarity: string;
  origin_tier: number | null;
  current_tier: number;
  is_chengyin: boolean;
  initial_set_id: string | null;
  unlocked_set_ids: string[];
  craft_score: number;
  affixes: ParsedAffixDraft[];
  tuned_count: number;
  is_fully_tuned: boolean;
  transmute_status: string;
  transmute_history_completeness: string;
  transmuted_slot_index: number | null;
  cooldown_evidence: string;
  raw_lines: string[];
  unparsed_lines: string[];
  warnings: string[];
  confidence: number;
}

export interface EquipmentMatchCandidate {
  equipment_id: string;
  equipment_name: string;
  revision_id: string;
  match_kind: "EXACT_DUPLICATE" | "EVOLVED_SAME_ITEM" | "SIMILAR_CANDIDATE";
  similarity_score: number;
  reasons: string[];
}

export interface ActionCostAllocation {
  resource_code: string;
  required_amount: number;
  operation_tier_scope: string;
  stock_tier_scope: string | null;
  matched_budget_tier_scope: string | null;
  eligible_fodder_ids: string[];
}

export interface OutcomeScenario {
  label: string;
  rolled_stat_id: string;
  rolled_value: number;
  new_weighted_score: number;
  delta_score: number;
  next_step_branch: string;
}

export interface StopLossVerdict {
  equipment_id: string;
  status: string;
  baseline_score: number;
  empirical_95_score: number | null;
  provable_upper_bound_score: number | null;
  unverified_assumptions: string[];
  explanation: string;
  proof_scope: {
    covered_scope: string;
    comparison_baseline_label: string;
  };
}

export interface CandidateActionEvaluation {
  action_id: string;
  action_type: string;
  target_equipment_id: string;
  target_equipment_name: string;
  target_equipment_revision_id: string;
  target_slot_index: number | null;
  eligible: boolean;
  blocking_reasons: string[];
  verification_prompts: string[];
  cost_quote_id: string | null;
  cost_source: string | null;
  costs: Record<string, number>;
  cost_allocations: ActionCostAllocation[];
  representative_delta: number;
  worst_delta: number;
  median_delta: number;
  high_delta: number;
  roi_score: number;
  positive_outcome_count: number;
  total_legal_outcome_count: number;
  scenarios: OutcomeScenario[];
  conditional_branches: string[];
  stop_loss_verdict: StopLossVerdict | null;
  probability_disclaimer: string;
}

export interface FreeSwapSlotChange {
  slot_key: string;
  current_equipment_id: string | null;
  current_equipment_name: string | null;
  current_selected_set_id: string | null;
  recommended_equipment_id: string;
  recommended_equipment_name: string;
  recommended_selected_set_id: string | null;
  change_kind: string;
}

export interface PlanResponse {
  plan_id: string | null;
  character_id: string;
  state_version: number;
  session_id: string | null;
  evaluated_at: string;
  recommendation_kind:
    | "FREE_LOADOUT_SWAP"
    | "PAID_SINGLE_STEP"
    | "HOLD_RESOURCES"
    | "BLOCKED_NEEDS_VERIFICATION";
  baseline_weighted_score: number | null;
  primary_action: CandidateActionEvaluation | null;
  ranked_actions: CandidateActionEvaluation[];
  blocked_actions: CandidateActionEvaluation[];
  free_swap_read_only: boolean;
  free_swap_delta: number | null;
  free_swap_optimality_guarantee: string | null;
  free_swap_changes: FreeSwapSlotChange[];
  eligible_material_ids: string[];
  remaining_effective_budgets: Record<string, number>;
  resource_budget_breakdown: Record<
    string,
    {
      stock_quantity: number;
      safety_floor: number;
      stock_above_floor: number;
      stock_tier_scope: string | null;
      session_authorized: boolean;
      matched_budget_tier_scope: string | null;
      session_remaining_budget: number | null;
      effective_available: number;
    }
  >;
  hold_comparison: Record<string, unknown>;
  stop_loss_verdicts: StopLossVerdict[];
  pending_verification_reasons: string[];
  summary_lines: string[];
  is_synthetic_model: boolean;
  real_sample_status: string;
}

export interface FeedbackReceipt {
  feedback_id: string;
  idempotency_key: string;
  character_id: string;
  recorded_session_id: string | null;
  attribution_mode: string;
  new_state_version: number;
  updated_equipment_id: string | null;
  new_equipment_revision_id: string | null;
  consumed_equipment_ids: string[];
  detached_loadout_refs: Array<Record<string, string>>;
  overspent_warnings: string[];
  invalidated_plan_ids: string[];
  recorded_at: string;
  replayed: boolean;
}
