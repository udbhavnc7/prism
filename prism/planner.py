"""Natural language -> typed plan.

This is the component a language model would normally supply. The rule-based
planner below covers a bounded set of question shapes exactly, and - far more
importantly - it refuses to guess. When a question is ambiguous it returns a
clarification question; when it is outside the supported set it abstains with a
reason. A model-backed planner can implement the same `Planner` protocol, and
its output is subject to exactly the same independent validation.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime
from typing import Protocol

from .schemas import (
    Aggregation,
    AnalysisPlan,
    ColumnRole,
    DatasetVersion,
    Filter,
    PeriodComparison,
    PeriodSpec,
    PlannerOutcome,
    PlannerResult,
    Sort,
    aggregation_alias,
    period_column,
    DELTA_SUFFIX,
)

DEFAULT_LIMIT = 50

_MONTHS = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

COMPARISON_WORDS = {
    "compare", "compared", "comparison", "versus", "vs", "change", "changed",
    "decline", "declined", "declines", "drop", "dropped", "decrease", "decreased",
    "increase", "increased", "growth", "grew", "contributed", "contribution",
    "contributing", "difference", "delta", "fell", "fall", "rose", "rise",
}
DECLINE_WORDS = {"decline", "declined", "declines", "drop", "dropped", "decrease", "decreased", "fell", "fall", "loss", "lost", "down"}
GROWTH_WORDS = {"increase", "increased", "growth", "grew", "rose", "rise", "gain", "gained", "up"}
COUNT_WORDS = {"how", "many", "count", "number", "orders", "volume"}
DISTRIBUTION_WORDS = {"distribution", "spread", "histogram", "dispersion", "outliers"}
DESCRIBE_WORDS = {"describe", "summary", "summarise", "summarize", "statistics", "stats", "profile"}
RANKING_WORDS = {"top", "which", "most", "highest", "largest", "best", "biggest", "lowest", "least", "smallest"}
TIME_SERIES_PHRASES = ("over time", "trend", "by month", "monthly", "by week", "weekly", "by day", "daily", "by year", "yearly")

_SYNONYMS = {
    "sales": ("revenue", "sales", "amount", "turnover", "sales_amount"),
    "revenue": ("revenue", "sales", "turnover"),
    "profit": ("profit", "margin", "earnings"),
    "cost": ("cost", "expense", "spend"),
    "price": ("price", "unit_price", "rate"),
    "units": ("units", "quantity", "qty", "volume"),
    "customers": ("customer", "client", "account"),
    "region": ("region", "area", "territory", "geo"),
    "country": ("country", "nation"),
    "category": ("category", "product_category", "segment", "type"),
    "product": ("product", "item", "sku"),
    "channel": ("channel", "source", "medium"),
}


_AGG_PATTERNS: list[tuple[tuple[str, ...], str]] = [
    (("average", "avg", "mean"), "mean"),
    (("median",), "median"),
    (("stddev", "standard deviation", "std dev"), "stddev"),
    (("minimum", "min"), "min"),
    (("maximum", "max"), "max"),
    (("unique", "distinct"), "count_distinct"),
]
_RELATIONSHIP_WORDS = {"relationship", "correlation", "correlate", "scatter", "versus", "vs"}
_QUARTER_RE = re.compile(r"\bq([1-4])(?:\s*(20\d{2}))?\b")
_TOP_BOTTOM_RE = re.compile(r"\b(top|bottom|first|last)\s+(\d+)\b")


def _extract_agg_func(text: str, tokens: set[str]) -> str:
    for phrases, func in _AGG_PATTERNS:
        for p in phrases:
            if " " in p and p in text:
                return func
            if p in tokens:
                return func
    return "sum"


def _extract_limit(text: str) -> tuple[int, str] | None:
    m = _TOP_BOTTOM_RE.search(text)
    if not m:
        return None
    kind = m.group(1)
    n = max(1, min(int(m.group(2)), 1000))
    direction = "asc" if kind in {"bottom", "last"} else "desc"
    return n, direction


def _extract_time_grain(text: str) -> str:
    if any(p in text for p in ("by day", "daily")):
        return "day"
    if any(p in text for p in ("by week", "weekly")):
        return "week"
    if any(p in text for p in ("by quarter", "quarterly")):
        return "quarter"
    if any(p in text for p in ("by year", "yearly", "annual")):
        return "year"
    return "month"


def _extract_filters(text: str, dimensions: list) -> list[Filter]:
    """Match explicit dimension sample values cited with filter prepositions or '='."""
    filters: list[Filter] = []
    seen_cols: set[str] = set()
    for col in dimensions:
        if col.id in seen_cols or not col.sample_values:
            continue
        for raw_val in col.sample_values:
            if raw_val is None or isinstance(raw_val, bool):
                continue
            val_str = str(raw_val).strip()
            if len(val_str) < 2:
                continue
            escaped = re.escape(val_str.lower())
            # Match "... for North", "... in Electronics", "... = Online", "... only Apparel"
            if re.search(rf"(?:\b(?:for|in|from|where|is|only)\b|=)\s*{escaped}\b", text):
                filters.append(Filter(column=col.id, op="=", value=raw_val))
                seen_cols.add(col.id)
                break
    return filters


def _normalize(question: str) -> str:
    text = question.lower().replace("-", " ").replace("_", " ")
    text = re.sub(r"[\u2013\u2014]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _tokens(text: str) -> set[str]:
    words = set(re.findall(r"[a-z0-9]+", text))
    return words | {w[:-1] for w in words if len(w) > 4 and w.endswith("s")}


def _column_terms(name: str) -> list[str]:
    slug = name.lower()
    terms = [slug] + [t for t in re.split(r"[^a-z0-9]+", slug) if t]
    return list(dict.fromkeys(terms))


def _match_columns(
    question: str, tokens: set[str], candidates: list, threshold: int = 1
) -> list[tuple[int, object]]:
    """Score columns whose names or synonyms appear in the question."""
    scored: list[tuple[int, object]] = []
    for column in candidates:
        score = 0
        for term in _column_terms(column.name):
            if len(term) >= 3 and term in tokens:
                score += 2
            elif len(term) >= 4 and term in question:
                score += 1
        for synonym_key, variants in _SYNONYMS.items():
            if synonym_key in tokens or synonym_key in question:
                if any(v in column.name.lower() for v in variants):
                    score += 3
        if score >= threshold:
            scored.append((score, column))
    scored.sort(key=lambda item: (-item[0], item[1].name))
    return scored


def _max_year(dv: DatasetVersion, temporal_id: str) -> int | None:
    column = dv.column(temporal_id)
    if column is None or not column.max_value:
        return None
    try:
        return datetime.fromisoformat(str(column.max_value)).year
    except ValueError:
        match = re.match(r"^(\d{4})", str(column.max_value))
        return int(match.group(1)) if match else None


def _month_window(month: int, year: int) -> tuple[str, str]:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1).isoformat(), date(year, month, last_day).isoformat()


def _extract_months(question: str) -> list[int]:
    found: list[tuple[int, int]] = []
    for name, number in _MONTHS.items():
        for match in re.finditer(rf"\b{name}\b", question):
            found.append((match.start(), number))
    seen: list[int] = []
    for _, number in sorted(found):
        if number not in seen:
            seen.append(number)
    return seen


def _extract_iso_ranges(question: str) -> list[tuple[str | None, str | None]]:
    return [
        (m.group(1), m.group(2))
        for m in re.finditer(r"(\d{4}-\d{2}-\d{2})(?:\s*(?:to|through|until|and)\s*(\d{4}-\d{2}-\d{2}))?", question)
    ]


class Planner(Protocol):
    def plan(self, question: str, dv: DatasetVersion) -> PlannerResult: ...


class RuleBasedPlanner:
    """Deterministic planner for a bounded set of analytical questions."""

    def plan(self, question: str, dv: DatasetVersion) -> PlannerResult:
        text = _normalize(question)
        tokens = _tokens(text)

        temporal_columns = [c for c in dv.columns if c.role is ColumnRole.TEMPORAL]
        measure_columns = [c for c in dv.columns if c.role is ColumnRole.MEASURE]
        dimension_columns = [c for c in dv.columns if c.role is ColumnRole.DIMENSION]

        if not measure_columns and not dimension_columns:
            return PlannerResult(
                outcome=PlannerOutcome.ABSTAIN,
                reason=(
                    "The dataset has no usable measure or dimension columns, so no "
                    "analytical plan can be built."
                ),
            )

        inline_filters = _extract_filters(text, dimension_columns)
        filtered_col_ids = {f.column for f in inline_filters}
        agg_func = _extract_agg_func(text, tokens)
        limit_info = _extract_limit(text)
        plan_limit = limit_info[0] if limit_info else DEFAULT_LIMIT
        sort_dir = limit_info[1] if limit_info else ("asc" if tokens & {"lowest", "least", "smallest"} else "desc")

        # --- explicit distribution / describe intents --------------------
        if tokens & DISTRIBUTION_WORDS:
            scored = _match_columns(text, tokens, measure_columns)
            if len(scored) == 1 or (len(scored) >= 2 and scored[0][0] >= scored[1][0] + 2):
                column = scored[0][1]
                return self._result(
                    dv,
                    AnalysisPlan(
                        dataset_version=dv.id,
                        operation="distribution",
                        filters=inline_filters,
                        target_columns=[column.id],
                        description=f"Distribution of {column.name}",
                    ),
                    [column.id],
                )
            if not scored and len(measure_columns) == 1:
                column = measure_columns[0]
                return self._result(
                    dv,
                    AnalysisPlan(
                        dataset_version=dv.id,
                        operation="distribution",
                        filters=inline_filters,
                        target_columns=[column.id],
                        description=f"Distribution of {column.name}",
                    ),
                    [column.id],
                )
            return self._clarify_metric(dv, measure_columns, "a distribution")

        if tokens & DESCRIBE_WORDS:
            targets = [c.id for c in measure_columns]
            if not targets:
                return PlannerResult(
                    outcome=PlannerOutcome.ABSTAIN,
                    reason="No numeric columns are available to summarise.",
                )
            return self._result(
                dv,
                AnalysisPlan(
                    dataset_version=dv.id,
                    operation="describe",
                    filters=inline_filters,
                    target_columns=targets,
                    description="Summary statistics",
                ),
                targets,
            )

        # --- period comparison ------------------------------------------
        periods = self._detect_periods(text, dv, temporal_columns)
        comparison_intent = bool(tokens & COMPARISON_WORDS) or len(periods) >= 2

        mentions_time = (
            bool(_extract_months(text))
            or bool([m for m in _extract_iso_ranges(text) if m[0]])
            or bool(_QUARTER_RE.search(text))
        )
        if mentions_time and not periods:
            # A period was named but it cannot be resolved against this dataset.
            # Guessing a window here would silently answer a different question.
            return PlannerResult(
                outcome=PlannerOutcome.ABSTAIN,
                reason=(
                    "The question names a period, but no date column (or resolvable year) "
                    "exists in this dataset version, so the period cannot be applied."
                ),
            )

        if comparison_intent and len(periods) >= 2:
            return self._build_comparison(
                dv, text, tokens, periods[:2], temporal_columns, measure_columns,
                [d for d in dimension_columns if d.id not in filtered_col_ids] or dimension_columns,
                inline_filters=inline_filters, agg_func=agg_func, plan_limit=plan_limit,
            )

        if comparison_intent and len(periods) == 1:
            if not temporal_columns:
                return PlannerResult(
                    outcome=PlannerOutcome.ABSTAIN,
                    reason="A period was named but the dataset has no date column.",
                )
            return self._build_comparison(
                dv, text, tokens, periods, temporal_columns, measure_columns,
                [d for d in dimension_columns if d.id not in filtered_col_ids] or dimension_columns,
                inline_filters=inline_filters, agg_func=agg_func, plan_limit=plan_limit,
            )

        if len(periods) >= 2 and not temporal_columns:
            return PlannerResult(
                outcome=PlannerOutcome.ABSTAIN,
                reason="Periods were named but the dataset has no date column.",
            )

        # --- time series -------------------------------------------------
        if (any(phrase in text for phrase in TIME_SERIES_PHRASES) or "quarterly" in text or "by quarter" in text) and temporal_columns:
            metric = self._pick_single_metric(dv, text, tokens, measure_columns)
            if metric is None:
                return self._clarify_metric(dv, measure_columns, "a trend")
            temporal = self._pick_temporal(text, tokens, temporal_columns)
            grain = _extract_time_grain(text)
            return self._result(
                dv,
                AnalysisPlan(
                    dataset_version=dv.id,
                    operation="aggregate",
                    group_by=[temporal.id],
                    time_grain=grain,  # type: ignore[arg-type]
                    filters=inline_filters,
                    aggregations=[Aggregation(column=metric.id, func=agg_func)],  # type: ignore[arg-type]
                    sort=[Sort(column=temporal.id, direction="asc")],
                    limit=plan_limit,
                    chart_hint="line",
                    description=f"{metric.name} ({agg_func}) by {grain}",
                ),
                [metric.id, temporal.id],
            )

        # --- relationship / scatter between 2 measures -------------------
        if (tokens & _RELATIONSHIP_WORDS) and not periods:
            scored_measures = _match_columns(text, tokens, measure_columns)
            if len(scored_measures) >= 2:
                m1, m2 = scored_measures[0][1], scored_measures[1][1]
                dim = self._pick_single_dimension(
                    dv, text, tokens, [d for d in dimension_columns if d.id not in filtered_col_ids] or dimension_columns
                )
                group_cols = [dim.id] if dim else ([dimension_columns[0].id] if dimension_columns else [])
                if group_cols:
                    return self._result(
                        dv,
                        AnalysisPlan(
                            dataset_version=dv.id,
                            operation="aggregate",
                            group_by=group_cols,
                            filters=inline_filters,
                            aggregations=[
                                Aggregation(column=m1.id, func=agg_func),  # type: ignore[arg-type]
                                Aggregation(column=m2.id, func=agg_func),  # type: ignore[arg-type]
                            ],
                            limit=plan_limit,
                            chart_hint="scatter",
                            description=f"{m1.name} vs {m2.name}",
                        ),
                        [m1.id, m2.id, *group_cols],
                    )

        # --- count -------------------------------------------------------
        if tokens & COUNT_WORDS:
            dimension = self._pick_single_dimension(
                dv, text, tokens, [d for d in dimension_columns if d.id not in filtered_col_ids] or dimension_columns
            )
            if dimension is None:
                return PlannerResult(
                    outcome=PlannerOutcome.ABSTAIN,
                    reason=(
                        "Counting needs a categorical column to group by, and none was "
                        "identified in the question."
                    ),
                )
            count_target = measure_columns[0].id if measure_columns else dimension.id
            c_func = "count_distinct" if agg_func == "count_distinct" else "count"
            return self._result(
                dv,
                AnalysisPlan(
                    dataset_version=dv.id,
                    operation="aggregate",
                    group_by=[dimension.id],
                    filters=inline_filters,
                    aggregations=[Aggregation(column=count_target, func=c_func)],  # type: ignore[arg-type]
                    sort=[Sort(column=aggregation_alias(Aggregation(column=count_target, func=c_func)), direction=sort_dir)],
                    limit=plan_limit,
                    description=f"Row count by {dimension.name}",
                ),
                [dimension.id],
            )

        # --- default: rank a metric by a dimension ------------------------
        metric = self._pick_single_metric(dv, text, tokens, measure_columns)
        if metric is None:
            return self._clarify_metric(dv, measure_columns, "this question")
        remaining_dims = [d for d in dimension_columns if d.id not in filtered_col_ids]
        scored_dims = _match_columns(text, tokens, remaining_dims or dimension_columns)
        if len(scored_dims) >= 2 and (" and " in text or " by " in text):
            # Support two-dimension breakdown when explicitly asked (e.g., "by region and channel")
            group_dims = [scored_dims[0][1], scored_dims[1][1]]
            group_ids = [d.id for d in group_dims]
            group_label = " + ".join(d.name for d in group_dims)
            agg = Aggregation(column=metric.id, func=agg_func)  # type: ignore[arg-type]
            return self._result(
                dv,
                AnalysisPlan(
                    dataset_version=dv.id,
                    operation="aggregate",
                    group_by=group_ids,
                    filters=inline_filters,
                    aggregations=[agg],
                    sort=[Sort(column=aggregation_alias(agg), direction=sort_dir)],
                    limit=plan_limit,
                    description=f"{metric.name} ({agg_func}) by {group_label}",
                ),
                [metric.id, *group_ids],
            )
        dimension = self._pick_single_dimension(
            dv, text, tokens, remaining_dims or dimension_columns
        )
        if dimension is None:
            return PlannerResult(
                outcome=PlannerOutcome.ABSTAIN,
                reason=(
                    "No categorical column in the question can group the metric. Name the "
                    "dimension explicitly, for example a region, category or channel."
                ),
                matched_columns=[metric.id],
            )
        agg = Aggregation(column=metric.id, func=agg_func)  # type: ignore[arg-type]
        return self._result(
            dv,
            AnalysisPlan(
                dataset_version=dv.id,
                operation="aggregate",
                group_by=[dimension.id],
                filters=inline_filters,
                aggregations=[agg],
                sort=[Sort(column=aggregation_alias(agg), direction=sort_dir)],
                limit=plan_limit,
                description=f"{metric.name} by {dimension.name}",
            ),
            [metric.id, dimension.id],
        )

    # -- helpers ---------------------------------------------------------

    def _result(
        self, dv: DatasetVersion, plan: AnalysisPlan, matched: list[str]
    ) -> PlannerResult:
        return PlannerResult(
            outcome=PlannerOutcome.PLAN, plan=plan, matched_columns=matched
        )

    def _clarify_metric(self, dv: DatasetVersion, measures: list, intent: str) -> PlannerResult:
        if not measures:
            return PlannerResult(
                outcome=PlannerOutcome.ABSTAIN,
                reason=f"No numeric measure is available for {intent}.",
            )
        options = ", ".join(c.name for c in measures[:6])
        return PlannerResult(
            outcome=PlannerOutcome.CLARIFY,
            question=f"Which measure should {intent} use? Available: {options}",
            clarify_options=[
                {"label": c.name, "column_id": c.id, "kind": "measure"}
                for c in measures[:6]
            ],
        )

    def _pick_temporal(self, text: str, tokens: set[str], temporals: list):
        scored = _match_columns(text, tokens, temporals)
        return scored[0][1] if scored else temporals[0]

    def _pick_single_metric(self, dv: DatasetVersion, text: str, tokens: set[str], measures: list):
        scored = _match_columns(text, tokens, measures)
        if len(scored) == 1:
            return scored[0][1]
        if len(scored) >= 2 and scored[0][0] >= scored[1][0] + 2:
            return scored[0][1]
        if len(measures) == 1:
            return measures[0]
        return None

    def _pick_single_dimension(
        self, dv: DatasetVersion, text: str, tokens: set[str], dimensions: list
    ):
        scored = _match_columns(text, tokens, dimensions)
        if len(scored) == 1:
            return scored[0][1]
        if len(scored) >= 2 and scored[0][0] >= scored[1][0] + 2:
            return scored[0][1]
        if len(dimensions) == 1:
            return dimensions[0]
        return None

    def _detect_periods(
        self, text: str, dv: DatasetVersion, temporals: list
    ) -> list[tuple[str, str, str]]:
        """Return [(label, start, end)] windows, most recent last."""
        periods: list[tuple[str, str, str]] = []

        iso = [m for m in _extract_iso_ranges(text) if m[0]]
        if len(iso) >= 2:
            for start, end in iso[:2]:
                periods.append((f"{start}..{end or start}", start, end or start))
            return periods

        month_numbers = _extract_months(text)
        if month_numbers:
            year_match = re.search(r"\b(20\d{2})\b", text)
            year = int(year_match.group(1)) if year_match else None
            if year is None and temporals:
                year = _max_year(dv, temporals[0].id)
            if year is None:
                return periods

            for month in month_numbers:
                start, end = _month_window(month, year)
                label = f"{calendar.month_name[month]} {year}"
                periods.append((label, start, end))
            return periods

        # Quarter references like Q3, Q4 or Q1 2026 vs Q2 2026
        quarter_matches = list(_QUARTER_RE.finditer(text))
        if quarter_matches:
            default_year = _max_year(dv, temporals[0].id) if temporals else None
            for match in quarter_matches[:2]:
                q = int(match.group(1))
                yr = int(match.group(2)) if match.group(2) else default_year
                if yr is None:
                    continue
                start_m = (q - 1) * 3 + 1
                end_m = start_m + 2
                s, _ = _month_window(start_m, yr)
                _, e = _month_window(end_m, yr)
                periods.append((f"Q{q} {yr}", s, e))
        return periods

    def _build_comparison(
        self,
        dv: DatasetVersion,
        text: str,
        tokens: set[str],
        periods: list[tuple[str, str, str]],
        temporals: list,
        measures: list,
        dimensions: list,
        *,
        inline_filters: list[Filter] | None = None,
        agg_func: str = "sum",
        plan_limit: int = DEFAULT_LIMIT,
    ) -> PlannerResult:
        if not temporals:
            return PlannerResult(
                outcome=PlannerOutcome.ABSTAIN,
                reason="A period comparison needs a date column and none was detected.",
            )
        if len(periods) == 1:
            label, start, end = periods[0]
            start_date = date.fromisoformat(start)
            end_date = date.fromisoformat(end)
            if (end_date - start_date).days > 45:
                # Quarter fallback: compare to the previous quarter
                prev_q_end_m = start_date.month - 1 or 12
                prev_yr = start_date.year - (1 if start_date.month == 1 else 0)
                prev_q_start_m = max(1, prev_q_end_m - 2)
                prev_start, _ = _month_window(prev_q_start_m, prev_yr)
                _, prev_end = _month_window(prev_q_end_m, prev_yr)
                prev_q = (prev_q_start_m - 1) // 3 + 1
                prev_label = f"Q{prev_q} {prev_yr}"
            else:
                prev_month = start_date.month - 1 or 12
                prev_year = start_date.year - (1 if start_date.month == 1 else 0)
                prev_start, prev_end = _month_window(prev_month, prev_year)
                prev_label = f"{calendar.month_name[prev_month]} {prev_year}"
            periods = [(prev_label, prev_start, prev_end), (label, start, end)]

        (label_a, start_a, end_a), (label_b, start_b, end_b) = periods[0], periods[1]

        metric = self._pick_single_metric(dv, text, tokens, measures)
        if metric is None:
            return self._clarify_metric(dv, measures, "this comparison")

        dimension = self._pick_single_dimension(dv, text, tokens, dimensions)
        if dimension is None:
            return PlannerResult(
                outcome=PlannerOutcome.ABSTAIN,
                reason=(
                    "A period comparison needs a categorical column to break the change "
                    "down by. Name one explicitly, for example a region or category."
                ),
                matched_columns=[metric.id],
            )

        temporal = self._pick_temporal(text, tokens, temporals)
        comp_agg = agg_func if agg_func != "count_distinct" else "count"
        aggregation = Aggregation(column=metric.id, func=comp_agg)  # type: ignore[arg-type]
        delta_column = period_column(aggregation, DELTA_SUFFIX)

        declining = bool(tokens & DECLINE_WORDS) or not (tokens & GROWTH_WORDS)
        filters = [Filter(column=temporal.id, op="not_null"), *(inline_filters or [])]
        plan = AnalysisPlan(
            dataset_version=dv.id,
            operation="compare_periods",
            group_by=[dimension.id],
            filters=filters,
            sort=[Sort(column=delta_column, direction="asc" if declining else "desc")],
            limit=plan_limit,
            chart_hint="bar",
            description=f"{metric.name} change by {dimension.name}: {label_a} to {label_b}",
            comparison_period=PeriodComparison(
                temporal_column=temporal.id,
                period_a=PeriodSpec(start=start_a, end=end_a, label=label_a),
                period_b=PeriodSpec(start=start_b, end=end_b, label=label_b),
                metric_aggregations=[aggregation],
                group_by=[dimension.id],
            ),
        )
        return self._result(dv, plan, [metric.id, dimension.id, temporal.id])


DEFAULT_PLANNER = RuleBasedPlanner()
