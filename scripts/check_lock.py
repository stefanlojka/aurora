"""Check that every installed Python package is pinned in constraints.txt, at that version.

    python scripts/check_lock.py

Run after `pip install -c constraints.txt ...` (CI does). pip already refuses versions that
contradict a constraint, but a package that is not in the file at all installs unpinned:
that happens when a dependency is added to pyproject.toml without running `make lock`.
"""

from __future__ import annotations

import re
from importlib.metadata import distributions
from pathlib import Path

CONSTRAINTS = Path(__file__).resolve().parents[1] / "constraints.txt"
# The project itself and the packaging tools pip-compile leaves out (setuptools is pinned).
IGNORED = {"aurora", "pip", "wheel"}


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pinned(text: str) -> dict[str, str]:
    pins = {}
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;#]+)", line)
        if m:
            pins[canonical(m[1])] = m[2]
    return pins


def problems(installed: dict[str, str], pins: dict[str, str]) -> list[str]:
    out = []
    for name, version in sorted(installed.items()):
        if name in IGNORED:
            continue
        if name not in pins:
            out.append(f"{name} {version} is installed but not in constraints.txt (run make lock)")
        elif pins[name] != version:
            out.append(f"{name} {version} is installed, constraints.txt pins {pins[name]}")
    return out


def main() -> int:
    installed = {canonical(d.metadata["Name"]): d.version for d in distributions()}
    found = problems(installed, pinned(CONSTRAINTS.read_text()))
    for p in found:
        print(p)
    print(f"{len(found)} problem(s); {len(installed)} installed packages checked against {CONSTRAINTS.name}")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
