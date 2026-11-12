import pytest

from rag.utils.symbol_lexicon import get_symbol_lexicon, SymbolLexicon


def test_symbol_lexicon_formats_symbols():
    lexicon = get_symbol_lexicon()
    formatted = lexicon.format_symbols("Ascendant in 19° ♐, ♃ in 12° ♎")
    assert "Sagittarius (♐)" in formatted
    assert "Jupiter (♃)" in formatted
    assert "Libra (♎)" in formatted


def test_symbol_lexicon_expands_alias_to_symbol():
    lexicon = get_symbol_lexicon()
    terms = lexicon.expand_term("archer")
    assert "sagittarius" in terms
    assert "♐" in terms


def test_expand_term_returns_all_domain_names():
    """△ should expand to both 'trine' (astrology) and 'triangle' (math)."""
    lexicon = get_symbol_lexicon()
    terms = lexicon.expand_term("△")
    assert "trine" in terms or "Trine" in terms
    assert "triangle" in terms or "Triangle" in terms


def test_detect_domains_astrology():
    lexicon = get_symbol_lexicon()
    domains = lexicon.detect_domains("trine between mars and venus")
    assert "astrology" in domains
    assert "math" not in domains


def test_detect_domains_math():
    lexicon = get_symbol_lexicon()
    domains = lexicon.detect_domains("calculate the integral of sigma")
    assert "math" in domains


def test_detect_domains_fallback():
    """No domain vocabulary in text -> fall back to all domains."""
    lexicon = get_symbol_lexicon()
    domains = lexicon.detect_domains("hello world")
    assert len(domains) == len(lexicon._domains)


def test_format_symbols_astrology_context():
    """In astrology context, △ should be formatted as 'Trine (△)'."""
    lexicon = get_symbol_lexicon()
    text = "The trine aspect between mars and venus is shown as △ in the chart"
    formatted = lexicon.format_symbols(text, domains={"astrology"})
    assert "Trine (△)" in formatted


def test_format_symbols_math_skips_triangle():
    """In math context, △ should stay unformatted (in skip_format)."""
    lexicon = get_symbol_lexicon()
    text = "The triangle △ABC has angles at each vertex"
    formatted = lexicon.format_symbols(text, domains={"math"})
    assert "Triangle (△)" not in formatted
    assert "△" in formatted


def test_format_symbols_autodetect_domain():
    """format_symbols without explicit domains uses text to detect domain."""
    lexicon = get_symbol_lexicon()
    # Astrology-heavy text -> should format △ as Trine
    astro_text = "The trine between mars and venus: △ indicates harmony"
    domains = lexicon.detect_domains(astro_text)
    formatted = lexicon.format_symbols(astro_text, domains=domains)
    assert "Trine (△)" in formatted


def test_domain_skip_format_respected():
    """Chemistry skip_format prevents inline notation expansion."""
    lexicon = get_symbol_lexicon()
    text = "The reaction H2 + O2 → H2O is exothermic"
    formatted = lexicon.format_symbols(text, domains={"chemistry"})
    # → is in chemistry's skip_format, should not be expanded
    assert "Reaction Arrow (→)" not in formatted


def test_known_domains_lists_loaded_maps():
    """known_domains exposes exactly the loaded symbol-map names (filename stems)."""
    known = get_symbol_lexicon().known_domains
    assert {"astrology", "math"} <= known
    # Junk that has no *.json map file is not a known domain.
    assert "财经该共" not in known
    assert "not_a_real_domain" not in known


def test_detect_symbol_domains_filters_junk_metadata(monkeypatch):
    """Auto-metadata multi-values the `domain` field; only values that match a loaded
    symbol map survive — junk is dropped, real domains kept (case-insensitively)."""
    from api.db.services import vision_pipeline

    monkeypatch.setattr(vision_pipeline.KnowledgebaseService, "get_by_id", lambda _kb_id: (False, None))
    monkeypatch.setattr(
        vision_pipeline.DocMetadataService,
        "get_flatted_meta_by_kbs",
        lambda kb_ids: {"domain": {"astrology": ["d1"], "财经该共 'enum': []": ["d2"], "Math": ["d3"]}},
    )
    assert vision_pipeline._detect_symbol_domains(["kb1"]) == {"astrology", "math"}


def test_detect_symbol_domains_all_junk_returns_none(monkeypatch):
    """When every `domain` value is junk (no matching map), return None — the symbol
    path then falls back to all-domain expansion rather than being driven by garbage."""
    from api.db.services import vision_pipeline

    monkeypatch.setattr(vision_pipeline.KnowledgebaseService, "get_by_id", lambda _kb_id: (False, None))
    monkeypatch.setattr(
        vision_pipeline.DocMetadataService,
        "get_flatted_meta_by_kbs",
        lambda kb_ids: {"domain": {"財经": ["d1"], "garbage_blob 'type': 'string'": ["d2"]}},
    )
    assert vision_pipeline._detect_symbol_domains(["kb1"]) is None


# --- symbol-map contract: phrase-aware expansion + annotation (2026-07-11) ---

