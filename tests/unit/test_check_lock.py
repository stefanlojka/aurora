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


def _installs() -> list[str]:
    root = Path(__file__).resolve().parents[2]
    files = [*sorted((root / "infrastructure/docker").glob("*.Dockerfile")), root / "Makefile",
             root / ".github/workflows/ci.yml"]
    return [f"{path.name}: {line.strip()}" for path in files for line in path.read_text().splitlines()
            if re.search(r"pip3? install|scripts/install\.py (?!\./)", line)]


def test_everything_is_installed_by_the_script_that_checks_the_hashes():
    installs = _installs()
    assert len(installs) >= 10
    assert [line for line in installs if "pip install" in line] == []


def test_every_package_in_the_locks_has_hashes_and_the_build_backend_is_among_them():
    root = Path(__file__).resolve().parents[2]
    for lock in ("constraints.txt", "constraints-experiments.txt"):
        text = (root / lock).read_text()
        entries = re.split(r"^(?=[A-Za-z0-9])", text, flags=re.MULTILINE)[1:]
        assert len(entries) == len(check_lock.pinned(text)) > 50
        assert [e.split()[0] for e in entries if not re.search(r"--hash=sha256:[0-9a-f]{64}\b", e)] == []
        assert "WARNING" not in text
    assert "setuptools" in check_lock.pinned((root / "constraints.txt").read_text())
