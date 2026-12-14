"""Dynamic game character optimization, UV/PBR baking, LODs, and topology QA."""

from .budgets import (
    BudgetProfile,
    CharacterRole,
    QualityTier,
    TargetPlatform,
    evaluate_budget,
    resolve_budget_profile,
)
from .pipeline import (
    BLENDER_OPTIMIZE_SCRIPT,
    OptimizationPipelineResult,
    run_optimization_pipeline,
)

__all__ = [
    "BLENDER_OPTIMIZE_SCRIPT",
    "BudgetProfile",
    "CharacterRole",
    "OptimizationPipelineResult",
    "QualityTier",
    "TargetPlatform",
    "evaluate_budget",
    "resolve_budget_profile",
    "run_optimization_pipeline",
]