def _contract_lexicon() -> SymbolLexicon:
    """Synthetic domain with a MULTI-WORD alias and a SHORT ASCII glyph, so the
    tests pin phrase matching and prose-corruption safety independent of which
    maps are mounted."""
    lex = SymbolLexicon()
    lex.add_domain(
        "tcmtest",
        {
            "symbol_to_name": {"☯": "yin_yang", "督": "governing_vessel"},
            "name_to_symbol": {"yin_yang": "☯", "governing_vessel": "督"},
            "aliases": {
                "yin yang": "yin_yang",
                "tai chi": "yin_yang",
                "governing vessel": "governing_vessel",
                "du mai": "governing_vessel",
            },
        },
    )
    lex.add_domain(
        "musictest",
        {
            "symbol_to_name": {"p": "piano"},
            "name_to_symbol": {"piano": "p"},
            "aliases": {},
        },
    )
    return lex


def test_expand_query_resolves_multiword_alias_to_symbol():
    lex = _contract_lexicon()
    out = lex.expand_query("function of the governing vessel", domains={"tcmtest"})
    assert "督" in out          # concept glyph bridged
    assert "du mai" in out.lower()  # alias spelling bridged for retrieval


def test_expand_query_is_domain_scoped_and_off_without_domain():
    lex = _contract_lexicon()
    # None domain => contract OFF, never all-maps
    assert lex.expand_query("governing vessel", domains=None) == "governing vessel"
    # Scoped to music => the TCM concept is not consulted
    assert "督" not in lex.expand_query("governing vessel", domains={"musictest"})


def test_annotate_adds_aliases_in_brackets_anchored_on_written_term():
    lex = _contract_lexicon()
    out = lex.annotate("The governing vessel runs up the spine.", domains={"tcmtest"})
    assert out.startswith("The governing vessel (")
    assert "督" in out
    assert "du mai" in out.lower()
    # original term is preserved, not replaced
    assert "governing vessel" in out


def test_annotate_never_corrupts_prose_with_short_glyphs():
    """The music map's single-char glyph 'p' must NOT substring-match inside
    ordinary words (the 'action.' -> 'actioNight' class of bug)."""
    lex = _contract_lexicon()
    # 'piano' is annotated; 'stop'/'apply' (containing 'p') are untouched.
    out = lex.annotate("Please stop and apply the piano dynamic.", domains={"musictest"})
    assert "stop" in out and "apply" in out
    assert "actio" not in out  # sanity
    assert "piano (p)" in out.lower() or "piano (" in out.lower()


def test_short_primary_symbol_resolves_with_boundaries():
    lex = _contract_lexicon()
    assert lex.canonical_concept("p", {"musictest"}) == "piano"
    assert "piano" in lex.expand_query("mark p here", {"musictest"}).lower()
    assert lex.expand_query("apply pressure", {"musictest"}) == "apply pressure"


def test_annotate_off_without_domain_and_scoped():
    lex = _contract_lexicon()
    assert lex.annotate("The governing vessel.", domains=None) == "The governing vessel."
    # Music-scoped annotation leaves the TCM concept alone.
    assert lex.annotate("The governing vessel.", domains={"musictest"}) == "The governing vessel."


def test_query_concept_aliases_returns_surface_and_equal_weight_terms():
    """Every alias of a concept in the query is offered as a search term, so
    the caller can weight them equally with the surface term (prio #1)."""
    lex = _contract_lexicon()
    pairs = dict(lex.query_concept_aliases("about the governing vessel today", domains={"tcmtest"}))
    assert "governing vessel" in pairs
    terms = {t.lower() for t in pairs["governing vessel"]}
    assert "du mai" in terms          # alias spelling
    assert "督" in pairs["governing vessel"]  # glyph
    # domain-off and cross-domain safety
    assert lex.query_concept_aliases("governing vessel", domains=None) == []
    assert lex.query_concept_aliases("governing vessel", domains={"musictest"}) == []


def test_domain_glossary_lists_concepts_with_aliases_for_graphrag():
    """GraphRAG entity extraction consumes this so aliases collapse to one
    canonical entity (prio #2)."""
    lex = _contract_lexicon()
    g = lex.domain_glossary({"tcmtest"})
    assert "Governing Vessel" in g or "governing vessel" in g.lower()
    assert "du mai" in g.lower()
    assert "督" in g
    # domain-off yields nothing (never all-maps)
    assert lex.domain_glossary(None) == ""


def test_glossary_for_text_is_chunk_scoped_to_present_concepts():
    """GraphRAG gets alias info ONLY for concepts present in the chunk, so
    concepts the corpus never mentions cost nothing (prio #2 refinement)."""
    lex = _contract_lexicon()
    present = lex.glossary_for_text("Balancing the governing vessel and yin yang.", {"tcmtest"})
    assert "du mai" in present.lower()
    assert "yin" in present.lower()
    # text with no domain concept -> empty (zero extra prompt tokens)
    assert lex.glossary_for_text("The quarterly revenue grew.", {"tcmtest"}) == ""
    assert lex.glossary_for_text("governing vessel", None) == ""


def test_annotate_joins_spaced_compound_to_unspaced_alias():
    """A compound written spaced in prose but stored unspaced in the map must
    annotate as ONE concept, not split per syllable (Huang Qi bug)."""
    lex = SymbolLexicon()
    lex.add_domain("herbs", {
        "symbol_to_name": {"黄芪": "astragalus"},
        "name_to_symbol": {"astragalus": "黄芪"},
        "aliases": {"huangqi": "astragalus", "huang qi extra": "astragalus"},
    })
    out = lex.annotate("Add Huang Qi to it.", domains={"herbs"})
    assert out.startswith("Add Huang Qi (")   # matched as one span
    assert "astragalus" in out.lower()
    assert out.count("(") == 1                 # not split into two annotations


