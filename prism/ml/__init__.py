"""ML Studio: leakage-aware, bounded automated model search.

Mirrors the AI Analyst contract. Natural language is *not* the interface here;
the user confirms a task and a target, and the studio proposes a typed
`TrainPlan`. That plan is independently validated, then a bounded worker fits
preprocessing inside each training fold, searches a small candidate list,
selects by cross-validation on the training split and evaluates the winner
exactly once on a locked holdout. Every reported metric comes from that
execution, and the split, seeds and library versions travel with the run.
"""

from __future__ import annotations

from .schemas import (
    CandidateResult,
    ConfusionMatrix,
    FeatureImportance,
    ModelVersion,
    SplitManifest,
    SplitSpec,
    TrainPlan,
    TrainPlanProposal,
    TrainRun,
    TrainTask,
)
from .service import MLStudioService

__all__ = [
    "CandidateResult",
    "ConfusionMatrix",
    "FeatureImportance",
    "MLStudioService",
    "ModelVersion",
    "SplitManifest",
    "SplitSpec",
    "TrainPlan",
    "TrainPlanProposal",
    "TrainRun",
    "TrainTask",
]
