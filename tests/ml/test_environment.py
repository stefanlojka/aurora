from ml import environment


def test_current_records_every_checked_library():
    env = environment.current()
    for key in environment.ML_LIBRARIES:
        assert env[key], key
    assert env["python"] and env["platform"]


def test_no_mismatch_under_the_training_environment():
    assert environment.mismatches(environment.current()) == []


def test_a_different_library_version_is_reported():
    recorded = environment.current() | {"scikit_learn": "0.0.1"}
    (problem,) = environment.mismatches(recorded)
    assert problem.startswith("scikit-learn ") and "(trained with 0.0.1)" in problem


def test_only_recorded_libraries_are_compared():
    """Packages before 1.1.0 recorded scikit-learn and numpy only."""
    env = environment.current()
    assert environment.mismatches({"scikit_learn": env["scikit_learn"], "numpy": env["numpy"]}) == []


def test_python_patch_version_and_platform_are_not_compared():
    recorded = environment.current() | {"python": "3.12.0", "platform": "elsewhere"}
    assert environment.mismatches(recorded) == []
