"""Bounded query execution.

Every execution happens against a fresh in-memory DuckDB database that only
ever contains a copy of one immutable dataset version. File access is disabled
before the user query runs, so a query cannot read the local filesystem or
reach the network even if the compiler were somehow bypassed. Memory, thread
count, wall-clock time and output rows are all capped.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import duckdb
import pyarrow.parquet as pq

from .compiler import CompiledQuery, TABLE
from .config import Settings
from .errors import ExecutionError, ExecutionTimeout, ResourceLimitError


@dataclass
class ExecutionResult:
    columns: list[str]
    rows: list[list[Any]]
    dtypes: dict[str, str]
    row_count: int
    truncated: bool


def _jsonable(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, float):
        # JSON has no NaN/Infinity; surface them as "no value" rather than
        # emitting a token that would silently break consumers.
        if math.isnan(value) or math.isinf(value):
            return None
        # DuckDB float arithmetic leaves noise like 529404.4600000007.
        return round(value, 6)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, (str, bool)):
        return value
    return str(value)


def _normalize(value: Any) -> Any:
    """Recursively convert Arrow scalars into JSON-safe Python values."""
    if isinstance(value, list):
        return [_normalize(v) for v in value]
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in value.items()}
    return _jsonable(value)


def execute_compiled(
    parquet_path: str,
    compiled: CompiledQuery,
    settings: Settings,
    *,
    timeout_s: float | None = None,
    memory_limit: str | None = None,
) -> ExecutionResult:
    """Run a compiled query under hard resource caps."""
    timeout = timeout_s if timeout_s is not None else settings.query_timeout_s
    budget = memory_limit or settings.query_memory_limit

    try:
        table = pq.read_table(parquet_path)
    except Exception as exc:  # pragma: no cover - corrupt artifact
        raise ExecutionError(f"Could not read dataset artifact: {exc}") from exc

    con = duckdb.connect(database=":memory:")
    state = {"timed_out": False}

    def _interrupt() -> None:
        state["timed_out"] = True
        try:
            con.interrupt()
        except Exception:  # pragma: no cover - interrupt is best-effort
            pass

    try:
        # Load the dataset into memory first, then cut off all external access.
        con.register("_incoming", table)
        con.execute(f"CREATE TABLE {TABLE} AS SELECT * FROM _incoming")
        con.unregister("_incoming")
        con.execute("SET enable_external_access=false")
        con.execute(f"SET memory_limit='{budget}'")
        con.execute(f"SET threads={max(1, settings.query_threads)}")

        # Wrap so the row cap applies regardless of what the plan requested.
        wrapped = f"SELECT * FROM ({compiled.sql}) AS _result LIMIT ?"
        params = [*compiled.params, settings.max_output_rows + 1]

        timer = threading.Timer(timeout, _interrupt)
        timer.daemon = True
        timer.start()
        try:
            relation = con.sql(wrapped, params=params)
            arrow = relation.to_arrow_table()
        finally:
            timer.cancel()
    except duckdb.OutOfMemoryException as exc:
        raise ResourceLimitError(
            f"Query exceeded the {budget} memory budget; narrow the query or filter more."
        ) from exc
    except duckdb.Error as exc:
        if state["timed_out"]:
            raise ExecutionTimeout(
                f"Query exceeded the {timeout:g}s time budget and was cancelled."
            ) from exc
        raise ExecutionError(f"Query failed: {exc}") from exc
    finally:
        try:
            con.close()
        except Exception:  # pragma: no cover
            pass

    columns = list(arrow.column_names)
    dtypes = {name: str(arrow.schema.field(name).type) for name in columns}
    records = arrow.to_pylist()

    truncated = len(records) > settings.max_output_rows
    if truncated:
        records = records[: settings.max_output_rows]

    rows = [[_normalize(rec.get(name)) for name in columns] for rec in records]

    return ExecutionResult(
        columns=columns,
        rows=rows,
        dtypes=dtypes,
        row_count=len(rows),
        truncated=truncated,
    )
