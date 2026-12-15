import io

import joblib

from ml.classification.baseline import TextClassifier
from ml.classification.vocabulary import (
    NAME_FIELDS,
    approved_names,
    excluded_terms,
    name_like_tokens,
    names_in_vocabulary,
)
from ml.datasets.synthetic import LABELS
from ml.extraction.extractor import RuleBasedExtractor

CONTRACT = ("This agreement is made between the parties. Signed by: Zorblat Quindle, "
            "Chief Executive Officer. Notices to zorblat.quindle@example.com. "
            "Each party shall perform the agreement in good faith.")


def test_words_not_written_in_lower_case_often_enough_are_name_like():
    plain = "The agreement is binding on each party; the parties agree. " * 3
    names = name_like_tokens([CONTRACT, plain, "Lower-case once: quindle. Twice: zorblat zorblat."])
    assert {"zorblat", "quindle", "signed", "notices"} <= names
    assert {"example", "com"} <= names  # from the email address
    # Written as a plain lower-case word at least three times: an ordinary word, kept.
    assert not {"agreement", "binding", "the", "party", "parties", "each"} & names


def test_lower_case_inside_an_identifier_does_not_count():
    texts = [f"Ref jdoe{i}/quindle-{i} filed." for i in range(5)] + ["Quindle signed."]
    assert "quindle" in name_like_tokens(texts)


def test_a_term_is_excluded_unless_the_synthetic_text_has_it():
    excluded = excluded_terms([CONTRACT] * 3, ["Invoice signed by the supplier."], (1, 2))
    assert {"zorblat", "quindle", "zorblat quindle", "by zorblat"} <= excluded
    assert "signed" not in excluded  # synthetic text uses it
    assert "agreement" not in excluded


def _texts(n):
    contracts = [CONTRACT.replace("good faith", f"good faith clause {i}") for i in range(n)]
    invoices = [f"Invoice number {i}. Total amount due to the supplier. Pay by bank transfer."
                for i in range(n)]
    return contracts + invoices, ["contract"] * n + ["invoice"] * n


def test_excluded_terms_are_not_in_the_model_file():
    texts, labels = _texts(6)
    exclude = excluded_terms(texts[:6], texts[6:], (1, 2))
    clf, _ = TextClassifier.train(texts, labels, calibrate=False, exclude_terms=exclude)
    word = clf.model.steps[0][1].transformer_list[0][1]
    assert not exclude & set(word.vocabulary_)
    assert "agreement" in word.vocabulary_
    buffer = io.BytesIO()
    joblib.dump(clf, buffer)
    assert b"quindle" not in buffer.getvalue()
    assert clf.predict(texts[0])[0] == "contract"


def test_without_exclusions_the_vocabulary_is_unchanged():
    texts, labels = _texts(6)
    clf, _ = TextClassifier.train(texts, labels, calibrate=False)
    word = clf.model.steps[0][1].transformer_list[0][1]
    assert "quindle" in word.vocabulary_
    assert word.vocabulary is None  # chosen by the vectorizer, as before


def test_an_approved_name_is_kept_out_even_where_the_document_writes_it_in_lower_case():
    texts = ["the certificate is for wrenna moss and the office of housing. number of days"] * 4
    synthetic = ["the number of the moss office is in the office of the moss"] * 4
    assert "wrenna" not in excluded_terms(texts, synthetic, (1, 2))  # the spelling alone
    names = approved_names([{"patient_name": "Wrenna Moss", "sender": "Office of Housing",
                             "subject": "days", "vendor_name": None}])
    assert names == ["Wrenna Moss", "Office of Housing"]
    excluded = excluded_terms(texts, synthetic, (1, 2), names)
    assert {"wrenna", "for wrenna", "wrenna moss", "housing", "of housing"} <= excluded
    # Ordinary words of the synthetic text stay usable, also next to other words.
    assert not {"moss", "of", "of days", "office of", "moss and"} & excluded


def test_a_known_name_of_ordinary_words_is_kept_out_as_a_whole():
    texts = ["sent by green office today"] * 4
    synthetic = ["a green letter from the office"] * 4
    excluded = excluded_terms(texts, synthetic, (1, 2), ["Green Office"])
    assert "green office" in excluded and "office today" not in excluded


def test_every_extracted_name_is_a_name_field():
    fields = {f for label in LABELS for f in RuleBasedExtractor().field_names(label)}
    assert {f for f in fields if f.endswith("_name") or f.startswith("party_") or f == "sender"
            } == set(NAME_FIELDS)


def test_swedish_names_are_found_in_a_vocabulary():
    found = names_in_vocabulary({"åsa öberg", "erik lind"}, ["Name: Åsa Öberg\nName: Erik Lind\n"])
    assert found["likely_person_names"] == 2
