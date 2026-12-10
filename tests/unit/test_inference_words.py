"""The inference worker passes the OCR's word confidences to the extractor."""

import json

from app.core.storage import StorageError, ocr_artifact_key
from workers.inference.engine import LoadedModel, infer

TEXT = "INVOICE\nInvoice number INV-1042\nTotal amount due: 870.74 EUR\n"


class FakeClassifier:
    def predict(self, text):
        return "invoice", 0.99, {"invoice": 0.99}, 1.0


class FakeStorage:
    class buckets:  # mirrors ObjectStorage.buckets
        derived = "derived"

    def __init__(self, artifact=None):
        self.artifact = artifact

    def get(self, bucket, key):
        if self.artifact is None:
            raise StorageError("missing")
        assert key == ocr_artifact_key("doc", "run")
        return json.dumps(self.artifact).encode()


def _tokens(low):
    out, pos = [], 0
    for word in TEXT.split():
        start = TEXT.index(word, pos)
        pos = start + len(word)
        out.append({"t": word, "s": start, "e": pos, "b": [0, 0, 1, 1],
                    "c": 0.3 if word == low else 0.95})
    return out


def _infer(storage):
    model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, FakeClassifier())
    out = infer(model, [(1, TEXT, 0.9)], storage, "doc", "run")
    return {f.name: f for f in out.fields}


def test_a_word_the_ocr_was_unsure_of_flags_the_value():
    artifact = {"pages": [{"page_number": 1, "tokens": _tokens(low="INV-1042")}]}
    fields = _infer(FakeStorage(artifact))
    assert fields["invoice_number"].review_hints == ["ocr_low_confidence"]
    assert fields["invoice_number"].bboxes  # the same tokens still give the boxes
    assert fields["total_amount"].review_hints == []


def test_without_the_ocr_artifact_values_are_extracted_without_the_check():
    fields = _infer(FakeStorage(None))
    assert fields["invoice_number"].value == "INV-1042"
    assert fields["invoice_number"].review_hints == []
