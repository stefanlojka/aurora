"""The library versions a model package depends on, recorded at training and checked at load.

A model package is a pickle. Unpickling it under other scikit-learn, numpy, scipy or joblib
versions can fail, or worse, load and predict differently: a 1.0.0 run in the local stack
stored confidence 0.9999995 for a document that the same registered artifact scores 0.9936
under the training versions. These libraries are pinned exactly in pyproject.toml; this
check catches a worker image that was built from something else.
"""

from __future__ import annotations

import platform
import sys
from importlib.metadata import PackageNotFoundError, version

# Key in metadata.json "environment" -> distribution name.
ML_LIBRARIES = {
    "scikit_learn": "scikit-learn",
    "numpy": "numpy",
    "scipy": "scipy",
    "joblib": "joblib",
}
# Packages before 1.1.0 recorded scikit-learn and numpy only; both must always be present.
REQUIRED_LIBRARIES = ("scikit_learn", "numpy")


def _installed(distribution: str) -> str | None:
    try:
        return version(distribution)
    except PackageNotFoundError:
        return None


def current() -> dict[str, str | None]:
    """The environment recorded in a model package's metadata."""
    env: dict[str, str | None] = {"python": sys.version.split()[0]}
    env.update({key: _installed(dist) for key, dist in ML_LIBRARIES.items()})
    env["platform"] = platform.platform()
    return env


def mismatches(recorded: dict) -> list[str]:
    """Differences between a package's recorded ML library versions and the installed ones.

    scikit-learn and numpy must always be recorded (packages before 1.1.0 recorded those two
    only); scipy and joblib are checked whenever recorded. Python and platform are
    informational: a patch release of Python does not change how these pickles load.
    """
    problems = []
    for key, dist in ML_LIBRARIES.items():
        wanted = recorded.get(key)
        if wanted is None or wanted == "":
            if key in REQUIRED_LIBRARIES:
                problems.append(f"{dist} version not recorded")
            continue
        if not isinstance(wanted, str):
            problems.append(f"{dist} recorded version is invalid")
            continue
        have = _installed(dist)
        if have != wanted:
            problems.append(f"{dist} {have or 'not installed'} (trained with {wanted})")
    return problems
