"""Whether the supplier that was read is the organisation AURORA works for (AURORA_OWN_NAMES).

On an invoice it receives, its own name is the customer's. It may also issue invoices itself, so the
name is only questioned, never removed (docs/ai-ml.md).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.workflows.known_shops import name_core

# From this many letters on, one of them may be misread. More would confuse neighbours: "East" and
# "West Sussex County Council" differ in two.
LONG_ENOUGH = 10


def is_own_name(name: str | None, own_names: Iterable[str]) -> bool:
    """Compares whole names, without case, spaces, punctuation, "The" and endings such as "Ltd"."""
    read = _compared(name or "")
    return bool(read) and any(_nearly_same(read, own) for own in map(_compared, own_names) if own)


def _compared(name: str) -> str:
    return name_core(re.sub(r"^\W*the\s+", "", name, flags=re.IGNORECASE))


def _nearly_same(a: str, b: str) -> bool:
    if a == b:
        return True
    if min(len(a), len(b)) < LONG_ENOUGH or abs(len(a) - len(b)) > 1:
        return False
    same = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    # After the first difference, the rest is equal: one letter is another one, missing or too many.
    return a[same + (len(a) >= len(b)):] == b[same + (len(b) >= len(a)):]
