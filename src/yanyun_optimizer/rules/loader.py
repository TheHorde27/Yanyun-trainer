"""Pure stdlib versioned rule-pack loader for calculator, optimizer, and planner."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from yanyun_optimizer.domain.enums import FeedbackActionType
from yanyun_optimizer.domain.errors import DomainError
from yanyun_optimizer.domain.models import Loadout


@dataclass(frozen=True)
class MartialArtSpec:
    """Single martial art entry loaded from versioned martial-paths.json."""

    id: str
    name_zh: str
    weapon_subtype: str
    attribute_family: str
    official_path_id: str


@dataclass(frozen=True)
class MartialPathSpec:
    """Single official martial path specification loaded from martial-paths.json."""

    id: str
    name_zh: str
    attribute_family: str
    main_martial_art_id: str
    sub_martial_art_id: str
    weapon_pair: tuple[str, str]
    allows_same_weapon_subtype: bool
    sub_build_ids: tuple[str, ...]
    numeric_validation_status: str
    evaluation_tier_cap: str
    mvp_vertical_slice_role: str


@dataclass(frozen=True)
class PendingParamStatus:
    """Evidence status for a pending/unverified numeric rule parameter."""

    param_key: str
    rule_ids: tuple[str, ...]
    validation_status: str
    value: Any
    pause_policy: str
    measurement_checklist_item: str


@dataclass(frozen=True)
class RulePack:
    """Immutable versioned game rule pack loaded from rules/<server>/<game_version>/."""

    server: str
    game_version: str
    tier: int
    attribute_families: dict[str, dict[str, Any]]
    weapon_subtypes: tuple[str, ...]
    martial_arts: dict[str, MartialArtSpec]
    official_paths: dict[str, MartialPathSpec]
    transmute_cooldown_days: int = 3
    reset_cooldown_days: int = 3
    transmute_correction_min_tier: int = 105
    post_chengyin_min_origin_tier: int = 110
    unified_library_size: int = 6
    effective_rate_caps: dict[str, float] = field(
        default_factory=lambda: {"precision": 1.0, "crit": 0.8, "affinity": 0.4}
    )
    multiplier_bounds: dict[str, float] = field(
        default_factory=lambda: {
            "crit_min": 1.35,
            "crit_max": 2.5,
            "affinity_min": 1.2,
            "affinity_max": 2.3,
        }
    )
    chengyin_cap_factor_reference: float = 0.94
    chengyin_cap_scope_server: str = "GLOBAL"
    chengyin_cap_scope_tier: int = 100
    combat_math_scope_server: str = "GLOBAL"
    combat_math_scope_tier: int = 100
    combat_math_validation_status: str = "REPRODUCIBLE_TEST"
    validated_anchor_scope: str = "GLOBAL_BT19_UP_TO_TIER_100"
    real_capture_accepted_paths: frozenset[str] = field(default_factory=frozenset)
    pending_params: dict[str, PendingParamStatus] = field(default_factory=dict)

    def get_path(self, path_id: str) -> MartialPathSpec | None:
        return self.official_paths.get(path_id)

    def get_weapon_pair_for_loadout(self, loadout: Loadout) -> tuple[str, str]:
        """Resolve required (main_weapon_subtype, sub_weapon_subtype) for official or custom."""
        main_art = self.martial_arts.get(loadout.martial_art_main_id)
        sub_art = self.martial_arts.get(loadout.martial_art_sub_id)
        if main_art is not None and sub_art is not None:
            return (main_art.weapon_subtype, sub_art.weapon_subtype)
        path_spec = self.official_paths.get(loadout.path_id)
        if path_spec is not None:
            return path_spec.weapon_pair
        raise DomainError(
            code="UNKNOWN_LOADOUT_MARTIAL_ARTS",
            message=(
                f"Cannot resolve weapon subtypes for loadout '{loadout.loadout_id}' "
                f"(path='{loadout.path_id}', main='{loadout.martial_art_main_id}', "
                f"sub='{loadout.martial_art_sub_id}')."
            ),
        )

    def get_attribute_family_for_loadout(self, loadout: Loadout) -> str:
        """Resolve attribute family ('lieshi'/'mingjin'/'qiansi'/'pozhu') data-driven."""
        path_spec = self.official_paths.get(loadout.path_id)
        if path_spec is not None:
            return path_spec.attribute_family
        main_art = self.martial_arts.get(loadout.martial_art_main_id)
        if main_art is not None:
            return main_art.attribute_family
        return "lieshi"

    def get_transmute_tendency(self, loadout: Loadout) -> str:
        """Return 'crit' or 'affinity' tendency from attribute_families catalog."""
        family = self.get_attribute_family_for_loadout(loadout)
        fam_info = self.attribute_families.get(family, {})
        return str(fam_info.get("transmute_library_tendency", "crit"))

    def get_validation_metadata(self, loadout: Loadout) -> tuple[str, str]:
        """Return (numeric_validation_status, evaluation_tier_cap) for a loadout."""
        path_spec = self.official_paths.get(loadout.path_id)
        if path_spec is not None:
            return path_spec.numeric_validation_status, path_spec.evaluation_tier_cap
        return ("unverified", "TIER_3_PROXY")

    def is_param_verified(self, param_key: str) -> bool:
        """Return True iff the named rule parameter has verified non-null value."""
        param = self.pending_params.get(param_key)
        if param is None:
            return False
        return (
            param.validation_status in {"OFFICIAL", "REPRODUCIBLE_TEST"}
            and param.value is not None
        )

    def evaluate_real_paid_recommendation_evidence(
        self,
        *,
        server: str,
        game_version: str,
        equipment_tier: int,
        path_ids: Sequence[str],
        action_type: FeedbackActionType,
        uses_five_stats: bool = False,
        uses_set_bonuses: bool = False,
    ) -> tuple[bool, tuple[str, ...], tuple[str, ...]]:
        """Decide whether authoritative RulePack evidence allows real material spending.

        User-supplied JSON flags (synthetic=false / is_synthetic=false) or arbitrary numeric
        overrides NEVER satisfy this gate; only verified rule scope, verified required rule
        parameters, and completed real-capture path acceptance unlock real paid recommendations.
        """
        del action_type
        blocking: list[str] = []
        prompts: list[str] = []

        if self.server.upper() != server.upper() or self.game_version != game_version:
            blocking.append("BLOCKED_RULE_PACK_VERSION_MISMATCH")
            prompts.append(
                f"规则包版本 ({self.server}/{self.game_version}) 与角色目标版本 "
                f"({server.upper()}/{game_version}) 不匹配，暂停真实材料消耗建议。"
            )

        if (
            self.combat_math_scope_server.upper() != server.upper()
            or self.combat_math_scope_tier < equipment_tier
            or self.combat_math_validation_status not in {"OFFICIAL", "REPRODUCIBLE_TEST"}
        ):
            blocking.append("BLOCKED_UNVERIFIED_COMBAT_MATH_SCOPE")
            prompts.append(
                f"当前战斗数学核仅验证至 {self.combat_math_scope_server} "
                f"<= {self.combat_math_scope_tier} 阶（{self.validated_anchor_scope}），"
                f"尚未覆盖 {server.upper()} {equipment_tier} 阶，暂停真实材料消耗建议。"
            )

        if not self.is_param_verified("effective_rate_resistance_cn_115"):
            blocking.append("BLOCKED_UNVERIFIED_RESISTANCE_R_RULE_010")
            prompts.append(
                "规则包中 RULE-010（三率白转黄抗性系数 r）尚未独立实采验证，"
                "暂停真实材料消耗建议。"
            )

        if not self.is_param_verified("affix_max_values_115"):
            blocking.append("BLOCKED_UNVERIFIED_AFFIX_CAPS_RULE_006")
            prompts.append(
                "规则包中 RULE-006（115 阶词条满值表与参考数值区间）尚未独立实采验证，"
                "暂停真实材料消耗建议。"
            )

        if uses_five_stats and not self.is_param_verified("five_stat_conversion_115"):
            blocking.append("BLOCKED_MISSING_FIVE_STAT_COEFFICIENTS_RULE_016")
            prompts.append(
                "规则包中 RULE-016（115 阶五维换算系数）尚未验证，暂停五维驱动的付费消耗建议。"
            )

        if uses_set_bonuses and not self.is_param_verified("set_bonuses_115"):
            blocking.append("BLOCKED_UNVERIFIED_SET_BONUSES_RULE_018")
            prompts.append(
                "规则包中 RULE-018（115 阶套装数值）尚未验证，暂停套装驱动的付费消耗建议。"
            )

        unaccepted_paths: list[str] = []
        for pid in path_ids:
            path_spec = self.official_paths.get(pid)
            if (
                pid not in self.real_capture_accepted_paths
                or path_spec is None
                or path_spec.numeric_validation_status != "verified"
            ):
                unaccepted_paths.append(pid)
        if unaccepted_paths or not path_ids:
            blocking.append("BLOCKED_PENDING_REAL_DATA_CAPTURE")
            joined = ", ".join(unaccepted_paths) if unaccepted_paths else "未指定流派"
            prompts.append(
                f"目标流派（{joined}）在 {server.upper()} {game_version} / {equipment_tier} 阶的"
                "实机验收状态为 PENDING_REAL_DATA_CAPTURE，"
                "未完成实机样本验收前暂停真实材料消耗建议。"
            )

        return len(blocking) == 0, tuple(dict.fromkeys(blocking)), tuple(dict.fromkeys(prompts))


def load_rule_pack(
    rules_dir: Path,
    *,
    server: str = "CN",
    game_version: str = "2.9.5B",
) -> RulePack:
    """Load validated core-mechanics.json and martial-paths.json into an immutable RulePack."""
    version_dir = rules_dir / server.lower() / game_version
    core_path = version_dir / "core-mechanics.json"
    paths_path = version_dir / "martial-paths.json"
    if not core_path.is_file() or not paths_path.is_file():
        raise DomainError(
            code="MISSING_RULE_PACK",
            message=(
                f"Required rule pack files missing under '{version_dir}' "
                f"(expected core-mechanics.json and martial-paths.json)."
            ),
        )

    core_doc: dict[str, Any] = json.loads(core_path.read_text(encoding="utf-8"))
    paths_doc: dict[str, Any] = json.loads(paths_path.read_text(encoding="utf-8"))

    meta = core_doc["_meta"]
    families: dict[str, dict[str, Any]] = {
        str(f["id"]): dict(f) for f in paths_doc["attribute_families"]
    }
    weapons = tuple(str(w["id"]) for w in paths_doc["weapon_subtypes"])
    arts: dict[str, MartialArtSpec] = {
        str(a["id"]): MartialArtSpec(
            id=str(a["id"]),
            name_zh=str(a["name_zh"]),
            weapon_subtype=str(a["weapon_subtype"]),
            attribute_family=str(a["attribute_family"]),
            official_path_id=str(a["official_path_id"]),
        )
        for a in paths_doc["martial_arts"]
    }
    official_paths: dict[str, MartialPathSpec] = {}
    for p in paths_doc["official_paths"]:
        wp = p["weapon_pair"]
        official_paths[str(p["id"])] = MartialPathSpec(
            id=str(p["id"]),
            name_zh=str(p["name_zh"]),
            attribute_family=str(p["attribute_family"]),
            main_martial_art_id=str(p["main_martial_art_id"]),
            sub_martial_art_id=str(p["sub_martial_art_id"]),
            weapon_pair=(str(wp[0]), str(wp[1])),
            allows_same_weapon_subtype=bool(p["allows_same_weapon_subtype"]),
            sub_build_ids=tuple(str(sb["id"]) for sb in p.get("sub_builds", [])),
            numeric_validation_status=str(p["numeric_validation_status"]),
            evaluation_tier_cap=str(p["evaluation_tier_cap"]),
            mvp_vertical_slice_role=str(p["mvp_vertical_slice_role"]),
        )

    tr_rules = core_doc["transmutation_rules"]
    math_scope = core_doc["combat_math_scope"]
    math_meta = math_scope["_meta"]
    chengyin_ref = core_doc["affix_rules"]["chengyin_cap_factor_reference"]
    chengyin_meta = chengyin_ref["_meta"]
    pending_raw = core_doc.get("pending_numeric_parameters", {})
    pending_params: dict[str, PendingParamStatus] = {}
    for key, entry in pending_raw.items():
        p_meta = entry["_meta"]
        pending_params[str(key)] = PendingParamStatus(
            param_key=str(key),
            rule_ids=tuple(str(r) for r in p_meta.get("rule_ids", ())),
            validation_status=str(p_meta["validation_status"]),
            value=entry.get("value"),
            pause_policy=str(entry.get("pause_policy", "")),
            measurement_checklist_item=str(entry.get("measurement_checklist_item", "")),
        )

    accepted_paths: set[str] = set()
    real_capture_raw = core_doc.get("real_capture_acceptance", {})
    if isinstance(real_capture_raw, dict):
        for path_key, cap_entry in real_capture_raw.items():
            if (
                isinstance(cap_entry, dict)
                and str(cap_entry.get("status", "")) == "ACCEPTED"
                and str(cap_entry.get("server", "")).upper() == str(meta["server"]).upper()
                and str(cap_entry.get("game_version", "")) == str(meta["game_version"])
                and int(cap_entry.get("tier", 0)) >= int(meta["tier"])
            ):
                accepted_paths.add(str(path_key))

    math_tier_raw = math_meta.get("tier", 0)
    math_tier = int(meta["tier"]) if math_tier_raw == "ALL" else int(math_tier_raw)
    chengyin_tier_raw = chengyin_meta.get("tier", 0)
    chengyin_tier = int(meta["tier"]) if chengyin_tier_raw == "ALL" else int(chengyin_tier_raw)

    return RulePack(
        server=str(meta["server"]).upper(),
        game_version=str(meta["game_version"]),
        tier=int(meta["tier"]),
        attribute_families=families,
        weapon_subtypes=weapons,
        martial_arts=arts,
        official_paths=official_paths,
        transmute_cooldown_days=int(
            tr_rules["transmute_correction"]["cooldown_days_cn_2_8_5_plus"]
        ),
        reset_cooldown_days=int(tr_rules["tuning_reset"]["cooldown_days_cn_2_8_5_plus"]),
        transmute_correction_min_tier=int(tr_rules["transmute_correction"]["min_current_tier"]),
        post_chengyin_min_origin_tier=int(tr_rules["post_chengyin_transmute"]["min_origin_tier"]),
        unified_library_size=int(tr_rules["unified_library_size"]),
        effective_rate_caps={
            str(k): float(v) for k, v in math_scope["effective_rate_caps"].items()
        },
        multiplier_bounds={str(k): float(v) for k, v in math_scope["multiplier_bounds"].items()},
        chengyin_cap_factor_reference=float(chengyin_ref["factor"]),
        chengyin_cap_scope_server=str(chengyin_meta["server"]).upper(),
        chengyin_cap_scope_tier=chengyin_tier,
        combat_math_scope_server=str(math_meta["server"]).upper(),
        combat_math_scope_tier=math_tier,
        combat_math_validation_status=str(math_meta["validation_status"]),
        validated_anchor_scope=str(math_scope.get("validated_anchor_scope", "")),
        real_capture_accepted_paths=frozenset(accepted_paths),
        pending_params=pending_params,
    )
