"""Dataset version -> typed `ScenarioPlan`.

The scenario calculator has no free-text interface: PRISM inspects the profiled
column registry and proposes a bounded default plan. Unlike the other planners,
a scenario cannot be completed automatically - it needs *an* adjustment - so
when the caller has not supplied one the planner asks for it rather than
guessing. A dataset with no numeric measure at all yields an abstention.
"""

from __future__ import annotations

from typing import Any

from ..config import Settings
from ..forecast.planner import _is_identifier_like, _resolve, eligible_measures
from ..schemas import NUMERIC_TYPES, DatasetVersion
from .schemas import (
    SCENARIO_AGGS,
    ScenarioAdjustment,
    ScenarioAgg,
    ScenarioPlan,
    ScenarioProposal,
)


def _coerce_adjustment(adjustment: Any) -> ScenarioAdjustment:
    """Accept a `ScenarioAdjustment` or its plain dict form."""
    if isinstance(adjustment, ScenarioAdjustment):
        return adjustment
    return ScenarioAdjustment(**adjustment)


def propose_scenario_plan(
    dv: DatasetVersion,
    *,
    settings: Settings,
    measure_column: str | None = None,
    aggregation: str | None = None,
    group_by: list[str] | None = None,
    filters: list | None = None,
    adjustment: ScenarioAdjustment | dict | None = None,
    limit: int | None = None,
    description: str | None = None,
) -> ScenarioProposal:
    """Propose a bounded default scenario for a dataset version."""
    auto: list[str] = []
    withheld: list[str] = []

    # --- measure --------------------------------------------------------
    if measure_column:
        column = _resolve(dv, measure_column)
        if column is None:
            return ScenarioProposal(
                outcome="clarify",
                question=f"No column matches measure '{measure_column}'.",
            )
        if column.dtype not in NUMERIC_TYPES or _is_identifier_like(column, dv.rows):
            return ScenarioProposal(
                outcome="clarify",
                question=(
                    f"'{column.name}' is not a usable numeric measure. Which numeric "
                    "column should the scenario adjust?"
                ),
            )
        resolved_measure = column
    else:
        measures = eligible_measures(dv)
        if not measures:
            return ScenarioProposal(
                outcome="abstain",
                reason="This dataset version has no numeric measure to adjust.",
                withheld=["scenario: no numeric measure."],
            )
        resolved_measure = measures[0]
        auto.append(f"Measure '{resolved_measure.name}' selected from the numeric columns.")

    for column in eligible_measures(dv):
        if column.id != resolved_measure.id:
            withheld.append(f"{column.name}: numeric but not the selected measure.")

    # --- adjustment -----------------------------------------------------
    if adjustment is None:
        return ScenarioProposal(
            outcome="clarify",
            measure_column=resolved_measure.id,
            question=(
                "What change should I simulate? Give a percentage or absolute change "
                f"to {resolved_measure.name}."
            ),
        )

    resolved_adjustment = _coerce_adjustment(adjustment)
    if not resolved_adjustment.column:
        resolved_adjustment = resolved_adjustment.model_copy(
            update={"column": resolved_measure.id}
        )

    resolved_aggregation: ScenarioAgg = (
        aggregation if aggregation in SCENARIO_AGGS else "sum"  # type: ignore[assignment]
    )

    plan = ScenarioPlan(
        dataset_version=dv.id,
        measure_column=resolved_measure.id,
        aggregation=resolved_aggregation,
        group_by=group_by or [],
        filters=filters or [],
        adjustment=resolved_adjustment,
        limit=limit,
        description=description or "What-if scenario",
    )

    # Imported here to avoid a planner <-> validator import cycle at import time.
    from .validator import validate_scenario_plan

    issues = validate_scenario_plan(plan, dv, settings)
    errors = [issue for issue in issues if issue.is_error]
    if errors:
        return ScenarioProposal(
            outcome="abstain",
            measure_column=resolved_measure.id,
            auto_decisions=auto,
            withheld=withheld,
            reason=(
                "The proposed scenario is not runnable: "
                + "; ".join(issue.message for issue in errors)
            ),
        )

    return ScenarioProposal(
        outcome="plan",
        plan=plan,
        measure_column=resolved_measure.id,
        auto_decisions=auto,
        withheld=withheld,
    )
