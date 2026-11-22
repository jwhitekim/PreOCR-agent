"""Oracle: per photo, the candidate plan with the lowest true CER.

It reads ground truth by design and is reported only as the upper bound
within its search range: "none" plus every single tool at every level. Its
choices are never fed to the agent or to other baselines.
"""

from __future__ import annotations

from ..tools import filters

CANDIDATES: tuple[str, ...] = ("none",) + tuple(
    f"{t}:{lv}" for t in filters.TOOLS for lv in filters.LEVELS
)


def select(states: dict[str, tuple[int, int]]) -> str:
    """states: plan -> (char_errors, n_chars). Ties go to the earlier candidate."""
    order = {p: i for i, p in enumerate(CANDIDATES)}

    def key(p):
        e, n = states[p]
        return (e / n if n else 0.0, order.get(p, len(order)))

    return min(states, key=key)
