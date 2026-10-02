"""R3 correction capture: user citation verdicts become R1 eval-set entries.

A chat user who clicks a citation and finds it wrong (or finds a source
missing) is producing exactly the labeled data the R1 answer-quality harness
is starved of. This module turns that action into a durable, well-formed
eval-seed entry: one JSON line per verdict, appended to
``EVAL_CITATION_FEEDBACK_PATH`` (default ``logs/eval_citation_feedback.jsonl``
under the project base). Entries carry the eval-case fields (``question``,
``gold_citations`` seed when the verdict is CORRECT) plus full provenance
(dialog/session/message ids, the clicked citation's doc/page/image/bbox, the
answer excerpt around the marker) so a human labeler can curate them into
``test/benchmark`` gold cases without re-deriving context.

Entry building is a pure function over the stored conversation dict —
unit-testable without a live stack; the endpoint only resolves + appends.
"""

from __future__ import annotations

import json
import fcntl
import os
import re
import time
from typing import Any, Optional

from common.file_utils import get_project_base_directory

VALID_VERDICTS = ("wrong", "missing", "correct")

_ANSWER_EXCERPT_MAX_CHARS = 800


def feedback_path() -> str:
    configured = os.environ.get("EVAL_CITATION_FEEDBACK_PATH")
    if configured:
        return configured
    return os.path.join(get_project_base_directory(), "logs", "eval_citation_feedback.jsonl")


def _chunk_page(chunk: dict) -> Optional[int]:
    for key in ("page_num", "page_num_int", "page"):
        value = chunk.get(key)
        if isinstance(value, list) and value:
            value = value[0]
        if value is None or isinstance(value, bool):
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    positions = chunk.get("positions") or chunk.get("position_int") or []
    if positions and isinstance(positions[0], (list, tuple)) and positions[0]:
        try:
            return int(positions[0][0])
        except (TypeError, ValueError):
            return None
    return None


def _marker_excerpt(answer: str, citation_index: Optional[int]) -> str:
    """The sentences/rows that actually carry the clicked marker; falls back to
    the head of the answer when the marker is absent (e.g. verdict=missing)."""
    if citation_index is not None:
        marker = re.compile(rf"\[(?:ID:)?{citation_index}\]")
        units = [line for line in (answer or "").splitlines() if marker.search(line)]
        if units:
            return "\n".join(units)[:_ANSWER_EXCERPT_MAX_CHARS]
    return (answer or "")[:_ANSWER_EXCERPT_MAX_CHARS]


def build_citation_feedback_entry(
    conv_dict: dict,
    *,
    message_id: str,
    verdict: str,
    citation_index: Optional[int] = None,
    note: str = "",
    figure_label: str = "",
    figure_subject: str = "",
) -> dict[str, Any]:
    """Build the eval-seed entry from the stored conversation. Raises ValueError
    on unresolvable input (bad verdict, unknown message, out-of-range index)."""
    verdict = str(verdict or "").strip().lower()
    if verdict not in VALID_VERDICTS:
        raise ValueError(f"verdict must be one of {VALID_VERDICTS}")
    if verdict != "missing" and citation_index is None:
        raise ValueError("citation_index is required unless verdict is 'missing'")

    messages = conv_dict.get("message") or []
    message_index = next(
        (i for i, m in enumerate(messages) if m.get("id") == message_id and m.get("role") == "assistant"),
        None,
    )
    if message_index is None:
        raise ValueError("assistant message not found")
    answer = str(messages[message_index].get("content") or "")
    question = next(
        (str(m.get("content") or "") for m in reversed(messages[:message_index]) if m.get("role") == "user"),
        "",
    )

    citation: dict[str, Any] = {}
    if citation_index is not None:
        references = conv_dict.get("reference") or []
        ref_index = (message_index - 1) // 2
        reference = references[ref_index] if 0 <= ref_index < len(references) else None
        chunks = (reference or {}).get("chunks") or []
        if not (0 <= int(citation_index) < len(chunks)):
            raise ValueError(f"citation_index {citation_index} out of range ({len(chunks)} chunks)")
        chunk = chunks[int(citation_index)]
        citation = {
            "index": int(citation_index),
            "doc_id": chunk.get("doc_id") or chunk.get("document_id") or "",
            "dataset_id": chunk.get("kb_id") or chunk.get("dataset_id") or "",
            "doc_name": chunk.get("docnm_kwd") or chunk.get("document_name") or "",
            "page": _chunk_page(chunk),
            "image_id": chunk.get("image_id") or chunk.get("img_id") or "",
            "positions": chunk.get("positions") or chunk.get("position_int") or [],
        }

    entry: dict[str, Any] = {
        "id": f"fb-{int(time.time() * 1000)}",
        "question": question,
        "provenance": {
            "source": "citation_feedback",
            "verdict": verdict,
            "note": str(note or "")[:2000],
            "dialog_id": conv_dict.get("dialog_id") or "",
            "session_id": conv_dict.get("id") or "",
            "message_id": message_id,
            "answer_excerpt": _marker_excerpt(answer, citation_index),
            "citation": citation,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        },
    }
    # Optional figure gold: the user names the label↔subject pairing the R1
    # figure-attribution metric consumes ("Fig. 10" ↔ "Shi Quan Da Bu Tang").
    figure_label = str(figure_label or "").strip()
    figure_subject = str(figure_subject or "").strip()
    if figure_label and figure_subject:
        entry["figure_targets"] = [{"label": figure_label[:120], "subject": figure_subject[:300]}]
    # A confirmed-correct citation is directly usable as gold; wrong/missing
    # verdicts stay in provenance for the labeler to convert (a negative gold
    # citation has no schema slot yet — deliberately not invented here).
    if verdict == "correct" and (citation.get("doc_name") or citation.get("doc_id")):
        gold: dict[str, Any] = {"doc": citation.get("doc_name") or citation.get("doc_id")}
        if citation.get("page") is not None:
            gold["page"] = citation["page"]
        # Vision evidence is retrieved as a REGION crop, so the crop id is what
        # the labeler actually confirmed — keeping only doc+page would score
        # "some text on page 90" as equal to "the figure they pointed at".
        if citation.get("image_id"):
            gold["region"] = citation["image_id"]
        entry["gold_citations"] = [gold]
    return entry


