"""A receipt's shop compared with the shops approved before (app/workflows/known_shops.py). Every name
here is made up. Who may see which name is covered in tests/integration/test_known_shops.py."""

import time

import pytest

from app.workflows import known_shops
from app.workflows.known_shops import find
from ml.extraction import receipts

KIOSK = "Hittepå Kiosk AB"
BELOW = "\nExempelgatan 1\n123 45 Exempelstad\nBulle 21.50\nKaffe 15.25\nTOTAL 36.75"


def name(top: str, *approved: str, read: str | None = None) -> str | None:
    found = find(top + BELOW, approved, read)
    return found.name if found else None


@pytest.mark.parametrize("top", [
    "Hittepå Kiosk AB", "HITTEPÅ KIOSK AB", "Hlttepå Kiosk AB",  # one letter of 14
    "Hittepå Kisk AB", "Hittepå Kiiosk AB",  # one lost, one too many
    "** Hittepå\nKiosk AB **", "Välkommen till\nHittepå Kiosk AB",
])
def test_an_approved_name_with_a_tenth_misread_is_found(top):
    assert name(top, "Annan Butik AB", KIOSK) == KIOSK


@pytest.mark.parametrize("top", [
    "Hlttepå Kiesk AB",  # two letters of 14
    "Påhittad Kiosk AB", "",
])
def test_a_name_with_more_misread_is_not(top):
    assert name(top, KIOSK) is None


def test_a_long_ending_does_not_make_two_shops_alike():
    # Two of 24 letters differ, but two of the 7 that tell the shops apart.
    assert name("KIOSKEN TRADING SDN BHD", "KIOSKAR TRADING SDN BHD") is None
    assert name("KIOSKEN TRADING SDN BHO", "KIOSKEN TRADING SDN BHD") == "KIOSKEN TRADING SDN BHD"


def test_the_place_is_where_the_page_has_it():
    text = "* * *\nVälkommen till Hlttepå\nKiosk AB, sedan 1999" + BELOW
    found = find(text, [KIOSK])
    assert text[found.start:found.end] == "Hlttepå\nKiosk AB"


def test_only_the_first_lines_count():
    lines = [f"rad nummer {word}" for word in ("ett", "två", "tre", "fyra", "fem")]
    assert find("\n".join([*lines[:4], KIOSK]), [KIOSK])
    assert find("\n".join([*lines, KIOSK]), [KIOSK]) is None


def test_the_lines_are_those_the_rules_read():
    assert (known_shops.TOP_LINES, known_shops.LONGEST_LINE) == (receipts.SHOP_LINES, receipts.MAX_LINE)


def test_two_names_that_fit_change_nothing():
    assert name("HITTEPA KIOSKEN X", "HITTEPA KIOSKEN Y", "HITTEPA KIOSKEN Z") is None
    # One is part of the other.
    assert name("HITTEPA KIOSKEN CENTRUM", "HITTEPA KIOSKEN", "HITTEPA KIOSKEN CENTRUM") == \
        "HITTEPA KIOSKEN CENTRUM"


def test_a_name_read_as_an_approved_one_stays():
    assert name("Hittepå Kiosk AB", KIOSK, read="HITTEPÅ KIOSK AB") is None


def test_the_newest_way_of_writing_counts():
    assert name("Hlttepå Kiosk AB", "HITTEPÅ KIOSK AB", KIOSK) == "HITTEPÅ KIOSK AB"


@pytest.mark.parametrize("short", ["Kiosken", "Hus Trading", "x" * 101, "", "—"])
def test_names_that_are_found_by_chance_are_not_compared(short):
    assert name(short, short) is None


def test_a_registration_number_is_not_part_of_the_name():
    assert name("HITTEPA KIOSK SDN BHD", "HITTEPA KIOSK SDN BHD (123456-X)") == "HITTEPA KIOSK SDN BHD"


def test_500_names_take_little_time():
    """Also when each of them could fit."""
    line = "hittepå kiosken i exempelstad vid stora torget och gamla bron mot norra stationen, öppet varje dag"
    names = [f"Hittepå Kiosken i Exempelstad {i:03d}x" for i in range(known_shops.MOST_NAMES)]
    started = time.perf_counter()
    find("\n".join([line] * 5), names)
    assert time.perf_counter() - started < 5
