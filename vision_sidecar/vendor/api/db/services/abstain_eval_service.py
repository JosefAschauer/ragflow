"""P2-4b — abstain-adjudication metric + A/B (RFC §10). Scores the residual-VLM lane's
merge/split/abstain decisions against the P2-4a gold labels.

The metric keeps abstain as its OWN outcome — it is NEVER blended into false-merge or
false-split (codex plan review). Over the labelled candidates (gold ∈ {merge, split}), a
model decision (merge | split | abstain) lands in one of six cells:

    gold=merge : model merge -> correct_merge ; split -> false_split      ; abstain -> abstain_on_merge (a missed merge)
    gold=split : model merge -> false_merge   ; split -> correct_split    ; abstain -> abstain_on_split (correct: no group)

Reported as conditional rates: false-MERGE among gold-split (the HARMFUL error), false-SPLIT
among gold-merge, plus correct/abstain rates per stratum and overall coverage. The A/B
compares the P1-only baseline (every candidate abstained — P1 forms no residual group) with
the P1+VLM decisions. Decisions are consumed from a SNAPSHOT (replay-deterministic); building
that snapshot from a live model is a separate step (``artifact_enrichment.adjudicate_decisions_for_eval``).
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from datetime import datetime, timezone
from typing import Any

import api.db.services.artifact_gold_service as gold

_OUTCOME_DECISIONS = ("merge", "split", "abstain")


def labels_from_records(labelled_records: list[dict[str, Any]]) -> dict[str, str]:
    """``{candidate_key: 'merge'|'split'}`` from ``artifact_gold_service.labelled_records``."""
    return {r["candidate_key"]: r["label"] for r in labelled_records if r.get("label") in ("merge", "split")}


def _normalize(decision: Any) -> str:
    """A model decision for scoring: merge | split | abstain. Any operational non-verdict
    (no_crop / error / missing) collapses to ``abstain`` — the lane produced no group, which is
    the honest P1 outcome; it is NOT a false split."""
    return decision if decision in _OUTCOME_DECISIONS else "abstain"


def _rate(numerator: int, denominator: int) -> float | None:
    return (numerator / denominator) if denominator else None


def score_abstain_adjudication(labels: dict[str, str], decisions: dict[str, str]) -> dict[str, Any]:
    """The 2×3 confusion + conditional rates. ``labels``: candidate_key→gold(merge|split).
    ``decisions``: candidate_key→model decision (missing ⇒ abstain)."""
    cells = {"correct_merge": 0, "false_split": 0, "abstain_on_merge": 0,
             "false_merge": 0, "correct_split": 0, "abstain_on_split": 0}
    for key, gold_label in labels.items():
        d = _normalize(decisions.get(key, "abstain"))
        if gold_label == "merge":
            cells["correct_merge" if d == "merge" else "false_split" if d == "split" else "abstain_on_merge"] += 1
        else:  # gold_label == "split"
            cells["false_merge" if d == "merge" else "correct_split" if d == "split" else "abstain_on_split"] += 1

    n_merge = cells["correct_merge"] + cells["false_split"] + cells["abstain_on_merge"]
    n_split = cells["false_merge"] + cells["correct_split"] + cells["abstain_on_split"]
    n = n_merge + n_split
    decided = cells["correct_merge"] + cells["false_split"] + cells["false_merge"] + cells["correct_split"]
    return {
        "n": n, "n_gold_merge": n_merge, "n_gold_split": n_split,
        "cells": cells,
        # HARMFUL error, conditioned on the stratum it can occur in:
        "false_merge_rate": _rate(cells["false_merge"], n_split),   # among gold-split
        "false_split_rate": _rate(cells["false_split"], n_merge),   # among gold-merge
        # value the lane adds / misses (abstain is a MISS on gold-merge, not an error):
        "correct_merge_rate": _rate(cells["correct_merge"], n_merge),
        "correct_split_rate": _rate(cells["correct_split"], n_split),
        "abstain_on_merge_rate": _rate(cells["abstain_on_merge"], n_merge),
        "abstain_on_split_rate": _rate(cells["abstain_on_split"], n_split),
        "coverage": _rate(decided, n),  # fraction the model actually decided (non-abstain)
    }


def p1_only_decisions(labels: dict[str, str]) -> dict[str, str]:
    """The P1-only baseline: P1 forms NO residual group, so every labelled candidate is an
    abstain. (Structurally 0 false-merge and 0 false-split — the A/B shows what the VLM adds
    and what it costs relative to this honest-leftovers baseline.)"""
    return {key: "abstain" for key in labels}


def run_abstain_ab(labels: dict[str, str], vlm_decisions: dict[str, str]) -> dict[str, Any]:
    """A/B: P1-only (all abstain) vs P1+VLM (the decision snapshot). Returns both metric blocks
    and the key deltas (VLM minus P1-only) a gold gate reads."""
    p1 = score_abstain_adjudication(labels, p1_only_decisions(labels))
    vlm = score_abstain_adjudication(labels, vlm_decisions)

    def _delta(field: str) -> float | None:
        a, b = vlm.get(field), p1.get(field)
        return None if a is None or b is None else a - b

    return {
        "p1_only": p1,
        "p1_vlm": vlm,
        "deltas": {
            "false_merge_rate": _delta("false_merge_rate"),   # cost the VLM introduces
            "false_split_rate": _delta("false_split_rate"),
            "correct_merge_rate": _delta("correct_merge_rate"),  # value the VLM adds
            "coverage": _delta("coverage"),
        },
    }


# --- Replay-snapshot persistence (RFC §10 P2-4b) --------------------------------------------
# The A/B result is stored WITH the raw decision snapshot (model id, per-candidate decision) so a
# metric regression re-scores the SAME decisions deterministically; a live model run is captured
# once. Stored in the artifact-gold dir (a sibling of the labels), locked with the same per-dataset
# lock; it NEVER touches the citation gold set.

def _abtest_path(dataset_id: str) -> str:
    return os.path.join(gold._gold_dir(), f"{gold._safe_dataset_component(dataset_id)}.abtest.json")


def save_ab_result(dataset_id: str, model_id: str, decisions: dict[str, str], ab_result: dict[str, Any]) -> dict[str, Any]:
    """Persist an A/B run (snapshot + result) atomically under the dataset's per-dataset lock."""
    payload = {
        "dataset_id": dataset_id,
        "model_id": str(model_id or ""),
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "decisions": decisions,
        "ab_result": ab_result,
    }
    with gold._locked(dataset_id):
        os.makedirs(gold._gold_dir(), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=gold._gold_dir(), prefix=f"{gold._safe_dataset_component(dataset_id)}.abtest.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, _abtest_path(dataset_id))
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)
            raise
    return payload


def read_ab_result(dataset_id: str) -> dict[str, Any] | None:
    """The stored A/B run, or None if none exists. A corrupt file RAISES (never silently None)."""
    try:
        with open(_abtest_path(dataset_id), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as e:
        raise RuntimeError(f"abstain A/B result file is corrupt: {_abtest_path(dataset_id)}: {e}") from e
