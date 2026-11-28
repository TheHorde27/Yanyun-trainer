"""Tests for versioned rule JSON Schema validation and production/synthetic isolation (AC-043)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from yanyun_optimizer.rules.__main__ import main as cli_main
from yanyun_optimizer.rules.validator import load_json_file, validate_rules_directory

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

