"""Dataset ingest: upload -> quarantine -> typed profile -> immutable Parquet.

The raw upload is kept in a quarantine directory and never mutated. The
executable artifact is a content-addressed Parquet file; the dataset version id
and the content hash both travel with every downstream result so evidence can
always be traced back to the exact bytes it was computed from.
"""

from __future__ import annotations

import hashlib
import math
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, get_args

import polars as pl

from .config import Settings
from .errors import IngestError, ResourceLimitError
from .profile import profile_frame
from .schemas import CsvSeparator, DatasetVersion

SUPPORTED_SUFFIXES = {".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".parquet", ".json"}


def validate_dataset_id(dataset_id: str) -> None:
    if (dataset_id in {".", ".."} or len(dataset_id) > 150
            or any(c in '/\\:*?"<>|' or ord(c) < 32 for c in dataset_id)):
        raise IngestError("Dataset identifiers must fit in a single portable filename.")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_tabular(path: Path, *, separator: CsvSeparator = ",") -> pl.DataFrame:
    """Read a supported tabular file into a Polars frame."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".csv":
            return pl.read_csv(
                path, separator=separator, infer_schema_length=10_000, try_parse_dates=True
            )
        if suffix in {".tsv", ".txt"}:
            return pl.read_csv(
                path, separator="\t", infer_schema_length=10_000, try_parse_dates=True
            )
        if suffix in {".xlsx", ".xlsm"}:
            return _read_excel_tabular(path)
        if suffix == ".parquet":
            return pl.read_parquet(path)
        if suffix == ".json":
            return pl.read_json(path)
    except IngestError:
        raise
    except Exception as exc:  # surface the parser failure as a client error
        raise IngestError(f"Could not parse '{path.name}': {exc}") from exc
    raise IngestError(
        f"Unsupported file type '{suffix}'. Supported: {', '.join(sorted(SUPPORTED_SUFFIXES))}"
    )


def _is_blank_cell(value: Any) -> bool:
    if value is None:
        return True
    return isinstance(value, str) and not value.strip()


def _trim_row(row: tuple[Any, ...]) -> list[Any]:
    cells = [
        value.strip() if isinstance(value, str) else value
        for value in row
    ]
    cells = [None if _is_blank_cell(value) else value for value in cells]
    while cells and cells[-1] is None:
        cells.pop()
    return cells


def _detect_header_index(rows: list[list[Any]]) -> int:
    """Locate the table header row, skipping narrow title banners if present."""
    preview = rows[:25]
    max_width = max((len(r) for r in preview), default=0)
    if max_width <= 1:
        return 0

    first_non_empty = sum(1 for v in preview[0] if v is not None)
    if first_non_empty >= max_width:
        return 0

    best_idx = 0
    best_score = (-1, -1)
    for idx, row in enumerate(preview):
        non_empty = sum(1 for v in row if v is not None)
        text_cells = sum(1 for v in row if isinstance(v, str))
        if non_empty >= 2 and non_empty >= max_width - 1 and text_cells >= 2:
            return idx
        score = (non_empty, text_cells)
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def _excel_column_series(name: str, values: list[Any]) -> pl.Series:
    """Build a Polars Series tolerating mixed cell types inside an Excel column."""
    non_null = [v for v in values if v is not None]
    if not non_null:
        return pl.Series(name, values, dtype=pl.String, strict=False)
    if all(isinstance(v, bool) for v in non_null):
        return pl.Series(name, values, dtype=pl.Boolean, strict=False)
    if all(isinstance(v, int) and not isinstance(v, bool) for v in non_null):
        return pl.Series(name, values, dtype=pl.Int64, strict=False)
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null):
        cleaned = [
            float(v) if (v is not None and math.isfinite(float(v))) else None
            for v in values
        ]
        return pl.Series(name, cleaned, dtype=pl.Float64, strict=False)
    if all(isinstance(v, datetime) for v in non_null):
        return pl.Series(name, values, dtype=pl.Datetime, strict=False)
    if all(isinstance(v, date) and not isinstance(v, datetime) for v in non_null):
        return pl.Series(name, values, dtype=pl.Date, strict=False)

    # Mixed types (for example numeric values alongside string markers like 'A')
    # must serialize cleanly as UTF-8 strings rather than raising pyarrow TypeError.
    as_text: list[str | None] = []
    for v in values:
        if v is None:
            as_text.append(None)
        elif isinstance(v, float) and math.isfinite(v) and v.is_integer():
            as_text.append(str(int(v)))
        else:
            as_text.append(str(v))
    return pl.Series(name, as_text, dtype=pl.String, strict=False)


def _read_excel_tabular(path: Path) -> pl.DataFrame:
    """Read an Excel sheet directly via openpyxl, handling banners and mixed types."""
    try:
        import openpyxl
    except ImportError:
        return pl.read_excel(path)

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        raw_rows: list[list[Any]] = []
        candidates = [wb.active, *[ws for ws in wb.worksheets if ws is not wb.active]]
        for ws in candidates:
            if ws is None:
                continue
            sheet_rows: list[list[Any]] = []
            for row in ws.iter_rows(values_only=True):
                trimmed = _trim_row(row)
                if trimmed:
                    sheet_rows.append(trimmed)
            if sheet_rows:
                raw_rows = sheet_rows
                break
    finally:
        wb.close()

    if not raw_rows:
        return pl.DataFrame()

    header_idx = _detect_header_index(raw_rows)
    header_raw = raw_rows[header_idx]
    data_rows = raw_rows[header_idx + 1 :]
    if not data_rows:
        data_rows = []

    width = max(len(header_raw), *(len(r) for r in data_rows)) if data_rows else len(header_raw)
    active_cols = [
        c
        for c in range(width)
        if (c < len(header_raw) and header_raw[c] is not None)
        or any(c < len(r) and r[c] is not None for r in data_rows)
    ]
    if not active_cols:
        return pl.DataFrame()

    seen: dict[str, int] = {}
    headers: list[str] = []
    for pos, col_idx in enumerate(active_cols):
        raw_name = header_raw[col_idx] if col_idx < len(header_raw) else None
        base = str(raw_name).strip() if raw_name is not None else f"column_{pos + 1}"
        if not base:
            base = f"column_{pos + 1}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        headers.append(base if count == 1 else f"{base}_{count}")

    series_list = [
        _excel_column_series(
            name,
            [r[col_idx] if col_idx < len(r) else None for r in data_rows],
        )
        for name, col_idx in zip(headers, active_cols)
    ]
    return pl.DataFrame(series_list)


def _enforce_limits(df: pl.DataFrame, settings: Settings) -> None:
    if df.height > settings.max_rows:
        raise ResourceLimitError(
            f"Dataset has {df.height:,} rows which exceeds the {settings.max_rows:,} row limit."
        )
    if df.height == 0:
        raise IngestError("Dataset contains no rows.")
    if df.width > settings.max_columns:
        raise ResourceLimitError(
            f"Dataset has {df.width:,} columns which exceeds the {settings.max_columns:,} column limit."
        )
    if df.width == 0:
        raise IngestError("Dataset contains no columns.")


def _sanitize_frame(df: pl.DataFrame) -> pl.DataFrame:
    """Coerce column names to strings and strip a leading index column."""
    if df.width and str(df.columns[0]).strip().lower() in {"", "unnamed: 0", "index"}:
        df = df.drop(df.columns[0])
    rename = {c: str(c) for c in df.columns if not isinstance(c, str)}
    if rename:
        df = df.rename(rename)
    return df


def ingest_bytes(
    filename: str,
    data: bytes,
    dataset_id: str,
    version: int,
    settings: Settings,
    *,
    owner: str = "local",
    separator: CsvSeparator = ",",
) -> DatasetVersion:
    """Turn raw upload bytes into a persisted, profiled, immutable version."""
    validate_dataset_id(dataset_id)
    settings.ensure_dirs()
    if len(data) > settings.max_upload_bytes:
        raise ResourceLimitError(
            f"Upload is {len(data) / 1024 / 1024:.1f} MB which exceeds the "
            f"{settings.max_upload_bytes / 1024 / 1024:.0f} MB limit."
        )

    content_hash = sha256_bytes(data)
    name = Path(filename).name or "upload.csv"
    suffix = Path(name).suffix.lower()
    csv_separator = separator if suffix == ".csv" else None
    if suffix == ".csv" and csv_separator not in get_args(CsvSeparator):
        raise IngestError("CSV separator must be comma, semicolon, tab or pipe.")

    # 1. quarantine: keep the original bytes, unmodified, for audit.
    quarantine = settings.uploads_dir / f"{dataset_id}_v{version}_{content_hash[:12]}{suffix}"
    quarantine.write_bytes(data)

    # 2. parse + validate against resource budgets.
    df = _sanitize_frame(read_tabular(quarantine, separator=separator))
    _enforce_limits(df, settings)

    # 3. profile.
    columns, warnings = profile_frame(df)

    try:
        duplicates = int(df.is_duplicated().sum())
    except Exception:  # pragma: no cover
        duplicates = 0
    if duplicates:
        warnings.append(
            f"{duplicates:,} duplicate row(s) detected; results may double-count them."
        )

    # 4. persist the immutable, content-addressed executable artifact.
    target = settings.datasets_dir / f"{dataset_id}_v{version}_{content_hash[:12]}.parquet"
    df.write_parquet(target)

    return DatasetVersion(
        id=f"{dataset_id}:v{version}",
        dataset_id=dataset_id,
        version=version,
        content_hash=content_hash,
        parquet_path=str(target.resolve()),
        rows=df.height,
        size_bytes=target.stat().st_size,
        columns=columns,
        created_at=datetime.now(timezone.utc),
        warnings=warnings,
        owner=owner,
        csv_separator=csv_separator,
    )