def build_direct_feedback_entry(
    *,
    question: str,
    dataset_id: str,
    verdict: str,
    doc_id: str = "",
    doc_name: str = "",
    page: Optional[int] = None,
    image_id: str = "",
    citation_index: Optional[int] = None,
    answer_excerpt: str = "",
    note: str = "",
    figure_label: str = "",
    figure_subject: str = "",
) -> dict:
    """Build a feedback entry from EXPLICIT citation fields (no stored
    conversation needed). Used by clients that already hold the reference chunk
    — notably rf-chat, which cannot supply a RAGFlow message id. Produces the
    SAME entry shape as build_citation_feedback_entry so both feed one gold set.
    """
    verdict = str(verdict or "").strip().lower()
    if verdict not in VALID_VERDICTS:
        raise ValueError(f"verdict must be one of {VALID_VERDICTS}")
    question = str(question or "").strip()
    if not question:
        raise ValueError("question is required")
    citation = {
        "index": int(citation_index) if citation_index is not None else None,
        "doc_id": str(doc_id or ""),
        "dataset_id": str(dataset_id or ""),
        "doc_name": str(doc_name or ""),
        "page": page,
        "image_id": str(image_id or ""),
        "positions": [],
    }
    entry: dict[str, Any] = {
        "id": f"fb-{int(time.time() * 1000)}",
        "question": question,
        "provenance": {
            "source": "direct_feedback",
            "verdict": verdict,
            "note": str(note or "")[:2000],
            "answer_excerpt": str(answer_excerpt or "")[:_ANSWER_EXCERPT_MAX_CHARS],
            "citation": citation,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        },
    }
    figure_label = str(figure_label or "").strip()
    figure_subject = str(figure_subject or "").strip()
    if figure_label and figure_subject:
        entry["figure_targets"] = [{"label": figure_label[:120], "subject": figure_subject[:300]}]
    if verdict == "correct" and (doc_name or doc_id):
        gold: dict[str, Any] = {"doc": doc_name or doc_id}
        if page is not None:
            gold["page"] = page
        # Same shape as the citation-index path, which this one documents itself
        # as mirroring: a verdict covers the crop and its text together, so the
        # crop id belongs in the gold, not only in provenance.
        if image_id:
            gold["region"] = str(image_id)
        entry["gold_citations"] = [gold]
    return entry


def append_citation_feedback(entry: dict) -> str:
    """Durably append one event under the same file lock used by recovery."""
    path = feedback_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with os.fdopen(fd, "ab", closefd=False) as stream:
            stream.write(line.encode("utf-8"))
            stream.flush()
            os.fsync(fd)
        # Persist a newly created journal's directory entry as well as its
        # contents. Do this under the shared lock, also safe for later appends.
        directory_fd = os.open(os.path.dirname(path), os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        os.close(fd)
    return path
