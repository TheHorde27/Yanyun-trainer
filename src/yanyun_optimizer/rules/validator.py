"""Schema and semantic validator for versioned rules and build configurations.

Zero dependency on Web UI, FastAPI, SQLite, OCR, or LLM layers.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from yanyun_optimizer.rules.models import ValidationIssue, ValidationReport

SCHEMA_BY_FILENAME: dict[str, str] = {
    "rule-registry.json": "rule-registry.schema.json",
    "core-mechanics.json": "core-mechanics.schema.json",
    "martial-paths.json": "martial-paths.schema.json",
}

FORBIDDEN_UPSTREAM_HOSTS: tuple[str, ...] = (
    "wanda1416/lvjiang",
    "yysls.leoq7.com",
    "spongem.com",
    "cassianflorin/temper",
    "aruseito/yysls-equipment-simulator",
)

FORBIDDEN_SOURCE_EXTENSIONS: tuple[str, ...] = (".xlsx", ".wasm")


def load_json_file(path: Path) -> Any:
    """Load a UTF-8 JSON file from disk."""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _build_schema_registry(schema_dir: Path) -> tuple[Registry[Any], dict[str, dict[str, Any]]]:
    """Load all local Draft 2020-12 schemas into an offline referencing Registry."""
    registry: Registry[Any] = Registry()
    schemas: dict[str, dict[str, Any]] = {}
    for schema_path in sorted(schema_dir.glob("*.schema.json")):
        content = load_json_file(schema_path)
        if not isinstance(content, dict):
            raise ValueError(f"Schema file must contain a JSON object: {schema_path}")
        schemas[schema_path.name] = content
        resource: Resource[Any] = Resource.from_contents(
            content, default_specification=DRAFT202012
        )
        schema_id = content.get("$id")
        if isinstance(schema_id, str) and schema_id:
            registry = registry.with_resource(schema_id, resource)
        registry = registry.with_resource(schema_path.name, resource)
    return registry, schemas


def _resolve_schema_name(file_path: Path) -> str | None:
    if file_path.name in SCHEMA_BY_FILENAME:
        return SCHEMA_BY_FILENAME[file_path.name]
    if file_path.name.endswith(".build.json"):
        return "build-config.schema.json"
    return None


def _format_json_path(path_parts: Iterable[str | int]) -> str:
    parts = [str(part) for part in path_parts]
    return "$." + ".".join(parts) if parts else "$"


def _find_synthetic_markers(
    node: Any, file_label: str, path_parts: tuple[str | int, ...] = ()
) -> list[ValidationIssue]:
    """Recursively reject any synthetic markers inside production rule documents."""
    issues: list[ValidationIssue] = []
    if isinstance(node, Mapping):
        if node.get("synthetic") is True:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=_format_json_path((*path_parts, "synthetic")),
                    code="SYNTHETIC_IN_PRODUCTION",
                    message="Synthetic data marker ('synthetic': true) is forbidden in production.",
                )
            )
        if str(node.get("validation_status", "")).upper() == "SYNTHETIC":
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=_format_json_path((*path_parts, "validation_status")),
                    code="SYNTHETIC_IN_PRODUCTION",
                    message="Synthetic validation_status is forbidden in production rules.",
                )
            )
        for key, value in node.items():
            issues.extend(_find_synthetic_markers(value, file_label, (*path_parts, str(key))))
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            issues.extend(_find_synthetic_markers(item, file_label, (*path_parts, idx)))
    return issues


def _check_evidence_block(
    *,
    validation_status: str,
    sources: Sequence[Mapping[str, Any]],
    file_label: str,
    json_path: str,
) -> list[ValidationIssue]:
    """Validate provenance requirements and reject disallowed upstream data sources."""
    issues: list[ValidationIssue] = []
    source_types = {str(src.get("source_type", "")) for src in sources}

    if validation_status == "OFFICIAL":
        if "OFFICIAL_ANNOUNCEMENT" not in source_types:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=f"{json_path}.sources",
                    code="INVALID_EVIDENCE_FOR_STATUS",
                    message=(
                        "Status 'OFFICIAL' requires at least one 'OFFICIAL_ANNOUNCEMENT' source "
                        "with url and clause."
                    ),
                )
            )
    elif validation_status == "REPRODUCIBLE_TEST":
        if not source_types.intersection({"OSS_COMMIT", "REPRODUCIBLE_MEASUREMENT"}):
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=f"{json_path}.sources",
                    code="INVALID_EVIDENCE_FOR_STATUS",
                    message=(
                        "Status 'REPRODUCIBLE_TEST' requires at least one 'OSS_COMMIT' or "
                        "'REPRODUCIBLE_MEASUREMENT' source."
                    ),
                )
            )
    elif validation_status in {"IN_GAME_TEXT", "COMMUNITY_RESEARCH"} and len(sources) == 0:
        issues.append(
            ValidationIssue(
                file_path=file_label,
                json_path=f"{json_path}.sources",
                code="MISSING_EVIDENCE",
                message=f"Status '{validation_status}' requires non-empty sources.",
            )
        )

    for idx, src in enumerate(sources):
        src_path = f"{json_path}.sources.{idx}"
        for field in ("url", "repo_url"):
            val = str(src.get(field, "")).lower()
            for forbidden in FORBIDDEN_UPSTREAM_HOSTS:
                if forbidden in val:
                    issues.append(
                        ValidationIssue(
                            file_path=file_label,
                            json_path=f"{src_path}.{field}",
                            code="FORBIDDEN_PROVENANCE",
                            message=f"Forbidden non-compatible or closed-source origin: {val}",
                        )
                    )
        for field in ("url", "file_path"):
            val = str(src.get(field, "")).lower()
            for ext in FORBIDDEN_SOURCE_EXTENSIONS:
                if val.endswith(ext):
                    issues.append(
                        ValidationIssue(
                            file_path=file_label,
                            json_path=f"{src_path}.{field}",
                            code="FORBIDDEN_PROVENANCE",
                            message=(
                                f"Unauthorized upstream artifact ({ext}) cannot be a rule source."
                            ),
                        )
                    )
    return issues


def _walk_meta_and_pending_checks(
    node: Any,
    *,
    file_label: str,
    registered_rule_ids: set[str] | None,
    allow_synthetic: bool,
    path_parts: tuple[str | int, ...] = (),
) -> list[ValidationIssue]:
    """Recursively verify `_meta` provenance, registered rule_ids, and unverified numeric guards."""
    issues: list[ValidationIssue] = []
    if isinstance(node, Mapping):
        meta = node.get("_meta")
        if isinstance(meta, Mapping):
            meta_path = _format_json_path((*path_parts, "_meta"))
            rule_ids = meta.get("rule_ids", [])
            if registered_rule_ids is not None and isinstance(rule_ids, list):
                for idx, rid in enumerate(rule_ids):
                    if str(rid) not in registered_rule_ids:
                        issues.append(
                            ValidationIssue(
                                file_path=file_label,
                                json_path=f"{meta_path}.rule_ids.{idx}",
                                code="UNREGISTERED_RULE_ID",
                                message=f"Rule ID '{rid}' is not registered in rule-registry.json.",
                            )
                        )
            status = str(meta.get("validation_status", ""))
            sources = meta.get("sources", [])
            if not allow_synthetic and isinstance(sources, list):
                issues.extend(
                    _check_evidence_block(
                        validation_status=status,
                        sources=[s for s in sources if isinstance(s, Mapping)],
                        file_label=file_label,
                        json_path=meta_path,
                    )
                )
            if (
                status in {"PENDING_INDEPENDENT_VERIFICATION", "UNKNOWN"}
                and "value" in node
                and node["value"] is not None
            ):
                issues.append(
                    ValidationIssue(
                        file_path=file_label,
                        json_path=_format_json_path((*path_parts, "value")),
                        code="UNVERIFIED_NUMERIC_VALUE",
                        message=(
                            f"Field with validation_status '{status}' must keep value=null "
                            "instead of filling unverified default numbers."
                        ),
                    )
                )
        for key, value in node.items():
            if key == "_meta":
                continue
            issues.extend(
                _walk_meta_and_pending_checks(
                    value,
                    file_label=file_label,
                    registered_rule_ids=registered_rule_ids,
                    allow_synthetic=allow_synthetic,
                    path_parts=(*path_parts, str(key)),
                )
            )
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            issues.extend(
                _walk_meta_and_pending_checks(
                    item,
                    file_label=file_label,
                    registered_rule_ids=registered_rule_ids,
                    allow_synthetic=allow_synthetic,
                    path_parts=(*path_parts, idx),
                )
            )
    return issues


def _validate_registry_semantics(doc: Mapping[str, Any], file_label: str) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    seen_ids: set[str] = set()
    rules = doc.get("rules", [])
    if not isinstance(rules, list):
        return issues
    for idx, entry in enumerate(rules):
        if not isinstance(entry, Mapping):
            continue
        rid = str(entry.get("rule_id", ""))
        entry_path = f"$.rules.{idx}"
        if rid in seen_ids:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=f"{entry_path}.rule_id",
                    code="DUPLICATE_RULE_ID",
                    message=f"Duplicate rule_id '{rid}' in rule-registry.json.",
                )
            )
        seen_ids.add(rid)
        sources = entry.get("sources", [])
        issues.extend(
            _check_evidence_block(
                validation_status=str(entry.get("validation_status", "")),
                sources=[s for s in sources if isinstance(s, Mapping)]
                if isinstance(sources, list)
                else [],
                file_label=file_label,
                json_path=entry_path,
            )
        )
    return issues


def _validate_martial_paths_semantics(
    doc: Mapping[str, Any], file_label: str
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    families = {
        str(f["id"]): f
        for f in doc.get("attribute_families", [])
        if isinstance(f, Mapping) and "id" in f
    }
    weapons = {
        str(w["id"]): w
        for w in doc.get("weapon_subtypes", [])
        if isinstance(w, Mapping) and "id" in w
    }
    arts: dict[str, Mapping[str, Any]] = {}
    for idx, art in enumerate(doc.get("martial_arts", [])):
        if not isinstance(art, Mapping):
            continue
        art_id = str(art.get("id", ""))
        if art_id in arts:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=f"$.martial_arts.{idx}.id",
                    code="DUPLICATE_MARTIAL_ART_ID",
                    message=f"Duplicate martial art id '{art_id}'.",
                )
            )
        arts[art_id] = art
        if str(art.get("weapon_subtype", "")) not in weapons:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=f"$.martial_arts.{idx}.weapon_subtype",
                    code="UNKNOWN_WEAPON_SUBTYPE",
                    message=f"Unknown weapon_subtype '{art.get('weapon_subtype')}'.",
                )
            )
        if str(art.get("attribute_family", "")) not in families:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=f"$.martial_arts.{idx}.attribute_family",
                    code="UNKNOWN_ATTRIBUTE_FAMILY",
                    message=f"Unknown attribute_family '{art.get('attribute_family')}'.",
                )
            )

    seen_paths: set[str] = set()
    for idx, path_entry in enumerate(doc.get("official_paths", [])):
        if not isinstance(path_entry, Mapping):
            continue
        p_path = f"$.official_paths.{idx}"
        pid = str(path_entry.get("id", ""))
        if pid in seen_paths:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=f"{p_path}.id",
                    code="DUPLICATE_PATH_ID",
                    message=f"Duplicate official path id '{pid}'.",
                )
            )
        seen_paths.add(pid)
        if str(path_entry.get("attribute_family", "")) not in families:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=f"{p_path}.attribute_family",
                    code="UNKNOWN_ATTRIBUTE_FAMILY",
                    message=f"Unknown attribute_family '{path_entry.get('attribute_family')}'.",
                )
            )
        main_id = str(path_entry.get("main_martial_art_id", ""))
        sub_id = str(path_entry.get("sub_martial_art_id", ""))
        if main_id == sub_id:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=p_path,
                    code="DUPLICATE_MARTIAL_ART_PAIR",
                    message=f"Path '{pid}' must reference two distinct martial arts.",
                )
            )
        main_art = arts.get(main_id)
        sub_art = arts.get(sub_id)
        if main_art is None:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=f"{p_path}.main_martial_art_id",
                    code="UNKNOWN_MARTIAL_ART",
                    message=f"Unknown main_martial_art_id '{main_id}'.",
                )
            )
        if sub_art is None:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path=f"{p_path}.sub_martial_art_id",
                    code="UNKNOWN_MARTIAL_ART",
                    message=f"Unknown sub_martial_art_id '{sub_id}'.",
                )
            )
        if main_art is not None and sub_art is not None:
            expected_pair = [str(main_art["weapon_subtype"]), str(sub_art["weapon_subtype"])]
            declared_pair = path_entry.get("weapon_pair")
            if declared_pair != expected_pair:
                issues.append(
                    ValidationIssue(
                        file_path=file_label,
                        json_path=f"{p_path}.weapon_pair",
                        code="WEAPON_PAIR_MISMATCH",
                        message=(
                            f"Path '{pid}' weapon_pair {declared_pair} does not match "
                            f"martial arts {expected_pair}."
                        ),
                    )
                )
            same_subtype = expected_pair[0] == expected_pair[1]
            if bool(path_entry.get("allows_same_weapon_subtype")) != same_subtype:
                issues.append(
                    ValidationIssue(
                        file_path=file_label,
                        json_path=f"{p_path}.allows_same_weapon_subtype",
                        code="SAME_WEAPON_FLAG_MISMATCH",
                        message=(
                            f"Path '{pid}' allows_same_weapon_subtype must be {same_subtype}."
                        ),
                    )
                )
    return issues


def validate_build_config(
    doc: Mapping[str, Any],
    martial_paths_doc: Mapping[str, Any],
    file_path: str = "<memory>",
) -> list[ValidationIssue]:
    """Validate an official or custom dual martial-art build config against the catalog."""
    issues: list[ValidationIssue] = []
    arts = {
        str(art["id"]): art
        for art in martial_paths_doc.get("martial_arts", [])
        if isinstance(art, Mapping) and "id" in art
    }
    official_paths = {
        str(p["id"]): p
        for p in martial_paths_doc.get("official_paths", [])
        if isinstance(p, Mapping) and "id" in p
    }

    mode = str(doc.get("mode", ""))
    path_id = str(doc.get("path_id", ""))
    main_id = str(doc.get("main_martial_art_id", ""))
    sub_id = str(doc.get("sub_martial_art_id", ""))

    if main_id not in arts:
        issues.append(
            ValidationIssue(
                file_path=file_path,
                json_path="$.main_martial_art_id",
                code="UNKNOWN_MARTIAL_ART",
                message=f"Unknown main_martial_art_id '{main_id}'.",
            )
        )
    if sub_id not in arts:
        issues.append(
            ValidationIssue(
                file_path=file_path,
                json_path="$.sub_martial_art_id",
                code="UNKNOWN_MARTIAL_ART",
                message=f"Unknown sub_martial_art_id '{sub_id}'.",
            )
        )
    if main_id == sub_id:
        issues.append(
            ValidationIssue(
                file_path=file_path,
                json_path="$.sub_martial_art_id",
                code="DUPLICATE_MARTIAL_ART",
                message="Main and sub martial arts must be two distinct martial arts.",
            )
        )

    if mode == "official":
        path_def = official_paths.get(path_id)
        if path_def is None:
            issues.append(
                ValidationIssue(
                    file_path=file_path,
                    json_path="$.path_id",
                    code="UNKNOWN_OFFICIAL_PATH",
                    message=f"Official path '{path_id}' is not defined in martial-paths.json.",
                )
            )
        else:
            expected_arts = {
                str(path_def["main_martial_art_id"]),
                str(path_def["sub_martial_art_id"]),
            }
            if {main_id, sub_id} != expected_arts:
                issues.append(
                    ValidationIssue(
                        file_path=file_path,
                        json_path="$.main_martial_art_id",
                        code="OFFICIAL_PATH_MARTIAL_ART_MISMATCH",
                        message=(
                            f"Official path '{path_id}' requires martial arts "
                            f"{sorted(expected_arts)}, got {sorted({main_id, sub_id})}."
                        ),
                    )
                )
            sub_build_id = doc.get("sub_build_id")
            if sub_build_id is not None:
                valid_sub_builds = {
                    str(sb["id"])
                    for sb in path_def.get("sub_builds", [])
                    if isinstance(sb, Mapping) and "id" in sb
                }
                if str(sub_build_id) not in valid_sub_builds:
                    issues.append(
                        ValidationIssue(
                            file_path=file_path,
                            json_path="$.sub_build_id",
                            code="UNKNOWN_SUB_BUILD",
                            message=(
                                f"sub_build_id '{sub_build_id}' is not defined for path "
                                f"'{path_id}'."
                            ),
                        )
                    )
    elif mode == "custom" and path_id != "custom":
        issues.append(
            ValidationIssue(
                file_path=file_path,
                json_path="$.path_id",
                code="INVALID_CUSTOM_PATH_ID",
                message="Custom build mode requires path_id == 'custom'.",
            )
        )

    weapons = doc.get("weapons")
    if isinstance(weapons, Mapping):
        if main_id in arts:
            expected_main_weapon = str(arts[main_id]["weapon_subtype"])
            if str(weapons.get("main_weapon_subtype", "")) != expected_main_weapon:
                issues.append(
                    ValidationIssue(
                        file_path=file_path,
                        json_path="$.weapons.main_weapon_subtype",
                        code="WEAPON_SUBTYPE_MISMATCH",
                        message=(
                            f"Martial art '{main_id}' requires weapon '{expected_main_weapon}', "
                            f"got '{weapons.get('main_weapon_subtype')}'."
                        ),
                    )
                )
        if sub_id in arts:
            expected_sub_weapon = str(arts[sub_id]["weapon_subtype"])
            if str(weapons.get("sub_weapon_subtype", "")) != expected_sub_weapon:
                issues.append(
                    ValidationIssue(
                        file_path=file_path,
                        json_path="$.weapons.sub_weapon_subtype",
                        code="WEAPON_SUBTYPE_MISMATCH",
                        message=(
                            f"Martial art '{sub_id}' requires weapon '{expected_sub_weapon}', "
                            f"got '{weapons.get('sub_weapon_subtype')}'."
                        ),
                    )
                )
        main_eq = weapons.get("main_equipment_id")
        sub_eq = weapons.get("sub_equipment_id")
        if main_eq is not None and sub_eq is not None and str(main_eq) == str(sub_eq):
            issues.append(
                ValidationIssue(
                    file_path=file_path,
                    json_path="$.weapons.sub_equipment_id",
                    code="DUPLICATE_WEAPON_EQUIPMENT_ID",
                    message=(
                        f"Main and sub weapon slots cannot reuse the same equipment_id '{main_eq}'."
                    ),
                )
            )
    return issues


def validate_single_document(
    file_path: Path,
    schema_name: str,
    rules_root: Path,
    *,
    allow_synthetic: bool = False,
    registered_rule_ids: set[str] | None = None,
    martial_paths_doc: Mapping[str, Any] | None = None,
) -> list[ValidationIssue]:
    """Validate one JSON document against its Draft 2020-12 schema and semantic invariants."""
    file_label = str(file_path)
    issues: list[ValidationIssue] = []

    if not allow_synthetic and any(
        "synthetic" in part.lower() for part in file_path.parts
    ):
        issues.append(
            ValidationIssue(
                file_path=file_label,
                json_path="$",
                code="SYNTHETIC_IN_PRODUCTION",
                message=(
                    "Files with 'synthetic' in path/name are forbidden inside production rules."
                ),
            )
        )

    try:
        doc = load_json_file(file_path)
    except json.JSONDecodeError as exc:
        issues.append(
            ValidationIssue(
                file_path=file_label,
                json_path="$",
                code="INVALID_JSON",
                message=f"Malformed JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}",
            )
        )
        return issues

    if not allow_synthetic:
        issues.extend(_find_synthetic_markers(doc, file_label))
    elif not (isinstance(doc, Mapping) and doc.get("synthetic") is True):
        issues.append(
            ValidationIssue(
                file_path=file_label,
                json_path="$.synthetic",
                code="SYNTHETIC_FLAG_REQUIRED",
                message="Synthetic fixtures must explicitly declare top-level 'synthetic': true.",
            )
        )

    schema_dir = rules_root / "schema"
    registry, schemas = _build_schema_registry(schema_dir)
    if schema_name not in schemas:
        issues.append(
            ValidationIssue(
                file_path=file_label,
                json_path="$",
                code="MISSING_SCHEMA",
                message=f"Schema '{schema_name}' not found in {schema_dir}.",
            )
        )
        return issues

    validator = Draft202012Validator(schemas[schema_name], registry=registry)
    for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.absolute_path)):
        issues.append(
            ValidationIssue(
                file_path=file_label,
                json_path=_format_json_path(err.absolute_path),
                code="SCHEMA_ERROR",
                message=err.message,
            )
        )

    if isinstance(doc, Mapping):
        if schema_name == "rule-registry.schema.json":
            issues.extend(_validate_registry_semantics(doc, file_label))
        else:
            issues.extend(
                _walk_meta_and_pending_checks(
                    doc,
                    file_label=file_label,
                    registered_rule_ids=registered_rule_ids,
                    allow_synthetic=allow_synthetic,
                )
            )
        if schema_name == "martial-paths.schema.json":
            issues.extend(_validate_martial_paths_semantics(doc, file_label))
        if schema_name == "build-config.schema.json" and martial_paths_doc is not None:
            issues.extend(validate_build_config(doc, martial_paths_doc, file_label))

    return issues


def validate_rules_directory(
    rules_root: Path,
    synthetic_paths: Sequence[Path] = (),
) -> ValidationReport:
    """Validate all production rules under `rules_root` and optional synthetic fixture paths."""
    checked_files: list[str] = []
    issues: list[ValidationIssue] = []

    schema_dir = rules_root / "schema"
    if not schema_dir.is_dir():
        issues.append(
            ValidationIssue(
                file_path=str(schema_dir),
                json_path="$",
                code="MISSING_SCHEMA_DIR",
                message="Rules schema directory does not exist.",
            )
        )
        return ValidationReport(checked_files=(), issues=tuple(issues))

    # Load registered rule_ids from all rule-registry.json files first
    registered_rule_ids: set[str] = set()
    martial_paths_doc: Mapping[str, Any] | None = None
    production_files = sorted(
        p for p in rules_root.rglob("*.json") if schema_dir not in p.parents
    )

    for path in production_files:
        if path.name == "rule-registry.json":
            try:
                reg_doc = load_json_file(path)
                if isinstance(reg_doc, Mapping) and isinstance(reg_doc.get("rules"), list):
                    for entry in reg_doc["rules"]:
                        if isinstance(entry, Mapping) and isinstance(entry.get("rule_id"), str):
                            registered_rule_ids.add(entry["rule_id"])
            except json.JSONDecodeError:
                pass
        elif path.name == "martial-paths.json":
            try:
                mp_doc = load_json_file(path)
                if isinstance(mp_doc, Mapping):
                    martial_paths_doc = mp_doc
            except json.JSONDecodeError:
                pass

    if not registered_rule_ids:
        issues.append(
            ValidationIssue(
                file_path=str(rules_root),
                json_path="$",
                code="MISSING_RULE_REGISTRY",
                message="No registered rule_ids found; expected a valid rule-registry.json.",
            )
        )

    for path in production_files:
        checked_files.append(str(path))
        schema_name = _resolve_schema_name(path)
        if schema_name is None:
            if any("synthetic" in part.lower() for part in path.parts):
                issues.append(
                    ValidationIssue(
                        file_path=str(path),
                        json_path="$",
                        code="SYNTHETIC_IN_PRODUCTION",
                        message="Synthetic file is forbidden inside production rules directory.",
                    )
                )
            else:
                try:
                    raw = load_json_file(path)
                    syn_issues = _find_synthetic_markers(raw, str(path))
                    if syn_issues:
                        issues.extend(syn_issues)
                        continue
                except json.JSONDecodeError:
                    pass
                issues.append(
                    ValidationIssue(
                        file_path=str(path),
                        json_path="$",
                        code="UNKNOWN_RULE_SCHEMA",
                        message=(
                            f"Unrecognized production rule filename '{path.name}'; "
                            "every JSON under rules/ must map to a registered schema."
                        ),
                    )
                )
            continue

        issues.extend(
            validate_single_document(
                path,
                schema_name,
                rules_root,
                allow_synthetic=False,
                registered_rule_ids=registered_rule_ids,
                martial_paths_doc=martial_paths_doc,
            )
        )

    # Validate optional synthetic fixtures using the exact same build-config schema & rules
    expanded_synthetic: list[Path] = []
    for sp in synthetic_paths:
        if sp.is_dir():
            expanded_synthetic.extend(sorted(sp.rglob("*.build.json")))
        elif sp.is_file():
            expanded_synthetic.append(sp)
        else:
            issues.append(
                ValidationIssue(
                    file_path=str(sp),
                    json_path="$",
                    code="MISSING_SYNTHETIC_PATH",
                    message=f"Synthetic fixture path does not exist: {sp}",
                )
            )

    for sp in expanded_synthetic:
        checked_files.append(str(sp))
        issues.extend(
            validate_single_document(
                sp,
                "build-config.schema.json",
                rules_root,
                allow_synthetic=True,
                registered_rule_ids=registered_rule_ids,
                martial_paths_doc=martial_paths_doc,
            )
        )

    return ValidationReport(
        checked_files=tuple(checked_files),
        issues=tuple(issues),
    )
