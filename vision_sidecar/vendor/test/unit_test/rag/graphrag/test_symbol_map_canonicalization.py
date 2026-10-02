from rag.graphrag.general.extractor import Extractor
from rag.utils import symbol_lexicon
from rag.utils.symbol_lexicon import SymbolLexicon


def _graph_lexicon() -> SymbolLexicon:
    lexicon = SymbolLexicon()
    lexicon.add_domain(
        "tcm",
        {
            "schema_version": 2,
            "concepts": {
                "feng_wind": {
                    "forms": ["wind", "風", "风"],
                    "primary_symbol": "風",
                },
                "cold": {
                    "forms": ["寒"],
                    "primary_symbol": "寒",
                },
            },
        },
    )
    return lexicon


def test_graphrag_groups_symbol_alias_and_name_under_one_node(monkeypatch):
    lexicon = _graph_lexicon()
    monkeypatch.setattr(symbol_lexicon, "get_symbol_lexicon", lambda: lexicon)
    extractor = Extractor(None, entity_types=["category"], symbol_domains={"tcm"})

    nodes, _edges = extractor._entities_and_relations(
        "chunk-1",
        [
            '"entity"<SEP>WiNd<SEP>category<SEP>Mixed-case English form',
            '"entity"<SEP>風<SEP>category<SEP>Chinese form',
            '"entity"<SEP>FENG_WIND<SEP>category<SEP>Uppercase canonical id',
        ],
        "<SEP>",
    )

    assert set(nodes) == {"FENG WIND"}
    assert len(nodes["FENG WIND"]) == 3


def test_graphrag_canonicalizes_relation_endpoints_and_drops_alias_self_edges(monkeypatch):
    lexicon = _graph_lexicon()
    monkeypatch.setattr(symbol_lexicon, "get_symbol_lexicon", lambda: lexicon)
    extractor = Extractor(None, entity_types=["category"], symbol_domains={"tcm"})

    _nodes, edges = extractor._entities_and_relations(
        "chunk-2",
        [
            '"relationship"<SEP>风<SEP>寒<SEP>Wind carries cold<SEP>pattern<SEP>1',
            '"relationship"<SEP>wind<SEP>風<SEP>Same concept<SEP>alias<SEP>1',
        ],
        "<SEP>",
    )

    assert set(edges) == {("COLD", "FENG WIND")}
    relation = edges[("COLD", "FENG WIND")][0]
    assert (relation["src_id"], relation["tgt_id"]) == ("COLD", "FENG WIND")


def test_symbol_maps_are_canonicalization_hints_not_graph_fact_sources(monkeypatch):
    lexicon = _graph_lexicon()
    monkeypatch.setattr(symbol_lexicon, "get_symbol_lexicon", lambda: lexicon)
    extractor = Extractor(None, entity_types=["category"], symbol_domains={"tcm"})

    nodes, edges = extractor._entities_and_relations("chunk-3", [], "<SEP>")

    assert nodes == {}
    assert edges == {}
    assert extractor._entity_types == ["category"]
