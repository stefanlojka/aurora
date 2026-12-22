"""The OCR measurement on real scans (docs/evaluation/ocr-real-scans.md), with made-up forms."""

import gzip
import hashlib
import json
import zipfile
from collections import Counter

import pytest

from ml.datasets import vrdu
from ml.datasets.sources import SOURCES
from scripts import evaluate_ocr_real as E

TEXT = "Registrant Zorbla Kvindel-Åhs\nReg. No. 4711\n"
SECOND = "Signed Brimfax Oy\n"


def _row(name: str) -> dict:
    full = TEXT + SECOND
    a, b = full.index("Zorbla"), full.index("4711")
    return {"filename": name, "ocr": {"text": full, "pages": [
                {"page_id": 0, "segment": [0, len(TEXT)], "tokens": []},
                {"page_id": 1, "segment": [len(TEXT), len(full)], "tokens": []}]},
            "annotations": [
                ["registrant_name", [["Zorbla Kvindel-Åhs", [0, 0.2, 0.1, 0.6, 0.2], [[a, a + 18]]]]],
                ["registration_num", [["4711", [0, 0.2, 0.3, 0.3, 0.4], [[b, b + 4]]]]],
                ["signer_name", [["4711 Signed", [0, 0, 0, 1, 1],
                                  [[b, b + 4], [len(TEXT), len(TEXT) + 6]]]]],
                ["not_a_field", [["Signed", [1, 0, 0, 1, 1], [[len(TEXT), len(TEXT) + 6]]]]]]}


def _page(text: str, method: str = "ocr") -> dict:
    return {"text": text, "method": method, "confidence": 0.9,
            "words": [[0, 6, 0.95], [7, 18, 0.4], [20, 24, 0.8]],
            "boxes": [[0.2, 0.1, 0.35, 0.2], [0.4, 0.1, 0.6, 0.2], [0.2, 0.3, 0.3, 0.4]]}


@pytest.fixture
def data_dir(tmp_path):
    folder = tmp_path / "vrdu"
    folder.mkdir()
    names = {x: [f"{x}-{i}.pdf" for i in range(300)] for x in vrdu.REGISTRATION_LAYOUTS}
    with zipfile.ZipFile(folder / SOURCES["vrdu"].archive, "w") as z:
        z.writestr(vrdu.REGISTRATION_DATASET, gzip.compress(
            "\n".join(json.dumps(_row(n)) for ns in names.values() for n in ns).encode()))
        for layout, ns in names.items():
            z.writestr(f"{vrdu.REGISTRATION}few_shot-splits/FARA-lv1-single_{layout}-train_200-"
                       "test_300-valid_100-SD_0.json",
                       json.dumps({"train": ns[:50], "valid": ns[50:70], "test": ns[70:]}))
            for n in ns:
                z.writestr(vrdu.REGISTRATION_IMAGES + n, n.encode())
    return tmp_path


def test_the_sample_is_fixed_and_outside_the_training_sample(data_dir):
    with zipfile.ZipFile(data_dir / "vrdu" / SOURCES["vrdu"].archive) as z:
        sample = vrdu.registration_ocr_sample(z)
        assert sample == vrdu.registration_ocr_sample(z)
        assert Counter(sample.values()) == dict.fromkeys(vrdu.REGISTRATION_LAYOUTS, 150)
        assert not set(sample) & set(vrdu.registration_sample(z))


def test_values_carry_their_page_and_are_marked_when_they_span_two():
    values = {v["field"]: v for v in vrdu.registration_values(_row("a"))}
    assert set(values) == {"registrant_name", "registration_num", "signer_name"}
    assert values["registrant_name"]["page"] == 0 and not values["registrant_name"]["split"]
    assert values["signer_name"]["split"]
    assert vrdu.page_texts(_row("a")) == [TEXT, SECOND]


