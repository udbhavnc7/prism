"""Grounded narration for a clustering.

The sentence is rendered from the values the bounded worker actually recorded -
the rows it used, the feature count, the chosen k and how it was chosen, the
final silhouette and inertia, and the cluster sizes - so it never contains a
number that was not computed. It ends by stating plainly that the cluster
labels are descriptive rather than causal.
"""

from __future__ import annotations

from ..narrate import format_value
from .schemas import ClusterManifest, ClusterSummary


def explain_clusters(manifest: ClusterManifest, clusters: list[ClusterSummary]) -> str:
    """Render the grounded summary of one clustering."""
    how = (
        "fixed by the plan"
        if manifest.k_selected_by == "fixed"
        else "chosen by silhouette score"
    )
    sentences = [
        f"Clustered {manifest.rows_used:,} row(s) over {len(manifest.features)} "
        f"feature(s) into {manifest.k} cluster(s), with k {how}."
    ]

    if manifest.rows_dropped:
        sentences.append(
            f"{manifest.rows_dropped:,} row(s) with a missing or invalid feature value "
            "were dropped before clustering."
        )

    if manifest.silhouette is not None:
        sentences.append(
            f"The final silhouette score is {format_value(manifest.silhouette)} and the "
            f"inertia is {format_value(manifest.inertia)}."
        )
    else:
        sentences.append(
            f"The final inertia is {format_value(manifest.inertia)}; a silhouette score "
            "could not be computed for this partition."
        )

    if clusters:
        sizes = ", ".join(
            f"cluster {c.cluster}: {c.size:,} row(s) ({c.share * 100:,.1f}%)"
            for c in clusters
        )
        sentences.append("Cluster sizes: " + sizes + ".")

    sentences.append("Cluster labels are descriptive, not causal.")
    return " ".join(sentences)
