"""Schema and data profiling: raw frame -> semantic column registry.

The profiler is deliberately conservative. It never silently rewrites data
(for example it will not turn a currency-formatted string into a number); it
reports what it sees as a warning so the user can make an explicit type
correction. Guessing here would break the "every number is executed" rule.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

import polars as pl

from .schemas import ColumnRole, ColumnType, SemanticColumn

_CURRENCY_RE = re.compile(r"^[\s]*[-+(]?\s*[$€£¥₹]\s*[\d,]+(\.\d+)?\s*[)]?$")
_DATE_LIKE_RE = re.compile(r"^\d{4}[-/]\d{2}[-/]\d{2}([ T]|$)")
_FORMULA_RE = re.compile(r"^\s*[=@+\-]")
_PLAIN_NUM_RE = re.compile(r"^\s*[-+]?[\d,]+(\.\d+)?\s*$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SSN_RE = re.compile(r"^\d{3}-\d{2}-\d{4}$")
_PHONE_RE = re.compile(r"^(?:\+?\d{1,3}[-.\s])?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}$")
_ID_SUFFIXES = ("_id", "_key", "_code", "_no", "_num", "id", "key", "uuid", "guid")
_PII_COLUMN_HINTS: dict[str, tuple[str, ...]] = {
    "email": ("email", "e_mail", "email_address"),
    "phone": ("phone", "phone_number", "mobile", "telephone", "cell"),
    "ssn": ("ssn", "social_security", "tax_id", "national_id"),
    "credit_card": ("credit_card", "card_number", "cc_num"),
    "ip_address": ("ip_address", "client_ip"),
    "address": ("street_address", "home_address", "mailing_address"),
}


def _detect_pii(name: str, column_id: str, text_samples: list[str]) -> str | None:
    lowered = column_id.lower()
    raw_lower = name.strip().lower()
    for pii_kind, tokens in _PII_COLUMN_HINTS.items():
        if any(tok == lowered or tok == raw_lower or lowered.endswith(f"_{tok}") for tok in tokens):
            return pii_kind
    if text_samples:
        n = len(text_samples)
        if sum(1 for s in text_samples if _EMAIL_RE.match(s)) >= max(1, int(n * 0.6)):
            return "email"
        if sum(1 for s in text_samples if _SSN_RE.match(s)) >= max(1, int(n * 0.6)):
            return "ssn"
        if sum(1 for s in text_samples if _PHONE_RE.match(s)) >= max(1, int(n * 0.6)):
            return "phone"
    return None


def _mask_pii_value(value: Any, pii_type: str) -> str:
    s = str(value)
    if pii_type == "email" and "@" in s:
        local, domain = s.split("@", 1)
        prefix = local[0] if local else "*"
        return f"{prefix}***@{domain}"
    if pii_type == "ssn" and len(s) >= 4:
        return f"***-**-{s[-4:]}"
    if pii_type == "phone" and len(s) >= 4:
        return f"***-***-{s[-4:]}"
    return "[REDACTED PII]"

_INT_DTYPES = {
    pl.Int8, pl.Int16, pl.Int32, pl.Int64,
    pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64,
}
_FLOAT_DTYPES = {pl.Float32, pl.Float64}


def slugify(name: str) -> str:
    """Turn a source column name into a safe, stable column id."""
    s = re.sub(r"[^0-9a-zA-Z]+", "_", str(name).strip()).strip("_").lower()
    if not s:
        s = "col"
    if s[0].isdigit():
        s = f"c_{s}"
    return s


def unique_column_ids(names: list[str]) -> dict[str, str]:
    """Map source name -> unique column id (handles duplicate/blank names)."""
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for name in names:
        base = slugify(name)
        candidate = base
        n = 2
        while candidate in used:
            candidate = f"{base}_{n}"
            n += 1
        used.add(candidate)
        mapping[name] = candidate
    return mapping


def _map_dtype(dtype: pl.DataType) -> ColumnType:
    if dtype in _INT_DTYPES:
        return ColumnType.INTEGER
    if dtype in _FLOAT_DTYPES or isinstance(dtype, pl.Decimal):
        return ColumnType.FLOAT
    if dtype == pl.Boolean:
        return ColumnType.BOOLEAN
    if dtype == pl.Date:
        return ColumnType.DATE
    if isinstance(dtype, pl.Datetime):
        return ColumnType.DATETIME
    return ColumnType.STRING


def _looks_like_id(name: str) -> bool:
    lowered = name.strip().lower()
    if lowered in {"id", "pk", "idx"}:
        return True
    return any(lowered.endswith(sfx) for sfx in _ID_SUFFIXES)


def _as_py(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float):
        return round(value, 6)
    return value


_CURRENCY_HINTS = (
    "revenue", "sales", "amount", "price", "cost", "profit", "income", "spend",
    "margin", "value", "total", "payment", "balance",
)
_RATIO_HINTS = ("pct", "percent", "rate", "ratio", "share", "score")
_COUNT_HINTS = ("units", "qty", "quantity", "count", "num", "number", "orders", "visits")


def infer_unit(name: str) -> str:
    """Best-effort unit label for a measure, or 'value' when unspecified.

    Units are reported, never invented: an unrecognised measure is labelled
    'value' rather than guessed.
    """
    lowered = name.lower()
    if any(h in lowered for h in _RATIO_HINTS):
        return "ratio"
    if any(h in lowered for h in _COUNT_HINTS):
        return "count"
    if any(h in lowered for h in _CURRENCY_HINTS):
        return "currency (unspecified)"
    return "value"


def _classify_role(
    column_id: str,
    name: str,
    dtype: ColumnType,
    distinct_count: int,
    rows: int,
) -> ColumnRole:
    if dtype in (ColumnType.DATE, ColumnType.DATETIME):
        return ColumnRole.TEMPORAL
    unique_ratio = (distinct_count / rows) if rows else 0.0
    if _looks_like_id(name):
        return ColumnRole.IDENTIFIER
    if dtype == ColumnType.FLOAT:
        return ColumnRole.MEASURE
    if dtype == ColumnType.INTEGER:
        # An integer column unique per row on a larger table behaves like a surrogate key.
        if distinct_count == rows and rows >= 20:
            return ColumnRole.IDENTIFIER
        return ColumnRole.MEASURE
    # string / boolean
    if distinct_count == rows and rows >= 20:
        return ColumnRole.IDENTIFIER
    if unique_ratio > 0.9 and distinct_count > 50:
        return ColumnRole.IDENTIFIER
    return ColumnRole.DIMENSION


def profile_frame(df: pl.DataFrame) -> tuple[list[SemanticColumn], list[str]]:
    """Return (semantic columns, dataset-level warnings)."""
    warnings: list[str] = []
    rows = df.height
    ids = unique_column_ids(list(df.columns))
    columns: list[SemanticColumn] = []

    for name in df.columns:
        series = df[name]
        column_id = ids[name]
        dtype = _map_dtype(series.dtype)
        null_count = int(series.null_count())
        try:
            distinct_count = int(series.n_unique())
        except Exception:  # pragma: no cover - defensive for exotic dtypes
            distinct_count = min(rows, 1000)

        role = _classify_role(column_id, name, dtype, distinct_count, rows)

        notes: list[str] = []
        if rows and null_count == rows:
            notes.append("column is entirely null")
            warnings.append(f"Column '{name}' is entirely null and cannot be used.")
        elif rows and null_count / rows > 0.5:
            notes.append(f"{null_count / rows:.0%} of values are null")
            warnings.append(
                f"Column '{name}' is more than half null; aggregations over it are unreliable."
            )

        if role is ColumnRole.IDENTIFIER and rows and distinct_count == rows:
            notes.append("unique per row; treated as identifier, not a dimension")

        text_samples: list[str] = []
        if dtype is ColumnType.STRING and null_count < rows:
            samples = [s for s in series.drop_nulls().unique().head(20).to_list()]
            text_samples = [str(s) for s in samples if isinstance(s, str)]
            if text_samples:
                date_like = sum(1 for s in text_samples if _DATE_LIKE_RE.match(s))
                if date_like >= max(1, int(len(text_samples) * 0.8)):
                    notes.append("values look like dates stored as text")
                    warnings.append(
                        f"Column '{name}' looks like a date stored as text. "
                        "Declare it as a date to enable period comparisons."
                    )
                currency_like = sum(1 for s in text_samples if _CURRENCY_RE.match(s))
                if currency_like >= max(1, int(len(text_samples) * 0.8)):
                    notes.append("values look like formatted currency")
                    warnings.append(
                        f"Column '{name}' holds formatted currency text, not a number. "
                        "It will not be summed until the type is corrected."
                    )
                formula_like = sum(
                    1
                    for s in text_samples
                    if _FORMULA_RE.match(s) and not _PLAIN_NUM_RE.match(s) and not _CURRENCY_RE.match(s)
                )
                if formula_like > 0:
                    notes.append("contains spreadsheet formula-like prefix")
                    warnings.append(
                        f"Column '{name}' contains spreadsheet formula-like values; "
                        "values remain inert literal text and are never evaluated."
                    )

        if _FORMULA_RE.match(name) and not _PLAIN_NUM_RE.match(name):
            notes.append("header starts with formula character")
            warnings.append(
                f"Header '{name}' begins with a formula prefix; treated strictly as a literal identifier."
            )

        if dtype is ColumnType.STRING and distinct_count > 1000:
            notes.append(f"high cardinality ({distinct_count} distinct values)")

        min_value = max_value = None
        if role is not ColumnRole.TEMPORAL and dtype in (
            ColumnType.INTEGER,
            ColumnType.FLOAT,
            ColumnType.DATE,
            ColumnType.DATETIME,
        ):
            try:
                min_value = _as_py(series.min())
                max_value = _as_py(series.max())
            except Exception:  # pragma: no cover
                min_value = max_value = None
        elif role is ColumnRole.TEMPORAL:
            try:
                min_value = _as_py(series.min())
                max_value = _as_py(series.max())
            except Exception:  # pragma: no cover
                pass

        pii_type = _detect_pii(name, column_id, text_samples)
        if pii_type:
            notes.append(f"PII redacted ({pii_type}) from metadata & external contexts")
            warnings.append(
                f"Column '{name}' appears to contain {pii_type} PII; sample previews are masked."
            )

        sample_limit = 12 if (role is ColumnRole.DIMENSION and distinct_count <= 25) else 3
        if role is ColumnRole.IDENTIFIER and not pii_type:
            sample_values = []
        elif pii_type:
            raw_samples = [_as_py(v) for v in series.drop_nulls().unique().head(3).to_list()]
            sample_values = [_mask_pii_value(v, pii_type) for v in raw_samples]
        else:
            sample_values = [
                _as_py(v) for v in series.drop_nulls().unique().head(sample_limit).to_list()
            ]

        columns.append(
            SemanticColumn(
                id=column_id,
                name=name,
                dtype=dtype,
                role=role,
                nullable=null_count > 0,
                null_count=null_count,
                distinct_count=distinct_count,
                min_value=min_value,
                max_value=max_value,
                sample_values=sample_values,
                notes=notes,
                pii_type=pii_type,
            )
        )

    if not any(c.role is ColumnRole.MEASURE for c in columns):
        warnings.append(
            "No numeric measure column was detected; aggregations will be limited to counts."
        )
    if not any(c.role is ColumnRole.TEMPORAL for c in columns):
        warnings.append(
            "No date/datetime column was detected; period comparisons are unavailable."
        )
    return columns, warnings