def test_annotate_skips_titlecase_compound_fragment_absent_from_map():
    """When a compound (Zhi Qiao) is absent from the map, a lone Title-Case
    syllable that IS in the map (Zhi=willpower) must not be mis-annotated."""
    lex = SymbolLexicon()
    lex.add_domain("herbs", {
        "symbol_to_name": {"志": "will"},
        "name_to_symbol": {"will": "志"},
        "aliases": {"zhi": "will", "willpower": "will"},
    })
    # "Zhi Qiao" -> Zhi is a fragment of a Title-Case compound: leave it alone.
    assert lex.annotate("Use Zhi Qiao here.", domains={"herbs"}) == "Use Zhi Qiao here."
    # lowercase common-noun mention is still annotated.
    assert "will" in lex.annotate("the zhi is strong", domains={"herbs"}).lower()


def test_empty_domain_set_fails_closed_never_all_maps():
    """An empty (non-None) domain set means 'no domain resolved': every
    surface must stay OFF (no expansion/annotation/glossary), never fall
    open to consulting all loaded maps."""
    lex = _contract_lexicon()
    q = "governing vessel and yin yang"
    assert lex.expand_query(q, domains=set()) == q
    assert lex.annotate(q, domains=set()) == q
    assert lex.glossary_for_text(q, domains=set()) == ""
    assert lex.query_concept_aliases(q, domains=set()) == []


def test_joined_compound_matches_without_any_spaced_alias_in_map():
    """The joined-form window must not depend on unrelated SPACED surfaces:
    a map holding compounds only unspaced still matches the spaced writing."""
    lex = SymbolLexicon()
    lex.add_domain("herbs", {
        "symbol_to_name": {"黄芪": "astragalus"},
        "name_to_symbol": {"astragalus": "黄芪"},
        "aliases": {"huangqi": "astragalus"},  # unspaced only -> max spaced words == 1
    })
    out = lex.annotate("Add Huang Qi to it.", domains={"herbs"})
    assert out.startswith("Add Huang Qi (")
    assert "astragalus" in out.lower()


def test_joined_compound_annotation_lands_before_trailing_punctuation():
    """The joined-form span must exclude trailing punctuation, like the spaced
    path does, so the annotation is inserted before the sentence period."""
    lex = SymbolLexicon()
    lex.add_domain("herbs", {
        "symbol_to_name": {"黄芪": "astragalus"},
        "name_to_symbol": {"astragalus": "黄芪"},
        "aliases": {"huangqi": "astragalus", "huang qi extra": "astragalus"},
    })
    out = lex.annotate("Add Huang Qi.", domains={"herbs"})
    assert out.endswith(").")  # ... Huang Qi (astragalus, 黄芪).


def test_annotation_scoped_to_evidence_concepts():
    """A prose word in the answer's language must not be annotated for a
    colliding map alias (German "gegen" vs pinyin "ge gen") unless the
    concept actually appears in the cited evidence."""
    lex = SymbolLexicon()
    lex.add_domain("herbs", {
        "symbol_to_name": {"葛根": "kudzu"},
        "name_to_symbol": {"kudzu": "葛根"},
        "aliases": {"gegen": "kudzu", "ge gen": "kudzu", "pueraria": "kudzu"},
    })
    answer = "Diese Punkte helfen gegen Schlaflosigkeit."
    # evidence without the concept -> no annotation of the German word
    allowed = lex.concepts_in_text("KI-6 relieves insomnia and anxiety.", {"herbs"})
    assert lex.annotate(answer, domains={"herbs"}, allowed_concepts=allowed) == answer
    # evidence that truly discusses the herb -> annotation allowed
    allowed = lex.concepts_in_text("Pueraria (ge gen) decoctions treat stiffness.", {"herbs"})
    out = lex.annotate("Ge Gen unterstützt die Formel.", domains={"herbs"}, allowed_concepts=allowed)
    assert "kudzu" in out.lower() or "葛根" in out
    # None keeps the unscoped behavior (the collision comes back)
    assert "pueraria" in lex.annotate(answer, domains={"herbs"}, allowed_concepts=None).lower()


def test_concepts_in_text_fail_closed():
    lex = _contract_lexicon()
    assert lex.concepts_in_text("governing vessel basics", None) == frozenset()
    assert "governing_vessel" in lex.concepts_in_text("the governing vessel and yin", {"tcmtest"}) or \
           len(lex.concepts_in_text("the governing vessel and yin", {"tcmtest"})) >= 1


def test_cased_non_ascii_glyph_matches_verbatim():
    """Non-ASCII surfaces are matched verbatim against original-case text, so
    cased scripts (Greek Ω) must be indexed with their case preserved —
    lowercasing them made such glyphs unmatchable (review 2026-07-13 #10)."""
    lex = SymbolLexicon()
    lex.add_domain("physics", {
        "symbol_to_name": {"Ω": "ohm"},
        "name_to_symbol": {"ohm": "Ω"},
        "aliases": {"ohms": "ohm"},
    })
    out = lex.annotate("a resistance of 5 Ω was measured", domains={"physics"})
    assert "ohm" in out.lower()
    assert "ohm" in lex.expand_query("what is 5 Ω", {"physics"}).lower()