def test_a_value_counts_when_the_page_has_it():
    record = {"doc": "a", "pages": [_page("REGISTRANT  zorbla\nkvindel Ahs Reg 4711"), _page(SECOND)]}
    values, pages, counts = E.compare("a", "Amendment", _row("a"), record)
    by = {v["field"]: v for v in values}
    assert not by["registrant_name"]["read"] and by["registrant_name"]["lenient"]
    assert by["registration_num"]["read"]
    assert by["registrant_name"]["lowest"] == 0.4 and by["registration_num"]["lowest"] == 0.8
    assert counts["values_on_two_pages"] == 1 and counts["pages_ocr"] == 2
    assert pages[1]["cer"] == 0 and 0 < pages[0]["cer"] < 1


def test_text_layer_pages_are_apart_and_a_failed_document_reads_nothing():
    layer = {"doc": "a", "pages": [_page(TEXT, "text_layer"), _page(SECOND, "text_layer")]}
    values, pages, counts = E.compare("a", "Amendment", _row("a"), layer)
    assert values == pages == []
    assert counts["values_on_text_layer_pages"] == counts["text_layer_values_read"] == 2
    failed = {"doc": "a", "error": "x", "pages": [{"text": "", "words": [], "boxes": []}]}
    values, pages, counts = E.compare("a", "Amendment", _row("a"), failed)
    assert [v["read"] for v in values] == [False, False] and pages == []
    assert counts["page_count_differs"] == 0


def test_only_words_mostly_inside_the_label_count():
    page = _page("")
    assert E.words_at(page, [0.2, 0.1, 0.6, 0.2]) == [0.95, 0.4]
    assert E.words_at(page, [0.2, 0.1, 0.45, 0.2]) == [0.95]
    assert E.words_at(page, [0.7, 0.7, 0.8, 0.8]) == []


def test_the_report_has_counts_and_no_value(data_dir, tmp_path, capsys):
    out, archive = tmp_path / "report.json", data_dir / "vrdu" / SOURCES["vrdu"].archive
    assert E.main(["--data-dir", str(data_dir), "--out", str(out)]) == 2  # not read yet
    with zipfile.ZipFile(archive) as z:
        names = sorted(vrdu.registration_ocr_sample(z))
    header = dict.fromkeys(("engine", "language", "language_data", "psm", "reader", "workers", "archive_sha256"), "x")
    records = [{"doc": n, "sha256": hashlib.sha256(n.encode()).hexdigest(), "seconds": 4.0,
                "pages": [_page("zorbla kvindel ahs"), _page(SECOND)]} for n in names]
    cache = vrdu.ocr_path(archive, "registration")
    cache.parent.mkdir()
    cache.write_text("\n".join(map(json.dumps, [header, *records])))
    assert E.main(["--data-dir", str(data_dir), "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert report["documents"] == 450 and report["seconds_per_ocr_page"]["median"] == 2.0
    assert report["values_read"]["all"] == {"n": 900, "read": 0, "share": 0.0, "interval": [0.0, 0.0]}
    assert report["values_read_lenient"]["by_field"]["registrant_name"]["share"] == 1.0
    assert report["confidence"]["not_read"]["below_threshold"] == 450
    text = (out.read_text() + capsys.readouterr().out).casefold()
    assert "zorbla" not in text and "4711" not in text and "amendment-" not in text
    cache.write_text("\n".join(map(json.dumps, [header, *records[1:]])))
    with pytest.raises(ValueError, match="cover the sample"):
        E.main(["--data-dir", str(data_dir), "--out", str(out)])


def test_the_audit_is_drawn_with_a_seed_and_stays_outside_the_repository(data_dir):
    values = [{"doc": str(i), "field": "f", "read": i % 2 == 0} for i in range(200)]
    drawn = E.draw_audit(values)
    assert len(drawn) == 40 and drawn == E.draw_audit(values[::-1])
    assert not any(v["read"] for v in drawn)
    cache = vrdu.ocr_path(data_dir / "vrdu" / SOURCES["vrdu"].archive, "registration")
    cache.parent.mkdir()
    cache.write_text("{}")
    with pytest.raises(SystemExit):
        E.main(["--data-dir", str(data_dir), "--audit", str(E.ROOT / "audit")])
