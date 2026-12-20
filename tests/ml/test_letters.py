"""Choosing real letters from authorities (ml/datasets/letters.py), on made-up pages."""

import hashlib
import json

import numpy as np
import pytest

from ml.datasets import letters as L
from ml.evaluation import external_eval, external_report

REGISTER = """<table><tr><th>Namn</th><th>Organisationsnr</th></tr>
<tr><th><input placeholder="Namn"></th></tr>
<tr><td>Boverket</td><td>202100-0000</td></tr>
<tr><td>Affärsverket svenska kraftnät</td><td>202100-0001</td></tr>
<tr><td>Länsstyrelsen i Skåne l&#228;n</td><td>202100-0002</td></tr>
</table>"""

PAGE = """<h1>Remiss av en promemoria</h1>
<h2>Remissinstanser:</h2><a href="/contentassets/a/remissinstanser.pdf">Remissinstanser (pdf 50 kB)</a>
<h2>Remissvar:</h2><ul>
<li><a href="/contentassets/a/boverket.pdf">Boverket.PDF (pdf 113 kB)</a></li>
<li><a href="/contentassets/a/byggforetagen.pdf">Byggföretagen.PDF (pdf 170 kB)</a></li>
<li><a href="/contentassets/a/boverket-bilaga.pdf">Boverket.PDF (pdf 20 kB)</a></li>
<li><a href="https://example.com/x.pdf">Elsewhere.pdf</a></li>
<li><a href="/remisser/annan-sida/">Not a PDF</a></li>
</ul><h2>Genväg</h2><a href="/contentassets/a/later.pdf">Later.pdf</a>"""


def test_the_register_gives_names_and_skips_header_rows():
    assert L.register_names(REGISTER) == ["Boverket", "Affärsverket svenska kraftnät", "Länsstyrelsen i Skåne län"]


def test_names_compare_without_case_dashes_or_the_pdf_suffix():
    assert L.normalize_name("Affärsverket Svenska  kraftnät.PDF (pdf 300 kB)") == "affärsverket svenska kraftnät"
    assert L.normalize_name("Västra Götaland – region") == L.normalize_name("västra götaland - REGION")


def test_only_consultations_of_the_planned_years_are_listed():
    sitemap = "".join(f"<url><loc>{u}</loc></url>" for u in (
        "https://www.regeringen.se/remisser/2020/12/a/",
        "https://www.regeringen.se/remisser/2021/01/b/",
        "https://www.regeringen.se/remisser/2025/12/c/",
        "https://www.regeringen.se/remisser/2026/01/d/",
        "https://www.regeringen.se/remisser/2023/05/e/bilaga/",
        "https://www.regeringen.se/pressmeddelanden/2023/05/f/",
    ))
    assert L.consultations(sitemap) == ["https://www.regeringen.se/remisser/2021/01/b/",
                                        "https://www.regeringen.se/remisser/2025/12/c/"]


def test_responses_are_the_pdfs_under_remissvar_one_per_sender_on_the_site():
    found = L.responses("c1", PAGE)
    assert [(r.sender, r.url) for r in found] == [
        ("Boverket", "https://www.regeringen.se/contentassets/a/boverket.pdf"),
        ("Byggföretagen", "https://www.regeringen.se/contentassets/a/byggforetagen.pdf"),
    ]
    assert L.responses("c1", "<h2>Remissinstanser:</h2><a href='/x.pdf'>x</a>") == []


def test_only_https_on_the_two_sites_is_allowed():
    assert L.allowed("https://www.regeringen.se/contentassets/a.pdf")
    assert L.allowed("https://myndighetsregistret.scb.se/Myndighet/HamtaMynd")
    assert not L.allowed("http://www.regeringen.se/a.pdf")
    assert not L.allowed("https://www.regeringen.se.example.com/a.pdf")
    assert not L.allowed("file:///etc/passwd")


