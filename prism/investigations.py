"""Explain the change in a replayed sum across two immutable snapshots."""
from datetime import datetime, timezone
from decimal import Decimal

from pydantic import BaseModel, Field

from .compiler import compile_plan, plan_hash
from .errors import PlanValidationError, ResourceLimitError
from .executor import execute_compiled
from .schemas import Filter, aggregation_alias


class Branch(BaseModel):
    dimension: str
    value: str | bool | int | float | None


class Breakdown(BaseModel):
    dimension: str
    branch: Branch | None = None
    note: str = Field(default="", max_length=1000)


def context(service, replay_id, owner):
    replay = service.get_analysis_bundle(replay_id, owner=owner)
    run = replay["analysis"]
    if not run.replay_of or not replay["result"]:
        raise PlanValidationError("Choose a completed replay.")
    original = service.get_analysis_bundle(run.replay_of, owner=owner)["analysis"]
    before, after = (service.get_version(r.dataset_version, owner) for r in (original, run))
    plan = run.plan
    dimensions = []
    reason = None
    if (
        not plan
        or plan.operation != "aggregate"
        or len(plan.aggregations) != 1
        or plan.aggregations[0].func != "sum"
        or (plan.metric and plan.metric.kind != "additive")
    ):
        reason = "Breakdowns are available for replays of one summed measure."
    else:
        for col in before.columns:
            target = after.column(col.id)
            if (col.role == "dimension" and not col.pii_type and target and target.role == "dimension"
                    and not target.pii_type and target.name == col.name and target.dtype == col.dtype
                    and col.id != aggregation_alias(plan.aggregations[0])):
                dimensions.append(dict(id=col.id, name=col.name))
        if not dimensions:
            reason = "Both versions need a matching non-sensitive dimension."
    return plan, before, after, dimensions, reason


def investigate(service, replay_id, owner, draft):
    plan, before, after, dimensions, reason = context(service, replay_id, owner)
    if reason:
        raise PlanValidationError(reason)
    allowed = {d["id"] for d in dimensions}
    if draft.dimension not in allowed:
        raise PlanValidationError("Choose a matching dimension.")
    filters = list(plan.filters)
    if branch := draft.branch:
        if branch.dimension not in allowed or branch.dimension == draft.dimension:
            raise PlanValidationError("Choose a different dimension for the second breakdown.")
        filters.append(Filter(column=branch.dimension, op="is_null" if branch.value is None else "=", value=branch.value))
    cap = min(201, service.settings.max_output_rows, service.settings.max_limit)
    evidence = []

    def calculate(version, groups):
        query = plan.model_copy(update=dict(dataset_version=version.id, group_by=groups, filters=filters,
                                            time_grain=None, sort=[], limit=cap if groups else 1))
        _, issues = service.validate(version.id, query, owner=owner)
        errors = [i for i in issues if i.severity == "error"]
        if errors:
            raise PlanValidationError(errors[0].message, errors)
        compiled = compile_plan(query, version, service.settings)
        result = execute_compiled(version.parquet_path, compiled, service.settings)
        if result.truncated or (groups and len(result.rows) >= cap):
            raise ResourceLimitError(f"Choose a dimension with fewer than {cap} groups per version.")
        evidence.append(dict(dataset_version=version.id, dataset_hash=version.content_hash,
                             plan_hash=plan_hash(query), sql=compiled.sql, params=compiled.params))
        return result.rows

    totals, groups = [], []
    for version in (before, after):
        totals.append(Decimal(str(calculate(version, [])[0][0] or 0)))
        groups.append({key: Decimal(str(value or 0)) for key, value in calculate(version, [draft.dimension])})
    net = totals[1] - totals[0]
    rows = []
    for key in dict.fromkeys([*groups[0], *groups[1]]):
        old, new = (g.get(key, Decimal(0)) for g in groups)
        delta = new - old
        rows.append(dict(key=key, before=str(old), after=str(new), delta=str(delta),
                         share=str(round(delta * 100 / net, 2)) if net else None))
    rows.sort(key=lambda r: (-abs(Decimal(r["delta"])), str(r["key"])))
    residual = net - sum(Decimal(r["delta"]) for r in rows)
    report = dict(**draft.model_dump(), metric=plan.metric.name if plan.metric else aggregation_alias(plan.aggregations[0]),
                  before=str(totals[0]), after=str(totals[1]), delta=str(net), residual=str(residual), rows=rows,
                  filters=[f.model_dump() for f in filters], evidence=evidence, created=datetime.now(timezone.utc).isoformat())
    title = f"{report['metric']} by {draft.dimension}"
    if branch:
        title += f" · {branch.dimension} = {branch.value}"
    report_id = service.store.save_investigation(before.dataset_id, replay_id, title, report)
    return dict(id=report_id, title=title, **report)
