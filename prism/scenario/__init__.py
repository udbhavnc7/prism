"""What-if scenario calculator.

The sixth PRISM mode. Given a confirmed dataset version, PRISM recomputes a
grouped aggregation twice - once over the data as it is (the *base*), and once
after applying a single, explicit, uniform adjustment to one measure (the
*scenario*) - and reports the base, the scenario and the delta per group.

The scenario is required to state its assumptions explicitly: the manifest
always carries the uniform-adjustment statement, the caveat that all other
columns and interactions are held fixed, and the reminder that a scenario is a
hypothetical restatement of recorded data rather than a prediction or a causal
claim. Every displayed number comes out of a bounded execution over one
immutable dataset version, never from a proposal.
"""

from __future__ import annotations

from .schemas import (
    ADJUSTMENT_MODES,
    SCENARIO_AGGS,
    AdjustmentMode,
    ScenarioAdjustment,
    ScenarioAgg,
    ScenarioManifest,
    ScenarioPlan,
    ScenarioProposal,
    ScenarioRow,
    ScenarioRun,
    plan_hash,
)
from .service import ScenarioService

__all__ = [
    "ADJUSTMENT_MODES",
    "SCENARIO_AGGS",
    "AdjustmentMode",
    "ScenarioAdjustment",
    "ScenarioAgg",
    "ScenarioManifest",
    "ScenarioPlan",
    "ScenarioProposal",
    "ScenarioRow",
    "ScenarioRun",
    "ScenarioService",
    "plan_hash",
]