def _responses(sender, n):
    return [L.Response(f"https://www.regeringen.se/remisser/2022/01/c{i:02d}/",
                       f"https://www.regeringen.se/contentassets/{i}/{sender}.pdf", sender) for i in range(n)]


def test_only_authorities_on_the_register_are_chosen_at_most_five_each():
    found = _responses("Boverket", 12) + _responses("Byggföretagen", 3) + _responses("Skatteverket", 2)
    chosen = L.choose(found, {"boverket", "skatteverket"})
    assert set(chosen) == {"boverket", "skatteverket"}
    assert len(chosen["boverket"]) == L.MAX_PER_SENDER and len(chosen["skatteverket"]) == 2


def test_an_authoritys_choice_does_not_depend_on_the_others():
    alone = L.choose(_responses("Boverket", 12), {"boverket"})
    together = L.choose(_responses("Boverket", 12) + _responses("Skatteverket", 9), {"boverket", "skatteverket"})
    assert alone["boverket"] == together["boverket"]


def test_a_quarter_of_the_authorities_is_held_out_the_same_way_each_time():
    names = [f"myndighet {i}" for i in range(40)]
    held_out = L.held_out_senders(names)
    assert len(held_out) == 10 and held_out <= set(names)
    assert L.held_out_senders(list(reversed(names))) == held_out


# --- loading for the evaluation, with made-up files --------------------------------------

def _letter(sender, split, blob, name):
    return {"sender": sender.casefold(), "link_text": sender, "split": split,
            "file": f"pdf/{name}.pdf", "sha256": hashlib.sha256(blob).hexdigest()}


def _data(tmp_path, ocr_text="Yttrande\nBoverket"):
    root = tmp_path / "letters"
    (root / "pdf").mkdir(parents=True)
    files = {"a": b"%PDF a", "b": b"%PDF b", "c": b"%PDF a", "d": b"%PDF d"}
    for name, blob in files.items():
        (root / "pdf" / f"{name}.pdf").write_bytes(blob)
    manifest = {"test_senders": 2, "letters": [
        _letter("Boverket", "test", files["a"], "a"),
        _letter("Boverket", "test", files["b"], "b"),
        _letter("Boverket", "test", files["c"], "c"),  # the same file as a
        _letter("Skatteverket", "test", files["d"], "d"),
        _letter("Trafikverket", "train", b"%PDF t", "t"),
    ]}
    (root / "manifest.json").write_text(json.dumps(manifest))
    (root / "ocr").mkdir()
    header = {"kind": "header", "engine": "tesseract 5", "language": "eng+swe", "psm": 3,
              "reader": "ml.preprocessing.ocr.extract_pdf"}
    records = [{"doc": f"{n}.pdf", "sha256": hashlib.sha256(files[n]).hexdigest(),
                "pages": [{"text": ocr_text, "confidence": None, "method": "text_layer",
                           "words": [], "boxes": []}]} for n in ("a", "b", "d")]
    (root / "ocr" / "test.jsonl").write_text(
        "\n".join(json.dumps(r) for r in [header, *records]) + "\n")
    return tmp_path


def test_each_file_counts_once_in_manifest_order(tmp_path):
    letters, duplicates = L.split_letters(_data(tmp_path), "test")
    assert [x["file"] for x in letters] == ["pdf/a.pdf", "pdf/b.pdf", "pdf/d.pdf"]
    assert duplicates == 1


def test_label_samples_take_one_training_letter_per_sender_the_same_way_each_time(tmp_path,
                                                                                 monkeypatch):
    root = tmp_path / "letters"
    root.mkdir()
    letters = [_letter(f"Myndighet {i}", "train", f"%PDF {i}-{j}".encode(), f"{i}-{j}")
               for i in range(8) for j in range(3)]
    letters.append(_letter("Testverket", "test", b"%PDF t", "t"))
    (root / "manifest.json").write_text(json.dumps({"test_senders": 1, "letters": letters}))
    monkeypatch.setattr(L, "SAMPLES", {"development": 4, "check": 2})
    first = L.label_samples(tmp_path)
    assert first == L.label_samples(tmp_path)
    assert [len(v) for v in first.values()] == [4, 2]
    drawn = first["development"] + first["check"]
    assert len({x["sender"] for x in drawn}) == 6
    assert all(x["split"] == "train" for x in drawn)


