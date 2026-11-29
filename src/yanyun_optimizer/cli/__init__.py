"""Thin local CLI entry layer (outside isolated domain/calculator/optimizer/planner cores)."""

from yanyun_optimizer.cli.app import (
    init_workspace_from_json,
    main,
    run_demo_loop,
    run_plan_for_character,
)

__all__ = [
    "init_workspace_from_json",
    "main",
    "run_demo_loop",
    "run_plan_for_character",
]
