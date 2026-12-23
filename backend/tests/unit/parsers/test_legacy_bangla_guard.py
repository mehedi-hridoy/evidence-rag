"""#144: NFC before offsets, and the Bijoy/SutonnyMJ guard (no false positives on English)."""

import unicodedata
from pathlib import Path

import anyio
import pytest
from fakes import make_pdf

from evidencerag.adapters.parsers import markdown, pdf, text
from evidencerag.adapters.parsers.common import (
    check_fonts,
    is_legacy_font,
    looks_like_legacy_text,
)
from evidencerag.domain.document import LegacyBangla, ParseRejected

BIJOY = "Avwg †Zvgv‡K fvjevwm| Avgvi †mvbvi evsjv, Avwg †Zvgvq fvjevwm| Avgvi †`‡ki gvwU"
UNICODE_BN = "আমি তোমাকে ভালোবাসি। আমার সোনার বাংলা, আমি তোমায় ভালোবাসি।"
ENGLISH = "The quick brown fox jumps over the lazy dog. Café déjà vu, naïve © 2024 ±5° « »."
REPO = Path(__file__).resolve().parents[4]


def test_bijoy_sample_is_detected_and_english_unicode_bangla_are_not() -> None:
    assert looks_like_legacy_text(BIJOY * 2)
    assert not looks_like_legacy_text(UNICODE_BN)
    assert not looks_like_legacy_text(ENGLISH)
    assert not looks_like_legacy_text("")
    assert not looks_like_legacy_text("† ‡")  # too few marks


def test_corpus_markdown_is_not_flagged() -> None:
    corpus = (REPO / "docs/corpus/fastapi.md").read_text(encoding="utf-8")
    assert not looks_like_legacy_text(corpus)
    markdown.parse(corpus.encode())


@pytest.mark.parametrize(
    ("name", "legacy"),
    [
        ("SutonnyMJ", True),
        ("ABCDEF+SutonnyMJ-Bold", True),
        ("Bijoy", True),
        ("RupaliMJ", False),  # a bare MJ suffix is not a signal
        ("HGMJ-Regular", False),
        ("Helvetica-BoldMJ", False),
        ("Helvetica", False),
        ("ABCDEF+TimesNewRomanPSMT", False),
        ("NotoSansBengali-Regular", False),
        ("Kalpurush", False),
    ],
)
def test_font_names(name: str, legacy: bool) -> None:
    assert is_legacy_font(name) is legacy


def test_pdf_with_sutonnymj_font_is_rejected() -> None:
    with pytest.raises(LegacyBangla, match="legacy non-Unicode"):
        pdf.parse(make_pdf([BIJOY.replace("(", "").replace(")", "")], base_font="SutonnyMJ"))


def test_pdf_english_and_helvetica_accepted() -> None:
    doc = pdf.parse(make_pdf(["Hello world, this is plain English text."]))
    assert doc.text.startswith("Hello world")


def test_legacy_bangla_is_a_parse_rejected() -> None:
    assert issubclass(LegacyBangla, ParseRejected)


@pytest.mark.parametrize("parse", [text.parse, markdown.parse])
def test_text_parsers_reject_bijoy_and_accept_unicode_bangla_and_english(parse) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(LegacyBangla):
        parse((BIJOY * 3).encode())
    assert parse(UNICODE_BN.encode()).text == UNICODE_BN
    assert parse(ENGLISH.encode()).text == ENGLISH


def test_nfc_applied_and_offsets_round_trip_markdown() -> None:
    decomposed = unicodedata.normalize("NFD", "# Café\nnaïve body\n## Ünder\nmore")
    assert decomposed != unicodedata.normalize("NFC", decomposed)
    doc = markdown.parse(decomposed.encode())
    assert doc.text == unicodedata.normalize("NFC", decomposed)
    assert [doc.text[s.start : s.end].split("\n", 1)[0] for s in doc.sections] == [
        "# Café",
        "## Ünder",
    ]
    assert doc.sections[-1].end == len(doc.text)


def test_nfc_text_parser() -> None:
    doc = text.parse("é".encode())
    assert doc.text == "é"
    assert doc.sections[0].end == 1


def test_font_name_alone_triggers_the_guard() -> None:
    with pytest.raises(LegacyBangla):
        pdf.parse(make_pdf(["Plain looking ascii words here"], base_font="ABCDEF+SutonnyMJ"))


