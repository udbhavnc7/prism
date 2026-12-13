"""Grounded narration for an insight scan.

Statements are rendered from the values the bounded worker actually recorded, so
a sentence never contains a number that was not executed. A descriptive finding
is phrased as an observed change or shape; a hypothesis is phrased as an
association with its p-value and corrected q-value, and it says out loud that it
is not evidence of causation.
"""

from __future__ import annotations

from ..narrate import format_value
from .schemas import Insight, ScanManifest


def _n(value: int | None) -> str:
    return "an unknown number of" if value is None else f"{value:,}"


def _pct_text(value: float | None) -> str:
    if value is None:
        return "an unknown percentage"
    sign = "+" if value >= 0 else ""
    return f"{sign}{value:.1f}%"


def _pvalue(value: float | None) -> str:
    """A p-value or q-value, never rendered as an impossible exact zero."""
    if value is None:
        return "not available"
    if value < 0.0001:
        return "<0.0001"
    return f"{value:.4f}"


def _sig_suffix(insight: Insight) -> str:
    parts: list[str] = []
    if insight.p_value is not None:
        parts.append(f"p={_pvalue(insight.p_value)}")
    if insight.q_value is not None:
        parts.append(f"q={_pvalue(insight.q_value)} after correction")
    if insight.effect_size is not None and insight.effect_label:
        parts.append(f"{insight.effect_label}={format_value(insight.effect_size)}")
    return f" ({'; '.join(parts)})" if parts else ""


def describe_insight(insight: Insight) -> str:
    """One grounded sentence for a single finding."""
    if insight.kind == "period_change":
        return _describe_period_change(insight)
    if insight.kind == "outlier_group":
        return _describe_outlier(insight)
    if insight.kind == "distribution":
        return _describe_distribution(insight)
    if insight.kind == "correlation":
        return _describe_correlation(insight)
    return insight.title


def _describe_period_change(insight: Insight) -> str:
    measure = insight.measure_name or insight.measure or "the measure"
    sentences = [
        f"Mean {measure} was {format_value(insight.value_a)} across {_n(insight.n_a)} "
        f"earlier row(s) and {format_value(insight.value_b)} across {_n(insight.n_b)} "
        f"later row(s), a change of {format_value(insight.delta)} "
        f"({_pct_text(insight.pct_change)}){_sig_suffix(insight)}."
    ]
    if insight.dimension_name and insight.group_value is not None:
        share = insight.metrics.get("share_of_overall_change")
        sentence = (
            f"Within {insight.dimension_name} = {insight.group_value}, the same window "
            "shows this change"
        )
        if share is not None:
            sentence += f", which is about {share:.1f}% of the dataset-wide change"
        sentences = [sentence + "."]
    sentences.append(
        "This is a measured change over an immutable dataset version, not a causal claim."
    )
    return " ".join(sentences)


def _describe_outlier(insight: Insight) -> str:
    measure = insight.measure_name or insight.measure or "the measure"
    dimension = insight.dimension_name or insight.dimension or "the dimension"
    return (
        f"Rows where {dimension} = {insight.group_value} average "
        f"{format_value(insight.value_a)} for {measure} across {_n(insight.n_a)} row(s), "
        f"versus {format_value(insight.value_b)} across the {_n(insight.n_b)} other "
        f"row(s){_sig_suffix(insight)}. This is a statistical association between "
        f"{dimension} and {measure}, and not evidence that {dimension} causes it."
    )


def _describe_distribution(insight: Insight) -> str:
    if insight.dimension_name and insight.group_value is not None:
        share = insight.metrics.get("top_share")
        uniform = insight.metrics.get("uniform_share")
        levels = insight.metrics.get("levels_observed")
        share_text = f"{share * 100:.1f}%" if share is not None else "an unknown share"
        uniform_text = f"{uniform * 100:.1f}%" if uniform is not None else "an even share"
        levels_text = f"{int(levels)} observed level(s)" if levels is not None else "the observed levels"
        return (
            f"{insight.dimension_name} concentrates on '{insight.group_value}', which "
            f"holds {share_text} of {_n(insight.n_a)} row(s) across {levels_text}, versus "
            f"{uniform_text} for an even split. This is a description of the data as "
            "recorded."
        )
    measure = insight.measure_name or insight.measure or "the measure"
    metrics = insight.metrics
    direction = "above" if (insight.effect_size or 0) >= 0 else "below"
    return (
        f"{measure} is not symmetric: its mean {format_value(metrics.get('mean'))} sits "
        f"{direction} its median {format_value(insight.value_b)} by "
        f"{format_value(insight.effect_size)} standard deviations over {_n(insight.n_a)} "
        f"row(s) (stddev {format_value(metrics.get('stddev'))}, "
        f"IQR {format_value(metrics.get('iqr'))}). This summarises shape rather than "
        "testing a hypothesis."
    )


def _describe_correlation(insight: Insight) -> str:
    left = insight.measure_name or insight.measure or "one measure"
    right = insight.group_value or "another measure"
    return (
        f"{left} and {right} move together with a Pearson correlation of "
        f"{format_value(insight.value_a)} over {_n(insight.n_a)} complete row(s)"
        f"{_sig_suffix(insight)}. Correlation is co-movement only; it is not evidence "
        "that one column causes the other."
    )


def explain_scan(manifest: ScanManifest, insights: list[Insight]) -> str:
    """Render the grounded summary of one scan."""
    descriptive = sum(1 for i in insights if i.evidence_class == "descriptive")
    hypotheses = sum(1 for i in insights if i.evidence_class == "hypothesis")

    sentences = [
        f"Scanned the dataset version for {', '.join(manifest.kinds) or 'no'} insight(s) "
        f"across {len(manifest.measures)} numeric measure(s) and "
        f"{len(manifest.dimensions)} dimension(s)."
    ]

    if manifest.periods:
        sentences.append("Periods compared: " + "; ".join(manifest.periods) + ".")

    sentences.append(
        f"{manifest.candidates_tested} candidate(s) were executed; "
        f"{manifest.tests_corrected} carried a p-value and were corrected together with "
        f"the Benjamini-Hochberg procedure at alpha={manifest.alpha}. "
        f"{manifest.significant_before} test(s) sat below alpha before correction, which "
        "is exactly the number the correction keeps from being read as the count of "
        "discoveries."
    )

    if insights:
        sentences.append(
            f"{manifest.reported} finding(s) are reported: {descriptive} descriptive "
            "measurement(s) and "
            f"{hypotheses} hypothesis(es) for follow-up."
        )
    else:
        sentences.append(
            "No candidate cleared its bar after correction, so the scan reports no "
            "findings rather than a weak one."
        )

    if manifest.cutoff_q is not None:
        sentences.append(
            f"The largest corrected significance among the reported hypotheses is "
            f"q={_pvalue(manifest.cutoff_q)}."
        )

    sentences.append(
        "Every number above comes from bounded execution over one immutable dataset "
        "version; descriptive findings are observations and hypotheses are associations "
        "to investigate, not established causes."
    )
    return " ".join(sentences)
