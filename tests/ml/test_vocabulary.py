import io

import joblib

from ml.classification.baseline import TextClassifier
from ml.classification.vocabulary import excluded_terms, name_like_tokens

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
