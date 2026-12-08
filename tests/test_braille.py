"""Braille translation and BRF formatting (findings C5 and C6)."""

import louis
import pytest

import pipeline as P

SAMPLES = [
    "The technology exists and the need is urgent.",
    "Dr. Smith spoke at 3:45 PM about the 2026 plans, with 42% growth!",
    'Question: "What is next?" Answer: braille displays (40 cells) and embossers.',
    "Contact test@example.com; the cost is $0.50 per hour.",
    "Unified English Braille (UEB) is used in the United States since 2016.",
]

# liblouis's default display table prints a few cells with the lower-case
# twins of North American Braille ASCII; both name the same dots.
LOWER_TWINS = str.maketrans({"`": "@", "{": "[", "|": "\\", "}": "]", "~": "^"})


def norm(ascii_braille: str) -> str:
    return ascii_braille.translate(LOWER_TWINS).upper()


@pytest.mark.parametrize("table", sorted(P.BRAILLE_TABLES))
@pytest.mark.parametrize("text", SAMPLES)
def test_ascii_matches_liblouis(table, text):
    """Our Unicode-to-ASCII path gives the same cells liblouis prints directly."""
    result = P.text_to_braille(text, table)
    direct = louis.translateString([P.BRAILLE_TABLES[table]], text)
    assert norm(result["braille_ascii"]) == norm(direct)


@pytest.mark.parametrize("table", sorted(P.BRAILLE_TABLES))
def test_unicode_output_is_braille(table):
    """The .brl text holds only Unicode braille cells and line breaks (C6)."""
    result = P.text_to_braille(" ".join(SAMPLES), table)
    for ch in result["braille_unicode"]:
        assert ch == "\n" or 0x2800 <= ord(ch) <= 0x283F, repr(ch)


def test_paragraphs_survive_translation():
    """Blank-line paragraph breaks and single line breaks are kept (C5)."""
    text = "First paragraph here.\n\nSecond paragraph.\n1. Item one\n2. Item two"
    out = P.text_to_braille(text, "ueb_grade2")["braille_unicode"]
    paragraphs = out.split("\n\n")
    assert len(paragraphs) == 2
    assert len(paragraphs[1].split("\n")) == 3


def test_extra_whitespace_is_normalised():
    out = P.text_to_braille("  One   two \r\n\r\n\r\n  three  ", "ueb_grade1")
    assert out["braille_unicode"].count("\n\n") == 1
    assert "  " not in out["braille_ascii"]


def test_empty_text():
    out = P.text_to_braille("   ", "ueb_grade2")
    assert out["braille_unicode"] == "" and out["braille_ascii"] == ""


def test_dots_seven_and_eight_are_dropped():
    # Dots 1 and 7 (U+2841) become dot 1, which is "a".
    assert P.unicode_braille_to_ascii("⡁⠀⠁") == "a a"


def test_unknown_table_falls_back_to_grade2():
    assert P.text_to_braille("hello", "nope")["table_used"] == "en-ueb-g2.ctb"


def test_brf_layout():
    long_text = "\n\n".join(
        " ".join(["Braille readers follow summaries line by line."] * 6) for _ in range(12)
    )
    ascii_braille = P.text_to_braille(long_text, "ueb_grade2")["braille_ascii"]
    brf = P.format_brf(ascii_braille)
    pages = brf.split("\f")
    assert len(pages) > 1
    for page in pages:
        lines = page.split("\n")
        assert len(lines) <= P.BRF_PAGE_LENGTH
        assert lines[0] != "", "a page never starts with a blank line"
        assert all(len(line) <= P.BRF_LINE_LENGTH for line in lines)
    # Exactly one blank line between paragraphs, never two in a row.
    assert "\n\n\n" not in brf
    brf.encode("ascii")  # BRF must be pure ASCII


def test_brf_keeps_paragraph_breaks():
    ascii_braille = P.text_to_braille("One.\n\nTwo.\n\nThree.", "ueb_grade1")["braille_ascii"]
    assert P.format_brf(ascii_braille).split("\n") == [",one4", "", ",two4", "", ",three4"]
