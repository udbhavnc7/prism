"""Grounded narration for an anomaly scan.

The sentence is rendered from the values the bounded worker actually recorded -
the executed rows, the method and threshold, and the flagged points - so it never
contains a number that was not computed. It also states the limits out loud: a
flagged row is unusual relative to this dataset version, not an error and not a
cause.
"""

from __future__ import annotations

from ..narrate import format_value
from .schemas import METHOD_LABELS, AnomalyGroupStat, AnomalyManifest, AnomalyPoint


def _describe_point(point: AnomalyPoint) -> str:
    where = f" in group '{point.group}'" if point.group else ""
    return (
        f"{format_value(point.value)}{where} ({point.direction}, "
        f"score {format_value(point.score)})"
    )


def explain_anomalies(
    manifest: AnomalyManifest,
    groups: list[AnomalyGroupStat],
    anomalies: list[AnomalyPoint],
) -> str:
    """Render the grounded summary of one anomaly scan."""
    method = METHOD_LABELS.get(manifest.method, manifest.method)
    scope = f"within each '{manifest.group_column}'" if manifest.group_column else "over all rows"

    sentences = [
        f"Scanned {format_value(manifest.rows_scanned)} non-null row(s) of "
        f"'{manifest.column_name}' {scope} using the {method} method at threshold "
        f"{format_value(manifest.threshold)}, across {format_value(manifest.groups_analyzed)} "
        "group(s)."
    ]

    sentences.append(
        f"Flagged {format_value(manifest.anomalies_found)} value(s) outside their group's "
        f"expected range and reported the top {format_value(manifest.anomalies_reported)}."
    )

    if anomalies:
        named = ", ".join(_describe_point(point) for point in anomalies[:3])
        sentences.append(f"The most extreme flagged values are {named}.")
    else:
        sentences.append("No values were flagged as anomalous.")

    sentences.append("This is a descriptive observation, not a causal claim.")
    return " ".join(sentences)
