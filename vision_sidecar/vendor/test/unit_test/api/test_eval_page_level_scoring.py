"""Pins for page-level retrieval scoring.

A confirmed citation records the document AND the page the labeler read, so
scoring only the document asks "did we find the right book" — on a 200-page
volume that is nearly free, and several citations into one book all resolve on
a single lucky chunk. These pin the finer question, and the span tolerance that
real data demands: chunks routinely cover a page break ([81, 82, 82]) and a
citation may be recorded against either side of it.
"""

from types import SimpleNamespace

import pytest

from api.apps.restful_apis import evaluation_api
from api.apps.restful_apis.evaluation_api import _chunk_docs, _gold_citations, _score_retrieval

BOOK = "николаев в.а. шопен-педагог (кн).pdf"


def _case(*citations):
    return {"question": "q", "gold_citations": [dict(zip(("doc", "page", "region"), c)) for c in citations]}


def _doc(name, pages, region=""):
    return {"label": name, "name": name, "doc_id": "", "pages": pages, "region": region}


def test_gold_pages_and_regions_survive_parsing():
    parsed = _gold_citations(_case((BOOK, 90), (BOOK, None), ("other.pdf", "122", "img-7")), "gold_citations")
    assert parsed == [(BOOK, 90, ""), (BOOK, None, ""), ("other.pdf", 122, "img-7")]


def test_a_chunk_spanning_a_page_break_satisfies_either_page():
    """Real chunks carry every page they cover. A citation recorded against 81
    and one recorded against 82 must both match the chunk holding both."""
    for cited in (81, 82):
        row = _score_retrieval(_case((BOOK, cited)), [_doc(BOOK, [81, 82])])
        assert row["recall"] == 1.0, f"page {cited} missed by a chunk covering 81-82"


def test_the_right_book_at_the_wrong_page_is_not_a_hit():
    """The whole point: document-level scoring called this a success."""
    row = _score_retrieval(_case((BOOK, 90)), [_doc(BOOK, [11])])
    assert row["recall"] == 0.0
    assert row["doc_recall"] == 1.0, "the document-level number stays visible for comparison"


def test_several_citations_into_one_book_are_scored_separately():
    """Three pages of one book were one gold document before, so a single chunk
    scored full recall on all three."""
    case = _case((BOOK, 88), (BOOK, 90), (BOOK, 91))
    row = _score_retrieval(case, [_doc(BOOK, [90])])
    assert row["recall"] == round(1 / 3, 10) or abs(row["recall"] - 1 / 3) < 1e-9
    assert row["doc_recall"] == 1.0


def test_gold_without_a_page_falls_back_to_the_document():
    row = _score_retrieval(_case((BOOK, None)), [_doc(BOOK, [11])])
    assert row["recall"] == 1.0
    assert row["gold_granularity"] == {"region": 0, "page": 0, "doc": 1}


def test_a_chunk_with_no_page_information_is_reported_not_guessed():
    """Formats without pagination cannot confirm or deny a page-level gold;
    counting them either way would be inventing a result."""
    row = _score_retrieval(_case((BOOK, 90)), [_doc(BOOK, [])])
    assert row["recall"] == 0.0
    assert row["retrieved_without_pages"] == 1
    assert row["doc_recall"] == 1.0


def test_chunk_docs_collect_every_page_a_chunk_covers():
    docs = _chunk_docs([{"docnm_kwd": "X.pdf", "doc_id": "d1", "page_num_int": [151, 152, 152, 152]}])
    assert docs[0]["pages"] == [151, 152]


def test_mrr_uses_the_first_page_level_hit():
    case = _case((BOOK, 90))
    row = _score_retrieval(case, [_doc("other.pdf", [1]), _doc(BOOK, [11]), _doc(BOOK, [90])])
    assert row["mrr"] == 1 / 3, "MRR must rank on the cited page, not the right book"


def test_a_confirmed_crop_is_scored_on_the_crop_not_its_page():
    """Vision evidence is retrieved as a REGION, so that is what the labeler
    confirmed. Unrelated text sharing the page must not satisfy it."""
    case = _case((BOOK, 90, "img-7"))
    assert _score_retrieval(case, [_doc(BOOK, [90], region="img-7")])["recall"] == 1.0
    text_on_same_page = _score_retrieval(case, [_doc(BOOK, [90], region="")])
    assert text_on_same_page["recall"] == 0.0
    assert text_on_same_page["doc_recall"] == 1.0
    assert text_on_same_page["gold_granularity"] == {"region": 1, "page": 0, "doc": 0}


def test_a_text_citation_is_never_held_to_a_region_it_never_had():
    """Each citation is scored at ITS OWN precision — the finest the labeler
    actually gave — so mixed gold sets stay honest in both directions."""
    row = _score_retrieval(_case((BOOK, 90)), [_doc(BOOK, [90], region="img-7")])
    assert row["recall"] == 1.0


def test_the_three_tiers_are_a_ladder():
    """region ⊆ page ⊆ doc, always. A matched crop IS the cited page known more
    precisely, so recall can never exceed page_recall — the first version broke
    this whenever the crop-bearing chunk carried no page."""
    case = _case((BOOK, 90, "img-7"))
    row = _score_retrieval(case, [_doc(BOOK, [], region="img-7")])
    assert row["recall"] <= row["page_recall"] <= row["doc_recall"]
    assert row["recall"] == 1.0 and row["page_recall"] == 1.0


