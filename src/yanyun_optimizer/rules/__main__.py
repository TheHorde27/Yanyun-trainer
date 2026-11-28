"""CLI entrypoint for local and CI rule validation."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from yanyun_optimizer.rules.validator import validate_rules_directory


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yanyun-validate-rules",
        description="Validate Yanyun Optimizer production rules and optional synthetic fixtures.",
    )
    parser.add_argument(
        "--rules-dir",
        type=Path,
        default=Path("rules"),
        help="Path to the production rules directory (default: rules).",
    )
    parser.add_argument(
        "--include-synthetic",
        type=Path,
        action="append",
        default=[],
        help="Optional synthetic fixture directory or *.build.json file to validate.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = validate_rules_directory(
        rules_root=args.rules_dir,
        synthetic_paths=args.include_synthetic,
    )
    print(report.format_text())
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
