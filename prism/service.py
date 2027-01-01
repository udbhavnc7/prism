"""Orchestration: the full evidence-first pipeline in one place.

    upload -> validate plan -> compile -> bounded execute -> derive evidence
           -> choose chart -> ground explanation -> persist

Nothing returns a number that did not come out of the execution step, and every
failure mode ends in an explicit job state rather than a silent retry.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .charts import select_chart
from .compiler import CompiledQuery, compile_plan, plan_hash
from .config import DEFAULT_SETTINGS, Settings
from .errors import ForbiddenError, NotFoundError, PlanValidationError, PrismError
from .executor import ExecutionResult, execute_compiled
import hashlib

import polars as pl

from .ingest import SUPPORTED_SUFFIXES, ingest_bytes, validate_dataset_id
from .metrics import plan_metric_question
from .llm import PrivacyLLMAdapter
from .narrate import explain
from .replay import compatibility, compare_results, schema_changes
from .planner import DEFAULT_PLANNER, Planner
from .profile import infer_unit, profile_frame
from .schemas import (
    DELTA_SUFFIX,
    PCT_CHANGE_SUFFIX,
    PERIOD_A_SUFFIX,
    PERIOD_B_SUFFIX,
    SHARE_SUFFIX,
    Aggregation,
    AnalysisPlan,
    AnalysisRun,
    ColumnRole,
    ColumnType,
    CsvSeparator,
    DatasetVersion,
    Job,
    JobState,
    PlannerOutcome,
    PlannerResult,
    ResultArtifact,
    ValidationIssue,
    aggregation_alias,
    comparison_output_columns,
    period_column,
)
from .store import Store
from .validator import validate_plan


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Submission:
    """Result of submitting a question or plan."""

    job: Job | None = None
    planner: PlannerResult | None = None
    analysis_id: str | None = None


def _round(value: Any) -> Any:
    return round(value, 6) if isinstance(value, float) else value


def _preview_value(value: Any) -> Any:
    """Normalize a DuckDB cell to a JSON-safe preview value."""
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return round(value, 6)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (list, dict)):
        return value
    try:
        return float(value)
    except Exception:
        return str(value)


def _derive_comparison(
    plan: AnalysisPlan, columns: list[str], rows: list[list[Any]]
) -> tuple[list[str], list[list[Any]]]:
    """Add delta / percent-change / share-of-change columns to a comparison."""
    cp = plan.comparison_period
    assert cp is not None
    out_columns = comparison_output_columns(plan)
    position = {name: i for i, name in enumerate(columns)}

    derived: list[list[Any]] = []
    for row in rows:
        new_row: list[Any] = [row[position[g]] for g in cp.group_by]
        for agg in cp.metric_aggregations:
            a = row[position[period_column(agg, PERIOD_A_SUFFIX)]]
            b = row[position[period_column(agg, PERIOD_B_SUFFIX)]]
            if a is None or b is None:
                delta = pct = None
            else:
                delta = b - a
                pct = (delta / a * 100.0) if a else None
            new_row.extend([a, b, _round(delta), _round(pct), None])
        derived.append(new_row)

    group_count = len(cp.group_by)
    for index, _agg in enumerate(cp.metric_aggregations):
        delta_pos = group_count + index * 5 + 2
        share_pos = group_count + index * 5 + 4
        total = sum(
            row[delta_pos] for row in derived if row[delta_pos] is not None
        )
        for row in derived:
            if row[delta_pos] is None or not total:
                continue
            row[share_pos] = _round(row[delta_pos] / total * 100.0)

    return out_columns, derived


def _sort_rows(rows: list[list[Any]], columns: list[str], sorts: list) -> list[list[Any]]:
    """Sort by plan sort keys; rows with a null key stay at the end."""
    position = {name: i for i, name in enumerate(columns)}
    for sort in reversed(sorts):
        pos = position.get(sort.column)
        if pos is None:
            continue
        present = [r for r in rows if r[pos] is not None]
        missing = [r for r in rows if r[pos] is None]
        try:
            present.sort(key=lambda r: r[pos], reverse=(sort.direction == "desc"))
        except TypeError:  # mixed types cannot be ordered; keep execution order
            present.sort(key=lambda r: str(r[pos]), reverse=(sort.direction == "desc"))
        rows = present + missing
    return rows


def _aggregation_unit(agg: Aggregation, dv: DatasetVersion) -> str:
    if agg.func in {"count", "count_distinct"}:
        return "count"
    column = dv.column(agg.column)
    return infer_unit(column.name) if column else "value"


def _artifact_units(
    plan: AnalysisPlan, dv: DatasetVersion, columns: list[str]
) -> dict[str, str]:
    units: dict[str, str] = {}

    if plan.operation == "aggregate":
        for gid in plan.group_by:
            units[gid] = "dimension"
        for agg in plan.aggregations:
            units[aggregation_alias(agg)] = plan.metric.unit if plan.metric else _aggregation_unit(agg, dv)
    elif plan.operation == "compare_periods":
        cp = plan.comparison_period
        assert cp is not None
        for gid in cp.group_by:
            units[gid] = "dimension"
        for agg in cp.metric_aggregations:
            unit = plan.metric.unit if plan.metric else _aggregation_unit(agg, dv)
            units[period_column(agg, PERIOD_A_SUFFIX)] = unit
            units[period_column(agg, PERIOD_B_SUFFIX)] = unit
            units[period_column(agg, DELTA_SUFFIX)] = unit
            units[period_column(agg, PCT_CHANGE_SUFFIX)] = "%"
            units[period_column(agg, SHARE_SUFFIX)] = "% of total change"
    elif plan.operation == "distribution":
        target = dv.column(plan.target_columns[0]) if plan.target_columns else None
        unit = infer_unit(target.name) if target else "value"
        units = {
            "bin_index": "bin index",
            "bin_start": unit,
            "bin_end": unit,
            "count": "count",
        }
    else:
        for name in columns:
            units[name] = "count" if "count" in name else "value"

    return {name: units.get(name, "") for name in columns}


class AnalystService:
    def __init__(
        self,
        settings: Settings | None = None,
        store: Store | None = None,
        planner: Planner | None = None,
    ) -> None:
        self.settings = settings or DEFAULT_SETTINGS
        self.settings.ensure_dirs()
        self.store = store or Store(self.settings.db_path)
        self.planner = planner or PrivacyLLMAdapter(self.settings, fallback=DEFAULT_PLANNER)

    # -- datasets --------------------------------------------------------

    def create_dataset(
        self,
        filename: str,
        data: bytes,
        dataset_id: str | None = None,
        name: str | None = None,
        owner: str = "local",
        *,
        separator: CsvSeparator = ",",
    ) -> DatasetVersion:
        ds_id = dataset_id or _new_id("ds")
        validate_dataset_id(ds_id)
        if dataset_id:
            existing_owner = self.store.get_dataset_owner(ds_id)
            if existing_owner is not None and existing_owner != owner:
                raise ForbiddenError(
                    f"Dataset '{ds_id}' belongs to a different workspace owner."
                )
        version = self.store.next_version_number(ds_id)
        dv = ingest_bytes(
            filename, data, ds_id, version, self.settings, owner=owner, separator=separator
        )
        self.store.save_dataset(ds_id, name or Path(filename).stem or ds_id, owner=owner)
        self.store.save_version(dv)
        return dv

    def get_version(self, version_id: str, owner: str | None = None) -> DatasetVersion:
        dv = self.store.get_version(version_id)
        if dv is None:
            raise NotFoundError(f"Dataset version '{version_id}' was not found.")
        if owner is not None and dv.owner != owner:
            raise ForbiddenError(
                f"Dataset version '{version_id}' is not accessible from workspace '{owner}'."
            )
        return dv

    def preview_rows(
        self, version_id: str, *, offset: int = 0, limit: int = 50, owner: str | None = None
    ) -> dict[str, Any]:
        """Bounded, read-only preview of the stored rows for a dataset version."""
        dv = self.get_version(version_id, owner=owner)
        offset = max(0, int(offset))
        limit = max(1, min(int(limit), self.settings.preview_max_rows))
        source = Path(dv.parquet_path).as_posix()

        import duckdb

        conn = duckdb.connect(":memory:")
        try:
            conn.execute(f"SET memory_limit='{self.settings.query_memory_limit}'")
            conn.execute(f"SET threads={int(self.settings.query_threads)}")
            total = conn.execute(
                "SELECT COUNT(*)::BIGINT FROM read_parquet(?)", [source]
            ).fetchone()[0]
            cursor = conn.execute(
                "SELECT * FROM read_parquet(?) LIMIT ? OFFSET ?",
                [source, limit, offset],
            )
            cols = [d[0] for d in cursor.description]
            rows = [[_preview_value(v) for v in r] for r in cursor.fetchall()]
        finally:
            conn.close()

        return {
            "dataset_version": dv.id,
            "columns": cols,
            "rows": rows,
            "total_rows": int(total),
            "offset": offset,
            "limit": limit,
        }

    def column_profile(
        self, version_id: str, column_id: str, *, owner: str | None = None
    ) -> dict[str, Any]:
        """Bounded live distribution profile for one column inside Data Explorer."""
        dv = self.get_version(version_id, owner=owner)
        col = dv.column(column_id)
        if col is None:
            raise NotFoundError(f"Column '{column_id}' was not found.")
        if col.pii_type:
            return {
                "dataset_version": dv.id,
                "column_id": col.id,
                "column_name": col.name,
                "dtype": col.dtype.value,
                "role": col.role.value,
                "pii_type": col.pii_type,
                "total_rows": dv.rows,
                "null_count": col.null_count,
                "distinct_count": col.distinct_count,
                "kind": "redacted",
                "bins": [],
                "stats": {},
            }

        import duckdb

        source = Path(dv.parquet_path).as_posix()
        quoted = '"' + col.id.replace('"', '""') + '"'
        conn = duckdb.connect(":memory:")
        try:
            conn.execute(f"SET memory_limit='{self.settings.query_memory_limit}'")
            conn.execute(f"SET threads={int(self.settings.query_threads)}")
            if col.is_numeric:
                row = conn.execute(
                    f"SELECT MIN({quoted})::DOUBLE, MAX({quoted})::DOUBLE, "
                    f"AVG({quoted})::DOUBLE, MEDIAN({quoted})::DOUBLE "
                    f"FROM read_parquet(?) WHERE {quoted} IS NOT NULL",
                    [source],
                ).fetchone()
                min_v, max_v, mean_v, med_v = row if row else (None, None, None, None)
                stats = {
                    "min": _round(min_v),
                    "max": _round(max_v),
                    "mean": _round(mean_v),
                    "median": _round(med_v),
                }
                bins: list[dict[str, Any]] = []
                if min_v is not None and max_v is not None and max_v > min_v:
                    step = (max_v - min_v) / 12.0
                    cur = conn.execute(
                        f"SELECT LEAST(11, GREATEST(0, CAST(FLOOR(({quoted} - ?) / ?) AS INT))) AS b, "
                        f"COUNT(*)::BIGINT AS cnt "
                        f"FROM read_parquet(?) WHERE {quoted} IS NOT NULL "
                        f"GROUP BY b ORDER BY b",
                        [min_v, step, source],
                    ).fetchall()
                    counts = {int(b): int(c) for b, c in cur}
                    for i in range(12):
                        lo = min_v + i * step
                        hi = lo + step
                        bins.append({"label": f"{_round(lo)}–{_round(hi)}", "count": counts.get(i, 0)})
                    return {
                        "dataset_version": dv.id,
                        "column_id": col.id,
                        "column_name": col.name,
                        "dtype": col.dtype.value,
                        "role": col.role.value,
                        "pii_type": None,
                        "total_rows": dv.rows,
                        "null_count": col.null_count,
                        "distinct_count": col.distinct_count,
                        "kind": "histogram",
                        "bins": bins,
                        "stats": stats,
                    }

            cur = conn.execute(
                f"SELECT COALESCE(CAST({quoted} AS VARCHAR), '(null)') AS val, COUNT(*)::BIGINT AS cnt "
                f"FROM read_parquet(?) GROUP BY 1 ORDER BY cnt DESC LIMIT 12",
                [source],
            ).fetchall()
            return {
                "dataset_version": dv.id,
                "column_id": col.id,
                "column_name": col.name,
                "dtype": col.dtype.value,
                "role": col.role.value,
                "pii_type": None,
                "total_rows": dv.rows,
                "null_count": col.null_count,
                "distinct_count": col.distinct_count,
                "kind": "categorical",
                "bins": [{"label": str(val), "count": int(cnt)} for val, cnt in cur],
                "stats": {},
            }
        finally:
            conn.close()

    def export_version(
        self, version_id: str, fmt: str = "csv", *, owner: str | None = None
    ) -> tuple[bytes, str, str]:
        """Export an immutable dataset version as CSV or Parquet."""
        dv = self.get_version(version_id, owner=owner)
        src = Path(dv.parquet_path)
        if fmt == "parquet":
            return src.read_bytes(), "application/octet-stream", f"{dv.dataset_id}_v{dv.version}.parquet"
        df = pl.read_parquet(src)
        rename = {c.id: c.name for c in dv.columns if c.id in df.columns}
        out = df.rename(rename).write_csv().encode("utf-8")
        return out, "text/csv; charset=utf-8", f"{dv.dataset_id}_v{dv.version}.csv"

    def delete_dataset(self, dataset_id: str, *, owner: str | None = None) -> dict[str, Any]:
        """Delete a dataset and its stored Parquet artifacts safely inside settings.root."""

        ds_owner = self.store.get_dataset_owner(dataset_id)
        if ds_owner is None:
            raise NotFoundError(f"Dataset '{dataset_id}' was not found.")
        if owner is not None and ds_owner != owner:
            raise ForbiddenError(f"Dataset '{dataset_id}' is not accessible from workspace '{owner}'.")
        paths = self.store.delete_dataset(dataset_id)
        for raw_path in paths:
            artifact = Path(raw_path).resolve()
            if artifact.parent == self.settings.datasets_dir.resolve():
                artifact.unlink(missing_ok=True)
                for suffix in SUPPORTED_SUFFIXES:
                    raw = self.settings.uploads_dir / (artifact.stem + suffix)
                    raw.unlink(missing_ok=True)
        return {"deleted": dataset_id, "versions_removed": len(paths)}

    def delete_model(self, model_id: str) -> dict[str, Any]:
        path_str = self.store.delete_model(model_id)
        if path_str is None:
            raise NotFoundError(f"Model '{model_id}' was not found.")
        models_dir = self.settings.models_dir.resolve()
        p = Path(path_str).resolve()
        if models_dir in p.parents and p.exists():
            p.unlink(missing_ok=True)
        return {"deleted": model_id}

    def patch_column(
        self,
        version_id: str,
        column_id: str,
        *,
        dtype: str | None = None,
        role: str | None = None,
        owner: str | None = None,
    ) -> DatasetVersion:
        """Explicitly correct a column's semantic type/role (P0 blueprint feature).

        Preserves immutability of prior versions by writing a new versioned Parquet
        artifact (v{next}) whenever a column type or semantic role changes, so prior
        analyses and hashes remain reproducible and untouched.
        """
        dv = self.get_version(version_id, owner=owner)
        col = next((c for c in dv.columns if c.id == column_id), None)
        if col is None:
            raise PlanValidationError(
                f"Unknown column '{column_id}'.",
                [
                    ValidationIssue(
                        severity="error",
                        code="unknown_column",
                        message=f"Unknown column: {column_id}",
                        location="column_id",
                    )
                ],
            )

        target_dtype = col.dtype
        changed_dtype = False
        if dtype is not None:
            try:
                target_dtype = ColumnType(dtype)
            except ValueError as exc:
                allowed = ", ".join(t.value for t in ColumnType)
                raise PlanValidationError(
                    f"Invalid dtype '{dtype}'.",
                    [
                        ValidationIssue(
                            severity="error",
                            code="invalid_dtype",
                            message=f"Invalid dtype '{dtype}'. Allowed: {allowed}",
                            location="dtype",
                        )
                    ],
                ) from exc
            changed_dtype = target_dtype != col.dtype

        target_role = col.role
        if role is not None:
            try:
                target_role = ColumnRole(role)
            except ValueError as exc:
                allowed = ", ".join(r.value for r in ColumnRole)
                raise PlanValidationError(
                    f"Invalid role '{role}'.",
                    [
                        ValidationIssue(
                            severity="error",
                            code="invalid_role",
                            message=f"Invalid role '{role}'. Allowed: {allowed}",
                            location="role",
                        )
                    ],
                ) from exc
        elif changed_dtype:
            if target_dtype in (ColumnType.DATE, ColumnType.DATETIME):
                target_role = ColumnRole.TEMPORAL
            elif target_dtype in (ColumnType.INTEGER, ColumnType.FLOAT):
                target_role = ColumnRole.MEASURE
            elif target_dtype in (ColumnType.STRING, ColumnType.BOOLEAN) and col.role in (
                ColumnRole.MEASURE,
                ColumnRole.TEMPORAL,
            ):
                target_role = ColumnRole.DIMENSION

        if not changed_dtype and target_role == col.role:
            return dv

        validate_dataset_id(dv.dataset_id)
        next_version = self.store.next_version_number(dv.dataset_id)
        df = pl.read_parquet(dv.parquet_path)
        cast_warnings: list[str] = []
        if changed_dtype and col.name in df.columns:
            before_nulls = int(df[col.name].null_count())
            df = self._cast_column(df, col.name, target_dtype)
            after_nulls = int(df[col.name].null_count())
            lost = max(0, after_nulls - before_nulls)
            if lost:
                cast_warnings.append(
                    f"Type correction on '{col.name}' to {target_dtype.value} produced "
                    f"{lost:,} unparsable null value(s)."
                )

        tmp_bytes_path = self.settings.datasets_dir / f"{dv.dataset_id}_v{next_version}_tmp.parquet"
        df.write_parquet(tmp_bytes_path)
        new_hash = hashlib.sha256(tmp_bytes_path.read_bytes()).hexdigest()
        target = self.settings.datasets_dir / f"{dv.dataset_id}_v{next_version}_{new_hash[:12]}.parquet"
        tmp_bytes_path.replace(target)

        refreshed, warnings = profile_frame(df)
        refreshed_by_name = {c.name: c for c in refreshed}
        updated_cols = []
        for existing in dv.columns:
            fresh = refreshed_by_name.get(existing.name)
            if fresh is None:
                updated_cols.append(existing.model_copy())
                continue
            fresh.id = existing.id
            if existing.id == column_id:
                fresh.dtype = target_dtype
                fresh.role = target_role
            else:
                fresh.dtype = existing.dtype
                fresh.role = existing.role
            updated_cols.append(fresh)

        new_dv = DatasetVersion(
            id=f"{dv.dataset_id}:v{next_version}",
            dataset_id=dv.dataset_id,
            version=next_version,
            content_hash=new_hash,
            parquet_path=str(target.resolve()),
            rows=df.height,
            size_bytes=target.stat().st_size,
            columns=updated_cols,
            created_at=_utcnow(),
            warnings=list(dict.fromkeys([*warnings, *cast_warnings])),
            owner=dv.owner,
            csv_separator=dv.csv_separator,
        )
        self.store.save_version(new_dv)
        return new_dv

    @staticmethod
    def _cast_column(df: pl.DataFrame, name: str, dtype: ColumnType) -> pl.DataFrame:
        col_expr = pl.col(name)
        is_text = df.schema[name] in (pl.Utf8, pl.String)
        try:
            if dtype in (ColumnType.INTEGER, ColumnType.FLOAT) and is_text:
                cleaned = (
                    col_expr.str.strip_chars()
                    .str.replace_all(r"^\((.*)\)$", "-$1")
                    .str.replace_all(r"[$€£¥₹,\s]", "")
                )
                expr = (
                    cleaned.cast(pl.Float64, strict=False).round(0).cast(pl.Int64, strict=False)
                    if dtype == ColumnType.INTEGER
                    else cleaned.cast(pl.Float64, strict=False)
                )
            elif dtype == ColumnType.INTEGER:
                expr = col_expr.cast(pl.Int64, strict=False)
            elif dtype == ColumnType.FLOAT:
                expr = col_expr.cast(pl.Float64, strict=False)
            elif dtype == ColumnType.BOOLEAN and is_text:
                lowered = col_expr.str.strip_chars().str.to_lowercase()
                expr = (
                    pl.when(lowered.is_in(["true", "yes", "1", "y", "t"]))
                    .then(pl.lit(True))
                    .when(lowered.is_in(["false", "no", "0", "n", "f"]))
                    .then(pl.lit(False))
                    .otherwise(pl.lit(None, dtype=pl.Boolean))
                )
            elif dtype == ColumnType.BOOLEAN:
                expr = col_expr.cast(pl.Boolean, strict=False)
            elif dtype == ColumnType.DATE and is_text:
                s = col_expr.str.strip_chars()
                expr = pl.coalesce(
                    [
                        s.str.to_date("%Y-%m-%d", strict=False),
                        s.str.to_date("%Y/%m/%d", strict=False),
                        s.str.to_date("%m/%d/%Y", strict=False),
                        s.str.to_date("%d-%m-%Y", strict=False),
                        s.str.to_date(strict=False),
                    ]
                )
            elif dtype == ColumnType.DATE:
                expr = col_expr.cast(pl.Date, strict=False)
            elif dtype == ColumnType.DATETIME and is_text:
                s = col_expr.str.strip_chars()
                expr = pl.coalesce(
                    [
                        s.str.to_datetime("%Y-%m-%dT%H:%M:%S", strict=False),
                        s.str.to_datetime("%Y-%m-%d %H:%M:%S", strict=False),
                        s.str.to_datetime("%Y/%m/%d %H:%M:%S", strict=False),
                        s.str.to_datetime(strict=False),
                    ]
                )
            elif dtype == ColumnType.DATETIME:
                expr = col_expr.cast(pl.Datetime, strict=False)
            else:
                expr = col_expr.cast(pl.Utf8, strict=False)
            return df.with_columns(expr.alias(name))
        except Exception:
            return df

    # -- planning --------------------------------------------------------

    def plan_question(
        self, version_id: str, question: str, *, owner: str | None = None
    ) -> PlannerResult:
        dv = self.get_version(version_id, owner=owner)
        named = plan_metric_question(question, dv, self.store.latest_metrics(dv.owner))
        return named if named is not None else self.planner.plan(question, dv)

    def _plan_issues(self, plan: AnalysisPlan, dv: DatasetVersion):
        if plan.metric and self.store.get_metric(dv.owner, plan.metric.id, plan.metric.revision) != plan.metric:
            return [ValidationIssue(severity="error", code="METRIC_REVISION",
                                    message="This metric revision does not match the workspace definition.")]
        return validate_plan(plan, dv, self.settings)

    def validate(self, version_id: str, plan: AnalysisPlan, *, owner: str | None = None):
        dv = self.get_version(version_id, owner=owner)
        return dv, self._plan_issues(plan, dv)

    def replay_preview(self, analysis_id: str, target_id: str, owner: str):
        bundle = self.get_analysis_bundle(analysis_id, owner=owner)
        run = bundle["analysis"]
        if run.plan is None or bundle["result"] is None:
            raise PlanValidationError("Replay requires a saved plan and a completed result.")
        source = self.get_version(run.dataset_version, owner=owner)
        target = self.get_version(target_id, owner=owner)
        if source.dataset_id != target.dataset_id or target.version <= source.version:
            raise PlanValidationError("Choose a newer version of the same dataset.")
        plan = run.plan.model_copy(update={"dataset_version": target.id})
        issues = compatibility(plan, source, target) + self._plan_issues(plan, target)
        return run, plan, issues, schema_changes(source, target)

    def comparison(self, replay_id: str, owner: str, offset: int, limit: int, include_unchanged: bool):
        replay = self.get_analysis_bundle(replay_id, owner=owner)
        run = replay["analysis"]
        if not run.replay_of or replay["result"] is None:
            raise PlanValidationError("This analysis has no completed replay comparison.")
        original = self.get_analysis_bundle(run.replay_of, owner=owner)
        before, after = original["result"], replay["result"]
        if before is None or run.plan is None:
            raise PlanValidationError("The original evidence is unavailable.")
        source = self.get_version(before.dataset_version, owner)
        target = self.get_version(after.dataset_version, owner)
        def evidence(artifact, version):
            return {"analysis_id": artifact.analysis_id, "version": version.version,
                    "dataset_version": version.id, "dataset_hash": artifact.dataset_hash,
                    "plan_hash": artifact.plan_hash, "input_rows": version.rows,
                    "result_rows": artifact.row_count, "truncated": artifact.truncated}
        return {**compare_results(run.plan, before, after, offset, limit, include_unchanged),
                "before": evidence(before, source), "after": evidence(after, target),
                "schema_changes": schema_changes(source, target), "operation": run.plan.operation,
                "metric": run.plan.metric}

    # -- submission ------------------------------------------------------

    def submit(
        self,
        version_id: str,
        *,
        question: str | None = None,
        plan: AnalysisPlan | None = None,
        owner: str = "local",
        replay_of: str | None = None,
    ) -> Submission:
        if plan is None and not question:
            raise PrismError("Provide either a plan or a question.")

        dv = self.get_version(version_id, owner=owner)
        planner_result: PlannerResult | None = None

        if plan is None:
            planner_result = self.plan_question(dv.id, question or "", owner=owner)
            if planner_result.outcome is not PlannerOutcome.PLAN or planner_result.plan is None:
                return Submission(planner=planner_result)
            plan = planner_result.plan

        if plan.dataset_version != dv.id:
            plan = plan.model_copy(update={"dataset_version": dv.id})

        issues = self._plan_issues(plan, dv)
        errors = [issue for issue in issues if issue.is_error]
        if errors:
            if planner_result is not None:
                # The planner produced something invalid: surface it as an
                # abstention rather than running a plan we do not trust.
                return Submission(
                    planner=PlannerResult(
                        outcome=PlannerOutcome.ABSTAIN,
                        reason=(
                            "The generated plan failed validation and was not run: "
                            + "; ".join(issue.message for issue in errors)
                        ),
                    )
                )
            raise PlanValidationError("The plan failed validation and was not run.", issues)

        analysis_id = _new_id("an")
        job_id = _new_id("job")
        now = _utcnow()
        run = AnalysisRun(
            replay_of=replay_of,
            id=analysis_id,
            job_id=job_id,
            dataset_version=dv.id,
            plan=plan,
            plan_hash=plan_hash(plan),
            source_question=question,
            created_at=now,
        )
        job = Job(
            id=job_id,
            kind="analysis",
            state=JobState.QUEUED,
            owner=owner,
            stage="queued",
            progress=5,
            created_at=now,
            analysis_id=analysis_id,
        )
        self.store.save_analysis(run)
        self.store.save_job(job)
        return Submission(job=job, planner=planner_result, analysis_id=analysis_id)

    # -- execution -------------------------------------------------------

    def run_job(self, job_id: str) -> Job:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"Job '{job_id}' was not found.")
        if job.state in {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}:
            return job
        if job.state is JobState.RUNNING or job.analysis_id is None:
            return job

        job = job.model_copy(
            update={"state": JobState.RUNNING, "stage": "validating", "progress": 20, "started_at": _utcnow()}
        )
        self.store.save_job(job)

        try:
            run = self.store.get_analysis(job.analysis_id)
            if run is None:
                raise NotFoundError(f"Analysis '{job.analysis_id}' was not found.")
            dv = self.get_version(run.dataset_version)
            self._execute(run, dv, job=job)
            job = job.model_copy(update={"state": JobState.SUCCEEDED, "stage": "completed", "progress": 100})
        except PrismError as exc:
            job = job.model_copy(update={"state": JobState.FAILED, "stage": "failed", "error": str(exc)})
        except Exception as exc:  # pragma: no cover - unexpected faults
            job = job.model_copy(
                update={"state": JobState.FAILED, "stage": "failed", "error": f"Unexpected error: {exc}"}
            )
        job = job.model_copy(update={"finished_at": _utcnow()})
        self.store.save_job(job)
        return job

    def _execute(self, run: AnalysisRun, dv: DatasetVersion, *, job: Job | None = None) -> None:
        plan = run.plan
        assert plan is not None

        issues = self._plan_issues(plan, dv)
        errors = [issue for issue in issues if issue.is_error]
        if errors:
            raise PlanValidationError(
                "Execution refused: the plan failed validation.", errors
            )

        if job is not None:
            job = job.model_copy(update={"stage": "executing_query", "progress": 55})
            self.store.save_job(job)

        compiled = compile_plan(plan, dv, self.settings)
        executed = execute_compiled(dv.parquet_path, compiled, self.settings)

        if job is not None:
            job = job.model_copy(update={"stage": "building_evidence", "progress": 85})
            self.store.save_job(job)

        if plan.metric:
            dv = dv.model_copy(update={"columns": [*dv.columns, plan.metric.measure()]})

        columns, rows, warnings, truncated = self._finalize_rows(plan, executed)

        artifact = self._build_artifact(
            run, dv, compiled, executed, columns, rows, warnings, truncated
        )
        self.store.save_result(artifact)

        updated = run.model_copy(
            update={
                "sql": compiled.sql,
                "chart": select_chart(plan, dv, columns, len(rows)),
                "explanation": explain(plan, dv, artifact),
                "warnings": warnings,
            }
        )
        self.store.save_analysis(updated)

    def _finalize_rows(
        self, plan: AnalysisPlan, executed: ExecutionResult
    ) -> tuple[list[str], list[list[Any]], list[str], bool]:
        columns = list(executed.columns)
        rows = [list(row) for row in executed.rows]
        warnings: list[str] = []
        truncated = executed.truncated

        if plan.operation == "compare_periods":
            columns, rows = _derive_comparison(plan, columns, rows)
            rows = _sort_rows(rows, columns, plan.sort)
            if plan.limit is not None and len(rows) > plan.limit:
                rows = rows[: plan.limit]
            if len(rows) >= self.settings.max_limit:
                truncated = True
                warnings.append(
                    f"Only the top {self.settings.max_limit:,} groups by the comparison "
                    "metric were ranked; add filters to cover every group."
                )

        if truncated:
            warnings.append(
                f"Result truncated to {len(rows):,} rows (cap "
                f"{self.settings.max_output_rows:,})."
            )
        return columns, rows, warnings, truncated

    def _build_artifact(
        self,
        run: AnalysisRun,
        dv: DatasetVersion,
        compiled: CompiledQuery,
        executed: ExecutionResult,
        columns: list[str],
        rows: list[list[Any]],
        warnings: list[str],
        truncated: bool,
    ) -> ResultArtifact:
        plan = run.plan
        assert plan is not None

        artifact = ResultArtifact(
            id=_new_id("res"),
            analysis_id=run.id,
            dataset_version=dv.id,
            dataset_hash=dv.content_hash,
            plan_hash=run.plan_hash,
            sql=compiled.sql,
            columns=columns,
            dtypes={name: executed.dtypes.get(name, "") for name in columns},
            rows=rows,
            units=_artifact_units(plan, dv, columns),
            row_count=len(rows),
            truncated=truncated,
            filters_applied=compiled.filters_applied,
            warnings=list(warnings),
            created_at=_utcnow(),
        )

        # Keep the stored artifact small enough to serve reliably. Trimming is
        # recorded, never silent.
        while (
            len(artifact.model_dump_json().encode("utf-8")) > self.settings.max_result_json_bytes
            and len(artifact.rows) > 1
        ):
            artifact.rows = artifact.rows[: max(1, len(artifact.rows) // 2)]
            artifact.row_count = len(artifact.rows)
            artifact.truncated = True
            note = "Result trimmed to fit the artifact size budget."
            if note not in artifact.warnings:
                artifact.warnings.append(note)
        return artifact

    # -- reads -----------------------------------------------------------

    def get_job(self, job_id: str, *, owner: str | None = None) -> Job:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFoundError(f"Job '{job_id}' was not found.")
        if owner is not None and job.owner != owner:
            raise ForbiddenError(f"Job '{job_id}' is not accessible from workspace '{owner}'.")
        return job

    def get_analysis_bundle(self, analysis_id: str, *, owner: str | None = None) -> dict[str, Any]:
        run = self.store.get_analysis(analysis_id)
        if run is None:
            raise NotFoundError(f"Analysis '{analysis_id}' was not found.")
        if owner is not None:
            self.get_version(run.dataset_version, owner=owner)
        return {
            "analysis": run,
            "result": self.store.get_result_for_analysis(analysis_id),
        }

    def cancel_job(self, job_id: str, *, owner: str | None = None) -> Job:
        """Cancel a job that has not started. Running jobs are not interrupted
        silently; their state is reported truthfully instead."""
        job = self.get_job(job_id, owner=owner)
        if job.state is JobState.QUEUED:
            job = job.model_copy(
                update={
                    "state": JobState.CANCELLED,
                    "stage": "cancelled",
                    "finished_at": _utcnow(),
                }
            )
            self.store.save_job(job)
        return job
