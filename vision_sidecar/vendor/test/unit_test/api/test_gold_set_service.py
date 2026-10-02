import json

import api.db.services.gold_set_service as gss


def _seed(tmp_path, monkeypatch, feedback_entries, managed_cases):
    fb = tmp_path / "eval_citation_feedback.jsonl"
    fb.write_text("\n".join(json.dumps(e) for e in feedback_entries), encoding="utf-8")
    monkeypatch.setattr(gss, "feedback_path", lambda: str(fb))
    monkeypatch.setattr(gss, "_managed_dir", lambda: str(tmp_path / "gold_sets"))
    if managed_cases is not None:
        gss.write_managed_cases("ds1", managed_cases)


def _fb(question, dataset_id, verdict, doc, page=None):
    cit = {"dataset_id": dataset_id, "doc_id": doc, "doc_name": doc, "page": page}
    return {"id": f"fb-{question}-{verdict}", "question": question,
            "provenance": {"verdict": verdict, "citation": cit}}


def test_captured_cases_filtered_by_dataset_and_folded_by_question(tmp_path, monkeypatch):
    entries = [
        _fb("What treats insomnia?", "ds1", "correct", "Herbs.pdf", 12),
        _fb("What treats insomnia?", "ds1", "wrong", "Wrong.pdf", 3),
        _fb("Other-dataset q", "ds2", "correct", "Elsewhere.pdf"),
    ]
    _seed(tmp_path, monkeypatch, entries, None)
    cases = gss.captured_cases_for_dataset("ds1")
    assert len(cases) == 1  # ds2 excluded; ds1's two verdicts folded into one question
    c = cases[0]
    assert {"doc": "Herbs.pdf", "page": 12} in c["gold_citations"]
    assert {"doc": "Wrong.pdf", "page": 3} in c["negatives"]


def test_get_gold_set_merges_managed_and_captured_live(tmp_path, monkeypatch):
    entries = [_fb("Q shared", "ds1", "correct", "Cap.pdf", 5)]
    managed = [{"id": "m1", "question": "Q shared", "gold_citations": [{"doc": "Managed.pdf"}]},
               {"id": "m2", "question": "Q managed-only", "answer_contains": ["foo"]}]
    _seed(tmp_path, monkeypatch, entries, managed)
    gold = {c["question"]: c for c in gss.get_gold_set("ds1")}
    assert set(gold) == {"Q shared", "Q managed-only"}
    shared = gold["Q shared"]
    # both sources unioned on the shared question
    assert {"doc": "Cap.pdf", "page": 5} in shared["gold_citations"]
    assert {"doc": "Managed.pdf"} in shared["gold_citations"]
    assert shared["source"] == "both"


def test_get_gold_set_preserves_answer_eval_labels_and_managed_scalars(tmp_path, monkeypatch):
    entries = [_fb("Q shared", "ds1", "correct", "Cap.pdf", 5)]
    managed = [{
        "id": "managed-id",
        "question": "Q shared",
        "gold_facts": ["fact A"],
        "answer_contains": ["term A"],
        "expects_table": False,
        "evidence_anchors": [{"document_id": "doc-a", "page": 2}],
        "expect_retrieval_query_contains": ["anchor"],
        "slice": "answer-quality",
    }]
    _seed(tmp_path, monkeypatch, entries, managed)

    case = gss.get_gold_set("ds1")[0]

    assert case["id"] == "managed-id"
    assert case["gold_facts"] == ["fact A"]
    assert case["answer_contains"] == ["term A"]
    assert case["expects_table"] is False
    assert case["evidence_anchors"] == [{"document_id": "doc-a", "page": 2}]
    assert case["expect_retrieval_query_contains"] == ["anchor"]
    assert case["slice"] == "answer-quality"
    assert {"doc": "Cap.pdf", "page": 5} in case["gold_citations"]


def test_turns_only_managed_cases_round_trip_and_merge_by_full_sequence(tmp_path, monkeypatch):
    managed = [
        {
            "id": "first",
            "turns": ["Set the context", "Ask the final question"],
            "answer_contains": ["term A"],
        },
        {
            "id": "managed-winner",
            "turns": ["Set the context", "Ask the final question"],
            "gold_facts": ["fact A"],
            "expects_table": True,
        },
    ]
    _seed(tmp_path, monkeypatch, [], managed)

    persisted = gss.read_managed_cases("ds1")
    assert len(persisted) == 2
    assert all(case["source"] == "managed" for case in persisted)

    gold = gss.get_gold_set("ds1")
    assert len(gold) == 1
    assert gold[0]["id"] == "managed-winner"
    assert gold[0]["turns"] == ["Set the context", "Ask the final question"]
    assert gold[0]["answer_contains"] == ["term A"]
    assert gold[0]["gold_facts"] == ["fact A"]
    assert gold[0]["expects_table"] is True


def test_gold_set_is_live_not_stale_when_new_flag_captured(tmp_path, monkeypatch):
    """The core requirement: appending a new capture is honored on the next
    read with no snapshot/copy step."""
    fb = tmp_path / "eval_citation_feedback.jsonl"
    fb.write_text(json.dumps(_fb("Q1", "ds1", "correct", "A.pdf")), encoding="utf-8")
    monkeypatch.setattr(gss, "feedback_path", lambda: str(fb))
    monkeypatch.setattr(gss, "_managed_dir", lambda: str(tmp_path / "gs"))
    assert len(gss.get_gold_set("ds1")) == 1
    # A user flags another citation on a new question -> appended to the JSONL.
    with open(fb, "a", encoding="utf-8") as f:
        f.write("\n" + json.dumps(_fb("Q2", "ds1", "correct", "B.pdf")))
    assert len(gss.get_gold_set("ds1")) == 2  # honored immediately, no stale copy
