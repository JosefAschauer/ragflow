"""P2-4b — abstain-adjudication metric + A/B. The load-bearing property (codex Critical):
abstain is its OWN outcome, never blended into false-merge or false-split."""

import api.db.services.abstain_eval_service as ev
import api.db.services.artifact_gold_service as gold
import pytest


def test_all_correct_has_zero_error_rates():
    labels = {"m1": "merge", "m2": "merge", "s1": "split", "s2": "split"}
    decisions = {"m1": "merge", "m2": "merge", "s1": "split", "s2": "split"}
    r = ev.score_abstain_adjudication(labels, decisions)
    assert r["false_merge_rate"] == 0.0 and r["false_split_rate"] == 0.0
    assert r["correct_merge_rate"] == 1.0 and r["correct_split_rate"] == 1.0
    assert r["coverage"] == 1.0
    assert r["cells"]["correct_merge"] == 2 and r["cells"]["correct_split"] == 2


def test_false_merge_is_conditioned_on_gold_split():
    # gold=split but model merged → the HARMFUL error, among gold-split only.
    labels = {"s1": "split", "s2": "split", "m1": "merge"}
    decisions = {"s1": "merge", "s2": "split", "m1": "merge"}
    r = ev.score_abstain_adjudication(labels, decisions)
    assert r["cells"]["false_merge"] == 1
    assert r["false_merge_rate"] == 0.5  # 1 of 2 gold-split
    assert r["false_split_rate"] == 0.0  # no gold-merge was split


def test_abstain_on_gold_merge_is_not_false_split():
    # THE codex Critical: a model abstain on a gold-merge is a MISS, never a false split.
    labels = {"m1": "merge", "m2": "merge"}
    decisions = {"m1": "abstain", "m2": "split"}
    r = ev.score_abstain_adjudication(labels, decisions)
    assert r["cells"]["abstain_on_merge"] == 1
    assert r["cells"]["false_split"] == 1
    assert r["false_split_rate"] == 0.5  # ONLY the explicit split, not the abstain
    assert r["abstain_on_merge_rate"] == 0.5
    assert r["coverage"] == 0.5  # one of two was decided


def test_abstain_on_gold_split_is_correct_outcome_not_false_merge():
    labels = {"s1": "split", "s2": "split"}
    decisions = {"s1": "abstain", "s2": "abstain"}
    r = ev.score_abstain_adjudication(labels, decisions)
    assert r["false_merge_rate"] == 0.0  # abstaining never merges
    assert r["cells"]["abstain_on_split"] == 2
    assert r["coverage"] == 0.0


def test_missing_and_operational_decisions_collapse_to_abstain():
    labels = {"m1": "merge", "s1": "split"}
    decisions = {"m1": "no_crop", "s1": "lane_off"}  # operational failure + lane-never-ran
    r = ev.score_abstain_adjudication(labels, decisions)
    assert r["cells"]["abstain_on_merge"] == 1 and r["cells"]["abstain_on_split"] == 1
    assert r["false_merge_rate"] == 0.0 and r["false_split_rate"] == 0.0  # neither is a false verdict


def test_empty_labels_rates_are_none_not_divide_by_zero():
    r = ev.score_abstain_adjudication({}, {})
    assert r["n"] == 0
    assert r["false_merge_rate"] is None and r["coverage"] is None


def test_p1_only_is_all_abstain():
    labels = {"m1": "merge", "s1": "split"}
    assert ev.p1_only_decisions(labels) == {"m1": "abstain", "s1": "abstain"}


def test_ab_baseline_has_zero_error_and_vlm_deltas():
    labels = {"m1": "merge", "m2": "merge", "s1": "split", "s2": "split"}
    vlm = {"m1": "merge", "m2": "abstain", "s1": "split", "s2": "merge"}
    ab = ev.run_abstain_ab(labels, vlm)
    # P1-only: forms no group -> 0 false-merge, 0 false-split, 0 correct-merge
    assert ab["p1_only"]["false_merge_rate"] == 0.0
    assert ab["p1_only"]["correct_merge_rate"] == 0.0
    # VLM: one correct merge of two gold-merge (0.5); one false merge of two gold-split (0.5)
    assert ab["p1_vlm"]["correct_merge_rate"] == 0.5
    assert ab["p1_vlm"]["false_merge_rate"] == 0.5
    # deltas = VLM gains correct merges at the cost of false merges vs the baseline
    assert ab["deltas"]["correct_merge_rate"] == 0.5
    assert ab["deltas"]["false_merge_rate"] == 0.5


def test_labels_from_records_filters_to_merge_split():
    records = [
        {"candidate_key": "k1", "label": "merge"},
        {"candidate_key": "k2", "label": "unsure"},
        {"candidate_key": "k3", "label": None},
        {"candidate_key": "k4", "label": "split"},
    ]
    assert ev.labels_from_records(records) == {"k1": "merge", "k4": "split"}


def test_ab_result_persistence_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(gold, "_gold_dir", lambda: str(tmp_path / "artifact_gold"))
    assert ev.read_ab_result("kb1") is None  # nothing stored yet
    labels = {"m1": "merge", "s1": "split"}
    decisions = {"m1": "merge", "s1": "abstain"}
    ab = ev.run_abstain_ab(labels, decisions)
    ev.save_ab_result("kb1", "qwen-vl", decisions, ab)
    back = ev.read_ab_result("kb1")
    assert back["model_id"] == "qwen-vl"
    assert back["decisions"] == decisions
    assert back["ab_result"]["p1_vlm"]["correct_merge_rate"] == 1.0


def test_ab_result_corrupt_file_raises(tmp_path, monkeypatch):
    import os
    monkeypatch.setattr(gold, "_gold_dir", lambda: str(tmp_path / "artifact_gold"))
    os.makedirs(str(tmp_path / "artifact_gold"), exist_ok=True)
    with open(str(tmp_path / "artifact_gold" / "kb1.abtest.json"), "w") as f:
        f.write("{bad")
    with pytest.raises(RuntimeError):
        ev.read_ab_result("kb1")
