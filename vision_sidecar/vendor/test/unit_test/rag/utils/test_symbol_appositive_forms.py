"""Pinning tests: canonicalization resolves appositive entity names.

Extractors gloss a name with its own alias — "ASCENDANT (ASC)", "SQUARE (90°
ASPECT)" — instead of writing the bare form. Exact-only lookup missed those, so
one concept entered the graph as several nodes (and, typed differently per
variant, entity resolution could not merge them either). The head outside the
parentheses is the entity; a parenthetical is a gloss. A parenthetical naming a
DIFFERENT concept is a qualifier, not a gloss, and must fail closed.
"""

from rag.utils.symbol_lexicon import SymbolLexicon

DOMAIN = "astrotest"


def _lexicon() -> SymbolLexicon:
    lex = SymbolLexicon()
    lex.add_domain(
        DOMAIN,
        {
            "schema_version": 2,
            "concepts": {
                "asc_angle": {"forms": ["ascendant", "asc", "rising sign"]},
                "MC": {"forms": ["midheaven", "medium coeli"]},
                "square_aspect": {"forms": ["square"]},
                "mars_planet": {"forms": ["mars", "♂"], "primary_symbol": "♂"},
                "aries_ruler": {"forms": ["ruler of aries"]},
                "leo_sign": {"forms": ["leo"]},
            },
        },
    )
    return lex


def test_gloss_repeating_the_concept_resolves():
    lex = _lexicon()
    assert lex.canonical_concept("ASCENDANT (ASC)", {DOMAIN}) == "asc_angle"
    assert lex.canonical_concept("ASC (ASCENDANT)", {DOMAIN}) == "asc_angle"
    assert lex.canonical_concept("Ascendant (Rising Sign)", {DOMAIN}) == "asc_angle"


def test_gloss_the_map_does_not_know_resolves_on_the_head():
    """"90° aspect" is not in the map; the head still identifies the entity."""
    lex = _lexicon()
    assert lex.canonical_concept("SQUARE (90° ASPECT)", {DOMAIN}) == "square_aspect"


def test_parenthetical_naming_another_concept_fails_closed():
    """A qualifier must not collapse two entities into one node."""
    lex = _lexicon()
    assert lex.canonical_concept("MARS (RULER OF ARIES)", {DOMAIN}) is None


def test_parenthetical_that_only_mentions_another_concept_fails_closed():
    """Exact-match-only would let one extra token defeat the guard, so
    "SUN (LEO)" and "SUN (LEO, 5TH HOUSE)" would resolve differently."""
    lex = _lexicon()
    assert lex.canonical_concept("MARS (LEO)", {DOMAIN}) is None
    assert lex.canonical_concept("MARS (LEO, 5TH HOUSE)", {DOMAIN}) is None
    assert lex.canonical_concept("MARS (IS RULER OF ARIES)", {DOMAIN}) is None


def test_glyph_ownership_counts_toward_id_ambiguity():
    """A concept's glyph is one of its forms: another map's id that writes the
    same glyph makes the id ambiguous, exactly like a colliding alias."""
    lex = _lexicon()
    lex.add_domain("glyphtest", {"schema_version": 2, "concepts": {"mars_planet_2": {"forms": ["ares", "♂"], "primary_symbol": "♂"}}})
    assert lex.canonical_concept("♂", {DOMAIN}) == "mars_planet"
    assert lex.canonical_concept("♂", {DOMAIN, "glyphtest"}) is None


def test_unresolvable_head_never_borrows_the_parenthetical():
    """"Transit of Mars" is not Mars; only the head may name the entity."""
    lex = _lexicon()
    assert lex.canonical_concept("TRANSIT (MARS)", {DOMAIN}) is None
    assert lex.canonical_concept("(MARS)", {DOMAIN}) is None


def test_exact_forms_and_fragments_are_unaffected():
    lex = _lexicon()
    assert lex.canonical_concept("ascendant", {DOMAIN}) == "asc_angle"
    assert lex.canonical_concept("mars square ascendant", {DOMAIN}) is None
    assert lex.canonical_concept("ASCENDANT (ASC)", None) is None


def test_short_concept_id_resolves_as_a_complete_name():
    """"MC" is 2 ASCII chars, so it is not a SCANNABLE surface and prose
    scanning never indexes it — but an extracted entity named exactly "MC" is a
    complete written form and must still collapse onto the concept."""
    lex = _lexicon()
    assert lex.canonical_concept("MC", {DOMAIN}) == "MC"
    assert lex.canonical_concept("midheaven", {DOMAIN}) == "MC"
    assert lex.canonical_concept("MC (MIDHEAVEN)", {DOMAIN}) == "MC"


def test_short_concept_id_stays_out_of_prose_scanning():
    """The exact-lookup widening must NOT make short ids matchable inside
    prose — that is what the scannability floor protects."""
    lex = _lexicon()
    assert "MC" not in lex.concepts_in_text("The MC hosted the show.", {DOMAIN})
    assert lex.expand_query("who is the MC", {DOMAIN}) == "who is the MC"


def test_id_key_claimed_by_two_concepts_fails_closed():
    """Two ids that normalize to one written key carry no information, exactly
    like an ambiguous surface — including the SAME id string in two maps, which
    names two different things (math's xi is ξ, TCM's is 細)."""
    lex = _lexicon()
    lex.add_domain("othertest", {"schema_version": 2, "concepts": {"m_c": {"forms": ["master of ceremonies"]}}})
    lex.add_domain("twintest", {"schema_version": 2, "concepts": {"MC": {"forms": ["master of ceremonies 2"]}}})
    assert lex.canonical_concept("MC", {DOMAIN, "othertest"}) is None
    assert lex.canonical_concept("MC", {DOMAIN, "twintest"}) is None
    assert lex.canonical_concept("MC", {DOMAIN}) == "MC"


def test_adding_a_domain_invalidates_the_warm_id_lookup():
    """The id view is derived from the maps like the scan index; leaving it warm
    after add_domain is fail-OPEN — a now-ambiguous id would keep resolving."""
    lex = _lexicon()
    assert lex.canonical_concept("MC", {DOMAIN}) == "MC"  # warms the cache
    lex.add_domain(DOMAIN, {"schema_version": 2, "concepts": {"master_of_ceremonies": {"forms": ["mc", "emcee"]}}})
    assert lex.canonical_concept("MC", {DOMAIN}) is None


def test_id_that_another_concept_writes_as_an_alias_fails_closed():
    """Ownership counts ALIASES too, not just ids: "earth" is astrology's planet
    and a TCM element's alias, so under both domains it resolves to neither."""
    lex = _lexicon()
    lex.add_domain("elementtest", {"schema_version": 2, "concepts": {"tu_earth": {"forms": ["earth", "土"]}}})
    lex.add_domain("planettest", {"schema_version": 2, "concepts": {"earth": {"forms": ["terra"]}}})
    assert lex.canonical_concept("earth", {"planettest"}) == "earth"
    assert lex.canonical_concept("earth", {"planettest", "elementtest"}) is None


def test_display_name_follows_the_appositive_resolution():
    lex = _lexicon()
    assert lex.canonical_display_name("ASCENDANT (ASC)", {DOMAIN}) == lex.canonical_display_name("asc", {DOMAIN})
