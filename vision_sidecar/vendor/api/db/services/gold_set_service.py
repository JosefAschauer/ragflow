"""Per-dataset gold set — the single, always-live source of truth for the
dataset-canvas Evaluation tab.

A dataset's gold set is the UNION, computed fresh on every read, of:
  1. MANAGED cases authored/imported in the Eval tab
     (``logs/gold_sets/<dataset_id>.json``), and
  2. CAPTURED cases from user correctness flags — the R3 citation-feedback
     JSONL (``eval_citation_feedback.jsonl``), filtered to this dataset.

Because both are read live and merged on demand (no cached snapshot), the
evaluation ALWAYS reflects the latest captures: once a user flags another
correct/wrong citation, the next eval run honors it without any copy step.

Case shape (superset of what the eval consumers need; ``question`` or
``turns`` is required):
    {"id", "question" | "turns",
     "gold_citations": [{"doc","page"?}, ...],   # positives (retrieval + answer)
     "negatives":      [{"doc","page"?}, ...],    # wrong/missing flags
     "figure_targets": [{"label","subject"}, ...],
     "answer_contains" / "gold_facts" / "expects_table" / ...,
     "source": "managed" | "captured"}
"""

from __future__ import annotations

import json
import os
from typing import Any

from api.db.services.eval_feedback_service import feedback_path
from common.file_utils import get_project_base_directory

# Fields that combine additively when a managed case and captured feedback share
# a question. Other managed fields are preserved as scalars (managed wins), so
# the live answer-eval path does not silently discard table, multi-turn, or
# evidence-anchor gold that the static runner understands.
_UNION_FIELDS = (
    "gold_citations",
    "negatives",
    "figure_targets",
    "answer_contains",
    "gold_facts",
    "evidence_anchors",
    "expect_retrieval_query_contains",
    "expect_retrieval_query_excludes",
)


def _case_key(case: dict[str, Any]) -> str | None:
    """Return a stable identity for single- or multi-turn evaluation cases."""
    question = str(case.get("question") or "").strip()
    if question:
        return f"question:{question}"

    turns = [str(turn).strip() for turn in case.get("turns") or [] if str(turn).strip()]
    if turns:
        return "turns:" + json.dumps(turns, ensure_ascii=False, separators=(",", ":"))
    return None


def _managed_dir() -> str:
    configured = os.environ.get("GOLD_SET_DIR")
    if configured:
        return configured
    return os.path.join(get_project_base_directory(), "logs", "gold_sets")


def _managed_path(dataset_id: str) -> str:
    safe = "".join(c for c in str(dataset_id) if c.isalnum() or c in "-_") or "unknown"
    return os.path.join(_managed_dir(), f"{safe}.json")


def read_managed_cases(dataset_id: str) -> list[dict[str, Any]]:
    path = _managed_path(dataset_id)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    cases = data.get("cases") if isinstance(data, dict) else data
    out = []
    for c in cases or []:
        if isinstance(c, dict) and _case_key(c):
            out.append({**c, "source": "managed"})
    return out


def write_managed_cases(dataset_id: str, cases: list[dict[str, Any]]) -> None:
    os.makedirs(_managed_dir(), exist_ok=True)
    clean = [
        {k: v for k, v in c.items() if k != "source"}
        for c in cases
        if isinstance(c, dict) and _case_key(c)
    ]
    tmp = _managed_path(dataset_id) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"dataset_id": dataset_id, "cases": clean}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _managed_path(dataset_id))