def test_the_second_check_sample_takes_senders_the_first_draw_left(tmp_path, monkeypatch):
    root = tmp_path / "letters"
    root.mkdir()
    letters = [_letter(f"Myndighet {i}", "train", f"%PDF {i}-{j}".encode(), f"{i}-{j}")
               for i in range(10) for j in range(2)]
    (root / "manifest.json").write_text(json.dumps({"test_senders": 0, "letters": letters}))
    monkeypatch.setattr(L, "SAMPLES", {"development": 4, "check": 2})
    monkeypatch.setattr(L, "SECOND_CHECK", 3)
    first = {x["sender"] for v in L.label_samples(tmp_path).values() for x in v}
    second = L.second_check_sample(tmp_path)
    assert second == L.second_check_sample(tmp_path)
    assert len({x["sender"] for x in second}) == 3
    assert not first & {x["sender"] for x in second}


def test_a_file_that_is_not_the_pinned_one_is_refused(tmp_path):
    data = _data(tmp_path)
    (data / "letters" / "pdf" / "b.pdf").write_bytes(b"%PDF changed")
    with pytest.raises(ValueError, match="pinned"):
        L.documents(data, "test")


def test_the_gold_is_the_type_and_the_sender_as_the_site_names_it(tmp_path):
    split = L.load(_data(tmp_path))
    assert [d.label for d in split.test] == ["correspondence"] * 3
    assert [d.fields for d in split.test] == [{"sender": "Boverket"}] * 2 + [
        {"sender": "Skatteverket"}]
    assert [d.group for d in split.test] == ["boverket", "boverket", "skatteverket"]
    summary = split.manifest["test"]
    assert (summary["n"], summary["senders"], summary["duplicate_files"]) == (3, 2, 1)
    assert summary["pages"] == {"text_layer": 3}


def _gold(data, rows):
    path = data / "letters" / "gold" / "test.jsonl"
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


GOLD_ROWS = [
    {"doc": "a.pdf", "fields": {"letter_date": "2024-05-02", "reference_number": "Dnr 1-24",
                                "subject": "Yttrande över promemorian"}, "excluded": {}},
    {"doc": "b.pdf", "fields": {"letter_date": "2024-06-01", "subject": "Remissvar"},
     "excluded": {"reference_number": "ambiguous"}},
    {"doc": "d.pdf", "fields": {"reference_number": "2024/7", "subject": "Svar"},
     "excluded": {"letter_date": "not shown on the first page"}},
]


def test_hand_labels_join_the_sender_and_left_out_fields_are_counted(tmp_path):
    data = _data(tmp_path)
    _gold(data, GOLD_ROWS)
    split = L.load(data)
    assert split.test[0].fields == {"sender": "Boverket", **GOLD_ROWS[0]["fields"]}
    assert split.test[1].excluded == {"reference_number": "ambiguous"}
    summary = split.manifest["test"]
    assert summary["excluded"] == {"letter_date: not shown on the first page": 1,
                                   "reference_number: ambiguous": 1}
    labels = summary["hand_labels"]
    assert labels["gold"] == {"letter_date": 2, "reference_number": 2, "subject": 3}
    blob = (data / "letters" / "gold" / "test.jsonl").read_bytes()
    assert labels["sha256"] == hashlib.sha256(blob).hexdigest()
    assert "AI assistant" in labels["labeller"]


def test_without_hand_labels_only_the_sender_is_known(tmp_path):
    split = L.load(_data(tmp_path))
    assert "hand_labels" not in split.manifest["test"]
    assert split.manifest["test"]["excluded"] == {}


