"""The gates file's source lists, which the model registry reads, match the ML code's."""

import json

from ml.datasets.combined import TEST_SOURCES
from ml.datasets.forms import FORM_SETS
from ml.training.train_classifier import GATES_FILE


def test_the_registry_sees_the_same_sources_as_training():
    spec = json.loads(GATES_FILE.read_text())
    assert spec["external_test_sources"] == list(TEST_SOURCES)
    assert spec["form_sources"] == list(FORM_SETS)
