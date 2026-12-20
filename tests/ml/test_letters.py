"""Choosing real letters from authorities (ml/datasets/letters.py), on made-up pages."""

from ml.datasets import letters as L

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