@pytest.mark.parametrize("rows, match", [
    (GOLD_ROWS[:2], "doesn't cover"),
    (GOLD_ROWS + GOLD_ROWS[:1], "twice"),
    ([GOLD_ROWS[0], {**GOLD_ROWS[1], "excluded": {}}, GOLD_ROWS[2]], "once"),
    ([GOLD_ROWS[0], {**GOLD_ROWS[1], "excluded": {"subject": "ambiguous",
                                                  "reference_number": "ambiguous"}},
      GOLD_ROWS[2]], "once"),
])
def test_hand_labels_that_miss_a_letter_or_a_field_are_refused(tmp_path, rows, match):
    data = _data(tmp_path)
    _gold(data, rows)
    with pytest.raises(ValueError, match=match):
        L.load(data)


def test_a_reading_of_other_files_is_refused(tmp_path):
    data = _data(tmp_path)
    path = data / "letters" / "ocr" / "test.jsonl"
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:-1]) + "\n")
    with pytest.raises(ValueError, match="doesn't cover"):
        L.load(data)


def test_intervals_by_group_resample_whole_groups():
    # One group all right, one all wrong: resampling groups spreads far wider than documents.
    hits = [True] * 5 + [False] * 5
    groups = ["a"] * 5 + ["b"] * 5
    lo, hi = external_eval._group_ci(hits, groups)
    assert lo == 0.0 and hi == 1.0
    assert external_eval._group_ci([], []) is None


class _Classifier:
    labels = ["correspondence", "invoice"]

    def predict_proba(self, texts):
        return np.array([[0.99, 0.01] for _ in texts])


def test_the_letters_report_shows_pages_and_intervals_by_sender(tmp_path):
    from ml.extraction.extractor import RuleBasedExtractor

    data = _data(tmp_path)
    split = L.load(data)
    results = external_eval.evaluate(split.test, _Classifier(), RuleBasedExtractor(),
                                     {"classification": 0.971, "field": 0.475}, ("sender",),
                                     group_intervals=True)
    assert results["group_intervals"]["groups"] == 2
    report = {
        "source": {**L.source(data).__dict__},
        "split": {"description": "test letters", "name": "test", "n": 3, "excluded": {},
                  "manifest": split.manifest},
        "model": {"name": "document-classifier", "version": "9.9.9", "dataset_version": "x",
                  "extractor_version": "rules-x", "thresholds": {}},
        "label": "correspondence", "results": results,
    }
    text = external_report.render(report)
    assert "Hand labels" not in text
    assert "3 read from the PDF's text layer, 0 by Tesseract" in text
    assert "## Intervals by sender" in text
    assert "## Results per sender" in text
    assert "rate is below 77.6%" in text  # 1 - 0.05 ** (1 / 2)


def test_the_report_scores_and_names_the_hand_labels(tmp_path):
    from ml.extraction.extractor import RuleBasedExtractor

    data = _data(tmp_path, ocr_text="Yttrande\nBoverket\nDatum 2024-05-02")
    _gold(data, GOLD_ROWS)
    split = L.load(data)
    fields = ("sender", *L.GOLD_FIELDS)
    results = external_eval.evaluate(split.test, _Classifier(), RuleBasedExtractor(),
                                     {"classification": 0.971, "field": 0.475}, fields,
                                     group_intervals=True)
    ext = results["extraction_given_type"]["fields"]
    assert ext["letter_date"]["gold"] == 2 and ext["subject"]["gold"] == 3
    report = {
        "source": {**L.source(data).__dict__},
        "split": {"description": "test letters", "name": "test", "n": 3,
                  "excluded": split.manifest["test"]["excluded"], "manifest": split.manifest},
        "model": {"name": "document-classifier", "version": "9.9.9", "dataset_version": "x",
                  "extractor_version": "rules-x", "thresholds": {}},
        "label": "correspondence", "results": results,
    }
    text = external_report.render(report)
    assert "- **Hand labels:** by the AI assistant" in text
    assert "`letter_date` 2, `reference_number` 2, `subject` 3" in text
    assert "| `reference_number: ambiguous` | 1 |" in text
    assert "`subject` found correctly" in text
