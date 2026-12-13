"""Task + target -> typed `TrainPlan`.

The ML Studio interface is not a free-text box: the user confirms a task and a
target, and this module turns that confirmation into a typed plan with explicit,
inspectable defaults. Like the AI Analyst planner, it refuses to guess - an
ambiguous target yields a clarification and an impossible one yields an
abstention, and whatever it proposes still has to pass the independent
validator before anything runs.
"""

from __future__ import annotations

from ..config import Settings
from ..schemas import NUMERIC_TYPES, TEMPORAL_TYPES, DatasetVersion
from . import catalog, features
from .schemas import SplitSpec, TrainPlan, TrainPlanProposal, TrainTask
from .validator import validate_train_plan


def _resolve_target(dv: DatasetVersion, reference: str) -> tuple[object, list[str]]:
    """Match a target reference to exactly one column.

    Returns (column | None, candidates). When more than one column matches, the
    candidate names are returned so the caller can ask a precise question.
    """
    ref = reference.strip()
    lowered = ref.lower()

    for column in dv.columns:
        if column.id == ref:
            return column, [column.name]

    exact = [c for c in dv.columns if c.name.lower() == lowered]
    if len(exact) == 1:
        return exact[0], [exact[0].name]
    if len(exact) > 1:
        return None, [c.name for c in exact]

    terms = {t for t in lowered.replace("_", " ").replace("-", " ").split() if len(t) >= 3}
    partial = [
        c
        for c in dv.columns
        if lowered in c.name.lower()
        or any(term in c.name.lower().replace("_", " ") for term in terms)
    ]
    if len(partial) == 1:
        return partial[0], [partial[0].name]
    return None, [c.name for c in partial]


def _infer_task(column) -> TrainTask:
    """A numeric, many-valued column is a regression target; anything else is a label."""
    if column.dtype in NUMERIC_TYPES:
        if column.distinct_count is None or column.distinct_count > 20:
            return "regression"
    return "classification"


