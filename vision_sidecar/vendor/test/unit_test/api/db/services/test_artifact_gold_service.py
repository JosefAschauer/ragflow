"""P2-4a — abstain-candidate gold service: canonical identity, provenance, atomic
round-trip, label validation, re-export merge, and the labelled/summary readers."""

import api.db.services.artifact_gold_service as gold
import pytest


@pytest.fixture(autouse=True)
def _tmp_gold_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(gold, "_gold_dir", lambda: str(tmp_path / "artifact_gold"))


def _cand(member_ids, reason="tie_run", crops=None, page=1):
    return {
        "reason": reason,
        "member_ids": list(member_ids),
        "crop_img_ids": list(crops or [f"c-{m}" for m in member_ids]),
        "page_num": page,
        "walk_positions": list(range(len(member_ids))),
    }


def _record(ds="kb1", doc="d1", gen="100", ids=("a", "b"), preview="left\nright"):
    return gold.build_candidate_record(
        dataset_id=ds, doc_id=doc, parse_generation=gen, grouper_version="3",
        candidate=_cand(ids), ocr_preview=preview,
    )


def test_canonical_descriptor_sorts_members_and_carries_identity():
    c = gold.canonical_descriptor("kb1", "d1", "100", ["b", "a", "c"], "3")
    assert c["member_ids"] == ["a", "b", "c"]  # order-independent
    assert c == {"dataset_id": "kb1", "doc_id": "d1", "parse_generation": "100",
                 "grouper_version": "3", "member_ids": ["a", "b", "c"]}


def test_candidate_key_is_deterministic_and_identity_scoped():
    base = gold.canonical_descriptor("kb1", "d1", "100", ["a", "b"], "3")
    assert gold.candidate_key(base) == gold.candidate_key(
        gold.canonical_descriptor("kb1", "d1", "100", ["b", "a"], "3"))  # member order irrelevant
    # every identity component changes the key — a stale label can't rematch
    assert gold.candidate_key(base) != gold.candidate_key(
        gold.canonical_descriptor("kb1", "d1", "101", ["a", "b"], "3"))  # reparse
    assert gold.candidate_key(base) != gold.candidate_key(
        gold.canonical_descriptor("kb1", "d1", "100", ["a", "b"], "4"))  # grouper bump
    assert gold.candidate_key(base) != gold.candidate_key(
        gold.canonical_descriptor("kb2", "d1", "100", ["a", "b"], "3"))  # other dataset
    assert gold.candidate_key(base) != gold.candidate_key(
        gold.canonical_descriptor("kb1", "d2", "100", ["a", "b"], "3"))  # other doc


def test_build_candidate_record_is_unlabelled_with_provenance():
    r = _record()
    assert r["label"] is None and r["labeler"] is None and r["labeled_at"] is None
    assert r["generator_version"] == gold.GENERATOR_VERSION
    assert r["exported_at"] and r["reason"] == "tie_run"
    assert r["crop_img_ids"] == ["c-a", "c-b"] and r["ocr_preview"] == "left\nright"
    assert r["canonical"]["member_ids"] == ["a", "b"]


def test_write_read_round_trip():
    recs = [_record(ids=("a", "b")), _record(ids=("c", "d"))]
    gold.write_records("kb1", recs)
    back = gold.read_records("kb1")
    assert {r["candidate_key"] for r in back} == {r["candidate_key"] for r in recs}


def test_read_missing_dataset_is_empty():
    assert gold.read_records("nope") == []


def test_set_label_validates_and_clears():
    r = _record()
    gold.write_records("kb1", [r])
    assert gold.set_label("kb1", r["candidate_key"], "merge", labeler="me@x") is True
    got = gold.read_records("kb1")[0]
    assert got["label"] == "merge" and got["labeler"] == "me@x" and got["labeled_at"]
    # clear
    assert gold.set_label("kb1", r["candidate_key"], None) is True
    assert gold.read_records("kb1")[0]["label"] is None
    assert gold.read_records("kb1")[0]["labeled_at"] is None
    # unknown label rejected
    with pytest.raises(ValueError):
        gold.set_label("kb1", r["candidate_key"], "combine")
    # unknown key is a no-op
    assert gold.set_label("kb1", "no-such-key", "merge") is False


