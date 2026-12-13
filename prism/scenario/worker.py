"""The bounded what-if worker.

A scenario is executed as two parameterized SQL aggregations run through the
same bounded executor the rest of PRISM uses: a fresh in-memory DuckDB that
holds one immutable dataset version, with external access disabled and memory,
thread, time and output-row caps enforced.

Both aggregations share the same WHERE clause and the same grouping. The first
summarises the measure as it is (the *base*); the second summarises the measure
after the single explicit adjustment is applied to every row (the *scenario*).
The adjustment magnitude is bound as a parameter, never interpolated, and the
one adjustment expression is the only difference between the two queries, so
the delta cannot come from anywhere but the adjustment itself.

A third bounded COUNT over the same scope records how many rows the base scan
covered. The worker reports the two result sets joined by group key, and states
its assumptions in the manifest.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..compiler import TABLE, CompiledQuery, _Scope, _where_clause
from ..config import Settings
from ..executor import ExecutionResult, execute_compiled
from ..schemas import DatasetVersion
from .schemas import ScenarioManifest, ScenarioPlan, ScenarioRow, ScenarioRun, plan_hash

# The bounded reductions a group can use. All exist in DuckDB and ignore NULLs.
_AGG_SQL = {
    "sum": "SUM",
    "mean": "AVG",
    "median": "MEDIAN",
    "min": "MIN",
    "max": "MAX",
    "count": "COUNT",
}


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _f(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _round(value: float | None, places: int = 6) -> float | None:
    return None if value is None else round(value, places)


@dataclass
class ScenarioOutcome:
    run: ScenarioRun


class _Sink:
    """Collects the SQL that produced the results, for the audit trail."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    def run(
        self,
        parquet_path: str,
        sql: str,
        params: list[Any],
        columns: list[str],
        settings: Settings,
    ) -> ExecutionResult:
        self.queries.append(sql)
        compiled = CompiledQuery(
            sql=sql, params=params, output_columns=columns, operation="scenario"
        )
        return execute_compiled(parquet_path, compiled, settings)


def _index(result: ExecutionResult, n_groups: int) -> list[tuple[tuple[Any, ...], float | None]]:
    """Flatten a result into (group_key, value) pairs, preserving row order."""
    pairs: list[tuple[tuple[Any, ...], float | None]] = []
    for row in result.rows:
        key = tuple(row[i] for i in range(n_groups))
        value = _f(row[n_groups]) if len(row) > n_groups else None
        pairs.append((key, value))
    return pairs


