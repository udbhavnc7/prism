"""Grounded narration for a join.

The sentence is rendered from the values the bounded worker actually recorded -
the two versions, the key pair, the key cardinality, the joined row count and the
mode - so it never contains a number that was not computed. It ends by stating
that a join relates two recorded versions and is not a causal claim.
"""

from __future__ import annotations

from .schemas import JoinManifest

_MODE_LABEL = {"preview": "bounded preview", "aggregate": "bounded group-by"}


def explain_join(manifest: JoinManifest, columns: list[str]) -> str:
    """Render the grounded summary of one join."""
    mode = _MODE_LABEL.get(manifest.mode, manifest.mode)
    return (
        f"Joined dataset version '{manifest.left_version}' to '{manifest.right_version}' "
        f"on {manifest.left_key} = {manifest.right_key} with a {manifest.how} join; the "
        f"key relationship is {manifest.cardinality} and the join matched "
        f"{manifest.joined_rows:,} row(s) across {manifest.column_count} column(s). "
        f"The result is a {mode} of {len(columns)} column(s) over two immutable dataset "
        "versions under the stated assumptions; it is not a causal claim."
    )