def test_merge_exported_preserves_prior_label_and_drops_stale():
    r1 = _record(ids=("a", "b"))
    labelled = {**r1, "label": "split", "labeler": "me@x", "labeled_at": "t0"}
    # re-export same doc: same candidate (refreshed preview) + a new one; a stale-gen
    # candidate that no longer surfaces is dropped.
    r1b = _record(ids=("a", "b"), preview="left2\nright2")
    r2 = _record(ids=("e", "f"))
    merged = gold.merge_exported_candidates([labelled], [r1b, r2])
    by_key = {r["candidate_key"]: r for r in merged}
    assert len(merged) == 2
    kept = by_key[r1b["candidate_key"]]
    assert kept["label"] == "split" and kept["labeler"] == "me@x"  # human label preserved
    assert kept["ocr_preview"] == "left2\nright2"  # volatile field refreshed
    assert by_key[r2["candidate_key"]]["label"] is None
    old_gen_record = _record(ids=("a", "b"), gen="99")
    assert old_gen_record["candidate_key"] not in by_key  # stale parse generation gone


def test_merge_exported_scopes_staleness_per_document():
    # Labels for doc d2 MUST survive a re-export that only covers doc d1 (codex Critical).
    d1 = {**_record(doc="d1", ids=("a", "b")), "label": "merge", "labeler": "me"}
    d2 = {**_record(doc="d2", ids=("c", "d")), "label": "split", "labeler": "me"}
    # re-export d1 only (d1's candidate no longer surfaces -> dropped); d2 untouched.
    merged = gold.merge_exported_candidates([d1, d2], [_record(doc="d1", ids=("x", "y"))])
    docs = {r["canonical"]["doc_id"]: r for r in merged}
    assert set(docs) == {"d1", "d2"}
    assert docs["d2"]["label"] == "split"  # other document's label preserved
    assert docs["d1"]["canonical"]["member_ids"] == ["x", "y"]  # d1 refreshed


def test_merge_carry_over_requires_full_canonical_match():
    # A prior label is carried onto a fresh record ONLY when the full descriptor matches —
    # a bare key match (forged here) must NOT transplant a verdict (hash is an index).
    fresh = _record(ids=("a", "b"))
    forged_prior = {**_record(ids=("a", "b")), "label": "merge",
                    "candidate_key": fresh["candidate_key"],
                    "canonical": {**fresh["canonical"], "member_ids": ["z", "z"]}}
    merged = gold.merge_exported_candidates([forged_prior], [fresh])
    assert merged[0]["label"] is None  # canonical mismatch -> no carry-over


def test_persist_export_round_trip_and_preserves_other_docs(tmp_path, monkeypatch):
    d2 = {**_record(doc="d2", ids=("c", "d")), "label": "split", "labeler": "me"}
    gold.write_records("kb1", [d2])
    gold.set_label("kb1", d2["candidate_key"], "split", labeler="me")
    gold.persist_export("kb1", [_record(doc="d1", ids=("a", "b"))])
    docs = {r["canonical"]["doc_id"] for r in gold.read_records("kb1")}
    assert docs == {"d1", "d2"}  # single-doc export did not wipe d2


def test_unsafe_dataset_id_rejected():
    for bad in ("../../gold_sets/kb1", "a/b", "..", ""):
        with pytest.raises(ValueError):
            gold._gold_path(bad)


def test_corrupt_gold_file_raises_not_silently_empty(tmp_path, monkeypatch):
    import os
    os.makedirs(str(tmp_path / "artifact_gold"), exist_ok=True)
    with open(str(tmp_path / "artifact_gold" / "kb1.json"), "w") as f:
        f.write("{ not valid json")
    with pytest.raises(RuntimeError):
        gold.read_records("kb1")


def test_labelled_records_excludes_unsure_and_unlabelled():
    a, b, c = _record(ids=("a",)), _record(ids=("b",)), _record(ids=("c",))
    gold.write_records("kb1", [a, b, c])
    gold.set_label("kb1", a["candidate_key"], "merge")
    gold.set_label("kb1", b["candidate_key"], "unsure")
    labelled = gold.labelled_records("kb1")
    assert [r["candidate_key"] for r in labelled] == [a["candidate_key"]]


def test_gold_summary_counts():
    recs = [_record(ids=(x,)) for x in ("a", "b", "c", "d")]
    gold.write_records("kb1", recs)
    gold.set_label("kb1", recs[0]["candidate_key"], "merge")
    gold.set_label("kb1", recs[1]["candidate_key"], "split")
    gold.set_label("kb1", recs[2]["candidate_key"], "unsure")
    assert gold.gold_summary("kb1") == {
        "total": 4, "merge": 1, "split": 1, "unsure": 1, "unlabelled": 1, "invalid": 0}


def test_gold_summary_surfaces_invalid_handedited_label():
    r = _record()
    # simulate a human hand-editing the JSON with a typo the writer never produced
    gold.write_records("kb1", [{**r, "label": "Merge"}])
    assert gold.gold_summary("kb1")["invalid"] == 1
    assert gold.labelled_records("kb1") == []  # excluded from scoring, not silently counted
