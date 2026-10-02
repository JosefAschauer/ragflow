import numpy as np

from common.constants import PAGERANK_FLD, TAG_FLD
# Real modules: collection-time sys.modules.setdefault stubs (infinity, rag.nlp.query,
# common.settings) outlived this file and broke later ones depending on collection order.
from rag.nlp.search import Dealer


def _make_search_res(tag_feas):
    return Dealer.SearchResult(
        total=1,
        ids=["c1"],
        field={"c1": {TAG_FLD: tag_feas, PAGERANK_FLD: 0}},
    )


def test_rank_feature_scores_parses_python_dict_string():
    dealer = Dealer.__new__(Dealer)
    sres = _make_search_res("{'apple': 2.0}")
    scores = dealer._rank_feature_scores({"apple": 1.0}, sres)
    assert np.isclose(scores[0], 10.0)


def test_rank_feature_scores_parses_json_string():
    dealer = Dealer.__new__(Dealer)
    sres = _make_search_res('{"apple": 2.0}')
    scores = dealer._rank_feature_scores({"apple": 1.0}, sres)
    assert np.isclose(scores[0], 10.0)


def test_rank_feature_scores_handles_dict_value():
    dealer = Dealer.__new__(Dealer)
    sres = _make_search_res({"apple": 2.0})
    scores = dealer._rank_feature_scores({"apple": 1.0}, sres)
    assert np.isclose(scores[0], 10.0)


def test_rank_feature_scores_ignores_invalid_tag_feas_string():
    dealer = Dealer.__new__(Dealer)
    sres = _make_search_res("not a dict")
    scores = dealer._rank_feature_scores({"apple": 1.0}, sres)
    assert np.isclose(scores[0], 0.0)


def test_rank_feature_scores_ignores_executable_tag_feas_string():
    dealer = Dealer.__new__(Dealer)
    sres = _make_search_res('{"apple": (__import__("time").sleep(1) or 1.0)}')
    scores = dealer._rank_feature_scores({"apple": 1.0}, sres)
    assert np.isclose(scores[0], 0.0)


def test_rank_feature_scores_returns_pagerank_when_no_tag_feature():
    dealer = Dealer.__new__(Dealer)
    sres = _make_search_res("{'apple': 2.0}")
    scores = dealer._rank_feature_scores({PAGERANK_FLD: 10}, sres)
    assert np.isclose(scores[0], 0.0)
