"""Pinning tests: build_symbol_hints is domain-scoped and fails closed.

The same glyph may name different concepts in different domains (△ is a trine
in astrology and a triangle in math). Hints must resolve within the KB's
resolved domains only, stay silent on within-scope ambiguity, and never hint
ASCII notation from a character-level scan.
"""

from rag.utils import symbol_lexicon
from rag.utils.symbol_classifier import build_symbol_hints
from rag.utils.symbol_lexicon import SymbolLexicon


def _lexicon() -> SymbolLexicon:
    lex = SymbolLexicon()
    lex.add_domain(
        "astrology",
        {
            "schema_version": 2,
            "concepts": {
                "trine": {"forms": ["△"], "primary_symbol": "△"},
                "pallas": {"forms": ["p"], "primary_symbol": "p"},
                "saturn": {"forms": ["♄"], "primary_symbol": "♄"},
            },
            "skip_format": ["♄"],
        },
    )
    lex.add_domain(
        "math",
        {
            "schema_version": 2,
            "concepts": {
                "triangle": {"forms": ["△"], "primary_symbol": "△"},
                "omega_upper": {"forms": ["Ω"], "primary_symbol": "Ω"},
            },
        },
    )
    return lex


def _patch(monkeypatch):
    lex = _lexicon()
    monkeypatch.setattr(symbol_lexicon, "get_symbol_lexicon", lambda: lex)
    return lex


def test_no_resolved_domain_means_no_hints(monkeypatch):
    _patch(monkeypatch)
    assert build_symbol_hints("a △ aspect") == ""
    assert build_symbol_hints("a △ aspect", None) == ""


def test_glyph_resolves_per_active_domain(monkeypatch):
    _patch(monkeypatch)
    astro = build_symbol_hints("a △ aspect", {"astrology"})
    math = build_symbol_hints("a △ shape", {"math"})
    assert "△ = Trine" in astro
    assert "△ = Triangle" in math


def test_within_scope_ambiguity_fails_closed(monkeypatch):
    _patch(monkeypatch)
    hints = build_symbol_hints("△ and Ω", {"astrology", "math"})
    assert "△" not in hints
    assert "Ω = Omega Upper" in hints


def test_ascii_notation_never_hinted_from_char_scan(monkeypatch):
    _patch(monkeypatch)
    assert build_symbol_hints("the p aspect", {"astrology"}) == ""


def test_skip_format_glyph_stays_silent(monkeypatch):
    _patch(monkeypatch)
    assert build_symbol_hints("♄ returns", {"astrology"}) == ""
