"""Bounded execution: caps hold and external access is cut off."""

from __future__ import annotations

import dataclasses

import pytest

from prism.compiler import CompiledQuery, compile_plan
from prism.errors import PrismError
from prism.executor import execute_compiled
from prism.schemas import Aggregation, AnalysisPlan


def _agg_plan(dv, column) -> AnalysisPlan:
    return AnalysisPlan(
        dataset_version=dv.id,
        operation="aggregate",
        group_by=[column(dv, "region").id],
        aggregations=[Aggregation(column=column(dv, "revenue").id, func="sum")],
        limit=100,
    )


def test_execute_returns_grouped_rows(version, settings, column):
    compiled = compile_plan(_agg_plan(version, column), version, settings)
    result = execute_compiled(version.parquet_path, compiled, settings)
    assert result.columns[0] == "region"
    assert result.row_count == 4
    assert result.truncated is False


def test_output_row_cap_is_enforced(version, settings, column):
    tight = dataclasses.replace(settings, max_output_rows=1)
    compiled = compile_plan(_agg_plan(version, column), version, tight)
    result = execute_compiled(version.parquet_path, compiled, tight)
    assert result.truncated is True
    assert result.row_count == 1


def test_floats_are_rounded(version, settings, column):
    compiled = compile_plan(_agg_plan(version, column), version, settings)
    result = execute_compiled(version.parquet_path, compiled, settings)
    for row in result.rows:
        for value in row:
            if isinstance(value, float):
                assert value == round(value, 6)


def test_external_file_access_is_disabled(version, settings):
    compiled = CompiledQuery(
        sql="SELECT * FROM read_csv_auto('C:/Windows/win.ini')",
        params=[],
        output_columns=[],
        operation="aggregate",
    )
    # The dataset loads into memory first; afterwards the engine cannot touch
    # the filesystem even if the compiled SQL asked it to.
    with pytest.raises(PrismError):
        execute_compiled(version.parquet_path, compiled, settings)