def run_scenario(
    plan: ScenarioPlan,
    dv: DatasetVersion,
    settings: Settings,
    *,
    job_id: str,
    run_id: str,
) -> ScenarioOutcome:
    """Recompute the grouped base, recompute it adjusted, and report the delta."""
    scope = _Scope(dv)
    sink = _Sink()
    measure_column = dv.column(plan.measure_column)
    measure_name = measure_column.name if measure_column else plan.measure_column
    measure_sql = scope.source(plan.measure_column)
    adjustment = plan.adjustment

    group_ids = list(plan.group_by)
    n_groups = len(group_ids)
    limit = settings.scenario_max_groups
    agg = _AGG_SQL.get(plan.aggregation, "SUM")

    where_sql, where_params, _described = _where_clause(plan.filters, scope)
    where_clause = f" WHERE {where_sql}" if where_sql else ""
    group_clause = (
        " GROUP BY " + ", ".join(str(i + 1) for i in range(n_groups)) if n_groups else ""
    )
    select_prefix = ", ".join(f"{scope.source(gid)} AS {scope.alias(gid)}" for gid in group_ids)
    lead = f"{select_prefix}, " if select_prefix else ""

    # -- 1. base: the measure exactly as it is --------------------------
    base_sql = (
        f"SELECT {lead}{agg}({measure_sql}) AS base FROM {TABLE}"
        f"{where_clause}{group_clause} ORDER BY base DESC LIMIT ?"
    )
    base_result = sink.run(
        dv.parquet_path,
        base_sql,
        [*where_params, limit],
        [*group_ids, "base"],
        settings,
    )

    # -- 2. scenario: the same query with the adjusted measure ----------
    # The adjustment is a bound parameter, never interpolated. Its placeholder
    # sits in the SELECT clause, so it precedes the WHERE placeholders.
    if adjustment is not None and adjustment.mode == "absolute":
        scenario_expr = f"({measure_sql} + ?)"
        adjustment_value = adjustment.value
    else:
        scenario_expr = f"({measure_sql} * (1 + ?))"
        adjustment_value = adjustment.value if adjustment is not None else 0.0
    scenario_sql = (
        f"SELECT {lead}{agg}({scenario_expr}) AS scenario FROM {TABLE}"
        f"{where_clause}{group_clause} ORDER BY scenario DESC LIMIT ?"
    )
    scenario_result = sink.run(
        dv.parquet_path,
        scenario_sql,
        [adjustment_value, *where_params, limit],
        [*group_ids, "scenario"],
        settings,
    )

    # -- 3. count the rows the base scan covered ------------------------
    count_sql = f"SELECT COUNT(*) AS n FROM {TABLE}{where_clause}"
    count_result = sink.run(dv.parquet_path, count_sql, [*where_params], ["n"], settings)
    rows_scanned = int(_f(count_result.rows[0][0]) or 0) if count_result.rows else 0

    # -- 4. join the two result sets by group key -----------------------
    base_pairs = _index(base_result, n_groups)
    scenario_pairs = _index(scenario_result, n_groups)
    scenario_map = dict(scenario_pairs)
    base_keys = {key for key, _ in base_pairs}

    warnings: list[str] = []
    rows: list[ScenarioRow] = []
    seen: set[tuple[Any, ...]] = set()
    unmatched = 0
    for key, base_value in base_pairs:
        if key in seen:
            continue
        seen.add(key)
        scenario_value = scenario_map.get(key)
        if scenario_value is None or base_value is None:
            unmatched += 1
            continue
        delta = scenario_value - base_value
        delta_pct = _round(100.0 * delta / base_value, 6) if base_value != 0 else None
        rows.append(
            ScenarioRow(
                group=list(key),
                base=_round(base_value, 6) or 0.0,
                scenario=_round(scenario_value, 6) or 0.0,
                delta=_round(delta, 6) or 0.0,
                delta_pct=delta_pct,
            )
        )
    unmatched += sum(1 for key, _ in scenario_pairs if key not in base_keys)
    if unmatched:
        warnings.append(
            f"{unmatched} group(s) appeared in only one of the base/scenario results "
            "and were dropped from the comparison."
        )

    if not rows:
        warnings.append(
            "The base and scenario aggregations shared no groups, so no comparison "
            "was produced."
        )

    # -- 5. manifest: state the assumptions explicitly ------------------
    manifest = ScenarioManifest(
        measure_column=plan.measure_column,
        measure_name=measure_name,
        aggregation=plan.aggregation,
        group_columns=group_ids,
        group_names=[
            dv.column(gid).name if dv.column(gid) else gid for gid in group_ids
        ],
        adjustment_column=adjustment.column if adjustment else plan.measure_column,
        adjustment_name=(
            dv.column(adjustment.column).name
            if adjustment and dv.column(adjustment.column)
            else (adjustment.column if adjustment else measure_name)
        ),
        adjustment_mode=adjustment.mode if adjustment else "",
        adjustment_value=adjustment.value if adjustment else 0.0,
        groups=len(rows),
        rows_scanned=rows_scanned,
        assumptions=_assumptions(measure_name, adjustment),
        warnings=warnings,
    )

    return _build_run(plan, dv, job_id, run_id, sink, rows, manifest, warnings, measure_name)


def _assumptions(measure_name: str, adjustment) -> list[str]:
    """The explicit statements a scenario rests on, in readable form."""
    if adjustment is not None and adjustment.mode == "pct":
        pct = adjustment.value * 100.0
        direction = "increase" if pct >= 0 else "decrease"
        uniform = f"Assumes a uniform {abs(pct):g}% {direction} applied to every row in scope."
    elif adjustment is not None:
        sign = "+" if adjustment.value >= 0 else ""
        uniform = f"Assumes {sign}{adjustment.value:g} added to every row in scope."
    else:  # pragma: no cover - the validator guarantees an adjustment
        uniform = "Assumes a uniform adjustment applied to every row in scope."
    return [
        uniform,
        "Assumes all other columns are unchanged and that there are no interaction "
        "or second-order effects.",
        "Assumes the adjustment does not change which rows match the filters.",
        "This is a hypothetical scenario, not a prediction and not a causal claim.",
    ]


def _library_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    try:
        import duckdb

        versions["duckdb"] = duckdb.__version__
    except Exception:  # pragma: no cover - defensive
        pass
    return versions


def _build_run(
    plan: ScenarioPlan,
    dv: DatasetVersion,
    job_id: str,
    run_id: str,
    sink: _Sink,
    rows: list[ScenarioRow],
    manifest: ScenarioManifest,
    warnings: list[str],
    measure_name: str | None,
) -> ScenarioOutcome:
    from .narrate import explain_scenario

    run = ScenarioRun(
        id=run_id,
        job_id=job_id,
        dataset_version=dv.id,
        dataset_hash=dv.content_hash,
        plan=plan,
        plan_hash=plan_hash(plan),
        measure_name=measure_name,
        group_columns=list(plan.group_by),
        group_names=manifest.group_names,
        rows=rows,
        manifest=manifest,
        queries=sink.queries,
        warnings=warnings,
        explanation=explain_scenario(manifest, rows),
        library_versions=_library_versions(),
        created_at=_now(),
    )
    return ScenarioOutcome(run=run)
