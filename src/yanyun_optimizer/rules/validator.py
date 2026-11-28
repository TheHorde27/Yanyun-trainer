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

REQUIRED_VERSION_FILES: tuple[str, ...] = (
    "core-mechanics.json",
    "martial-paths.json",
)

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


def _validate_directory_alignment(
    doc: Mapping[str, Any],
    *,
    schema_name: str,
    file_label: str,
    expected_server: str | None,
    expected_game_version: str | None,
) -> list[ValidationIssue]:
    """Ensure directory server/version segments match document root metadata."""
    issues: list[ValidationIssue] = []
    if schema_name == "rule-registry.schema.json":
        if expected_server is not None:
            declared_server = str(doc.get("server", "")).upper()
            if declared_server != expected_server.upper():
                issues.append(
                    ValidationIssue(
                        file_path=file_label,
                        json_path="$.server",
                        code="DIRECTORY_METADATA_MISMATCH",
                        message=(
                            f"Directory server '{expected_server.upper()}' does not match "
                            f"root server '{doc.get('server')}'."
                        ),
                    )
                )
        return issues

    meta = doc.get("_meta")
    if not isinstance(meta, Mapping):
        return issues

    if expected_server is not None:
        declared_server = str(meta.get("server", "")).upper()
        if declared_server != expected_server.upper():
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path="$._meta.server",
                    code="DIRECTORY_METADATA_MISMATCH",
                    message=(
                        f"Directory server '{expected_server.upper()}' does not match "
                        f"root _meta.server '{meta.get('server')}'."
                    ),
                )
            )
    if expected_game_version is not None:
        declared_version = str(meta.get("game_version", ""))
        if declared_version != expected_game_version:
            issues.append(
                ValidationIssue(
                    file_path=file_label,
                    json_path="$._meta.game_version",
                    code="DIRECTORY_METADATA_MISMATCH",
                    message=(
                        f"Directory version '{expected_game_version}' does not match "
                        f"root _meta.game_version '{declared_version}'."
                    ),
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
    raw_families = doc.get("attribute_families")
    raw_weapons = doc.get("weapon_subtypes")
    raw_arts = doc.get("martial_arts")
    raw_paths = doc.get("official_paths")
    if not (
        isinstance(raw_families, list)
        and isinstance(raw_weapons, list)
        and isinstance(raw_arts, list)
        and isinstance(raw_paths, list)
    ):
        return issues

    families = {
        str(f["id"]): f for f in raw_families if isinstance(f, Mapping) and "id" in f
    }
    weapons = {
        str(w["id"]): w for w in raw_weapons if isinstance(w, Mapping) and "id" in w
    }
    arts: dict[str, Mapping[str, Any]] = {}
    for idx, art in enumerate(raw_arts):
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
    for idx, path_entry in enumerate(raw_paths):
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
    raw_arts = martial_paths_doc.get("martial_arts")
    raw_paths = martial_paths_doc.get("official_paths")
    if not (isinstance(raw_arts, list) and isinstance(raw_paths, list)):
        issues.append(
            ValidationIssue(
                file_path=file_path,
                json_path="$._meta",
                code="INVALID_MARTIAL_PATHS_CATALOG",
                message="Provided martial-paths catalog does not have valid list structures.",
            )
        )
        return issues

    arts = {str(art["id"]): art for art in raw_arts if isinstance(art, Mapping) and "id" in art}
    official_paths = {
        str(p["id"]): p for p in raw_paths if isinstance(p, Mapping) and "id" in p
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


def _select_catalog_for_build(
    doc: Mapping[str, Any],
    *,
    file_label: str,
    martial_paths_doc: Mapping[str, Any] | None,
    martial_paths_catalogs: Mapping[tuple[str, str], Mapping[str, Any]] | None,
) -> tuple[Mapping[str, Any] | None, ValidationIssue | None]:
    """Select the exact matching validated martial-paths catalog by (server, game_version)."""
    meta = doc.get("_meta")
    if not isinstance(meta, Mapping):
        return None, ValidationIssue(
            file_path=file_label,
            json_path="$._meta",
            code="MISSING_MARTIAL_PATHS_CATALOG",
            message="Cannot resolve martial-paths catalog without valid root _meta.",
        )

    cfg_server = str(meta.get("server", "")).upper()
    cfg_version = str(meta.get("game_version", ""))

    if martial_paths_catalogs is not None:
        catalog = martial_paths_catalogs.get((cfg_server, cfg_version))
        if catalog is None:
            return None, ValidationIssue(
                file_path=file_label,
                json_path="$._meta",
                code="MISSING_MARTIAL_PATHS_CATALOG",
                message=(
                    f"No valid martial-paths.json catalog found for "
                    f"server='{cfg_server}', game_version='{cfg_version}'."
                ),
            )
        return catalog, None

    if martial_paths_doc is None:
        return None, ValidationIssue(
            file_path=file_label,
            json_path="$._meta",
            code="MISSING_MARTIAL_PATHS_CATALOG",
            message=(
                f"No martial-paths.json catalog available to validate build config for "
                f"server='{cfg_server}', game_version='{cfg_version}'."
            ),
        )

    cat_meta = martial_paths_doc.get("_meta")
    if isinstance(cat_meta, Mapping):
        cat_server = str(cat_meta.get("server", "")).upper()
        cat_version = str(cat_meta.get("game_version", ""))
        if (cat_server, cat_version) != (cfg_server, cfg_version):
            return None, ValidationIssue(
                file_path=file_label,
                json_path="$._meta",
                code="MISSING_MARTIAL_PATHS_CATALOG",
                message=(
                    f"Build config targets ({cfg_server}, {cfg_version}), but provided catalog "
                    f"is ({cat_server}, {cat_version})."
                ),
            )
    return martial_paths_doc, None


def validate_single_document(
    file_path: Path,
    schema_name: str,
    rules_root: Path,
    *,
    allow_synthetic: bool = False,
    registered_rule_ids: set[str] | None = None,
    martial_paths_doc: Mapping[str, Any] | None = None,
    martial_paths_catalogs: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
    expected_server: str | None = None,
    expected_game_version: str | None = None,
    _preloaded_schemas: tuple[Registry[Any], dict[str, dict[str, Any]]] | None = None,
) -> list[ValidationIssue]:
    """Validate one JSON document against its Draft 2020-12 schema and semantic invariants.

    Stops structure-dependent semantic checks immediately whenever JSON Schema validation fails.
    """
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

    if _preloaded_schemas is not None:
        registry, schemas = _preloaded_schemas
    else:
        registry, schemas = _build_schema_registry(rules_root / "schema")

    if schema_name not in schemas:
        issues.append(
            ValidationIssue(
                file_path=file_label,
                json_path="$",
                code="MISSING_SCHEMA",
                message=f"Schema '{schema_name}' not found in {rules_root / 'schema'}.",
            )
        )
        return issues

    validator = Draft202012Validator(schemas[schema_name], registry=registry)
    schema_issues: list[ValidationIssue] = [
        ValidationIssue(
            file_path=file_label,
            json_path=_format_json_path(err.absolute_path),
            code="SCHEMA_ERROR",
            message=err.message,
        )
        for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.absolute_path))
    ]
    if schema_issues:
        issues.extend(schema_issues)
        return issues

    if not isinstance(doc, Mapping):
        return issues

    issues.extend(
        _validate_directory_alignment(
            doc,
            schema_name=schema_name,
            file_label=file_label,
            expected_server=expected_server,
            expected_game_version=expected_game_version,
        )
    )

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

    if schema_name == "build-config.schema.json":
        catalog, catalog_issue = _select_catalog_for_build(
            doc,
            file_label=file_label,
            martial_paths_doc=martial_paths_doc,
            martial_paths_catalogs=martial_paths_catalogs,
        )
        if catalog_issue is not None:
            issues.append(catalog_issue)
        elif catalog is not None:
            issues.extend(validate_build_config(doc, catalog, file_label))

    return issues


def _extract_expected_location(
    path: Path, rules_root: Path, schema_name: str
) -> tuple[str | None, str | None, ValidationIssue | None]:
    """Derive expected (server, game_version) from production directory layout."""
    rel = path.relative_to(rules_root)
    if schema_name == "rule-registry.schema.json":
        if len(rel.parts) != 2:
            return None, None, ValidationIssue(
                file_path=str(path),
                json_path="$",
                code="INVALID_RULE_LAYOUT",
                message="rule-registry.json must be located at rules/<server>/rule-registry.json.",
            )
        return rel.parts[0].upper(), None, None

    if len(rel.parts) != 3:
        return None, None, ValidationIssue(
            file_path=str(path),
            json_path="$",
            code="INVALID_RULE_LAYOUT",
            message=(
                f"Versioned rule file '{path.name}' must be located at "
                "rules/<server>/<game_version>/<filename>."
            ),
        )
    return rel.parts[0].upper(), rel.parts[1], None


def _check_rule_pack_completeness(rules_root: Path, schema_dir: Path) -> list[ValidationIssue]:
    """Verify every server/version rule pack contains all required files."""
    issues: list[ValidationIssue] = []
    server_dirs = [
        d
        for d in sorted(rules_root.iterdir())
        if d.is_dir() and d.resolve() != schema_dir.resolve()
    ]
    if not server_dirs:
        issues.append(
            ValidationIssue(
                file_path=str(rules_root),
                json_path="$",
                code="MISSING_SERVER_RULES_DIR",
                message="No server rule directories found under rules root.",
            )
        )
        return issues

    for server_dir in server_dirs:
        server_code = server_dir.name.upper()
        registry_path = server_dir / "rule-registry.json"
        if not registry_path.is_file():
            issues.append(
                ValidationIssue(
                    file_path=str(registry_path),
                    json_path="$",
                    code="MISSING_REQUIRED_RULE_FILE",
                    message=(
                        f"Missing required rule-registry.json for server '{server_code}': "
                        f"{registry_path}"
                    ),
                )
            )

        version_dirs = [d for d in sorted(server_dir.iterdir()) if d.is_dir()]
        if not version_dirs:
            issues.append(
                ValidationIssue(
                    file_path=str(server_dir),
                    json_path="$",
                    code="MISSING_RULE_VERSION_DIR",
                    message=f"No versioned rule directories found under server '{server_code}'.",
                )
            )
            continue

        for ver_dir in version_dirs:
            for required_name in REQUIRED_VERSION_FILES:
                required_path = ver_dir / required_name
                if not required_path.is_file():
                    issues.append(
                        ValidationIssue(
                            file_path=str(required_path),
                            json_path="$",
                            code="MISSING_REQUIRED_RULE_FILE",
                            message=(
                                f"Missing required '{required_name}' for rule pack "
                                f"({server_code}, {ver_dir.name}): {required_path}"
                            ),
                        )
                    )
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

    preloaded_schemas = _build_schema_registry(schema_dir)

    # 1. Check required files per server and version pack before/alongside file validation
    issues.extend(_check_rule_pack_completeness(rules_root, schema_dir))

    production_files = sorted(
        p for p in rules_root.rglob("*.json") if schema_dir not in p.parents
    )

    registry_files: list[Path] = []
    catalog_files: list[Path] = []
    mechanics_files: list[Path] = []
    prod_build_files: list[Path] = []
    unknown_files: list[Path] = []

    for path in production_files:
        schema_name = _resolve_schema_name(path)
        if schema_name == "rule-registry.schema.json":
            registry_files.append(path)
        elif schema_name == "martial-paths.schema.json":
            catalog_files.append(path)
        elif schema_name == "core-mechanics.schema.json":
            mechanics_files.append(path)
        elif schema_name == "build-config.schema.json":
            prod_build_files.append(path)
        else:
            unknown_files.append(path)

    # 2. Validate unknown files (catch smuggled synthetic JSON or stray files)
    for path in unknown_files:
        checked_files.append(str(path))
        if any("synthetic" in part.lower() for part in path.parts):
            issues.append(
                ValidationIssue(
                    file_path=str(path),
                    json_path="$",
                    code="SYNTHETIC_IN_PRODUCTION",
                    message="Synthetic file is forbidden inside production rules directory.",
                )
            )
            continue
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

    # 3. Validate rule registries per server first; register rule_ids only from schema-valid docs
    registered_rule_ids_by_server: dict[str, set[str]] = {}
    for path in registry_files:
        checked_files.append(str(path))
        exp_server, exp_ver, layout_issue = _extract_expected_location(
            path, rules_root, "rule-registry.schema.json"
        )
        if layout_issue is not None:
            issues.append(layout_issue)
        file_issues = validate_single_document(
            path,
            "rule-registry.schema.json",
            rules_root,
            allow_synthetic=False,
            expected_server=exp_server,
            expected_game_version=exp_ver,
            _preloaded_schemas=preloaded_schemas,
        )
        issues.extend(file_issues)
        has_structural_failure = any(
            i.code in {"INVALID_JSON", "SCHEMA_ERROR", "DIRECTORY_METADATA_MISMATCH"}
            for i in file_issues
        )
        if not has_structural_failure and layout_issue is None and exp_server is not None:
            reg_doc = load_json_file(path)
            ids = {
                str(entry["rule_id"])
                for entry in reg_doc["rules"]
                if isinstance(entry, Mapping) and "rule_id" in entry
            }
            registered_rule_ids_by_server.setdefault(exp_server, set()).update(ids)

    # 4. Validate martial-paths.json files and register ONLY fully validated catalogs by (srv, ver)
    validated_catalogs: dict[tuple[str, str], Mapping[str, Any]] = {}
    for path in catalog_files:
        checked_files.append(str(path))
        exp_server, exp_ver, layout_issue = _extract_expected_location(
            path, rules_root, "martial-paths.schema.json"
        )
        if layout_issue is not None:
            issues.append(layout_issue)
        reg_ids = (
            registered_rule_ids_by_server.get(exp_server)
            if exp_server is not None
            else None
        )
        file_issues = validate_single_document(
            path,
            "martial-paths.schema.json",
            rules_root,
            allow_synthetic=False,
            registered_rule_ids=reg_ids,
            expected_server=exp_server,
            expected_game_version=exp_ver,
            _preloaded_schemas=preloaded_schemas,
        )
        issues.extend(file_issues)
        if not file_issues and layout_issue is None and exp_server and exp_ver:
            validated_catalogs[(exp_server, exp_ver)] = load_json_file(path)

    # 5. Validate core-mechanics.json files against their server's registry & version directory
    for path in mechanics_files:
        checked_files.append(str(path))
        exp_server, exp_ver, layout_issue = _extract_expected_location(
            path, rules_root, "core-mechanics.schema.json"
        )
        if layout_issue is not None:
            issues.append(layout_issue)
        reg_ids = (
            registered_rule_ids_by_server.get(exp_server)
            if exp_server is not None
            else None
        )
        issues.extend(
            validate_single_document(
                path,
                "core-mechanics.schema.json",
                rules_root,
                allow_synthetic=False,
                registered_rule_ids=reg_ids,
                expected_server=exp_server,
                expected_game_version=exp_ver,
                _preloaded_schemas=preloaded_schemas,
            )
        )

    # 6. Validate production build configs using ONLY their matching validated (server, version)
    for path in prod_build_files:
        checked_files.append(str(path))
        exp_server, exp_ver, layout_issue = _extract_expected_location(
            path, rules_root, "build-config.schema.json"
        )
        if layout_issue is not None:
            issues.append(layout_issue)
        reg_ids = (
            registered_rule_ids_by_server.get(exp_server)
            if exp_server is not None
            else None
        )
        issues.extend(
            validate_single_document(
                path,
                "build-config.schema.json",
                rules_root,
                allow_synthetic=False,
                registered_rule_ids=reg_ids,
                martial_paths_catalogs=validated_catalogs,
                expected_server=exp_server,
                expected_game_version=exp_ver,
                _preloaded_schemas=preloaded_schemas,
            )
        )

    # 7. Validate optional synthetic fixtures by declared (_meta.server, _meta.game_version)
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
        syn_reg_ids: set[str] | None = None
        try:
            peek = load_json_file(sp)
            if isinstance(peek, Mapping) and isinstance(peek.get("_meta"), Mapping):
                syn_server = str(peek["_meta"].get("server", "")).upper()
                syn_reg_ids = registered_rule_ids_by_server.get(syn_server)
        except json.JSONDecodeError:
            pass

        issues.extend(
            validate_single_document(
                sp,
                "build-config.schema.json",
                rules_root,
                allow_synthetic=True,
                registered_rule_ids=syn_reg_ids,
                martial_paths_catalogs=validated_catalogs,
                _preloaded_schemas=preloaded_schemas,
            )
        )

    return ValidationReport(
        checked_files=tuple(checked_files),
        issues=tuple(issues),
    )