def test_every_tier_divides_by_the_same_citation_count():
    """doc_recall counted DISTINCT DOCUMENTS while the finer tiers counted
    citations, so page_recall > doc_recall was routine and the three could not
    be read as a ladder."""
    case = _case((BOOK, 1), (BOOK, 2), ("other.pdf", 5))
    row = _score_retrieval(case, [_doc(BOOK, [1, 2])])
    assert row["page_recall"] == 2 / 3
    assert row["doc_recall"] == 2 / 3, "two of three CITATIONS had their document retrieved"


def test_gold_that_normalises_equal_is_counted_once():
    """The numerator keys on the normalised tuple, so the denominator must too.
    A managed case authored 'Chopin.pdf' beside a captured 'chopin.pdf' for the
    same page survives both callers' raw-dict dedup and used to halve a perfect
    score."""
    case = {"question": "q", "gold_citations": [{"doc": "Chopin.pdf", "page": 90}, {"doc": "chopin.pdf", "page": "90"}]}
    row = _score_retrieval(case, [_doc("chopin.pdf", [90])])
    assert row["recall"] == 1.0


def test_pages_are_read_from_the_field_the_retriever_actually_returns():
    """The retriever emits `page_num`; `page_num_int` is the doc store's name.
    Reading only the latter made every chunk page-less and scored a rank-1 hit
    on the cited page as a miss."""
    assert _chunk_docs([{"docnm_kwd": "X.pdf", "page_num": [90]}])[0]["pages"] == [90]
    assert _chunk_docs([{"docnm_kwd": "X.pdf", "page_num_int": [90]}])[0]["pages"] == [90]
    # positions carry the page first; used when no page field is present.
    assert _chunk_docs([{"docnm_kwd": "X.pdf", "positions": [[90, 34, 359, 189, 274]]}])[0]["pages"] == [90]


def test_a_scalar_page_field_does_not_explode_the_run():
    """A TypeError here became an `error` row that every mean silently excluded
    — a shrinking denominator rather than a visible failure."""
    assert _chunk_docs([{"docnm_kwd": "X.pdf", "page_num": 12}])[0]["pages"] == [12]
    assert _chunk_docs([{"docnm_kwd": "X.pdf", "page_num": "12"}])[0]["pages"] == [12]


def test_the_crop_id_is_read_from_either_field_name():
    assert _chunk_docs([{"docnm_kwd": "X.pdf", "image_id": "IMG-7"}])[0]["region"] == "img-7"
    assert _chunk_docs([{"docnm_kwd": "X.pdf", "img_id": "img-7"}])[0]["region"] == "img-7"


def test_an_unjudgeable_region_is_reported_not_counted_either_way():
    """A chunk's crop id varies by retrieval branch, and page/block units get
    fresh ones — so silence at the region tier is not disagreement."""
    row = _score_retrieval(_case((BOOK, 90, "img-7")), [_doc(BOOK, [90], region="")])
    assert row["recall"] == 0.0
    assert row["page_recall"] == 1.0, "the page tier still judges it"
    assert row["gold_region_unjudgeable"] == 1


def test_a_negative_is_a_false_positive_only_where_it_can_be_judged():
    """An unjudgeable tier is not evidence of a wrong hit: a page-level negative
    met by a page-less chunk used to be reported as a false positive."""
    flagged_wrong = {"question": "q", "gold_citations": [], "negatives": [{"doc": BOOK, "page": 5}]}
    assert _score_retrieval(flagged_wrong, [_doc(BOOK, [])])["false_positives"] == []
    assert _score_retrieval(flagged_wrong, [_doc(BOOK, [5])])["false_positives"] == [BOOK]


@pytest.mark.asyncio
async def test_retrieval_eval_skips_turns_only_gold_with_an_explicit_note(monkeypatch):
    key = ("tenant-1", "kb-1", "retrieval")
    job = {"status": "running", "done": 0, "total": 0}
    monkeypatch.setattr(evaluation_api, "_EVAL_JOBS", {key: job})
    monkeypatch.setattr(
        evaluation_api,
        "get_gold_set",
        lambda _kb_id: [
            {
                "turns": ["Establish the topic", "What about the second item?"],
                "gold_citations": [{"doc": "Multi.pdf"}],
            },
            {"question": "A self-contained retrieval question", "gold_citations": [{"doc": "Single.pdf"}]},
        ],
    )
    monkeypatch.setattr(evaluation_api, "_resolve_kb_embedding_model_config", lambda _kb: {})
    monkeypatch.setattr(evaluation_api, "LLMBundle", lambda *_args: object())
    monkeypatch.setattr(evaluation_api, "detect_symbol_domains", lambda _kb_ids: [])
    retrieved_questions = []

    async def fake_retrieve(question, *_args, **_kwargs):
        retrieved_questions.append(question)
        return []

    monkeypatch.setattr(evaluation_api, "_retrieve", fake_retrieve)

    await evaluation_api._run_retrieval_eval(
        key,
        SimpleNamespace(id="kb-1", tenant_id="tenant-1"),
    )

    assert job["status"] == "done"
    assert job["total"] == 1
    assert job["done"] == 1
    assert job["result"]["summary"]["n"] == 1
    assert retrieved_questions == ["A self-contained retrieval question"]
    assert job["result"]["note"].startswith("Skipped 1 multi-turn gold case")