def test_ambiguous_surface_is_dropped_from_the_index():
    """A written form that resolves to TWO concepts carries no information:
    "shen" is the pinyin of both 肾 (kidney) and 神 (spirit), so annotating
    "calming the Shen" with the kidney's aliases is wrong half the time.
    Unambiguous compounds built from it must still resolve."""
    lex = SymbolLexicon()
    lex.add_domain("tcmtest", {
        # `spirit`'s canonical name IS "shen", and "shen" is also an alias of
        # `kidney` — exactly the collision the real TCM map has.
        "symbol_to_name": {"肾": "kidney", "神": "shen"},
        "name_to_symbol": {"kidney": "肾", "shen": "神"},
        "aliases": {
            "shen": "kidney",      # collides with the `shen` concept itself
            "shen shu": "kidney",  # unambiguous compound
            "shenmen": "shen",     # unambiguous compound
        },
    })
    s2c, _info, _mw = lex._concept_index(frozenset({"tcmtest"}))
    assert s2c.get("shen") is None, "ambiguous bare surface must be dropped"
    assert s2c.get("shen shu") == "kidney"
    assert s2c.get("shenmen") == "shen"
    # the answer must not be annotated on an ambiguous bare surface
    assert "肾" not in lex.annotate("calming the Shen", domains={"tcmtest"})
    # ... while an unambiguous mention still annotates
    assert "kidney" in lex.annotate("needle Shen Shu", domains={"tcmtest"}).lower()


def _ambiguous_lexicon() -> SymbolLexicon:
    """`shen` is claimed by BOTH concepts — the real 肾/神 collision."""
    lex = SymbolLexicon()
    lex.add_domain("t", {
        "symbol_to_name": {"肾": "kidney", "神": "shen"},
        "name_to_symbol": {"kidney": "肾", "shen": "神"},
        "aliases": {"shen": "kidney", "shen shu": "kidney", "shenmen": "shen"},
    })
    return lex


def test_ambiguity_drop_is_bidirectional():
    """Dropping an ambiguous surface from the LOOKUP index is only half the
    contract. If the concept still EMITS it, `expand_query` appends "shen" to a
    kidney query and retrieves 神/spirit chunks — exactly the failure the rule
    exists to prevent — `annotate` lists it as an alias, and the GraphRAG
    glossary tells the extractor "shen" means Kidney while also naming Shen a
    separate concept. (Found by the codex-code-reviewer agent, 2026-07-14.)

    Assertions are on the emitted ALIAS ITEMS, not on whitespace tokens: the
    surviving compound "shen shu" legitimately contains the word "shen".
    """
    lex = _ambiguous_lexicon()
    active = frozenset({"t"})
    _s2c, info, _mw = lex._concept_index(active)

    # emission source: the ambiguous surface is gone from the concept's aliases
    kidney_aliases = {a.lower() for a in info["kidney"]["aliases"]}
    assert "shen" not in kidney_aliases, kidney_aliases
    assert "shen shu" in kidney_aliases  # unambiguous compound survives

    # annotate emits a comma-separated alias list in the parenthetical
    annotated = lex.annotate("kidney deficiency", domains={"t"})
    items = annotated.split("(", 1)[1].split(")", 1)[0].split(", ")
    assert "shen" not in items, annotated
    assert "shen shu" in items

    # the GraphRAG glossary line for Kidney must not claim "shen"
    glossary = lex.domain_glossary(active)
    kidney_line = next(line for line in glossary.splitlines() if line.startswith("- Kidney:"))
    listed = kidney_line.split(":", 1)[1].strip().split(", ")
    assert "shen" not in listed, kidney_line
    assert "shen shu" in listed
    # the OTHER concept keeps its own unambiguous alias
    assert any("shenmen" in line for line in glossary.splitlines())

    # and the retrieval query keeps the useful expansions without the ambiguous one
    expanded = lex.expand_query("kidney deficiency", active)
    assert "shen shu" in expanded and "肾" in expanded


def test_consolidated_format_drives_retrieval_graphrag_and_gap_catalog():
    """V2 maps store one auditable row per concept. Every consumer compiles
    from that row; typed relations are not retrieval aliases."""
    lex = SymbolLexicon()
    lex.add_domain("tcmv2", {
        "schema_version": 2,
        "concepts": {
            "feng_wind": {
                "forms": ["wind", "風", "风"],
                "primary_symbol": "風",
            },
            "wind_cold": {
                "forms": ["wind cold", "風寒", "风寒"],
                "primary_symbol": "風寒",
            },
            # No glyph: the gap analyzer must still probe this concept.
            "qi_stagnation": {
                "forms": ["qi stagnation", "氣滯", "气滞"],
            },
        },
        "relations": [
            {"from": "wind_cold", "type": "narrower_than", "to": "feng_wind"},
        ],
    })

    pairs = dict(lex.query_concept_aliases("wind treatment", {"tcmv2"}))
    assert {"風", "风"} <= set(pairs["wind"])
    assert "wind cold" not in {item.lower() for item in pairs["wind"]}

    glossary = lex.glossary_for_text("The text names 風.", {"tcmv2"})
    assert "wind" in glossary.lower()
    assert "wind cold" not in glossary.lower()

    catalog = lex.concept_catalog({"tcmv2"})
    assert set(catalog) == {"feng_wind", "wind_cold", "qi_stagnation"}
    assert "氣滯" in catalog["qi_stagnation"]["aliases"]

    # Both directions compile from the same row.
    assert {"wind", "風", "风"} <= lex.expand_term("feng_wind", {"tcmv2"})
    assert {"wind", "風", "风"} <= lex.expand_term("风", {"tcmv2"})
    assert lex.canonical_concept("WIND", {"tcmv2"}) == "feng_wind"
    assert lex.canonical_concept("風", {"tcmv2"}) == "feng_wind"

    # Dormant callers still receive views derived from the concept row.
    assert lex.name_to_symbol["feng_wind"] == "風"
    assert lex.symbol_to_name["風"] == "feng_wind"
    assert lex.symbol_to_name["风"] == "feng_wind"


