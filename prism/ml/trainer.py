"""The bounded ML worker.

Everything expensive is bounded: rows, features, candidate count and CV folds
were enforced by validation before this runs. Each candidate is a full
`Pipeline` whose preprocessing is fit *inside* every training fold, so the
holdout never influences an imputer, an encoder or a scaler. Candidates are
ranked by cross-validation on the training split alone; the winner is then
evaluated exactly once on the held-out test split, and that single evaluation is
what the run reports.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import calibration_curve
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    brier_score_loss,
    confusion_matrix,
    explained_variance_score,
    f1_score,
    log_loss,
    mean_absolute_error,
    median_absolute_error,
    precision_recall_curve,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
    roc_curve,
    root_mean_squared_error,
)
from sklearn.model_selection import (
    GroupKFold,
    KFold,
    StratifiedKFold,
    TimeSeriesSplit,
    cross_val_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor

from ..config import Settings
from ..errors import PlanValidationError, PrismError, ResourceLimitError
from ..schemas import DatasetVersion
from . import catalog, features
from .schemas import (
    CalibrationCurve,
    CandidateResult,
    ConfusionMatrix,
    CurveData,
    FeatureImportance,
    ModelVersion,
    ResidualPoint,
    SplitManifest,
    SubgroupMetric,
    TrainPlan,
    TrainRun,
)
from .validator import validate_train_plan


@dataclass
class TrainingOutcome:
    run: TrainRun
    model: ModelVersion


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _make_estimator(task: str, spec: catalog.CandidateSpec, seed: int):
    params = dict(spec.params)
    if spec.estimator == "dummy":
        return (
            DummyClassifier(random_state=seed, **params)
            if task == "classification"
            else DummyRegressor(**params)
        )
    if spec.estimator == "logistic":
        return LogisticRegression(random_state=seed, **params)
    if spec.estimator == "linear":
        return Ridge(random_state=seed, **params)
    if spec.estimator == "decision_tree":
        cls = DecisionTreeClassifier if task == "classification" else DecisionTreeRegressor
        return cls(random_state=seed, **params)
    if spec.estimator == "random_forest":
        cls = RandomForestClassifier if task == "classification" else RandomForestRegressor
        return cls(random_state=seed, **params)
    if spec.estimator == "gradient_boosting":
        cls = (
            HistGradientBoostingClassifier
            if task == "classification"
            else HistGradientBoostingRegressor
        )
        return cls(random_state=seed, **params)
    raise PrismError(f"Unknown estimator '{spec.estimator}'.")


def _preprocessor(
    numeric_ids: list[str], categorical_ids: list[str], settings: Settings
) -> ColumnTransformer:
    transformers: list[tuple] = []
    if numeric_ids:
        transformers.append(
            (
                "num",
                Pipeline(
                    [
                        ("impute", SimpleImputer(strategy="median")),
                        ("scale", StandardScaler()),
                    ]
                ),
                numeric_ids,
            )
        )
    if categorical_ids:
        transformers.append(
            (
                "cat",
                Pipeline(
                    [
                        ("impute", SimpleImputer(strategy="most_frequent")),
                        (
                            "encode",
                            OneHotEncoder(
                                handle_unknown="ignore",
                                min_frequency=0.01,
                                max_categories=settings.ml_max_categories,
                            ),
                        ),
                    ]
                ),
                categorical_ids,
            )
        )
    return ColumnTransformer(transformers, remainder="drop")


def _effective_folds(
    plan: TrainPlan, y_train: pd.Series, groups: np.ndarray | None, n_train: int
) -> int:
    folds = plan.cv_folds
    if plan.split.strategy == "group" and groups is not None:
        folds = min(folds, len(pd.unique(groups)))
    elif plan.task == "classification":
        counts = y_train.value_counts()
        if len(counts):
            folds = min(folds, int(counts.min()))
    return max(0, min(folds, n_train))


def _cv_object(strategy: str, task: str, folds: int, seed: int):
    if strategy == "group":
        return GroupKFold(n_splits=folds)
    if strategy == "time":
        return TimeSeriesSplit(n_splits=folds)
    if strategy == "stratified" and task == "classification":
        return StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed)
    return KFold(n_splits=folds, shuffle=True, random_state=seed)


def train(
    plan: TrainPlan,
    dv: DatasetVersion,
    settings: Settings,
    *,
    job_id: str,
    run_id: str | None = None,
    model_id: str | None = None,
) -> TrainingOutcome:
    """Run one validated, bounded model search and register the winner."""
    issues = validate_train_plan(plan, dv, settings)
    errors = [issue for issue in issues if issue.is_error]
    if errors:
        raise PrismError(
            "Training refused: the plan failed validation. "
            + "; ".join(issue.message for issue in errors)
        )

    settings.ensure_dirs()
    metric_key = plan.primary_metric or catalog.default_metric(plan.task)
    metric = catalog.metric_spec(plan.task, metric_key)
    assert metric is not None

    selection = features.select_features(dv, plan, settings)
    feature_ids = selection.feature_ids
    numeric_ids, categorical_ids = features.column_kinds(dv, feature_ids)
    warnings: list[str] = list(selection.warnings)

    extras: list[str] = []
    if plan.split.group_column:
        extras.append(plan.split.group_column)
    if plan.split.time_column:
        extras.append(plan.split.time_column)
    if plan.subgroup_column:
        extras.append(plan.subgroup_column)
    load_ids = list(dict.fromkeys([*feature_ids, plan.target_column, *extras]))
    frame = features.load_frame(dv, load_ids)

    raw_target = frame[plan.target_column]
    if plan.task == "classification":
        target = raw_target.astype("string")
    else:
        target = pd.to_numeric(raw_target, errors="coerce")

    valid = target.notna()
    dropped_rows = int((~valid).sum())
    frame = frame.loc[valid].reset_index(drop=True)
    target = target.loc[valid].reset_index(drop=True)
    if plan.task == "classification":
        target = target.astype("object")

    if len(frame) < 20:
        raise ResourceLimitError(
            f"Only {len(frame)} rows have a usable target; at least 20 are required."
        )
    if dropped_rows:
        warnings.append(
            f"{dropped_rows:,} row(s) were dropped because the target was missing."
        )

    split = features.split_indices(frame, plan, plan.task, settings)
    train_pos, test_pos = split.train_pos, split.test_pos
    if len(train_pos) < 5 or len(test_pos) < 1:
        raise ResourceLimitError("The chosen split leaves too few rows to train and test.")

    X = frame[feature_ids]
    X_train, X_test = X.iloc[train_pos], X.iloc[test_pos]
    y_train, y_test = target.iloc[train_pos], target.iloc[test_pos]

    groups_train = None
    if plan.split.strategy == "group" and plan.split.group_column:
        groups_all = frame[plan.split.group_column].astype("string").to_numpy()
        groups_train = groups_all[train_pos]

    if plan.task == "classification":
        counts = y_train.value_counts()
        if len(counts) >= 2:
            minority = counts.min() / counts.sum()
            if minority < 0.1:
                warnings.append(
                    f"Classes are imbalanced (smallest class is {minority:.1%} of the "
                    "training rows); use a metric such as macro F1 and treat accuracy "
                    "with caution."
                )

    overlap = features.duplicate_overlap(
        frame, train_pos, test_pos, [*feature_ids, plan.target_column]
    )
    if overlap:
        warnings.append(
            f"{overlap:,} held-out row(s) duplicate a training row exactly; the test "
            "score is optimistic for those rows."
        )

    # Check training split numeric correlations for potential target leakage.
    if plan.task == "regression" and numeric_ids:
        y_num = pd.to_numeric(y_train, errors="coerce")
        for fid in numeric_ids:
            col_num = pd.to_numeric(X_train[fid], errors="coerce")
            both = y_num.notna() & col_num.notna()
            if int(both.sum()) >= 10 and col_num.loc[both].nunique() > 1 and y_num.loc[both].nunique() > 1:
                corr = float(col_num.loc[both].corr(y_num.loc[both]))
                if not np.isnan(corr) and abs(corr) >= 0.98:
                    warnings.append(
                        f"Potential target leakage: '{features.name_of(dv, fid)}' has "
                        f"|r|={abs(corr):.3f} with the target on training rows; verify it is "
                        "not derived from the target."
                    )

    candidate_keys = plan.candidates or catalog.default_candidates(plan.task)
    if "dummy" not in candidate_keys:
        candidate_keys = ["dummy", *candidate_keys]

    folds = _effective_folds(plan, y_train, groups_train, len(train_pos))
    cv = _cv_object(plan.split.strategy, plan.task, folds, plan.random_state) if folds >= 2 else None

    leaderboard: list[CandidateResult] = []
    for key in candidate_keys:
        spec = catalog.candidate_spec(plan.task, key)
        assert spec is not None
        record = CandidateResult(
            name=spec.key, label=spec.label, complexity=spec.complexity, params=dict(spec.params)
        )
        pipeline = Pipeline(
            [
                ("pre", _preprocessor(numeric_ids, categorical_ids, settings)),
                ("model", _make_estimator(plan.task, spec, plan.random_state)),
            ]
        )
        started = time.perf_counter()
        try:
            if cv is None or metric.scorer is None:
                record.notes.append("Cross-validation skipped; too few rows or folds.")
            else:
                scores = cross_val_score(
                    pipeline,
                    X_train,
                    y_train,
                    cv=cv,
                    scoring=metric.scorer,
                    groups=groups_train if plan.split.strategy == "group" else None,
                    n_jobs=1,
                    error_score="raise",
                )
                record.cv_mean = _round(metric.scorer, float(np.mean(scores)))
                record.cv_std = _round(metric.scorer, float(np.std(scores)))
        except Exception as exc:  # a candidate that cannot score is skipped, not faked
            record.notes.append(f"Cross-validation failed: {exc}")
        record.fit_seconds = round(time.perf_counter() - started, 3)
        leaderboard.append(record)

    rankable = [c for c in leaderboard if c.cv_mean is not None]
    if not rankable:
        raise PrismError(
            "No candidate could be cross-validated on the training split; the dataset "
            "version is too small or too skewed for this plan."
        )

    # Rank by the task metric (highest when higher_is_better, lowest otherwise),
    # then prefer the simpler model, then the name.
    rankable.sort(key=lambda c: (-c.cv_mean if metric.higher_is_better else c.cv_mean))
    best_score = rankable[0].cv_mean
    tied = [c for c in rankable if c.cv_mean == best_score]
    tied.sort(key=lambda c: (c.complexity, c.name))
    selected = tied[0]
    selected.selected = True

    fitted = Pipeline(
        [
            ("pre", _preprocessor(numeric_ids, categorical_ids, settings)),
            (
                "model",
                _make_estimator(
                    plan.task,
                    catalog.candidate_spec(plan.task, selected.name),  # type: ignore[arg-type]
                    plan.random_state,
                ),
            ),
        ]
    )
    fitted.fit(X_train, y_train)

    test_metrics, confusion, classes, roc_data, pr_data, calibration_data, residuals = _evaluate(
        plan.task, fitted, X_test, y_test
    )
    baseline_metrics = _baseline_metrics(
        plan, numeric_ids, categorical_ids, settings, X_train, y_train, X_test, y_test
    )

    cv_test_gap: float | None = None
    if selected.cv_mean is not None and test_metrics.get(metric_key) is not None:
        cv_val = float(selected.cv_mean)
        test_val = float(test_metrics[metric_key])  # type: ignore[arg-type]
        cv_test_gap = round(cv_val - test_val if metric.higher_is_better else test_val - cv_val, 6)
        if metric.higher_is_better and cv_test_gap > 0.15:
            warnings.append(
                f"Generalization gap: held-out {metric.label} ({test_val:.3f}) is "
                f"{cv_test_gap:.3f} below CV mean ({cv_val:.3f}); check for overfitting or shift."
            )
        elif not metric.higher_is_better and cv_val > 0 and test_val > cv_val * 1.35:
            warnings.append(
                f"Generalization gap: held-out {metric.label} ({test_val:.3f}) exceeded "
                f"CV mean ({cv_val:.3f}) by more than 35%."
            )

    importances = _importances(
        fitted, X_test, y_test, feature_ids, dv, metric, settings, plan.random_state
    )

    subgroup_metrics: list[SubgroupMetric] = []
    if plan.subgroup_column and plan.subgroup_column in frame.columns:
        subgroup_metrics = _subgroup_performance(
            plan.task,
            fitted,
            X_test,
            y_test,
            frame[plan.subgroup_column].iloc[test_pos],
            metric_key,
        )

    run_id = run_id or _new_id("train")
    model_id = model_id or _new_id("model")
    model_path = settings.models_dir / f"{model_id}.joblib"
    joblib.dump(fitted, model_path)

    feature_names = [features.name_of(dv, cid) for cid in feature_ids]
    manifest = SplitManifest(
        strategy=plan.split.strategy,
        train_rows=len(train_pos),
        test_rows=len(test_pos),
        dropped_rows=dropped_rows,
        train_hash=features.manifest_hash(frame, train_pos, [*feature_ids, plan.target_column]),
        test_hash=features.manifest_hash(frame, test_pos, [*feature_ids, plan.target_column]),
        group_column=plan.split.group_column,
        time_column=plan.split.time_column,
        duplicate_overlap=overlap,
        ordered_by_time=split.ordered_by_time,
    )

    if selected.name == "dummy":
        warnings.append(
            "The dummy baseline was the best candidate; no model beat it on the training "
            "split, so the features carry little signal for this target."
        )

    import sklearn

    importances_payload = importances
    run = TrainRun(
        id=run_id,
        job_id=job_id,
        dataset_version=dv.id,
        dataset_hash=dv.content_hash,
        plan=plan,
        plan_hash=plan_hash(plan),
        task=plan.task,
        primary_metric=metric_key,
        higher_is_better=metric.higher_is_better,
        target_column=plan.target_column,
        target_name=features.name_of(dv, plan.target_column),
        feature_columns=feature_ids,
        feature_names=feature_names,
        split=manifest,
        leaderboard=leaderboard,
        selected=selected.name,
        test_metrics=test_metrics,
        baseline_metrics=baseline_metrics,
        confusion=confusion,
        importances=importances_payload,
        roc_curve=roc_data,
        pr_curve=pr_data,
        calibration=calibration_data,
        residual_plot=residuals,
        cv_test_gap=cv_test_gap,
        subgroup_column=plan.subgroup_column,
        subgroup_metrics=subgroup_metrics,
        classes=classes,
        warnings=warnings,
        library_versions={
            "scikit-learn": sklearn.__version__,
            "pandas": pd.__version__,
            "numpy": np.__version__,
        },
        created_at=_now(),
    )

    model = ModelVersion(
        id=model_id,
        train_run_id=run_id,
        dataset_version=dv.id,
        dataset_hash=dv.content_hash,
        plan_hash=run.plan_hash,
        task=plan.task,
        target_column=plan.target_column,
        target_name=run.target_name,
        feature_columns=feature_ids,
        feature_names=feature_names,
        pipeline_path=str(model_path.resolve()),
        model_file=model_path.name,
        input_schema={
            cid: (dv.column(cid).dtype.value if dv.column(cid) else "string")
            for cid in feature_ids
        },
        metrics=test_metrics,
        classes=classes,
        model_card={
            "task": plan.task,
            "target": run.target_name,
            "features": feature_names,
            "selected_model": selected.label,
            "selected_params": selected.params,
            "primary_metric": metric_key,
            "cv_mean": selected.cv_mean,
            "cv_std": selected.cv_std,
            "test_metrics": test_metrics,
            "baseline_metrics": baseline_metrics,
            "split": manifest.model_dump(),
            "random_state": plan.random_state,
            "library_versions": run.library_versions,
            "warnings": warnings,
            "intended_use": (
                "Exploratory tabular modelling on this dataset version. Not a "
                "production scoring service and not evidence of causation."
            ),
        },
        created_at=_now(),
    )
    return TrainingOutcome(run=run, model=model)


def plan_hash(plan: TrainPlan) -> str:
    import hashlib
    import json

    payload = plan.model_dump(mode="json", exclude_none=True)
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _round(scorer: str | None, value: float) -> float:
    if scorer and scorer.startswith("neg_"):
        # sklearn's negative-loss scorers are reported as their positive cost.
        return round(-value, 6)
    return round(value, 6)


def _downsample_curve(xs: np.ndarray, ys: np.ndarray, max_points: int = 60) -> tuple[list[float], list[float]]:
    if len(xs) <= max_points:
        return [round(float(x), 4) for x in xs], [round(float(y), 4) for y in ys]
    idx = np.linspace(0, len(xs) - 1, max_points, dtype=int)
    return [round(float(xs[i]), 4) for i in idx], [round(float(ys[i]), 4) for i in idx]


def _safe_mape(y_true: np.ndarray, y_pred: np.ndarray) -> float | None:
    mask = y_true != 0
    if not mask.any():
        return None
    val = float(np.mean(np.abs((y_true[mask] - y_pred[mask]) / y_true[mask])))
    return None if np.isnan(val) or np.isinf(val) else round(val, 6)


def _evaluate(
    task: str, fitted: Pipeline, X_test: pd.DataFrame, y_test: pd.Series
) -> tuple[
    dict[str, float | None],
    ConfusionMatrix | None,
    list[str],
    CurveData | None,
    CurveData | None,
    CalibrationCurve | None,
    list[ResidualPoint],
]:
    predictions = fitted.predict(X_test)
    metrics: dict[str, float | None] = {}
    confusion: ConfusionMatrix | None = None
    classes: list[str] = []
    roc_data: CurveData | None = None
    pr_data: CurveData | None = None
    calibration: CalibrationCurve | None = None
    residuals: list[ResidualPoint] = []

    if task == "classification":
        labels = [str(c) for c in fitted.classes_]
        classes = labels
        metrics["accuracy"] = round(float(accuracy_score(y_test, predictions)), 6)
        metrics["balanced_accuracy"] = round(float(balanced_accuracy_score(y_test, predictions)), 6)
        metrics["f1_macro"] = round(
            float(f1_score(y_test, predictions, average="macro", zero_division=0)), 6
        )
        metrics["precision_macro"] = round(
            float(precision_score(y_test, predictions, average="macro", zero_division=0)), 6
        )
        metrics["recall_macro"] = round(
            float(recall_score(y_test, predictions, average="macro", zero_division=0)), 6
        )
        metrics["roc_auc"] = None
        metrics["pr_auc"] = None
        metrics["log_loss"] = None
        metrics["brier_score"] = None
        if hasattr(fitted, "predict_proba"):
            try:
                proba_all = fitted.predict_proba(X_test)
                try:
                    metrics["log_loss"] = round(
                        float(log_loss(y_test, proba_all, labels=list(fitted.classes_))), 6
                    )
                except Exception:
                    metrics["log_loss"] = None
                if len(labels) == 2:
                    proba = proba_all[:, 1]
                    pos_label = fitted.classes_[1]
                    y_bin = (y_test == pos_label).astype(int)
                    auc_val = round(float(roc_auc_score(y_bin, proba)), 6)
                    metrics["roc_auc"] = auc_val
                    fpr, tpr, _ = roc_curve(y_bin, proba)
                    rx, ry = _downsample_curve(fpr, tpr)
                    roc_data = CurveData(x=rx, y=ry, auc=auc_val)
                    prec, rec, _ = precision_recall_curve(y_bin, proba)
                    pr_auc = round(float(average_precision_score(y_bin, proba)), 6)
                    metrics["pr_auc"] = pr_auc
                    # precision_recall_curve returns recall descending; reverse for plotting recall->precision
                    px, py = _downsample_curve(rec[::-1], prec[::-1])
                    pr_data = CurveData(x=px, y=py, auc=pr_auc)
                    metrics["brier_score"] = round(float(brier_score_loss(y_bin, proba)), 6)
                    if len(y_bin) >= 15 and int(y_bin.nunique()) == 2:
                        n_bins = min(8, max(3, len(y_bin) // 10))
                        prob_true, prob_pred = calibration_curve(
                            y_bin, proba, n_bins=n_bins, strategy="uniform"
                        )
                        edges = np.linspace(0.0, 1.0, n_bins + 1)
                        bin_counts: list[int] = []
                        for i in range(n_bins):
                            lo, hi = edges[i], edges[i + 1]
                            mask = (proba >= lo) & (proba <= hi if i == n_bins - 1 else proba < hi)
                            cnt = int(mask.sum())
                            if cnt > 0:
                                bin_counts.append(cnt)
                        ece: float | None = None
                        if len(bin_counts) == len(prob_true) and sum(bin_counts) > 0:
                            ece = round(
                                float(
                                    sum(
                                        c * abs(float(t) - float(p))
                                        for c, t, p in zip(bin_counts, prob_true, prob_pred)
                                    )
                                    / sum(bin_counts)
                                ),
                                6,
                            )
                        calibration = CalibrationCurve(
                            x=[round(float(v), 4) for v in prob_pred],
                            y=[round(float(v), 4) for v in prob_true],
                            counts=bin_counts,
                            ece=ece,
                        )
            except Exception:
                metrics["roc_auc"] = None
        matrix = confusion_matrix(y_test, predictions, labels=list(fitted.classes_))
        confusion = ConfusionMatrix(
            labels=labels, matrix=[[int(v) for v in row] for row in matrix.tolist()]
        )
    else:
        y_arr = y_test.to_numpy(dtype=float)
        p_arr = np.asarray(predictions, dtype=float)
        metrics["r2"] = round(float(r2_score(y_arr, p_arr)), 6)
        metrics["explained_variance"] = round(float(explained_variance_score(y_arr, p_arr)), 6)
        metrics["mae"] = round(float(mean_absolute_error(y_arr, p_arr)), 6)
        metrics["median_ae"] = round(float(median_absolute_error(y_arr, p_arr)), 6)
        metrics["rmse"] = round(float(root_mean_squared_error(y_arr, p_arr)), 6)
        metrics["mape"] = _safe_mape(y_arr, p_arr)
        n_pts = min(len(y_arr), 200)
        if n_pts > 0:
            step = max(1, len(y_arr) // n_pts)
            for idx in range(0, len(y_arr), step):
                if len(residuals) >= 200:
                    break
                a_v = float(y_arr[idx])
                p_v = float(p_arr[idx])
                residuals.append(
                    ResidualPoint(
                        actual=round(a_v, 4),
                        predicted=round(p_v, 4),
                        residual=round(a_v - p_v, 4),
                    )
                )
    return metrics, confusion, classes, roc_data, pr_data, calibration, residuals


def evaluate_model_on_version(
    model: ModelVersion,
    fitted: Pipeline,
    dv: DatasetVersion,
    settings: Settings,
    *,
    limit: int | None = None,
) -> dict[str, object]:
    """Evaluate a registered model artifact on any schema-compatible dataset version."""
    by_name = {c.name: c for c in dv.columns}
    missing = [name for name in [*model.feature_names, model.target_name] if name not in by_name]
    if missing:
        raise PlanValidationError(
            f"Dataset version '{dv.id}' is missing required column(s): {', '.join(missing)}."
        )

    feature_cols = [by_name[name] for name in model.feature_names]
    target_col = by_name[model.target_name]
    read_cols = list(dict.fromkeys([c.name for c in [*feature_cols, target_col]]))
    row_cap = min(limit, settings.ml_max_rows) if limit is not None else settings.ml_max_rows
    frame = pd.read_parquet(dv.parquet_path, columns=read_cols).head(row_cap)

    if model.task == "classification":
        raw_target = frame[target_col.name].astype("string")
    else:
        raw_target = pd.to_numeric(frame[target_col.name], errors="coerce")
    valid = raw_target.notna()
    dropped = int((~valid).sum())
    frame = frame.loc[valid].reset_index(drop=True)
    y_eval = raw_target.loc[valid].reset_index(drop=True)
    if model.task == "classification":
        y_eval = y_eval.astype("object")

    if len(frame) < 5:
        raise ResourceLimitError(
            f"Only {len(frame)} usable row(s) found for evaluation; at least 5 are required."
        )

    rename = {col.name: model_col for col, model_col in zip(feature_cols, model.feature_columns)}
    X_eval = pd.DataFrame(
        {model_col: frame[col.name] for col, model_col in zip(feature_cols, model.feature_columns)}
    )
    _ = rename
    metrics, confusion, _, roc_data, pr_data, calibration, residuals = _evaluate(
        model.task, fitted, X_eval, y_eval
    )
    deltas: dict[str, float | None] = {}
    for k, val in metrics.items():
        base = model.metrics.get(k)
        deltas[k] = round(float(val) - float(base), 6) if val is not None and base is not None else None

    warnings: list[str] = []
    if dropped:
        warnings.append(f"{dropped:,} row(s) had missing '{model.target_name}' values and were excluded.")
    if model.task == "classification" and model.classes:
        unseen = sorted({str(v) for v in y_eval.unique()} - set(model.classes))
        if unseen:
            warnings.append(f"Snapshot contains target label(s) absent from training: {', '.join(unseen)}.")

    return {
        "model_id": model.id,
        "dataset_version": dv.id,
        "dataset_hash": dv.content_hash,
        "task": model.task,
        "target_name": model.target_name,
        "rows_evaluated": len(frame),
        "dropped_rows": dropped,
        "metrics": metrics,
        "registry_metrics": model.metrics,
        "deltas": deltas,
        "confusion": confusion.model_dump() if confusion else None,
        "roc_curve": roc_data.model_dump() if roc_data else None,
        "pr_curve": pr_data.model_dump() if pr_data else None,
        "calibration": calibration.model_dump() if calibration else None,
        "residual_plot": [r.model_dump() for r in residuals],
        "warnings": warnings,
    }


def _subgroup_performance(
    task: str,
    fitted: Pipeline,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    groups: pd.Series,
    metric_key: str,
    min_samples: int = 10,
) -> list[SubgroupMetric]:
    """Compute held-out metric per subgroup only when sample size >= min_samples."""
    predictions = fitted.predict(X_test)
    g_str = groups.astype("string").fillna("<missing>")
    out: list[SubgroupMetric] = []
    for label in sorted(g_str.unique().tolist(), key=str):
        mask = (g_str == label).to_numpy()
        n = int(mask.sum())
        if n < min_samples:
            out.append(
                SubgroupMetric(
                    group=str(label),
                    n=n,
                    metric_value=None,
                    note=f"Suppressed: fewer than {min_samples} holdout samples.",
                )
            )
            continue
        yt = y_test.iloc[mask]
        yp = predictions[mask]
        val: float | None = None
        if task == "classification":
            if metric_key == "accuracy":
                val = round(float(accuracy_score(yt, yp)), 4)
            else:
                val = round(float(f1_score(yt, yp, average="macro", zero_division=0)), 4)
        else:
            if metric_key == "mae":
                val = round(float(mean_absolute_error(yt, yp)), 4)
            elif metric_key == "rmse":
                val = round(float(root_mean_squared_error(yt, yp)), 4)
            elif metric_key == "median_ae":
                val = round(float(median_absolute_error(yt, yp)), 4)
            elif metric_key == "mape":
                val = _safe_mape(yt.to_numpy(dtype=float), np.asarray(yp, dtype=float))
            else:
                val = round(float(r2_score(yt, yp)), 4) if yt.nunique() > 1 else None
        out.append(SubgroupMetric(group=str(label), n=n, metric_value=val))
        if len(out) >= 20:
            break
    return out


def _baseline_metrics(
    plan: TrainPlan,
    numeric_ids: list[str],
    categorical_ids: list[str],
    settings: Settings,
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_test: pd.DataFrame,
    y_test: pd.Series,
) -> dict[str, float | None]:
    """Always report the dummy baseline next to the model: a score without one
    is not comparable to anything."""
    spec = catalog.candidate_spec(plan.task, "dummy")
    assert spec is not None
    baseline = Pipeline(
        [
            ("pre", _preprocessor(numeric_ids, categorical_ids, settings)),
            ("model", _make_estimator(plan.task, spec, plan.random_state)),
        ]
    )
    baseline.fit(X_train, y_train)
    metrics, _, _, _, _, _, _ = _evaluate(plan.task, baseline, X_test, y_test)
    return metrics


def _importances(
    fitted: Pipeline,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    feature_ids: list[str],
    dv: DatasetVersion,
    metric: catalog.MetricSpec,
    settings: Settings,
    seed: int,
) -> list[FeatureImportance]:
    if metric.scorer is None or len(X_test) < 10 or not feature_ids:
        return []
    try:
        result = permutation_importance(
            fitted,
            X_test,
            y_test,
            n_repeats=5,
            random_state=seed,
            n_jobs=1,
            scoring=metric.scorer,
        )
    except Exception:
        return []
    pairs = [
        FeatureImportance(
            column=feature_ids[i],
            name=features.name_of(dv, feature_ids[i]),
            importance=round(float(result.importances_mean[i]), 6),
        )
        for i in range(len(feature_ids))
    ]
    pairs.sort(key=lambda item: item.importance, reverse=True)
    return pairs[: settings.ml_max_importance_features]