def _iter_captured() -> list[dict[str, Any]]:
    path = feedback_path()
    out: list[dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        return []
    return out


def captured_cases_for_dataset(dataset_id: str) -> list[dict[str, Any]]:
    """Live-read the citation-feedback JSONL and fold this dataset's verdicts
    into gold cases keyed by question. correct -> gold_citations; wrong/missing
    -> negatives; figure_targets carried through."""
    wanted = str(dataset_id or "").strip()
    by_q: dict[str, dict[str, Any]] = {}
    for entry in _iter_captured():
        prov = entry.get("provenance") or {}
        citation = prov.get("citation") or {}
        if str(citation.get("dataset_id") or "").strip() != wanted:
            continue
        question = str(entry.get("question") or "").strip()
        if not question:
            continue
        case = by_q.setdefault(
            question,
            {"id": entry.get("id") or f"cap-{len(by_q)}", "question": question,
             "gold_citations": [], "negatives": [], "figure_targets": [], "source": "captured"},
        )
        verdict = str(prov.get("verdict") or "").lower()
        ref = {"doc": citation.get("doc_name") or citation.get("doc_id") or ""}
        if citation.get("page") is not None:
            ref["page"] = citation["page"]
        # Evidence is shown as a crop AND its text, and the labeler's verdict
        # covers both — so the crop identity is part of what they confirmed.
        # Provenance has always recorded it; only the derived gold dropped it,
        # which flattened every flagged figure to "some chunk on that page".
        # Deriving it here rather than only at write time recovers the
        # granularity of verdicts already collected.
        if citation.get("image_id"):
            ref["region"] = citation["image_id"]
        if verdict == "correct":
            for g in entry.get("gold_citations") or [ref]:
                g = dict(g)
                if not g.get("region") and citation.get("image_id"):
                    g["region"] = citation["image_id"]
                if g not in case["gold_citations"]:
                    case["gold_citations"].append(g)
        elif verdict in ("wrong", "missing") and ref.get("doc") and ref not in case["negatives"]:
            case["negatives"].append(ref)
        for ft in entry.get("figure_targets") or []:
            if ft not in case["figure_targets"]:
                case["figure_targets"].append(ft)
    return list(by_q.values())


def get_gold_set(dataset_id: str) -> list[dict[str, Any]]:
    """The dataset's current gold set: managed cases + captured cases, merged
    live. Cases are keyed by question, or by the full turn sequence when no
    question is present. Managed cases win on scalar fields while additive
    evaluation labels are unioned."""
    merged: dict[str, dict[str, Any]] = {}
    for case in captured_cases_for_dataset(dataset_id) + read_managed_cases(dataset_id):
        case_key = _case_key(case)
        if not case_key:
            continue
        if case_key not in merged:
            item = {key: value for key, value in case.items() if key not in ("source", "sources")}
            item["id"] = item.get("id") or f"g-{len(merged)}"
            if case.get("question"):
                item["question"] = str(case["question"]).strip()
            for key in _UNION_FIELDS:
                item[key] = list(case.get(key) or [])
            item["sources"] = {case.get("source", "captured")}
            merged[case_key] = item
        else:
            m = merged[case_key]
            for key in _UNION_FIELDS:
                for item in case.get(key) or []:
                    if item not in m[key]:
                        m[key].append(item)
            # Iteration order is captured then managed, so this makes the
            # documented "managed wins on scalar fields" rule real while list
            # fields above remain unions.
            for key, value in case.items():
                if key not in _UNION_FIELDS and key not in ("question", "source", "sources"):
                    m[key] = value
            m["sources"].add(case.get("source", "captured"))
    out = []
    for m in merged.values():
        srcs = m.pop("sources")
        m["source"] = "both" if len(srcs) > 1 else next(iter(srcs), "captured")
        out.append(m)
    return out


def gold_set_summary(dataset_id: str) -> dict[str, Any]:
    cases = get_gold_set(dataset_id)
    return {
        "total": len(cases),
        "with_positives": sum(1 for c in cases if c.get("gold_citations")),
        "with_negatives": sum(1 for c in cases if c.get("negatives")),
        "with_figures": sum(1 for c in cases if c.get("figure_targets")),
        "managed": sum(1 for c in cases if c.get("source") in ("managed", "both")),
        "captured": sum(1 for c in cases if c.get("source") in ("captured", "both")),
    }