def test_consolidated_overlay_preserves_ambiguous_surface_fail_closed():
    """A mounted concept-row overlay extends a legacy map without silently
    last-writer-wins resolving a surface claimed by two concepts."""
    lex = SymbolLexicon()
    lex.add_domain("tcm", {
        "name_to_symbol": {"kidney": "肾"},
        "symbol_to_name": {"肾": "kidney"},
        "aliases": {"shen": "kidney", "shen shu": "kidney"},
    })
    lex.add_domain("tcm", {
        "schema_version": 2,
        "concepts": {
            "spirit": {
                "forms": ["shen", "shenmen", "神"],
                "primary_symbol": "神",
            },
        },
    })

    surface_to_concept, _info, _mw = lex._concept_index(frozenset({"tcm"}))
    assert surface_to_concept.get("shen") is None
    assert surface_to_concept["shen shu"] == "kidney"
    assert surface_to_concept["shenmen"] == "spirit"


def test_consolidated_ambiguous_form_fails_closed_in_both_directions():
    lex = SymbolLexicon()
    lex.add_domain("tcm", {
        "schema_version": 2,
        "concepts": {
            "kidney": {
                "forms": ["shen", "shen shu", "肾"],
                "primary_symbol": "肾",
            },
            "spirit": {
                "forms": ["shen", "shenmen", "神"],
                "primary_symbol": "神",
            },
        },
    })

    assert lex.canonical_concept("shen", {"tcm"}) is None
    assert lex.expand_term("shen", {"tcm"}) == {"shen"}
    assert "shen" not in {term.lower() for term in lex.expand_term("kidney", {"tcm"})}
    assert "shen shu" in {term.lower() for term in lex.expand_term("kidney", {"tcm"})}


def test_ambiguous_primary_symbol_is_absent_from_derived_reverse_map():
    lex = SymbolLexicon()
    lex.add_domain("notation", {
        "schema_version": 2,
        "concepts": {
            "first": {"forms": ["X"], "primary_symbol": "X"},
            "second": {"forms": ["X"], "primary_symbol": "X"},
        },
    })

    assert lex.canonical_concept("X", {"notation"}) is None
    assert "X" in lex.known_symbols
    assert "X" not in lex.symbol_to_name
    assert "X" not in lex.expand_term("first", {"notation"})


def test_transitional_concept_lists_remain_readable_for_rebase_safety():
    lex = SymbolLexicon()
    lex.add_domain("transition", {
        "schema_version": 2,
        "aliases": {"feng_wind": ["wind", "風", "风"]},
        "name_to_symbol": {"feng_wind": "風"},
        "symbol_to_name": {"風": "feng_wind"},
    })

    assert lex.canonical_concept("wind", {"transition"}) == "feng_wind"
    assert {"wind", "風", "风"} <= lex.expand_term("風", {"transition"})


def test_legacy_overlay_keeps_explicit_surface_override_behavior():
    lex = SymbolLexicon()
    lex.add_domain("legacy", {
        "aliases": {"shared term": "old_concept"},
    })
    lex.add_domain("legacy", {
        "aliases": {"shared term": "corrected_concept"},
    })

    surface_to_concept, _info, _mw = lex._concept_index(frozenset({"legacy"}))
    assert surface_to_concept["shared term"] == "corrected_concept"


def test_annotation_emits_only_forms_attested_by_evidence():
    lex = _contract_lexicon()
    domains = {"tcmtest"}

    evidence_forms = lex.concept_forms_in_text(
        "The cited source calls the governing vessel Du Mai (督).",
        domains,
    )
    out = lex.annotate(
        "The governing vessel runs up the spine.",
        domains=domains,
        evidence_forms_by_concept=evidence_forms,
    )
    assert out.startswith("The governing vessel (")
    assert "Du Mai" in out
    assert "督" in out
    assert "tai chi" not in out.lower()

    # A map alias absent from evidence is retrieval vocabulary, not display
    # evidence. With only the same surface attested, no bracket is injected.
    same_surface_only = lex.concept_forms_in_text("governing vessel", domains)
    assert lex.annotate(
        "The governing vessel runs up the spine.",
        domains=domains,
        evidence_forms_by_concept=same_surface_only,
    ) == "The governing vessel runs up the spine."


def test_query_aliases_dedupe_case_only_canonical_forms():
    lex = SymbolLexicon()
    lex.add_domain("casefold", {
        "aliases": {"du_mai": ["governing vessel", "督脉"]},
        "name_to_symbol": {"du_mai": "督脉"},
    })

    aliases = dict(lex.query_concept_aliases("governing vessel", {"casefold"}))["governing vessel"]
    assert len(aliases) == len({alias.lower() for alias in aliases})
    assert "du mai" in aliases


def test_words_resolve_case_insensitively_without_case_alias_rows():
    lex = SymbolLexicon()
    lex.add_domain("tcm", {
        "schema_version": 2,
        "concepts": {
            "du_mai": {
                "forms": ["governing vessel", "governor vessel", "督脉"],
                "primary_symbol": "督脉",
            },
        },
    })

    assert lex.canonical_concept("GOVERNING VESSEL", {"tcm"}) == "du_mai"
    assert lex.canonical_concept("GoVeRnOr VeSsEl", {"tcm"}) == "du_mai"
    assert lex.concepts_in_text("THE GOVERNOR VESSEL", {"tcm"}) == frozenset({"du_mai"})