def propose_train_plan(
    dv: DatasetVersion,
    *,
    target: str,
    task: TrainTask | None = None,
    settings: Settings,
    feature_columns: list[str] | None = None,
    exclude_columns: list[str] | None = None,
    split_strategy: str | None = None,
    group_column: str | None = None,
    time_column: str | None = None,
    primary_metric: str | None = None,
    candidates: list[str] | None = None,
    cv_folds: int | None = None,
    test_size: float | None = None,
    subgroup_column: str | None = None,
    description: str | None = None,
) -> TrainPlanProposal:
    """Propose a validated `TrainPlan` for a confirmed task and target."""
    column, matches = _resolve_target(dv, target)
    if column is None:
        if not matches:
            return TrainPlanProposal(
                outcome="abstain",
                reason=(
                    f"No column matches the target '{target}'. Available columns: "
                    + ", ".join(c.name for c in dv.columns)
                ),
            )
        return TrainPlanProposal(
            outcome="clarify",
            question=(
                f"'{target}' matches more than one column. Which should be the target: "
                + ", ".join(matches)
                + "?"
            ),
        )

    auto: list[str] = []
    resolved_task: TrainTask = task or _infer_task(column)
    if task is None:
        auto.append(f"Task inferred as {resolved_task} from target '{column.name}'.")

    if column.dtype in TEMPORAL_TYPES:
        return TrainPlanProposal(
            outcome="abstain",
            target_column=column.id,
            reason=(
                f"Target '{column.name}' is a date/datetime column; choose a label or a "
                "number to predict."
            ),
        )

    # --- split strategy -------------------------------------------------
    if split_strategy:
        strategy = split_strategy
    elif time_column:
        strategy = "time"
    elif group_column:
        strategy = "group"
    elif resolved_task == "classification":
        strategy = "stratified"
    else:
        strategy = "random"
    if split_strategy is None:
        reasons = {
            "stratified": "keeps class balance",
            "time": "the holdout is the most recent slice",
            "group": "groups never straddle the boundary",
            "random": "plain random",
        }
        auto.append(
            f"Split strategy '{strategy}' chosen by default ({reasons[strategy]})."
        )

    if strategy == "group" and not group_column:
        return TrainPlanProposal(
            outcome="clarify",
            target_column=column.id,
            question="A group split needs a group column. Which column defines the groups?",
        )
    if strategy == "time" and not time_column:
        temporal = [c for c in dv.columns if c.dtype in TEMPORAL_TYPES and c.id != column.id]
        if len(temporal) == 1:
            time_column = temporal[0].id
            auto.append(f"Time column '{temporal[0].name}' used to order the split.")
        else:
            return TrainPlanProposal(
                outcome="clarify",
                target_column=column.id,
                question="A time split needs a date column. Which column orders the data in time?",
            )

    # --- metric and candidates -----------------------------------------
    resolved_metric = primary_metric or catalog.default_metric(resolved_task)
    if primary_metric is None:
        auto.append(f"Primary metric defaulted to {resolved_metric} for {resolved_task}.")
    resolved_candidates = list(candidates) if candidates else catalog.default_candidates(resolved_task)

    folds = cv_folds or settings.ml_default_cv_folds
    resolved_test_size = (
        test_size if test_size is not None else settings.ml_default_test_size
    )

    plan = TrainPlan(
        dataset_version=dv.id,
        task=resolved_task,
        target_column=column.id,
        feature_columns=list(feature_columns or []),
        exclude_columns=list(exclude_columns or []),
        split=SplitSpec(
            strategy=strategy,
            test_size=resolved_test_size,
            seed=settings.ml_random_state,
            group_column=group_column,
            time_column=time_column,
        ),
        candidates=resolved_candidates,
        primary_metric=resolved_metric,
        cv_folds=folds,
        random_state=settings.ml_random_state,
        subgroup_column=subgroup_column,
        description=description or f"Predict {column.name} ({resolved_task})",
    )

    selection = features.select_features(dv, plan, settings)
    withheld = [f"{name}: {why}" for name, why in selection.dropped]
    numeric_ids, categorical_ids = features.column_kinds(dv, selection.feature_ids)
    preprocessing_summary = [
        "All preprocessing fits strictly inside each training fold (zero holdout leakage).",
    ]
    if numeric_ids:
        preprocessing_summary.append(
            f"Numeric ({len(numeric_ids)}): median imputation + StandardScaler."
        )
    if categorical_ids:
        preprocessing_summary.append(
            f"Categorical ({len(categorical_ids)}): most-frequent imputation + OneHotEncoder "
            f"(handle_unknown='ignore', max {settings.ml_max_categories} levels)."
        )

    from .validator import LEAKAGE_NAME_HINTS, validate_train_plan

    leakage_warnings: list[str] = []
    for fid in selection.feature_ids:
        col = dv.column(fid)
        if col is None:
            continue
        lowered = col.name.lower()
        if any(hint in lowered for hint in LEAKAGE_NAME_HINTS) or (
            column.name.lower() in lowered and col.id != column.id
        ):
            leakage_warnings.append(
                f"Feature '{col.name}' resembles a target/outcome or derived metric — review before training."
            )

    issues = validate_train_plan(plan, dv, settings)
    errors = [issue for issue in issues if issue.is_error]
    if errors:
        return TrainPlanProposal(
            outcome="abstain",
            target_column=column.id,
            auto_decisions=auto,
            withheld=withheld,
            preprocessing_summary=preprocessing_summary,
            leakage_warnings=leakage_warnings,
            reason=(
                "The proposed plan is not runnable: "
                + "; ".join(issue.message for issue in errors)
            ),
        )

    return TrainPlanProposal(
        outcome="plan",
        plan=plan,
        target_column=column.id,
        auto_decisions=auto,
        withheld=withheld,
        preprocessing_summary=preprocessing_summary,
        leakage_warnings=leakage_warnings,
    )
