import json
from pathlib import Path

from rag.utils.corpus_coverage import ground_rank as _ground_rank
from rag.utils.corpus_coverage import load_symbol_map_probes as _load_probes
from rag.utils.corpus_coverage import probe_queries
from scripts.corpus_gap_probe import load_probes as load_cli_probes


def test_gap_probes_use_concept_lists_and_include_alias_only_concepts(tmp_path):
    symbol_map = tmp_path / "tcm.json"
    symbol_map.write_text(
        json.dumps(
            {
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
                    # No primary symbol: every concept row must still be probed.
                    "qi_stagnation": {
                        "forms": ["qi stagnation", "氣滯", "气滞"],
                    },
                },
                "relations": [
                    {"from": "wind_cold", "type": "narrower_than", "to": "feng_wind"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    probes = {probe["concept"]: probe for probe in _load_probes(symbol_map)}

    assert set(probes) == {"feng_wind", "wind_cold", "qi_stagnation"}
    assert {"wind", "風", "风"} <= set(probes["feng_wind"]["terms"])
    assert {"wind", "風", "风"} <= set(probes["feng_wind"]["queries"])
    assert "wind cold" not in probes["feng_wind"]["terms"]
    assert "氣滯" in probes["qi_stagnation"]["terms"]


def test_gap_presence_is_or_across_name_alias_and_symbol(tmp_path):
    symbol_map = tmp_path / "music.json"
    symbol_map.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "concepts": {
                    "piano": {
                        "forms": ["soft", "p"],
                        "primary_symbol": "p",
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    probe = _load_probes(symbol_map)[0]

    assert "p" in probe["terms"]
    assert _ground_rank([{"content": "Use piano here."}], probe["terms"])[0] == 1
    assert _ground_rank([{"content": "Use the soft dynamic."}], probe["terms"])[0] == 1
    assert _ground_rank([{"content": "Mark this passage p."}], probe["terms"])[0] == 1
    # Boundary matching keeps a short symbol from false-covering ordinary prose.
    assert _ground_rank([{"content": "Apply pressure."}], ["p"]) == (0, "", "")


def test_gap_probes_query_native_forms_and_dedupe_case_variants(tmp_path):
    symbol_map = tmp_path / "tcm.json"
    symbol_map.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "concepts": {
                    "du_mai": {
                        "forms": ["governing vessel", "governor vessel", "督", "督脈", "督脉"],
                        "primary_symbol": "督脉",
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    probe = _load_probes(symbol_map)[0]

    assert {"governing vessel", "governor vessel", "督", "督脈", "督脉"} <= set(probe["queries"])
    assert len(probe["queries"]) == len({query.casefold() for query in probe["queries"]})
    assert _ground_rank([{"content": "THE GOVERNOR VESSEL IS DESCRIBED HERE."}], probe["terms"])[0] == 1
    assert _ground_rank([{"content": "此段說明督脈循行。"}], probe["terms"])[0] == 1
    assert probe_queries(probe) == probe["queries"]
    assert probe_queries(probe, 2) == probe["queries"][:2]


def test_cli_probe_uses_the_same_consolidated_map_compiler(tmp_path):
    symbol_map = tmp_path / "tcm.json"
    symbol_map.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "concepts": {
                    "du_mai": {
                        "forms": ["governor vessel", "督脉"],
                        "primary_symbol": "督脉",
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    assert load_cli_probes(symbol_map) == _load_probes(symbol_map)


def test_select_symbol_map_auto_scopes_to_single_resolved_domain():
    from rag.utils.corpus_coverage import select_symbol_map

    available = {"tcm": Path("/maps/tcm.json"), "math": Path("/maps/math.json")}
    assert select_symbol_map({"tcm"}, available) == ("tcm", "")


def test_select_symbol_map_fails_closed_without_resolved_domain():
    from rag.utils.corpus_coverage import select_symbol_map

    available = {"tcm": Path("/maps/tcm.json")}
    name, reason = select_symbol_map(None, available)
    assert name is None
    assert "parser_config.symbol_domain" in reason
    name, reason = select_symbol_map({"astrology"}, available)  # resolved but no map file
    assert name is None
    assert "tcm" in reason  # actionable: lists what IS available


def test_select_symbol_map_requires_explicit_choice_on_multiple_domains():
    from rag.utils.corpus_coverage import select_symbol_map

    available = {"tcm": Path("/maps/tcm.json"), "math": Path("/maps/math.json")}
    name, reason = select_symbol_map({"tcm", "math"}, available)
    assert name is None
    assert "explicit symbol_map" in reason


def test_ground_rank_attributes_the_grounding_chunks_branch():
    """Coverage rows must say WHICH retrieval branch surfaced the concept:
    vision-only coverage is a fragility signal (rank-artifact scores), not
    the same finding as text+vision coverage. `source_branch` is stamped by
    the Dealer during fusion and survives the REST serializer unchanged;
    `modality` is the fallback; absent both, the chunk is text-branch."""
    from rag.utils.corpus_coverage import chunk_branch

    assert chunk_branch({}) == "text"
    assert chunk_branch({"modality": "vision"}) == "vision"
    assert chunk_branch({"source_branch": "vision+text"}) == "vision+text"
    assert chunk_branch({"source_branch": "text", "modality": "vision"}) == "text"

    rank, term, branch = _ground_rank(
        [
            {"content": "unrelated", "source_branch": "text"},
            {"content": "governor vessel described", "source_branch": "vision+text"},
        ],
        ["governor vessel"],
    )
    assert (rank, term, branch) == (2, "governor vessel", "vision+text")
