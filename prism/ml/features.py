"""Feature eligibility, splitting and leakage checks.

Selection is driven entirely by the profiled column registry, not by the data
values, so what counts as a feature is inspectable and reproducible. The rules
are conservative on purpose: identifiers, high-cardinality text and temporal
columns are withheld from the feature set by default because each of them is a
common leakage path, and every withholding is reported rather than silent.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..config import Settings
from ..schemas import NUMERIC_TYPES, TEMPORAL_TYPES, ColumnRole, DatasetVersion
from .schemas import TrainPlan, TrainTask


@dataclass
class FeatureSelection:
    feature_ids: list[str]
    dropped: list[tuple[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _is_identifier_like(dv: DatasetVersion, column_id: str, rows: int) -> bool:
    column = dv.column(column_id)
    if column is None:
        return True
    if column.role is ColumnRole.IDENTIFIER:
        return True
    # A numeric column that is unique on every row behaves like a row key.
    return bool(rows and column.distinct_count == rows and column.dtype in NUMERIC_TYPES)


def select_features(dv: DatasetVersion, plan: TrainPlan, settings: Settings) -> FeatureSelection:
    """Decide which columns may enter the feature set, and why the rest may not."""
    requested = list(plan.feature_columns)
    requested_set = set(requested)
    excluded = set(plan.exclude_columns)
    selection = FeatureSelection(feature_ids=[])
    cap = plan.max_features or settings.ml_max_features

    for column in dv.columns:
        if column.id == plan.target_column:
            continue
        if column.id in excluded:
            continue
        if requested_set and column.id not in requested_set:
            continue

        if column.role is ColumnRole.IDENTIFIER or _is_identifier_like(
            dv, column.id, dv.rows
        ):
            selection.dropped.append(
                (column.name, "identifier-like column withheld to avoid leakage")
            )
            continue
        if column.dtype in TEMPORAL_TYPES:
            selection.dropped.append(
                (column.name, "temporal column withheld; derive features from it explicitly")
            )
            continue
        if column.null_count and column.null_count >= dv.rows:
            selection.dropped.append((column.name, "column is entirely null"))
            continue
        if (
            column.distinct_count is not None
            and column.distinct_count > settings.ml_max_categories
            and column.dtype not in NUMERIC_TYPES
        ):
            selection.dropped.append(
                (
                    column.name,
                    f"high-cardinality text ({column.distinct_count} levels) withheld",
                )
            )
            continue

        selection.feature_ids.append(column.id)

    # Honour an explicit request: say so when it could not be met.
    if requested:
        kept = set(selection.feature_ids)
        for column_id in requested:
            if column_id not in kept:
                column = dv.column(column_id)
                name = column.name if column else column_id
                selection.warnings.append(
                    f"Requested feature '{name}' was withheld by the leakage rules."
                )

    if len(selection.feature_ids) > cap:
        dropped_now = selection.feature_ids[cap:]
        selection.feature_ids = selection.feature_ids[:cap]
        for column_id in dropped_now:
            column = dv.column(column_id)
            selection.dropped.append(
                (
                    column.name if column else column_id,
                    f"beyond the {cap}-feature bound for a single run",
                )
            )
        selection.warnings.append(
            f"Only the first {cap} eligible features were used; "
            f"{len(dropped_now)} more were withheld by the feature bound."
        )

    if selection.dropped:
        names = ", ".join(name for name, _ in selection.dropped[:8])
        more = "…" if len(selection.dropped) > 8 else ""
        selection.warnings.append(
            f"Withheld from the feature set: {names}{more}"
        )
    return selection


def column_kinds(
    dv: DatasetVersion, feature_ids: list[str]
) -> tuple[list[str], list[str]]:
    """Split feature ids into (numeric, categorical) by profiled dtype."""
    numeric: list[str] = []
    categorical: list[str] = []
    for column_id in feature_ids:
        column = dv.column(column_id)
        if column is not None and column.dtype in NUMERIC_TYPES:
            numeric.append(column_id)
        else:
            categorical.append(column_id)
    return numeric, categorical


def feature_name_map(dv: DatasetVersion, ids: list[str]) -> dict[str, str]:
    names: dict[str, str] = {}
    for column_id in ids:
        column = dv.column(column_id)
        names[column_id] = column.name if column else column_id
    return names


def name_of(dv: DatasetVersion, column_id: str) -> str:
    column = dv.column(column_id)
    return column.name if column else column_id


def load_frame(dv: DatasetVersion, column_ids: list[str]) -> pd.DataFrame:
    """Read only the needed columns out of the immutable Parquet artifact.

    Columns are renamed to their registry ids so downstream code never has to
    re-derive names from the source file.
    """
    names = [name_of(dv, column_id) for column_id in column_ids]
    frame = pd.read_parquet(dv.parquet_path, columns=names)
    rename = {name_of(dv, column_id): column_id for column_id in column_ids}
    return frame.rename(columns=rename)


@dataclass
class SplitResult:
    train_pos: np.ndarray
    test_pos: np.ndarray
    strategy: str
    ordered_by_time: bool = False


def split_indices(
    frame: pd.DataFrame,
    plan: TrainPlan,
    task: TrainTask,
    settings: Settings,
) -> SplitResult:
    """Carve one locked holdout. The split never sees the candidate models."""
    from sklearn.model_selection import GroupShuffleSplit, train_test_split

    spec = plan.split
    n = len(frame)
    positions = np.arange(n)
    test_size = min(max(spec.test_size, 0.05), 0.6)

    if spec.strategy == "time" and spec.time_column:
        order = frame[spec.time_column].to_numpy()
        sorted_pos = np.argsort(order, kind="stable")
        n_test = max(1, int(round(n * test_size)))
        return SplitResult(
            train_pos=sorted_pos[: n - n_test],
            test_pos=sorted_pos[n - n_test :],
            strategy="time",
            ordered_by_time=True,
        )

    if spec.strategy == "group" and spec.group_column:
        groups = frame[spec.group_column].astype("string").fillna("<missing>").to_numpy()
        splitter = GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=spec.seed)
        train_pos, test_pos = next(splitter.split(positions, groups=groups))
        return SplitResult(train_pos=train_pos, test_pos=test_pos, strategy="group")

    if spec.strategy == "stratified" and task == "classification":
        y = frame[plan.target_column].to_numpy()
        train_pos, test_pos = train_test_split(
            positions, test_size=test_size, random_state=spec.seed, stratify=y
        )
        return SplitResult(train_pos=train_pos, test_pos=test_pos, strategy="stratified")

    train_pos, test_pos = train_test_split(
        positions, test_size=test_size, random_state=spec.seed
    )
    return SplitResult(train_pos=train_pos, test_pos=test_pos, strategy="random")


def duplicate_overlap(
    frame: pd.DataFrame, train_pos: np.ndarray, test_pos: np.ndarray, columns: list[str]
) -> int:
    """Count holdout rows whose full content also appears in training.

    Duplicated rows across the boundary inflate test scores; the count is
    reported so the score is never read as more general than it is.
    """
    if not columns or len(train_pos) == 0 or len(test_pos) == 0:
        return 0
    try:
        hashes = pd.util.hash_pandas_object(frame[columns].astype("string"), index=False)
    except Exception:  # pragma: no cover - defensive
        return 0
    train = set(hashes.iloc[train_pos].tolist())
    return int(sum(1 for value in hashes.iloc[test_pos].tolist() if value in train))


def manifest_hash(frame: pd.DataFrame, positions: np.ndarray, columns: list[str]) -> str:
    """Stable content hash of the rows a split used."""
    import hashlib

    if len(positions) == 0:
        return hashlib.sha256(b"empty").hexdigest()[:16]
    try:
        hashes = pd.util.hash_pandas_object(
            frame[columns].iloc[positions].astype("string"), index=False
        )
        payload = hashes.to_numpy(dtype="uint64").tobytes()
    except Exception:  # pragma: no cover - defensive
        payload = repr(len(positions)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def target_issues(dv: DatasetVersion, plan: TrainPlan) -> list[str]:
    """Reasons the chosen target cannot support the chosen task."""
    column = dv.column(plan.target_column)
    if column is None:
        return [f"Target column '{plan.target_column}' does not exist."]
    issues: list[str] = []
    if column.dtype in TEMPORAL_TYPES:
        issues.append(
            f"Target '{column.name}' is a date/datetime column; choose a label or a number."
        )
    if column.null_count and column.null_count >= dv.rows:
        issues.append(f"Target '{column.name}' is entirely null.")
    if plan.task == "regression" and column.dtype not in NUMERIC_TYPES:
        issues.append(
            f"Regression requires a numeric target; '{column.name}' is {column.dtype.value}."
        )
    if plan.task == "classification":
        if (
            column.dtype in NUMERIC_TYPES
            and column.distinct_count is not None
            and column.distinct_count > 50
        ):
            issues.append(
                f"Classification needs a categorical target; '{column.name}' has "
                f"{column.distinct_count} distinct numeric values (treat it as regression)."
            )
        if column.distinct_count == dv.rows and dv.rows:
            issues.append(
                f"Target '{column.name}' is unique on every row, so there is nothing to learn."
            )
        if column.distinct_count is not None and column.distinct_count < 2:
            issues.append(f"Target '{column.name}' has a single value.")
    return issues
