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
