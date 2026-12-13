"""Grounded narration for a scenario.

The sentence is rendered from the values the bounded worker actually recorded -
the base and scenario aggregations it executed and the deltas it derived - so it
never contains a number that was not computed. Unlike a forecast, a scenario has
no backtest to cite; what it must surface instead is the assumption the whole
exercise rests on: that one uniform adjustment was applied to every row in
scope. It states that out loud and names the biggest movers.
"""

from __future__ import annotations

from ..narrate import format_value
from .schemas import ScenarioManifest, ScenarioRow


def _group_label(manifest: ScenarioManifest, row: ScenarioRow) -> str:
    if not manifest.group_names:
        return "the dataset"
    parts = []
    for index, name in enumerate(manifest.group_names):
        value = row.group[index] if index < len(row.group) else None
        parts.append(f"{name} = {format_value(value)}")
    return ", ".join(parts)


def explain_scenario(manifest: ScenarioManifest, rows: list[ScenarioRow]) -> str:
    """Render the grounded summary of one scenario."""
    measure = manifest.measure_name or "the measure"
    grouping = (
        "grouped by " + " + ".join(manifest.group_names)
        if manifest.group_names
        else "in total"
    )

    sentences = [
        f"Recomputed {manifest.aggregation} of {measure} {grouping} over "
        f"{manifest.rows_scanned:,} scanned row(s), producing {manifest.groups} "
        "group(s)."
    ]

    if manifest.assumptions:
        sentences.append(manifest.assumptions[0])

    if rows:
        movers = sorted(rows, key=lambda r: abs(r.delta), reverse=True)[:3]
        parts = []
        for row in movers:
            label = _group_label(manifest, row)
            change = f"{row.delta_pct:+,.2f}%" if row.delta_pct is not None else "n/a"
            parts.append(
                f"{label}: {format_value(row.base)} to {format_value(row.scenario)} "
                f"(delta {format_value(row.delta)}, {change})"
            )
        sentences.append("The largest movers are " + "; ".join(parts) + ".")
    else:
        sentences.append("No groups were returned for the base/scenario comparison.")

    sentences.append("Assumptions: " + " ".join(manifest.assumptions))
    sentences.append(
        "This is a hypothetical scenario computed from executed rows; it is a "
        "counterfactual restatement of the recorded data, not a prediction and "
        "not a causal claim."
    )
    return " ".join(sentences)
