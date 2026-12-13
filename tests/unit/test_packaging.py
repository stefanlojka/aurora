"""The images install the packages listed in pyproject.toml, not the source tree: a package
missing from the list works in every local test and breaks the containers."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_every_package_is_listed():
    setuptools = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]
    found = set()
    for name, folder in setuptools["package-dir"].items():
        for module in (ROOT / folder).rglob("*.py"):
            found.add(".".join([name, *module.parent.relative_to(ROOT / folder).parts]))
    assert "app.workflows.processing" in found
    assert sorted(setuptools["packages"]) == sorted(found)
