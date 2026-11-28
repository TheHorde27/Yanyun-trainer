"""Tests for versioned rule JSON Schema validation and production/synthetic isolation (AC-043)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from yanyun_optimizer.rules.__main__ import main as cli_main
from yanyun_optimizer.rules.validator import (
    load_json_file,
    validate_rules_directory,
    validate_single_document,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
PROD_RULES_DIR = REPO_ROOT / "rules"
SYNTHETIC_DIR = REPO_ROOT / "tests" / "fixtures" / "synthetic"


def _copy_rules_tree(tmp_path: Path) -> Path:
    dest = tmp_path / "rules"
    shutil.copytree(PROD_RULES_DIR, dest)
    return dest


def test_production_rules_and_synthetic_fixtures_pass_validation() -> None:
    report = validate_rules_directory(PROD_RULES_DIR, synthetic_paths=[SYNTHETIC_DIR])
    assert report.ok, report.format_text()
    assert len(report.checked_files) >= 6


def test_cli_returns_zero_on_valid_rules() -> None:
    exit_code = cli_main(
        [
            "--rules-dir",
            str(PROD_RULES_DIR),
            "--include-synthetic",
            str(SYNTHETIC_DIR),
        ]
    )
    assert exit_code == 0


def test_unregistered_rule_id_fails_with_file_and_reason(tmp_path: Path) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    mech_path = rules_dir / "cn" / "2.9.5B" / "core-mechanics.json"
    doc: dict[str, Any] = load_json_file(mech_path)
    doc["set_switching_rules"]["_meta"]["rule_ids"] = ["RULE-999"]
    mech_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    report = validate_rules_directory(rules_dir)
    assert not report.ok
    codes = {issue.code for issue in report.issues}
    assert "UNREGISTERED_RULE_ID" in codes
    assert any(
        issue.code == "UNREGISTERED_RULE_ID"
        and "core-mechanics.json" in issue.file_path
        and "RULE-999" in issue.message
        for issue in report.issues
    )


def test_missing_or_invalid_official_evidence_fails(tmp_path: Path) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    mech_path = rules_dir / "cn" / "2.9.5B" / "core-mechanics.json"
    doc: dict[str, Any] = load_json_file(mech_path)
    doc["set_switching_rules"]["_meta"]["sources"] = []
    mech_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    report = validate_rules_directory(rules_dir)
    assert not report.ok
    assert any(
        issue.code == "INVALID_EVIDENCE_FOR_STATUS"
        and "core-mechanics.json" in issue.file_path
        for issue in report.issues
    )


def test_forbidden_noncommercial_or_closed_source_origin_rejected(tmp_path: Path) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    reg_path = rules_dir / "cn" / "rule-registry.json"
    doc: dict[str, Any] = load_json_file(reg_path)
    doc["rules"][0]["sources"].append(
        {
            "source_type": "OSS_COMMIT",
            "label": "Forbidden lvjiang config",
            "repo_url": "https://github.com/wanda1416/lvjiang",
            "commit_sha": "eddb9ff273c9866d9040e5de28c22717b4ada1a5",
            "file_path": "config/system/yysls/affixes.yaml",
            "lines": "L1-L10",
        }
    )
    reg_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    report = validate_rules_directory(rules_dir)
    assert not report.ok
    assert any(
        issue.code == "FORBIDDEN_PROVENANCE" and "rule-registry.json" in issue.file_path
        for issue in report.issues
    )


def test_synthetic_data_smuggled_into_production_rules_dir_is_blocked(tmp_path: Path) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    smuggled_path = rules_dir / "cn" / "2.9.5B" / "smuggled.build.json"
    shutil.copyfile(SYNTHETIC_DIR / "hengdao_jue.build.json", smuggled_path)

    report = validate_rules_directory(rules_dir)
    assert not report.ok
    assert any(
        issue.code == "SYNTHETIC_IN_PRODUCTION" and "smuggled.build.json" in issue.file_path
        for issue in report.issues
    )

    exit_code = cli_main(["--rules-dir", str(rules_dir)])
    assert exit_code == 1


def test_pending_unverified_numeric_parameter_cannot_fill_default_number(tmp_path: Path) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    mech_path = rules_dir / "cn" / "2.9.5B" / "core-mechanics.json"
    doc: dict[str, Any] = load_json_file(mech_path)
    doc["pending_numeric_parameters"]["five_stat_conversion_115"]["value"] = {"jin_to_max": 1.25}
    mech_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    report = validate_rules_directory(rules_dir)
    assert not report.ok
    assert any(
        issue.code in {"SCHEMA_ERROR", "UNVERIFIED_NUMERIC_VALUE"}
        and "core-mechanics.json" in issue.file_path
        for issue in report.issues
    )


def test_synthetic_fixture_missing_explicit_synthetic_flag_is_rejected(tmp_path: Path) -> None:
    bad_fixture = tmp_path / "unmarked.build.json"
    doc: dict[str, Any] = load_json_file(SYNTHETIC_DIR / "hengdao_jue.build.json")
    doc["synthetic"] = False
    bad_fixture.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    report = validate_rules_directory(PROD_RULES_DIR, synthetic_paths=[bad_fixture])
    assert not report.ok
    assert any(
        issue.code == "SYNTHETIC_FLAG_REQUIRED" and "unmarked.build.json" in issue.file_path
        for issue in report.issues
    )


def test_missing_required_meta_fields_fail_with_schema_error(tmp_path: Path) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    mech_path = rules_dir / "cn" / "2.9.5B" / "core-mechanics.json"
    doc: dict[str, Any] = load_json_file(mech_path)
    del doc["_meta"]["server"]
    mech_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    report = validate_rules_directory(rules_dir)
    assert not report.ok
    assert any(
        issue.code == "SCHEMA_ERROR"
        and "core-mechanics.json" in issue.file_path
        and "_meta" in issue.json_path
        for issue in report.issues
    )


def test_unrecognized_json_file_in_production_rules_fails(tmp_path: Path) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    rogue_path = rules_dir / "cn" / "2.9.5B" / "rogue_unverified.json"
    rogue_path.write_text('{"arbitrary": 123}', encoding="utf-8")

    report = validate_rules_directory(rules_dir)
    assert not report.ok
    assert any(
        issue.code == "UNKNOWN_RULE_SCHEMA"
        and "rogue_unverified.json" in issue.file_path
        for issue in report.issues
    )


def test_missing_core_mechanics_fails_cli_and_reports_missing_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    mech_path = rules_dir / "cn" / "2.9.5B" / "core-mechanics.json"
    mech_path.unlink()

    exit_code = cli_main(["--rules-dir", str(rules_dir)])
    captured = capsys.readouterr().out
    assert exit_code != 0
    assert "MISSING_REQUIRED_RULE_FILE" in captured
    assert str(mech_path) in captured


def test_missing_martial_paths_fails_cli_and_blocks_build_config_validation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    mp_path = rules_dir / "cn" / "2.9.5B" / "martial-paths.json"
    mp_path.unlink()

    exit_code = cli_main(
        [
            "--rules-dir",
            str(rules_dir),
            "--include-synthetic",
            str(SYNTHETIC_DIR / "hengdao_jue.build.json"),
        ]
    )
    captured = capsys.readouterr().out
    assert exit_code != 0
    assert "MISSING_REQUIRED_RULE_FILE" in captured
    assert str(mp_path) in captured
    assert "MISSING_MARTIAL_PATHS_CATALOG" in captured

    # Direct single-document build-config validation without catalog must also error explicitly
    direct_issues = validate_single_document(
        SYNTHETIC_DIR / "hengdao_jue.build.json",
        "build-config.schema.json",
        rules_dir,
        allow_synthetic=True,
        martial_paths_doc=None,
    )
    assert any(issue.code == "MISSING_MARTIAL_PATHS_CATALOG" for issue in direct_issues)


def test_directory_and_metadata_server_or_version_mismatch_fails(tmp_path: Path) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    mech_path = rules_dir / "cn" / "2.9.5B" / "core-mechanics.json"
    mech_doc: dict[str, Any] = load_json_file(mech_path)
    mech_doc["_meta"]["game_version"] = "2.9.6A"
    mech_path.write_text(json.dumps(mech_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    mp_path = rules_dir / "cn" / "2.9.5B" / "martial-paths.json"
    mp_doc: dict[str, Any] = load_json_file(mp_path)
    mp_doc["_meta"]["server"] = "GLOBAL"
    mp_path.write_text(json.dumps(mp_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    report = validate_rules_directory(rules_dir, synthetic_paths=[SYNTHETIC_DIR])
    assert not report.ok
    assert any(
        issue.code == "DIRECTORY_METADATA_MISMATCH"
        and "core-mechanics.json" in issue.file_path
        and issue.json_path == "$._meta.game_version"
        for issue in report.issues
    )
    assert any(
        issue.code == "DIRECTORY_METADATA_MISMATCH"
        and "martial-paths.json" in issue.file_path
        and issue.json_path == "$._meta.server"
        for issue in report.issues
    )
    # Invalidated martial-paths.json must not be registered for build configs
    assert any(
        issue.code == "MISSING_MARTIAL_PATHS_CATALOG"
        and "hengdao_jue.build.json" in issue.file_path
        for issue in report.issues
    )


def test_multiple_versions_select_only_matching_martial_paths_catalog(tmp_path: Path) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    ver_300 = rules_dir / "cn" / "3.0.0"
    shutil.copytree(rules_dir / "cn" / "2.9.5B", ver_300)

    # Update 3.0.0 core-mechanics root version
    mech_300_path = ver_300 / "core-mechanics.json"
    mech_300: dict[str, Any] = load_json_file(mech_300_path)
    mech_300["_meta"]["game_version"] = "3.0.0"
    mech_300_path.write_text(json.dumps(mech_300, ensure_ascii=False, indent=2), encoding="utf-8")

    # Diverge 3.0.0 martial-paths catalog: lieshi_jun replaces sub_builds with a 3.0.0-only id
    mp_300_path = ver_300 / "martial-paths.json"
    mp_300: dict[str, Any] = load_json_file(mp_300_path)
    mp_300["_meta"]["game_version"] = "3.0.0"
    for path_entry in mp_300["official_paths"]:
        if path_entry["id"] == "lieshi_jun":
            path_entry["sub_builds"] = [{"id": "hengdao_v3_only", "name_zh": "3.0.0 专属横刀轴"}]
    mp_300_path.write_text(json.dumps(mp_300, ensure_ascii=False, indent=2), encoding="utf-8")

    base_cfg: dict[str, Any] = load_json_file(SYNTHETIC_DIR / "hengdao_jue.build.json")

    # 1) 2.9.5B config using 2.9.5B sub_build_id -> PASS (not overwritten by 3.0.0)
    cfg_295_ok = tmp_path / "cfg_295_ok.build.json"
    cfg_295_ok.write_text(json.dumps(base_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    # 2) 3.0.0 config using 3.0.0-only sub_build_id -> PASS
    cfg_300_ok_doc = json.loads(json.dumps(base_cfg))
    cfg_300_ok_doc["_meta"]["game_version"] = "3.0.0"
    cfg_300_ok_doc["sub_build_id"] = "hengdao_v3_only"
    cfg_300_ok = tmp_path / "cfg_300_ok.build.json"
    cfg_300_ok.write_text(
        json.dumps(cfg_300_ok_doc, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    report_ok = validate_rules_directory(rules_dir, synthetic_paths=[cfg_295_ok, cfg_300_ok])
    assert report_ok.ok, report_ok.format_text()

    # 3) 2.9.5B config trying to use 3.0.0-only sub_build_id -> FAIL
    cfg_295_cross_doc = json.loads(json.dumps(base_cfg))
    cfg_295_cross_doc["sub_build_id"] = "hengdao_v3_only"
    cfg_295_cross = tmp_path / "cfg_295_cross.build.json"
    cfg_295_cross.write_text(
        json.dumps(cfg_295_cross_doc, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 4) 3.0.0 config trying to use 2.9.5B-only sub_build_id -> FAIL
    cfg_300_cross_doc = json.loads(json.dumps(base_cfg))
    cfg_300_cross_doc["_meta"]["game_version"] = "3.0.0"
    cfg_300_cross_doc["sub_build_id"] = "pure_hengdao"
    cfg_300_cross = tmp_path / "cfg_300_cross.build.json"
    cfg_300_cross.write_text(
        json.dumps(cfg_300_cross_doc, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 5) Config declaring nonexistent game_version -> FAIL with MISSING_MARTIAL_PATHS_CATALOG
    cfg_missing_ver_doc = json.loads(json.dumps(base_cfg))
    cfg_missing_ver_doc["_meta"]["game_version"] = "9.9.9"
    cfg_missing_ver = tmp_path / "cfg_missing_ver.build.json"
    cfg_missing_ver.write_text(
        json.dumps(cfg_missing_ver_doc, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    report_bad = validate_rules_directory(
        rules_dir,
        synthetic_paths=[cfg_295_cross, cfg_300_cross, cfg_missing_ver],
    )
    assert not report_bad.ok
    assert any(
        issue.code == "UNKNOWN_SUB_BUILD" and "cfg_295_cross.build.json" in issue.file_path
        for issue in report_bad.issues
    )
    assert any(
        issue.code == "UNKNOWN_SUB_BUILD" and "cfg_300_cross.build.json" in issue.file_path
        for issue in report_bad.issues
    )
    assert any(
        issue.code == "MISSING_MARTIAL_PATHS_CATALOG"
        and "cfg_missing_ver.build.json" in issue.file_path
        for issue in report_bad.issues
    )


def test_illegal_martial_arts_null_reports_field_path_without_uncaught_exception(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rules_dir = _copy_rules_tree(tmp_path)
    mp_path = rules_dir / "cn" / "2.9.5B" / "martial-paths.json"
    doc: dict[str, Any] = load_json_file(mp_path)
    doc["martial_arts"] = None
    mp_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    exit_code = cli_main(
        [
            "--rules-dir",
            str(rules_dir),
            "--include-synthetic",
            str(SYNTHETIC_DIR / "hengdao_jue.build.json"),
        ]
    )
    captured = capsys.readouterr().out
    assert exit_code != 0
    assert "SCHEMA_ERROR" in captured
    assert "martial-paths.json" in captured
    assert "$.martial_arts" in captured
    # Broken catalog must not be registered; dependent build config reports missing catalog cleanly
    assert "MISSING_MARTIAL_PATHS_CATALOG" in captured
