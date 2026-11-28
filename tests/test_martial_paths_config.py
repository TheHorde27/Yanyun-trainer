"""Configuration skeleton tests for all 12 official martial paths and custom dual builds.

Scope note: Validates AC-039 configuration capability ONLY (schema, catalog completeness,
weapon pairing, custom dual legality, and synthetic representative fixtures). Calculation
parts of AC-039 belong to Sprint 1.3 and are intentionally NOT claimed as verified here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from yanyun_optimizer.rules.validator import (
    load_json_file,
    validate_build_config,
    validate_single_document,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
PROD_RULES_DIR = REPO_ROOT / "rules"
MARTIAL_PATHS_FILE = PROD_RULES_DIR / "cn" / "2.9.5B" / "martial-paths.json"
CORE_MECHANICS_FILE = PROD_RULES_DIR / "cn" / "2.9.5B" / "core-mechanics.json"
SYNTHETIC_DIR = REPO_ROOT / "tests" / "fixtures" / "synthetic"


def test_catalog_contains_all_12_official_paths_10_weapons_and_24_martial_arts() -> None:
    catalog: dict[str, Any] = load_json_file(MARTIAL_PATHS_FILE)
    assert len(catalog["attribute_families"]) == 4
    assert len(catalog["weapon_subtypes"]) == 10
    assert len(catalog["martial_arts"]) == 24
    assert len(catalog["official_paths"]) == 12

    path_ids = {p["id"] for p in catalog["official_paths"]}
    assert path_ids == {
        "mingjin_hong",
        "mingjin_ying",
        "mingjin_ting",
        "lieshi_wei",
        "lieshi_jun",
        "qiansi_yu",
        "qiansi_lin",
        "qiansi_yi",
        "pozhu_feng",
        "pozhu_chen",
        "pozhu_yuan",
        "pozhu_zun",
    }

    # No CN 115-tier path may falsely claim `verified` before independent sampling
    for path_entry in catalog["official_paths"]:
        assert path_entry["numeric_validation_status"] != "verified"


def test_unverified_cn_115_numeric_parameters_remain_null() -> None:
    mechanics: dict[str, Any] = load_json_file(CORE_MECHANICS_FILE)
    pending = mechanics["pending_numeric_parameters"]
    expected_pending = {
        "affix_max_values_115",
        "effective_rate_resistance_cn_115",
        "tuning_material_costs_115",
        "five_stat_conversion_115",
        "tuning_probability_distribution",
        "set_bonuses_115",
        "transmute_empty_pool_reset_policy",
        "post_chengyin_correction_allowed",
    }
    assert expected_pending.issubset(pending.keys())
    for key in expected_pending:
        assert pending[key]["value"] is None
        assert pending[key]["_meta"]["validation_status"] in {
            "PENDING_INDEPENDENT_VERIFICATION",
            "UNKNOWN",
        }


def test_all_12_official_paths_can_be_configured_and_validated() -> None:
    catalog: dict[str, Any] = load_json_file(MARTIAL_PATHS_FILE)
    arts = {art["id"]: art for art in catalog["martial_arts"]}

    for idx, path_entry in enumerate(catalog["official_paths"]):
        main_id = path_entry["main_martial_art_id"]
        sub_id = path_entry["sub_martial_art_id"]
        cfg: dict[str, Any] = {
            "mode": "official",
            "path_id": path_entry["id"],
            "sub_build_id": path_entry["sub_builds"][0]["id"],
            "main_martial_art_id": main_id,
            "sub_martial_art_id": sub_id,
            "weapons": {
                "main_weapon_subtype": arts[main_id]["weapon_subtype"],
                "sub_weapon_subtype": arts[sub_id]["weapon_subtype"],
                "main_equipment_id": f"eq-main-{idx}",
                "sub_equipment_id": f"eq-sub-{idx}",
            },
        }
        issues = validate_build_config(cfg, catalog)
        assert issues == [], f"Unexpected issues for {path_entry['id']}: {issues}"


def test_dual_spear_path_rejects_reusing_same_equipment_id() -> None:
    catalog: dict[str, Any] = load_json_file(MARTIAL_PATHS_FILE)
    cfg: dict[str, Any] = {
        "mode": "official",
        "path_id": "mingjin_ting",
        "main_martial_art_id": "jueyu_spear",
        "sub_martial_art_id": "boshan_spear",
        "weapons": {
            "main_weapon_subtype": "spear",
            "sub_weapon_subtype": "spear",
            "main_equipment_id": "same-spear-uuid",
            "sub_equipment_id": "same-spear-uuid",
        },
    }
    issues = validate_build_config(cfg, catalog)
    assert any(issue.code == "DUPLICATE_WEAPON_EQUIPMENT_ID" for issue in issues)


def test_custom_dual_martial_arts_allows_cross_family_and_same_weapon_but_blocks_invalid() -> None:
    catalog: dict[str, Any] = load_json_file(MARTIAL_PATHS_FILE)

    # Valid cross-family custom build (hengdao + umbrella)
    valid_cross: dict[str, Any] = {
        "mode": "custom",
        "path_id": "custom",
        "main_martial_art_id": "zhanxue_hengdao",
        "sub_martial_art_id": "jiuchong_umbrella",
        "weapons": {
            "main_weapon_subtype": "hengdao",
            "sub_weapon_subtype": "umbrella",
            "main_equipment_id": "eq-h1",
            "sub_equipment_id": "eq-u1",
        },
    }
    assert validate_build_config(valid_cross, catalog) == []

    # Valid same-weapon-subtype custom build (two distinct sword martial arts, distinct equipment)
    valid_dual_sword: dict[str, Any] = {
        "mode": "custom",
        "path_id": "custom",
        "main_martial_art_id": "wuming_sword",
        "sub_martial_art_id": "jiju_nine_sword",
        "weapons": {
            "main_weapon_subtype": "sword",
            "sub_weapon_subtype": "sword",
            "main_equipment_id": "eq-s1",
            "sub_equipment_id": "eq-s2",
        },
    }
    assert validate_build_config(valid_dual_sword, catalog) == []

    # Invalid: duplicate identical martial art
    invalid_dup_art: dict[str, Any] = {
        "mode": "custom",
        "path_id": "custom",
        "main_martial_art_id": "zhanxue_hengdao",
        "sub_martial_art_id": "zhanxue_hengdao",
        "weapons": {
            "main_weapon_subtype": "hengdao",
            "sub_weapon_subtype": "hengdao",
        },
    }
    issues_dup = validate_build_config(invalid_dup_art, catalog)
    assert any(issue.code == "DUPLICATE_MARTIAL_ART" for issue in issues_dup)

    # Invalid: weapon subtype does not match selected martial art
    invalid_weapon: dict[str, Any] = {
        "mode": "custom",
        "path_id": "custom",
        "main_martial_art_id": "zhanxue_hengdao",
        "sub_martial_art_id": "jiuqu_spear",
        "weapons": {
            "main_weapon_subtype": "sword",
            "sub_weapon_subtype": "spear",
        },
    }
    issues_weapon = validate_build_config(invalid_weapon, catalog)
    assert any(issue.code == "WEAPON_SUBTYPE_MISMATCH" for issue in issues_weapon)


def test_hengdao_and_huiyi_synthetic_fixtures_share_same_schema_and_validator() -> None:
    catalog: dict[str, Any] = load_json_file(MARTIAL_PATHS_FILE)
    registry: dict[str, Any] = load_json_file(PROD_RULES_DIR / "cn" / "rule-registry.json")
    registered_ids = {r["rule_id"] for r in registry["rules"]}

    for filename in (
        "hengdao_jue.build.json",
        "huiyi_mingjin.build.json",
        "custom_dual.build.json",
    ):
        fixture_path = SYNTHETIC_DIR / filename
        issues = validate_single_document(
            fixture_path,
            "build-config.schema.json",
            PROD_RULES_DIR,
            allow_synthetic=True,
            registered_rule_ids=registered_ids,
            martial_paths_doc=catalog,
        )
        assert issues == [], f"{filename} failed validation: {issues}"