def test_ingest_maps_the_guard_to_its_own_error_code() -> None:
    from evidencerag.interfaces.api.errors import _SERVICE_STATUS
    from evidencerag.interfaces.parsers import PARSERS
    from evidencerag.services.errors import LegacyBanglaEncoding
    from evidencerag.services.ingest import _parse
    from evidencerag.services.parse_queue import ParseQueue

    with pytest.raises(LegacyBanglaEncoding, match="convert it to Unicode") as info:
        anyio.run(_parse, "b.txt", (BIJOY * 3).encode(), PARSERS[".txt"], ParseQueue())
    assert info.value.code == "legacy_bangla_encoding"
    assert _SERVICE_STATUS[LegacyBanglaEncoding] == 422


def test_real_bangla_in_a_sutonny_named_font_is_accepted() -> None:
    check_fonts(("ABCDEF+SutonnyOMJ", ch) for ch in UNICODE_BN)  # no raise


def test_latin_glyphs_in_a_legacy_font_are_rejected() -> None:
    with pytest.raises(LegacyBangla):
        check_fonts(("SutonnyMJ", ch) for ch in "Avgvi evsjv")


def test_mj_named_latin_font_with_english_is_accepted() -> None:
    doc = pdf.parse(make_pdf(["Normal English text in an MJ font"], base_font="HGMJ-Regular"))
    assert doc.text.startswith("Normal English")


def test_short_page_with_footnote_daggers_is_not_rejected_per_page() -> None:
    title = "Report \u2020\u2021\u2020\u2021\u2020\u2021\u2020"  # 7 marks in a short page
    assert not looks_like_legacy_text(title)  # no Bijoy words, so not legacy even alone
    body = " ".join(["ordinary english words about retrieval"] * 40)
    doc = pdf.parse(make_pdf([title, body]))
    assert "retrieval" in doc.text


_ACCEPT = {
    "footnotes": "Results are shown in Table 2.\nSmith\u2020 and Jones\u2021 agree.\n"
    "\u2020 See appendix. \u2021 Fig. 2\u2021 omitted. \u2020Note: preliminary. "
    "\u2021Revised. Brown\u2020, Lee\u2021, Kim\u2020, Roe\u2021, Wu\u2020.",
    "authors": "Ann Lee\u2020, Bo Kim\u2021, Cy Roe\u2020\u2021\n\u2020 MIT \u2021 Stanford\n"
    "\u2020\u2020 Equal contribution\n",
    "french": "Le c\u0153ur et l\u2019\u0153uvre: \u0153il, s\u0153ur, b\u0153uf, m\u0153urs, "
    "v\u0153ux, \u0153uf, man\u0153uvre, ch\u0153ur.",
    "czech": "\u0160koda \u0160kolsk\u00fd \u0160\u00e1rka \u0160pan\u011blsko "
    "\u0160tefan \u0160ibenice \u0160umava \u0160peky.",
    "table": "a \u2030 b \u2030 c \u2030 d \u2030 e \u2030 f \u2030 g \u2030\n12\u2030 5\u2030 "
    "3\u2030 7\u2030 9\u2030 1\u2030",
}


@pytest.mark.parametrize("name", list(_ACCEPT))
@pytest.mark.parametrize("parse", [text.parse, markdown.parse])
def test_short_documents_with_symbols_are_accepted(name: str, parse) -> None:  # type: ignore[no-untyped-def]
    assert not looks_like_legacy_text(_ACCEPT[name])
    parse(_ACCEPT[name].encode())


def test_bijoy_paragraph_inside_english_document_is_rejected() -> None:
    english = "\n".join(["This is an ordinary English sentence about retrieval."] * 30)
    doc = english + "\n" + BIJOY + "\n" + BIJOY + "\n" + english
    assert looks_like_legacy_text(doc)
    with pytest.raises(LegacyBangla):
        text.parse(doc.encode())


def test_bengali_glyphs_in_legacy_font_below_one_percent_rule() -> None:
    mixed = [("SutonnyMJ", c) for c in "Avgvi evsjv"] + [("SutonnyMJ", c) for c in UNICODE_BN]
    check_fonts(mixed)  # >1% real Bengali: not legacy