def test_consolidated_rows_reject_redundant_case_aliases():
    lex = SymbolLexicon()

    with pytest.raises(ValueError, match="duplicate forms ignoring case"):
        lex.add_domain("casefold", {
            "schema_version": 2,
            "concepts": {
                "wind": {"forms": ["breeze", "BREEZE"]},
            },
        })


def test_one_letter_non_ascii_math_symbols_remain_case_sensitive():
    lex = SymbolLexicon()
    lex.add_domain("math", {
        "schema_version": 2,
        "concepts": {
            "omega": {"forms": ["ω"], "primary_symbol": "ω"},
            "omega_upper": {"forms": ["Ω"], "primary_symbol": "Ω"},
        },
    })

    assert lex.canonical_concept("ω", {"math"}) == "omega"
    assert lex.canonical_concept("Ω", {"math"}) == "omega_upper"


def test_despaced_twin_across_concepts_fails_closed_everywhere():
    """Romanized CJK is written spaced and solid ("chen pi" / "chenpi"). When
    two concepts each claim one spelling, the WRITTEN TERM is ambiguous: both
    spellings must fail closed together, or the herb's synonyms fragment across
    both rows and expansion turns lossy (the pharmacopoeia-stub bug, 2026-07-16).
    """
    lex = SymbolLexicon()
    lex.add_domain("t", {
        "schema_version": 2,
        "concepts": {
            "chenpi": {"forms": ["citrus peel", "陈皮"]},
            "citri_pericarpium": {"forms": ["chen pi"]},
        },
    })
    s2c, _info, _mw = lex._concept_index(frozenset({"t"}))
    assert s2c.get("chen pi") is None, "spaced twin must be dropped"
    # concept ids are surfaces too: the solid spelling collides via the id
    assert s2c.get("chenpi") is None, "solid twin must be dropped with it"
    # bidirectional: neither concept may EMIT the contested term
    for pairs in (lex.query_concept_aliases("chen pi dosage", {"t"}),
                  lex.query_concept_aliases("chenpi dosage", {"t"})):
        for _surface, aliases in pairs:
            assert "chen pi" not in aliases and "chenpi" not in aliases
    # and the loader records the drop for the gap analyzer
    dropped = lex.dropped_surfaces({"t"})
    assert "chen pi" in dropped and set(dropped["chen pi"]) == {"chenpi", "citri_pericarpium"}


def test_despaced_twins_within_one_concept_are_kept():
    """"san qi" and "sanqi" on the SAME row are one owner — no ambiguity."""
    lex = SymbolLexicon()
    lex.add_domain("t", {
        "schema_version": 2,
        "concepts": {"notoginseng": {"forms": ["san qi", "sanqi", "三七"]}},
    })
    s2c, _info, _mw = lex._concept_index(frozenset({"t"}))
    assert s2c.get("san qi") == "notoginseng"
    assert s2c.get("sanqi") == "notoginseng"
    assert lex.dropped_surfaces({"t"}) == {}


def test_hyphens_stay_significant_in_ambiguity_grouping():
    """Homeopathic abbreviations distinguish "cocc." (Cocculus) from "coc-c."
    (Coccus cacti). Folding hyphens would manufacture a collision between two
    correct, distinct surfaces — only spacing/underscores may be folded."""
    lex = SymbolLexicon()
    lex.add_domain("t", {
        "schema_version": 2,
        "concepts": {
            "cocculus_indicus": {"forms": ["cocc."]},
            "coccus_cacti": {"forms": ["coc-c."]},
        },
    })
    s2c, _info, _mw = lex._concept_index(frozenset({"t"}))
    assert s2c.get("cocc.") == "cocculus_indicus"
    assert s2c.get("coc-c.") == "coccus_cacti"
    assert lex.dropped_surfaces({"t"}) == {}


def test_vocabulary_gaps_loader_reports_dropped_surfaces(tmp_path):
    """The gap analyzer must see dropped surfaces as VOCABULARY gaps: a term
    the map cannot resolve is unsearchable no matter what the corpus holds."""
    import json
    from rag.utils.corpus_coverage import load_symbol_map_vocabulary_gaps
    p = tmp_path / "t.json"
    p.write_text(json.dumps({
        "schema_version": 2,
        "concepts": {
            "kidney": {"forms": ["shen", "肾"]},
            "spirit": {"forms": ["shen", "神"]},
        },
    }), encoding="utf-8")
    gaps = load_symbol_map_vocabulary_gaps(p)
    assert set(gaps) == {"shen"}
    assert set(gaps["shen"]) == {"kidney", "spirit"}


def test_repo_map_content_fixes_are_pinned():
    """Content review 2026-07-16: generic words removed from the bundled maps
    must not creep back (they annotate ordinary prose as domain concepts)."""
    lex = get_symbol_lexicon()
    assert lex.annotate("5 minutes later.", domains={"astrology"}) == "5 minutes later."
    out = lex.annotate("the co-author wrote co", domains={"chemistry"})
    assert "carbon" not in out
    # delta_heat fused a quantity with two opposite directions — split stays split
    cat = lex.concept_catalog({"chemistry"})
    assert "delta_heat" not in cat
    assert {"enthalpy", "endothermic", "exothermic"} <= set(cat)
    # repo homeopathy ids align with the operator overlay so the merged view
    # never has two rows claiming one abbreviation (anac./bor./clem./podo.)
    hcat = lex.concept_catalog({"homeopathy"})
    for cid in ("anacardium_orientale", "borax_veneta", "clematis_erecta", "podophyllum_peltatum"):
        assert cid in hcat


