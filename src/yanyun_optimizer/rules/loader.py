"""Pure stdlib versioned rule-pack loader for calculator, optimizer, and planner."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
        chengyin_cap_factor_reference=float(
            core_doc["affix_rules"]["chengyin_cap_factor_reference"]["factor"]
        ),
        pending_params=pending_params,
    )
