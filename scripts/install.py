#!/usr/bin/env python
"""Install AURORA with the given extras from the locks, checking every package's SHA-256.

    python scripts/install.py api                       # as the API's image does
    python scripts/install.py --editable dev            # make install
    python scripts/install.py --editable dev tracking   # with MLflow
    python scripts/install.py --packages-only tracking  # without AURORA itself

pip can check the packages' hashes or install a project from its folder, not both at once. So
this does it in two steps: the packages by name, with versions and hashes from constraints.txt
(and constraints-experiments.txt for the extras that need it), then the project without its
dependencies. Only ready-built packages are accepted, because building one runs its code; the one
exception is NOT_READY_BUILT. Whatever is built uses the build backend from the lock.

Uses only the standard library, because it runs before anything is installed.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPERIMENTS = {"tracking", "transformer"}
# Has no ready-built package. Its hash covers only the script that downloads the `ec` program from
# GitHub, not the program itself. Only the dev extra has it: no image does.
NOT_READY_BUILT = "editorconfig-checker"


def requirements(project: dict, extras: list[str]) -> list[str]:
    """What the project needs with `extras`, with its references to itself ("aurora[core]")
    replaced by what they stand for."""
    optional = project["optional-dependencies"]
    found = list(project["dependencies"])
    todo, seen = list(extras), set()
    while todo:
        extra = todo.pop(0)
        if extra in seen:
            continue
        if extra not in optional:
            raise SystemExit(f"no extra named {extra!r} in pyproject.toml")
        seen.add(extra)
        for requirement in optional[extra]:
            own = re.fullmatch(rf"{re.escape(project['name'])}\[([^\]]+)\]", requirement)
            if own:
                todo += [name.strip() for name in own[1].split(",")]
            else:
                found.append(requirement)
    return list(dict.fromkeys(found))


def commands(names_file: str, extras: list[str], *, editable: bool, packages_only: bool) -> list[list[str]]:
    pip = [sys.executable, "-m", "pip", "install"]
    locks = ["-c", "constraints.txt"]
    if EXPERIMENTS & set(extras):
        locks += ["-c", "constraints-experiments.txt"]
    build = ["--build-constraint", "constraints.txt"]
    out = [[*pip, "--require-hashes", "--only-binary", ":all:", "--no-binary", NOT_READY_BUILT, *build,
            "-r", names_file, *locks]]
    if not packages_only:
        out.append([*pip, "--no-deps", *build, *(["--editable"] if editable else []), "."])
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("extras", nargs="+", help="extras from pyproject.toml, such as api or dev")
    parser.add_argument("--editable", action="store_true", help="run AURORA from this folder")
    parser.add_argument("--packages-only", action="store_true", help="don't install AURORA itself")
    args = parser.parse_args()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    with tempfile.TemporaryDirectory() as folder:
        names = Path(folder) / "requirements.txt"
        names.write_text("\n".join(requirements(project, args.extras)) + "\n")
        for command in commands(str(names), args.extras, editable=args.editable,
                                packages_only=args.packages_only):
            code = subprocess.run(command, cwd=ROOT, check=False).returncode  # noqa: S603 - fixed command
            if code:
                return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