def test_non_scannable_ambiguous_form_is_not_emitted():
    """A surface too short to scan can still be claimed by two concepts. It
    must not be EMITTED by either (expand/glossary/retrieval aliases), and the
    gap report must agree with runtime behavior. (codex review 2026-07-16, #1)"""
    lex = SymbolLexicon()
    lex.add_domain("t", {
        "schema_version": 2,
        "concepts": {
            "alpha": {"forms": ["alpha word", "ab"]},
            "beta": {"forms": ["beta word", "ab"]},
        },
    })
    assert "ab" in lex.dropped_surfaces({"t"})
    assert "ab" not in lex.expand_query("alpha word", domains={"t"}).split()
    for _surface, aliases in lex.query_concept_aliases("alpha word dosage", {"t"}):
        assert "ab" not in aliases
    assert "ab" not in lex.glossary_for_text("alpha word here", domains={"t"})


def test_ambiguity_key_is_idempotent_for_unicode_casefolding_to_ascii():
    """K (U+212A) casefolds to ASCII "k": both ambiguity passes must group
    "K test" / "ktest" / "k_test" identically, and the runtime index must
    not silently drop a surface the gap report doesn't name.
    (codex review 2026-07-16, #2)"""
    lex = SymbolLexicon()
    lex.add_domain("t", {
        "schema_version": 2,
        "concepts": {
            "alpha": {"forms": ["K test"]},
            "beta": {"forms": ["ktest"]},
            "gamma": {"forms": ["k_test"]},
        },
    })
    dropped = lex.dropped_surfaces({"t"})
    s2c, _info, _mw = lex._concept_index(frozenset({"t"}))
    # all three spellings are one written term claimed by three concepts:
    # every one must be dropped AND reported — the two layers agree.
    assert set(dropped) == {"K test", "ktest", "k_test"}
    for surface in ("K test", "k test", "ktest", "k_test"):
        assert s2c.get(surface.casefold()) is None


def test_legacy_glyph_collision_is_reported_as_dropped():
    """On the legacy format a shared glyph never appears in `forms`; it drops
    from symbol_to_name and must be reported, not silently vanish.
    (codex review 2026-07-16, #3)"""
    lex = SymbolLexicon()
    lex.add_domain("t", {
        "symbol_to_name": {"☉": "alpha"},
        "name_to_symbol": {"alpha": "☉", "beta": "☉"},
        "aliases": {},
    })
    dropped = lex.dropped_surfaces({"t"})
    assert "☉" in dropped and set(dropped["☉"]) == {"alpha", "beta"}
    s2c, _info, _mw = lex._concept_index(frozenset({"t"}))
    assert s2c.get("☉") is None


def test_ambiguous_glyph_is_dropped_bidirectionally_from_the_index():
    """When two v2 concepts share a primary_symbol, neither may keep it as its
    glyph in the runtime index (annotate would append it to both)."""
    lex = SymbolLexicon()
    lex.add_domain("t", {
        "schema_version": 2,
        "concepts": {
            "alpha": {"forms": ["alpha word", "☉"], "primary_symbol": "☉"},
            "beta": {"forms": ["beta word", "☉"], "primary_symbol": "☉"},
        },
    })
    _s2c, info, _mw = lex._concept_index(frozenset({"t"}))
    assert info["alpha"]["glyph"] is None
    assert info["beta"]["glyph"] is None
    assert "☉" not in lex.annotate("alpha word here", domains={"t"})


def _cjk_compound_lexicon() -> SymbolLexicon:
    """山 (mountain/shan) and 山药 (Chinese yam) — glyph vs compound."""
    lex = SymbolLexicon()
    lex.add_domain("t", {
        "schema_version": 2,
        "concepts": {
            "shan": {"forms": ["山"], "primary_symbol": "山"},
            "chinese_yam": {"forms": ["shan yao", "山药"]},
        },
    })
    return lex


def test_cjk_compound_followed_by_punctuation_annotates_whole_compound():
    """"…山药." must annotate the 2-char compound, not the bare glyph 山:
    the tokenizer keeps the trailing dot and the trim floor was calibrated
    for ASCII (>=3), silently blocking every 2-char CJK term at sentence
    end. (pre-existing, root-caused 2026-07-16)"""
    out = _cjk_compound_lexicon().annotate("zhi shi, 山药.", domains={"t"})
    assert "山药 (" in out
    assert "山 (" not in out.replace("山药 (", "")


def test_cjk_verbatim_pass_matches_longest_surface_first():
    """Inside an unbroken CJK run the compound must win over its first glyph
    regardless of dict insertion order (the verbatim pass previously iterated
    unsorted, so 山 could claim the span and block 山药)."""
    out = _cjk_compound_lexicon().annotate("服用山药粉", domains={"t"})
    assert "山药 (" in out
    assert "山 (" not in out.replace("山药 (", "")


