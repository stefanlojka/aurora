import re
from pathlib import Path

from scripts import check_lock

CONSTRAINTS = """# generated
alembic==1.20.1
    # via aurora
Pillow==12.0.0
python-multipart==0.0.20 ; python_version >= "3.12"
"""


def test_pins_are_parsed_with_canonical_names():
    assert check_lock.pinned(CONSTRAINTS) == {
        "alembic": "1.20.1", "pillow": "12.0.0", "python-multipart": "0.0.20"}


def test_a_locked_environment_has_no_problems():
    installed = {"alembic": "1.20.1", "pillow": "12.0.0", "python-multipart": "0.0.20",
                 "aurora": "0.1.0", "pip": "26.3"}
    assert check_lock.problems(installed, check_lock.pinned(CONSTRAINTS)) == []


def test_an_unlocked_or_different_package_is_reported():
    installed = {"alembic": "1.20.2", "requests": "2.33.0"}
    found = check_lock.problems(installed, check_lock.pinned(CONSTRAINTS))
    assert found == [
        "alembic 1.20.2 is installed, constraints.txt pins 1.20.1",
        "requests 2.33.0 is installed but not in constraints.txt (run make lock)",
    ]


def test_the_committed_lock_pins_the_ml_stack_as_pyproject_does():
    """pyproject.toml pins the ML libraries exactly; the lock must agree with it."""
    import tomllib

    root = check_lock.CONSTRAINTS.parent
    ml = tomllib.loads((root / "pyproject.toml").read_text())["project"]["optional-dependencies"]["ml"]
    pins = check_lock.pinned(check_lock.CONSTRAINTS.read_text())
    for requirement in ml:
        name, version = requirement.split("==")
        assert pins[check_lock.canonical(name)] == version, requirement


def test_the_experiments_lock_only_adds_to_the_main_one():
    """Both are used together, so a package in both could be pinned at two versions."""
    import tomllib

    root = check_lock.CONSTRAINTS.parent
    main = check_lock.pinned(check_lock.CONSTRAINTS.read_text())
    added = check_lock.pinned((root / "constraints-experiments.txt").read_text())
    assert main.keys() & added.keys() == set()
    extras = tomllib.loads((root / "pyproject.toml").read_text())["project"]["optional-dependencies"]
    wanted = {check_lock.canonical(r.split(">=")[0]) for r in extras["tracking"] + extras["transformer"]}
    assert wanted == {"mlflow", "torch", "transformers", "accelerate"} <= added.keys()


def test_every_image_installs_its_python_packages_from_the_lock():
    images = check_lock.CONSTRAINTS.parent / "infrastructure/docker"
    installs = [line for f in images.glob("*.Dockerfile") for line in f.read_text().splitlines()
                if line.startswith("RUN") and "pip install" in line]
    assert len(installs) >= 6
    assert [line for line in installs if "-c constraints.txt" not in line] == []


def _project_installs() -> list[str]:
    root = Path(__file__).resolve().parents[2]
    files = [*sorted((root / "infrastructure/docker").glob("*.Dockerfile")), root / "Makefile",
             root / ".github/workflows/ci.yml"]
    return [f"{path.name}: {line.strip()}" for path in files for line in path.read_text().splitlines()
            if re.search(r"pip install -c constraints\.txt", line)]


def test_the_build_backend_is_pinned_too():
    """pip builds the project in a separate environment, where -c doesn't reach: setuptools would
    be whatever version is newest that day."""
    root = Path(__file__).resolve().parents[2]
    assert "setuptools" in check_lock.pinned((root / "constraints.txt").read_text())
    installs = _project_installs()
    assert len(installs) >= 9
    assert [line for line in installs if "--build-constraint constraints.txt" not in line] == []
