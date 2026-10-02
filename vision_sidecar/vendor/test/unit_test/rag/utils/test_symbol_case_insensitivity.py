"""Pinning tests: symbol-map handling is case-insensitive everywhere.

Documents emphasize terms by writing them ENTIRELY IN CAPITALS, and case
variants of one spelling are one form, never two aliases. This must hold at
every consumer — query expansion, answer annotation, gap-probe grounding, and
GraphRAG canonicalization. The single deliberate exception: one-letter
non-ASCII glyph pairs (Ω vs ω) stay case-sensitive because they are distinct
mathematical concepts.
"""

from rag.utils import symbol_lexicon
from rag.utils.corpus_coverage import ground_rank
from rag.utils.symbol_lexicon import SymbolLexicon


def _lexicon() -> SymbolLexicon:
    lex = SymbolLexicon()
    lex.add_domain(
        "tcm",
        {
            "schema_version": 2,
            "concepts": {
                "du_mai": {
                    "forms": ["governing vessel", "governor vessel", "督脉"],
                    "primary_symbol": "督脉",
                },
            },
        },
    )
    return lex


def test_expand_query_matches_all_caps_emphasis():
    lex = _lexicon()
    expanded = lex.expand_query("What is the GOVERNING VESSEL?", {"tcm"})
    assert "督脉" in expanded


def test_annotate_anchors_on_all_caps_surface_without_rewriting_it():
    lex = _lexicon()
    out = lex.annotate("The GOVERNING VESSEL runs along the spine.", {"tcm"})
    assert out.startswith("The GOVERNING VESSEL (")
    assert "督脉" in out


def test_canonical_concept_resolves_any_casing(monkeypatch):
    lex = _lexicon()
    monkeypatch.setattr(symbol_lexicon, "get_symbol_lexicon", lambda: lex)
    assert lex.canonical_concept("GOVERNING VESSEL", {"tcm"}) == "du_mai"
    assert lex.canonical_concept("Governing Vessel", {"tcm"}) == "du_mai"
    assert lex.canonical_display_name("DU_MAI", {"tcm"}) == "Du Mai"


def test_ground_rank_matches_all_caps_chunk_content():
    chunks = [{"content": "THE GOVERNING VESSEL IS ONE OF THE EIGHT VESSELS."}]
    rank, term, _branch = ground_rank(chunks, ["governing vessel"])
    assert (rank, term) == (1, "governing vessel")
    # and the reverse: a caps term from map data still grounds lowercase text
    rank, term, _branch = ground_rank([{"content": "the governing vessel"}], ["GOVERNING VESSEL"])
    assert rank == 1


def test_one_letter_glyph_pairs_keep_case():
    lex = SymbolLexicon()
    lex.add_domain(
        "math",
        {
            "schema_version": 2,
            "concepts": {
                "omega_upper": {"forms": ["Ω"], "primary_symbol": "Ω"},
                "omega_lower": {"forms": ["ω"], "primary_symbol": "ω"},
            },
        },
    )
    assert lex.canonical_concept("Ω", {"math"}) == "omega_upper"
    assert lex.canonical_concept("ω", {"math"}) == "omega_lower"
    rank, _, _b = ground_rank([{"content": "angular frequency ω"}], ["Ω"])
    assert rank == 0  # Ω must NOT match ω
