import tomllib

import pytest

from scripts import install

PROJECT = {
    "name": "aurora",
    "dependencies": ["pydantic>=2.9"],
    "optional-dependencies": {
        "core": ["sqlalchemy>=2.0", "psycopg[binary]>=3.2"],
        "api": ["aurora[core]", "fastapi>=0.115"],
        "ocr": ["aurora[core]", "pillow>=11.0"],
        "dev": ["aurora[api, ocr]", "pytest>=8.3"],
    },
}


def test_references_to_the_project_itself_are_resolved():
    assert install.requirements(PROJECT, ["dev"]) == [
        "pydantic>=2.9", "pytest>=8.3", "fastapi>=0.115", "pillow>=11.0",
        "sqlalchemy>=2.0", "psycopg[binary]>=3.2"]


def test_an_unknown_extra_is_refused():
    with pytest.raises(SystemExit, match="'apii'"):
        install.requirements(PROJECT, ["apii"])


def test_no_requirement_of_this_project_still_names_it():
    project = tomllib.loads((install.ROOT / "pyproject.toml").read_text())["project"]
    for extra in project["optional-dependencies"]:
        assert not [r for r in install.requirements(project, [extra]) if r.startswith("aurora")], extra


def test_packages_are_checked_and_the_project_is_built_under_the_lock():
    packages, project = install.commands("names.txt", ["dev"], editable=True, packages_only=False)
    assert "--require-hashes" in packages
    assert packages[packages.index("--only-binary") + 1] == ":all:"
    assert "constraints-experiments.txt" not in packages
    assert "--no-deps" in project
    for command in (packages, project):
        assert command[command.index("--build-constraint") + 1] == "constraints.txt"


def test_no_image_gets_the_package_that_has_to_be_built():
    project = tomllib.loads((install.ROOT / "pyproject.toml").read_text())["project"]
    for extra in ("api", "ocr", "inference", "ops", "backup", "tracking"):
        assert not [r for r in install.requirements(project, [extra]) if r.startswith(install.NOT_READY_BUILT)]


def test_the_experiments_use_their_lock_as_well():
    [packages] = install.commands("names.txt", ["tracking"], editable=False, packages_only=True)
    assert [packages[i + 1] for i, a in enumerate(packages) if a == "-c"] == [
        "constraints.txt", "constraints-experiments.txt"]
