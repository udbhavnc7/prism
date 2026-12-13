"""Two dataset versions -> typed `JoinPlan`.

The multi-table mode has no free-text interface: PRISM inspects the two profiled
column registries and proposes a bounded default join. It auto-detects a shared
key column, records every choice it makes on the user's behalf, and refuses to
guess - when no shared non-numeric column exists it asks the user which key to
join on rather than inventing one.
"""

from __future__ import annotations

from ..config import Settings
from ..schemas import NUMERIC_TYPES, ColumnRole, DatasetVersion, SemanticColumn
from .schemas import (
    JOIN_AGGS,
    JOIN_HOWS,
    JoinPlan,
    JoinProposal,
    format_ref,
    parse_ref,
)


def _resolve(dv: DatasetVersion, reference: str) -> SemanticColumn | None:
    """Match a column reference to exactly one registered column, or None."""
    ref = reference.strip()
    if not ref:
        return None
    for column in dv.columns:
        if column.id == ref:
            return column
    lowered = ref.lower()
    exact = [c for c in dv.columns if c.name.lower() == lowered]
    if len(exact) == 1:
        return exact[0]
    terms = {t for t in lowered.replace("_", " ").replace("-", " ").split() if len(t) >= 3}
    partial = [
        c
        for c in dv.columns
        if lowered in c.name.lower()
        or any(term in c.name.lower().replace("_", " ") for term in terms)
    ]
    return partial[0] if len(partial) == 1 else None


def _shared_key(
    left_dv: DatasetVersion, right_dv: DatasetVersion
) -> tuple[SemanticColumn, SemanticColumn] | None:
    """Best shared non-numeric column name across two versions, or None.

    Identifier-like columns are preferred over plain dimensions, since a shared
    identifier is almost always the intended join key. Only a column that is
    non-numeric on BOTH sides qualifies, so the join stays a key match rather
    than a coincidental match on a number.
    """
    right_by_name = {c.name.lower(): c for c in right_dv.columns}
    candidates: list[tuple[int, SemanticColumn, SemanticColumn]] = []
    for left in left_dv.columns:
        if left.dtype in NUMERIC_TYPES:
            continue
        right = right_by_name.get(left.name.lower())
        if right is None or right.dtype in NUMERIC_TYPES:
            continue
        rank = 0 if left.role is ColumnRole.IDENTIFIER else 1
        candidates.append((rank, left, right))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    _rank, left, right = candidates[0]
    return left, right


def propose_join_plan(
    left_dv: DatasetVersion,
    right_dv: DatasetVersion,
    *,
    settings: Settings,
    left_key: str | None = None,
    right_key: str | None = None,
    how: str | None = None,
    group_by: list[str] | None = None,
    measure: str | None = None,
    aggregation: str | None = None,
    preview_limit: int | None = None,
    description: str | None = None,
) -> JoinProposal:
    """Propose a bounded default join for two dataset versions."""
    auto: list[str] = []
    withheld: list[str] = []

    # --- join type ------------------------------------------------------
    resolved_how = how or "inner"
    if resolved_how not in JOIN_HOWS:
        return JoinProposal(
            outcome="abstain",
            reason=f"Unsupported join type '{resolved_how}'. Available: {', '.join(JOIN_HOWS)}.",
        )
    if how is None:
        auto.append(f"Join type '{resolved_how}' combines matched keys only.")
    else:
        auto.append(f"Join type '{resolved_how}' requested.")

    # --- aggregation ----------------------------------------------------
    resolved_aggregation = aggregation or "sum"
    if resolved_aggregation not in JOIN_AGGS:
        return JoinProposal(
            outcome="abstain",
            reason=(
                f"Unsupported aggregation '{resolved_aggregation}'. "
                f"Available: {', '.join(JOIN_AGGS)}."
            ),
        )

    # --- key pair -------------------------------------------------------
    if left_key or right_key:
        if not left_key:
            return JoinProposal(
                outcome="clarify",
                question="Which column on the left version is the join key?",
                withheld=withheld,
            )
        if not right_key:
            return JoinProposal(
                outcome="clarify",
                question="Which column on the right version is the join key?",
                withheld=withheld,
            )
        left_column = _resolve(left_dv, left_key)
        if left_column is None:
            return JoinProposal(
                outcome="clarify",
                question=f"No left column matches join key '{left_key}'.",
                withheld=withheld,
            )
        right_column = _resolve(right_dv, right_key)
        if right_column is None:
            return JoinProposal(
                outcome="clarify",
                question=f"No right column matches join key '{right_key}'.",
                withheld=withheld,
            )
        auto.append(
            f"Joined left '{left_column.name}' to right '{right_column.name}'."
        )
    else:
        shared = _shared_key(left_dv, right_dv)
        if shared is None:
            return JoinProposal(
                outcome="clarify",
                question=(
                    "No shared non-numeric column name was found between the two "
                    "versions. Which columns should be joined?"
                ),
                withheld=[
                    "join: no shared non-numeric column name to auto-detect a key."
                ],
            )
        left_column, right_column = shared
        auto.append(
            f"Auto-detected shared key '{left_column.name}' "
            f"({left_column.dtype.value}) present in both versions."
        )

    resolved_group_by = list(group_by or [])

    plan = JoinPlan(
        left_version=left_dv.id,
        right_version=right_dv.id,
        left_key=left_column.id,
        right_key=right_column.id,
        how=resolved_how,  # type: ignore[arg-type]
        group_by=resolved_group_by,
        measure=measure,
        aggregation=resolved_aggregation,  # type: ignore[arg-type]
        preview_limit=preview_limit,
        description=description or "Multi-table join",
    )
    if measure is None:
        auto.append("Measure not set, so the join returns a bounded preview of joined rows.")
    else:
        side, column_id = parse_ref(measure)
        auto.append(
            f"Aggregated {side} column '{column_id}' with {resolved_aggregation} "
            "over the joined relation."
        )

    # Imported here to avoid a planner <-> validator import cycle at import time.
    from .validator import validate_join_plan

    issues = validate_join_plan(plan, left_dv, right_dv, settings)
    errors = [issue for issue in issues if issue.is_error]
    if errors:
        return JoinProposal(
            outcome="abstain",
            auto_decisions=auto,
            withheld=withheld,
            reason=(
                "The proposed join is not runnable: "
                + "; ".join(issue.message for issue in errors)
            ),
        )

    return JoinProposal(
        outcome="plan",
        plan=plan,
        auto_decisions=auto,
        withheld=withheld,
    )
