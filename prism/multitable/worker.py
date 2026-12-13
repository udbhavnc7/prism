"""The bounded multi-table worker.

A join combines two immutable dataset versions over a single key pair. Both
artifacts are loaded into one in-memory DuckDB database, all external access is
cut off, and memory, thread and wall-clock caps are enforced - the same bounds
the rest of PRISM's executor uses, applied to two tables instead of one.

Every number the worker reports - the row counts, the key cardinalities, the
joined row count and the bounded preview or group-by - is executed, never
guessed. The rewrite that renames duplicate columns across the two sides is the
only construction step, and it is whitelisted: identifiers are quoted column
names from the validated registries, and no user value is interpolated.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import duckdb
import pyarrow.parquet as pq

from ..compiler import _Scope
from ..config import Settings
from ..errors import (
    ExecutionError,
    ExecutionTimeout,
    PlanValidationError,
    ResourceLimitError,
)
from ..executor import _normalize
from ..schemas import DatasetVersion
from .schemas import (
    JoinManifest,
    JoinPlan,
    JoinRun,
    parse_ref,
    plan_hash,
)

# Join types and bounded reductions, mapped to their DuckDB spelling.
_JOIN_KW = {"inner": "INNER", "left": "LEFT"}
_AGG_SQL = {
    "sum": "SUM",
    "mean": "AVG",
    "median": "MEDIAN",
    "min": "MIN",
    "max": "MAX",
    "count": "COUNT",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _qq(name: str) -> str:
    """Quote an identifier, doubling any embedded quote."""
    return '"' + name.replace('"', '""') + '"'


@dataclass
class JoinOutcome:
    run: JoinRun


def join(
    plan: JoinPlan,
    left_dv: DatasetVersion,
    right_dv: DatasetVersion,
    settings: Settings,
    *,
    job_id: str,
    run_id: str,
) -> JoinOutcome:
    """Load both versions, check key cardinality, and return a bounded result."""
    left_scope = _Scope(left_dv)
    right_scope = _Scope(right_dv)

    # The joined relation, materialised once as a subquery whose columns are
    # side-prefixed so the two sides never collide.
    core, joined_columns = _join_view(plan, left_dv, right_dv, left_scope, right_scope)
    lkey = left_scope.source(plan.left_key)
    rkey = right_scope.source(plan.right_key)

    queries: list[str] = []
    con = duckdb.connect(database=":memory:")
    state = {"timed_out": False}

    def _interrupt() -> None:
        state["timed_out"] = True
        try:
            con.interrupt()
        except Exception:  # pragma: no cover - interrupt is best-effort
            pass

    timer: threading.Timer | None = None
    try:
        _load_table(con, "left", left_dv.parquet_path)
        _load_table(con, "right", right_dv.parquet_path)
        con.execute("SET enable_external_access=false")
        con.execute(f"SET memory_limit='{settings.query_memory_limit}'")
        con.execute(f"SET threads={max(1, settings.query_threads)}")

        timer = threading.Timer(settings.query_timeout_s, _interrupt)
        timer.daemon = True
        timer.start()

        counts = _counts(con, state, core, lkey, rkey, queries)
        rows = counts.get("joined_rows", 0)
        left_rows = counts.get("left_rows", 0)
        right_rows = counts.get("right_rows", 0)
        left_key_distinct = counts.get("left_key_distinct", 0)
        right_key_distinct = counts.get("right_key_distinct", 0)
        left_null_keys = counts.get("left_null_keys", 0)
        right_null_keys = counts.get("right_null_keys", 0)

        cardinality = _cardinality(left_rows, right_rows, left_key_distinct, right_key_distinct)
        if cardinality == "many-to-many" and rows > settings.join_max_rows:
            raise ResourceLimitError(
                f"The many-to-many join would produce {rows:,} rows, above the "
                f"{settings.join_max_rows:,} row bound; narrow the keys or filter first."
            )

        warnings: list[str] = []
        if cardinality != "one-to-one":
            warnings.append(
                f"The join is {cardinality}: the key is not unique on both sides, so the "
                "joined relation can hold more rows than either input."
            )
        if left_null_keys or right_null_keys:
            warnings.append(
                f"{left_null_keys:,} null left key(s) and {right_null_keys:,} null right "
                "key(s) were dropped by the exact key match."
            )

        mode, sql, params, columns = _result_query(
            plan, settings, core, joined_columns, left_dv, right_dv
        )
        arrow = _fetch(con, state, sql, params, queries)
        result_columns, result_rows = _to_rows(arrow)
        # Trust the executed column names over the plan's prediction.
        columns = result_columns or columns

        manifest = JoinManifest(
            left_version=left_dv.id,
            right_version=right_dv.id,
            left_key=left_scope.names.get(plan.left_key, plan.left_key),
            right_key=right_scope.names.get(plan.right_key, plan.right_key),
            how=plan.how,
            mode=mode,
            left_rows=left_rows,
            right_rows=right_rows,
            left_key_distinct=left_key_distinct,
            right_key_distinct=right_key_distinct,
            joined_rows=rows,
            cardinality=cardinality,
            column_count=len(columns),
            assumptions=_assumptions(),
            warnings=warnings,
        )
    except duckdb.OutOfMemoryException as exc:  # pragma: no cover - defensive
        raise ResourceLimitError(
            f"Join exceeded the {settings.query_memory_limit} memory budget; narrow the "
            "join or filter more."
        ) from exc
    except duckdb.Error as exc:
        if state["timed_out"]:
            raise ExecutionTimeout(
                f"Join exceeded the {settings.query_timeout_s:g}s time budget and was "
                "cancelled."
            ) from exc
        raise ExecutionError(f"Join query failed: {exc}") from exc
    finally:
        if timer is not None:
            timer.cancel()
        try:
            con.close()
        except Exception:  # pragma: no cover
            pass

    from .narrate import explain_join

    run = JoinRun(
        id=run_id,
        job_id=job_id,
        dataset_version=left_dv.id,
        dataset_hash=left_dv.content_hash,
        left_version=left_dv.id,
        right_version=right_dv.id,
        plan=plan,
        plan_hash=plan_hash(plan),
        mode=mode,
        columns=columns,
        rows=result_rows,
        row_count=len(result_rows),
        manifest=manifest,
        queries=queries,
        warnings=warnings,
        explanation=explain_join(manifest, columns),
        library_versions=_library_versions(),
        created_at=_now(),
    )
    return JoinOutcome(run=run)


# --------------------------------------------------------------------------
# SQL construction
# --------------------------------------------------------------------------


def _join_view(
    plan: JoinPlan,
    left_dv: DatasetVersion,
    right_dv: DatasetVersion,
    left_scope: _Scope,
    right_scope: _Scope,
) -> tuple[str, list[str]]:
    """The joined relation as a SELECT with side-prefixed output columns."""
    selects: list[str] = []
    columns: list[str] = []
    for column in left_dv.columns:
        alias = f"left_{column.name}"
        selects.append(f"l.{left_scope.source(column.id)} AS {_qq(alias)}")
        columns.append(alias)
    for column in right_dv.columns:
        alias = f"right_{column.name}"
        selects.append(f"r.{right_scope.source(column.id)} AS {_qq(alias)}")
        columns.append(alias)
    keyword = _JOIN_KW.get(plan.how, "INNER")
    core = (
        f"SELECT {', '.join(selects)} FROM \"left\" l {keyword} JOIN \"right\" r "
        f"ON l.{left_scope.source(plan.left_key)} = r.{right_scope.source(plan.right_key)}"
    )
    return core, columns


def _counts(
    con: duckdb.DuckDBPyConnection,
    state: dict[str, bool],
    core: str,
    lkey: str,
    rkey: str,
    queries: list[str],
) -> dict[str, int]:
    """One bounded query for the row counts, key cardinalities and join size."""
    sql = (
        "SELECT "
        '(SELECT COUNT(*) FROM "left") AS left_rows, '
        '(SELECT COUNT(*) FROM "right") AS right_rows, '
        f'(SELECT COUNT(DISTINCT l.{lkey}) FROM "left" l) AS left_key_distinct, '
        f'(SELECT COUNT(DISTINCT r.{rkey}) FROM "right" r) AS right_key_distinct, '
        f"(SELECT COUNT(*) FROM ({core}) t) AS joined_rows, "
        f'(SELECT COUNT(*) FROM "left" l WHERE l.{lkey} IS NULL) AS left_null_keys, '
        f'(SELECT COUNT(*) FROM "right" r WHERE r.{rkey} IS NULL) AS right_null_keys'
    )
    arrow = _fetch(con, state, sql, [], queries)
    columns, rows = _to_rows(arrow)
    if not rows:
        return {}
    record = dict(zip(columns, rows[0]))
    return {key: int(value or 0) for key, value in record.items()}


def _result_query(
    plan: JoinPlan,
    settings: Settings,
    core: str,
    joined_columns: list[str],
    left_dv: DatasetVersion,
    right_dv: DatasetVersion,
) -> tuple[str, str, list[Any], list[str]]:
    """Build the bounded preview or group-by query over the joined relation."""
    if plan.measure is None:
        limit = min(
            plan.preview_limit or settings.join_preview_rows, settings.join_preview_rows
        )
        sql = f"SELECT * FROM ({core}) t LIMIT ?"
        return "preview", sql, [limit], list(joined_columns)

    group_aliases: list[str] = []
    for ref in plan.group_by:
        side, column = _resolve_ref(ref, left_dv, right_dv)
        group_aliases.append(f"{side}_{column.name}")

    side, measure_column = _resolve_ref(plan.measure, left_dv, right_dv)
    measure_alias = f"{side}_{measure_column.name}"
    output_alias = f"{plan.aggregation}_{measure_column.name}"

    select_terms = [f"{_qq(alias)} AS {_qq(alias)}" for alias in group_aliases]
    select_terms.append(
        f"{_AGG_SQL.get(plan.aggregation, 'SUM')}({_qq(measure_alias)}) AS {_qq(output_alias)}"
    )
    columns = [*group_aliases, output_alias]

    sql = f"SELECT {', '.join(select_terms)} FROM ({core}) t"
    if group_aliases:
        ordinals = ", ".join(str(i + 1) for i in range(len(group_aliases)))
        sql += f" GROUP BY {ordinals}"
    # Rank by the aggregate so a bounded result keeps the largest groups.
    agg_position = len(group_aliases) + 1
    sql += f" ORDER BY {agg_position} DESC LIMIT ?"
    return "aggregate", sql, [settings.join_max_groups], columns


def _resolve_ref(ref: str, left_dv: DatasetVersion, right_dv: DatasetVersion):
    """Resolve a side-qualified reference to (side, column); validated upstream."""
    side, column_id = parse_ref(ref)
    dv = left_dv if side == "left" else right_dv if side == "right" else None
    if dv is None:
        raise PlanValidationError(f"Reference '{ref}' does not name a valid side.")
    column = dv.column(column_id)
    if column is None:
        raise PlanValidationError(f"Reference '{ref}' names an unknown column.")
    return side, column


# --------------------------------------------------------------------------
# bounded execution helpers
# --------------------------------------------------------------------------


def _load_table(con: duckdb.DuckDBPyConnection, name: str, parquet_path: str) -> None:
    """Load one parquet artifact into a table; external access is cut off after."""
    try:
        table = pq.read_table(parquet_path)
    except Exception as exc:  # pragma: no cover - corrupt artifact
        raise ExecutionError(f"Could not read dataset artifact: {exc}") from exc
    incoming = f"_{name}_incoming"
    con.register(incoming, table)
    con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM {incoming}')
    con.unregister(incoming)


def _fetch(
    con: duckdb.DuckDBPyConnection,
    state: dict[str, bool],
    sql: str,
    params: list[Any],
    queries: list[str],
):
    queries.append(sql)
    relation = con.sql(sql, params=params or None)
    return relation.to_arrow_table()


def _to_rows(arrow) -> tuple[list[str], list[list[Any]]]:
    columns = list(arrow.column_names)
    records = arrow.to_pylist()
    rows = [[_normalize(rec.get(name)) for name in columns] for rec in records]
    return columns, rows


def _cardinality(
    left_rows: int, right_rows: int, left_key_distinct: int, right_key_distinct: int
) -> str:
    left_unique = left_key_distinct == left_rows
    right_unique = right_key_distinct == right_rows
    if not left_unique and not right_unique:
        return "many-to-many"
    if not right_unique:
        return "one-to-many"
    if not left_unique:
        return "many-to-one"
    return "one-to-one"


def _assumptions() -> list[str]:
    return [
        "Rows are matched by exact key equality; unmatched rows are dropped for an "
        "inner join and preserved from the left side for a left join.",
        "Only two dataset versions and a single key pair are supported by a join.",
        "A join relates two recorded dataset versions under the stated assumptions; "
        "it is not a causal claim.",
    ]


def _library_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    try:
        import duckdb as _duckdb

        versions["duckdb"] = _duckdb.__version__
    except Exception:  # pragma: no cover - defensive
        pass
    return versions
