"""Replay compatibility and group-aligned differences between stored result artifacts."""

from decimal import Decimal

from .errors import PlanValidationError
from .schemas import AnalysisPlan, DatasetVersion, ResultArtifact, ValidationIssue


def schema_changes(before: DatasetVersion, after: DatasetVersion) -> list[dict]:
    def signature(column):
        return f"{column.name} ({column.dtype.value}, {column.role.value})"

    old = {col.id: signature(col) for col in before.columns}
    new = {col.id: signature(col) for col in after.columns}
    return [
        {"column": key, "before": old.get(key), "after": new.get(key)}
        for key in sorted(old.keys() | new.keys()) if old.get(key) != new.get(key)
    ]


def compatibility(plan: AnalysisPlan, before: DatasetVersion, after: DatasetVersion):
    # Matching slug IDs alone could silently bind a renamed or colliding header.
    used = set(plan.group_by + plan.target_columns)
    used.update(f.column for f in plan.filters)
    used.update(a.column for a in plan.aggregations)
    if cp := plan.comparison_period:
        used.update(cp.group_by)
        used.add(cp.temporal_column)
        used.update(a.column for a in cp.metric_aggregations)
    if plan.metric:
        used.discard(plan.metric.id)
        used.add(plan.metric.base_column)
        used.update(a.column for a in plan.metric.adjustments)
        if plan.metric.denominator_column:
            used.add(plan.metric.denominator_column)
        used.update(a.column for a in plan.metric.denominator_adjustments)
        if plan.metric.date_column:
            used.add(plan.metric.date_column)
    issues = []
    for cid in sorted(used):
        old, new = before.column(cid), after.column(cid)
        if old is None or new is None:
            message = f"Required column '{cid}' is missing."
        elif new.name != old.name:
            message = f"Column '{old.name}' now resolves to '{new.name}'."
        elif new.dtype != old.dtype and not (new.is_numeric and old.is_numeric):
            message = f"Column '{old.name}' changed from {old.dtype.value} to {new.dtype.value}."
        else:
            continue
        issues.append(ValidationIssue(severity="error", code="replay_schema", location=cid, message=message))
    return issues


def compare_results(plan: AnalysisPlan, before: ResultArtifact, after: ResultArtifact,
                    offset: int, limit: int, include_unchanged: bool) -> dict:
    if before.columns != after.columns or len(set(before.columns)) != len(before.columns):
        raise PlanValidationError("The stored output columns cannot be matched unambiguously.")
    if plan.operation == "describe":
        keys = ["column_name"]
    elif plan.operation == "distribution":
        keys = ["bin_index"]
    elif plan.operation == "compare_periods":
        keys = plan.comparison_period.group_by
    else:
        keys = plan.group_by

    key_indices = [before.columns.index(k) for k in keys]
    metrics = [(i, c) for i, c in enumerate(before.columns) if c not in keys]

    def index(rows):
        indexed = {}
        for position, row in enumerate(rows, 1):
            key = tuple(row[i] for i in key_indices)
            if key in indexed:
                raise PlanValidationError("Duplicate group keys in the stored result prevent an exact comparison.")
            indexed[key] = (position, row)
        return indexed

    old, new = index(before.rows), index(after.rows)
    counts = dict(added=0, removed=0, changed=0, unchanged=0)
    page = []
    total = 0
    for key in dict.fromkeys([*old, *new]):
        old_pos, left = old.get(key, (None, None))
        new_pos, right = new.get(key, (None, None))
        if left is None:
            status = "added"
        elif right is None:
            status = "removed"
        elif left != right or (plan.sort and old_pos != new_pos):
            status = "changed"
        else:
            status = "unchanged"
        counts[status] += 1
        if status == "unchanged" and not include_unchanged:
            continue
        total += 1
        if not offset < total <= offset + limit:
            continue
        cells = []
        for i, column in metrics:
            a, b = left[i] if left else None, right[i] if right else None
            delta = percent = None
            if type(a) in (int, float) and type(b) in (int, float):
                x, y = Decimal(str(a)), Decimal(str(b))
                delta = str(y - x)
                if x:
                    percent = format((y - x) / abs(x) * 100, ".2f")
            cells.append({"column": column, "before": None if a is None else str(a),
                          "after": None if b is None else str(b), "delta": delta,
                          "percent": percent, "unit": before.units.get(column)})
        page.append({"key": dict(zip(keys, [None if v is None else str(v) for v in key])),
                     "status": status, "before_position": old_pos if plan.sort else None,
                     "after_position": new_pos if plan.sort else None, "cells": cells})
    return {"counts": counts, "rows": page, "total": total}