def test_cjk_equal_length_overlaps_resolve_leftmost_first():
    """Equal-length overlapping CJK surfaces resolve leftmost-first (the ASCII
    pass's rule), never by dict insertion or lexicographic order.
    (codex review 2026-07-16, follow-up finding #2)"""
    lex = SymbolLexicon()
    lex.add_domain("t", {
        "schema_version": 2,
        "concepts": {
            "left_pair": {"forms": ["甲乙"]},
            "right_pair": {"forms": ["乙丙"]},
        },
    })
    hits = list(lex._iter_concept_hits("甲乙丙", frozenset({"t"})))
    assert [(a, b, c) for a, b, c in hits] == [(0, 2, "left_pair")]


def test_detect_symbol_domains_never_infers_from_dataset_name(monkeypatch):
    """A KB merely NAMED like a symbol map must NOT activate that map
    (operator decision 2026-07-17): two datasets of one domain made
    name-matching unownable — activation is an explicit act, either
    parser_config.symbol_domain or the bulk-applied 'domain' meta field."""
    from types import SimpleNamespace

    from api.db.services import vision_pipeline

    monkeypatch.setattr(
        vision_pipeline.KnowledgebaseService,
        "get_by_id",
        staticmethod(lambda kb_id: (True, SimpleNamespace(name="astrology", parser_config={}))),
    )
    monkeypatch.setattr(
        vision_pipeline.DocMetadataService,
        "get_flatted_meta_by_kbs",
        lambda kb_ids: {},
    )
    assert vision_pipeline._detect_symbol_domains(["kb1"]) is None

    # ... while the explicit KB-level setting still resolves.
    monkeypatch.setattr(
        vision_pipeline.KnowledgebaseService,
        "get_by_id",
        staticmethod(lambda kb_id: (True, SimpleNamespace(name="whatever", parser_config={"symbol_domain": "astrology"}))),
    )
    assert vision_pipeline._detect_symbol_domains(["kb1"]) == {"astrology"}


# --- invariant 234 (D2, D4; docs/develop/rfc_answer_scope_and_postprocessing.md §4, §6) ---------------------------


def _annotation_lexicon() -> SymbolLexicon:
    lex = SymbolLexicon()
    lex.add_domain("tcmx", {
        "symbol_to_name": {"督": "governing_vessel"},
        "name_to_symbol": {"governing_vessel": "督"},
        "aliases": {
            "fu ling": "poria", "poria": "poria",
            "zusanli": "st36", "st 36": "st36",
            "neiguan": "pc6", "pc 6": "pc6",
            "ye jiao teng": "polygoni_caulis", "caulis polygoni multiflori": "polygoni_caulis",
            "bai tou weng": "pulsatilla", "radix pulsatillae": "pulsatilla",
            "governing vessel": "governing_vessel", "du mai": "governing_vessel",
        },
    })
    return lex


@pytest.mark.parametrize("answer, forms, expected", [
    # an adjacent parenthetical that already shows the form is not repeated
    ("- **Fu Ling (Poria)** calms.", {"poria": ("Fu Ling", "Poria")}, "- **Fu Ling (Poria)** calms."),
    ("- **Zusanli (ST 36)** tonifies.", {"st36": ("Zusanli", "ST 36")}, "- **Zusanli (ST 36)** tonifies."),
    # a hit inside a parenthetical joins it instead of nesting a second pair
    ("Pericardium 6 (Neiguan) is used.", {"pc6": ("Neiguan", "PC 6")}, "Pericardium 6 (Neiguan, PC 6) is used."),
    # an OCR-spaced spelling of the answer's own surface is not an alias
    ("- **Ye Jiao Teng** calms.", {"polygoni_caulis": ("Ye Jiao T eng",)}, "- **Ye Jiao Teng** calms."),
    # a dose parenthetical shows none of the forms: the annotation stays, separately
    ("Bai Tou Weng (15 g) is chief.", {"pulsatilla": ("Radix Pulsatillae",)},
     "Bai Tou Weng (Radix Pulsatillae) (15 g) is chief."),
    # a plain hit is annotated as before
    ("Add Fu Ling here.", {"poria": ("Poria",)}, "Add Fu Ling (Poria) here."),
    # the attested glyph goes through the same drop; the rest joins the parenthetical once
    ("The governing vessel (Du Mai) runs.", {"governing_vessel": ("Du Mai", "督")},
     "The governing vessel (Du Mai, 督) runs."),
    # an emphasis closer between the name and its parenthetical (rule U's bold item names; sol diff F1)
    ("- **Fu Ling** (Poria) calms.", {"poria": ("Poria",)}, "- **Fu Ling** (Poria) calms."),
    ("- **Bai Tou Weng** (Radix Pulsatillae) — 15 g [ID:18]", {"pulsatilla": ("Radix Pulsatillae",)},
     "- **Bai Tou Weng** (Radix Pulsatillae) — 15 g [ID:18]"),
    ("Pericardium 6 (**Neiguan**) is used.", {"pc6": ("PC 6",)}, "Pericardium 6 (**Neiguan**, PC 6) is used."),
    # a glyph the parenthetical already shows is dropped like any alias; the rest joins it
    ("The governing vessel (督) runs.", {"governing_vessel": ("Du Mai", "督")}, "The governing vessel (督, Du Mai) runs."),
    # a shown form is dropped before the alias cap, so it never takes a slot (sol diff F7)
    ("Add Fu Ling (Poria) here.", {"poria": ("Poria", "Hoelen", "Tuckahoe")}, "Add Fu Ling (Poria, Hoelen, Tuckahoe) here."),
])
def test_annotate_never_repeats_or_nests_a_shown_form(answer, forms, expected):
    out = _annotation_lexicon().annotate(answer, domains={"tcmx"}, evidence_forms_by_concept=forms)
    assert out == expected
