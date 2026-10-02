"""Per-dataset ABSTAIN-CANDIDATE gold set — merge/split ground truth for the §3c
residual-VLM lane (RFC §10 P2-4a).

This is DELIBERATELY separate from ``gold_set_service`` (which is question→citation
gold for retrieval/answer eval). The truth here is per grouping CANDIDATE: did the
deterministic P1 grouper's abstain on this adjacent member-set deserve a *merge* or
a *split*? A human labels the candidates that ``discover_abstain_candidates`` surfaces;
P2-4b scores the VLM's decisions against these labels.

Identity is a CANONICAL descriptor, not a bare member-id hash (codex plan review): a
reparse regenerates chunk ids, and two datasets can share a member-id list, so a label
must be pinned to ``dataset_id``, ``doc_id``, the document's parse generation
(``process_begin_at`` — the stable revision signal enrichment already fences on) and the
grouper version, alongside the sorted member ids. ``candidate_key`` is a hash of that
canonical descriptor, used only as a stable index; the descriptor itself is persisted and
carry-over of a human label requires the FULL descriptor to match, so a hash collision can
never transplant a verdict.

Storage: ``logs/artifact_gold/<dataset_id>.json`` (per-dataset advisory lock around every
read-modify-write; atomic unique-temp + replace). This module NEVER touches
``gold_set_service``'s ``logs/gold_sets/`` — the dataset id is validated as a bare filename
and the resolved path is asserted to stay inside the artifact-gold dir. One record per
candidate:

    {"candidate_key", "canonical": {"dataset_id","doc_id","parse_generation",
       "grouper_version","member_ids":[sorted]},
     "reason", "page_num", "crop_img_ids", "ocr_preview",
     "label": "merge"|"split"|"unsure"|None, "labeler", "labeled_at",
     "generator_version", "exported_at"}
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import tempfile
import xxhash
from datetime import datetime, timezone
from typing import Any, Iterable

from common.file_utils import get_project_base_directory

# Candidate-record schema version — bump when the exported record shape changes so a
# labeler / the metric can detect a stale export.
GENERATOR_VERSION = "p2-4a-1"

# The only labels a human may assign. "unsure" is a real verdict (defer), NOT a merge
# and NOT a split — the metric treats it as an abstain-eligible exclusion, never as truth.
VALID_LABELS = ("merge", "split", "unsure")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical_descriptor(
    dataset_id: str, doc_id: str, parse_generation: Any, member_ids: Iterable[str], grouper_version: str
) -> dict[str, Any]:
    """The stable identity of a grouping candidate. ``member_ids`` are sorted so the
    descriptor is order-independent; ``parse_generation`` + ``grouper_version`` make a
    label invalid (a fresh candidate) once the doc is reparsed or the grouper changes."""
    return {
        "dataset_id": str(dataset_id or ""),
        "doc_id": str(doc_id or ""),
        "parse_generation": "" if parse_generation is None else str(parse_generation),
        "grouper_version": str(grouper_version or ""),
        "member_ids": sorted(str(m) for m in member_ids),
    }


def candidate_key(canonical: dict[str, Any]) -> str:
    """A stable hash of the canonical descriptor — an INDEX, never the sole identity
    (carry-over also requires full descriptor equality). Serialized with sorted keys so
    the hash is deterministic across processes."""
    blob = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return xxhash.xxh64(blob.encode("utf-8", "surrogatepass")).hexdigest()


def _gold_dir() -> str:
    configured = os.environ.get("ARTIFACT_GOLD_DIR")
    if configured:
        return configured
    return os.path.join(get_project_base_directory(), "logs", "artifact_gold")


def _safe_dataset_component(dataset_id: str) -> str:
    """The dataset id becomes a bare filename, so it must be a single safe path segment.
    Reject anything with a separator or parent ref — never let a crafted id escape the
    artifact-gold dir (e.g. into gold_set_service's logs/gold_sets/)."""
    ds = str(dataset_id or "").strip()
    if not ds or os.sep in ds or (os.altsep and os.altsep in ds) or ds in (".", "..") or "\0" in ds:
        raise ValueError(f"unsafe dataset id for a gold filename: {dataset_id!r}")
    return ds


def _gold_path(dataset_id: str) -> str:
    directory = _gold_dir()
    path = os.path.join(directory, f"{_safe_dataset_component(dataset_id)}.json")
    # Defence in depth: the resolved path MUST stay inside the artifact-gold dir, so a
    # misconfigured ARTIFACT_GOLD_DIR or a surprising id can never land on another store.
    real_dir = os.path.realpath(directory)
    if os.path.commonpath([real_dir, os.path.realpath(path)]) != real_dir:
        raise ValueError(f"gold path escapes the artifact-gold directory: {path}")
    return path


def _lock_path(dataset_id: str) -> str:
    return os.path.join(_gold_dir(), f"{_safe_dataset_component(dataset_id)}.lock")


@contextlib.contextmanager
def _locked(dataset_id: str):
    """Per-dataset advisory lock (fcntl.flock) serializing read-modify-write, so a
    concurrent exporter and labeler cannot clobber each other's labels."""
    os.makedirs(_gold_dir(), exist_ok=True)
    fd = os.open(_lock_path(dataset_id), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _valid_label(label: Any) -> bool:
    return label is None or label in VALID_LABELS


def read_records(dataset_id: str) -> list[dict[str, Any]]:
    """Every persisted candidate record for the dataset (labelled or not). A MISSING file
    reads empty; a file that EXISTS but is unparseable raises — never silently returns
    empty (which would let the next write overwrite and destroy labels)."""
    path = _gold_path(dataset_id)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    except json.JSONDecodeError as e:
        raise RuntimeError(f"artifact gold file is corrupt, refusing to proceed (would destroy labels): {path}: {e}") from e
    records = data.get("records") if isinstance(data, dict) else data
    return [r for r in (records or []) if isinstance(r, dict) and r.get("candidate_key")]


def _write_records_unlocked(dataset_id: str, records: list[dict[str, Any]]) -> None:
    """Atomically persist the dataset's records via a UNIQUE temp file + os.replace, so
    two concurrent writers never share a temp path. Callers hold the per-dataset lock."""
    os.makedirs(_gold_dir(), exist_ok=True)
    clean = [r for r in records if isinstance(r, dict) and r.get("candidate_key")]
    fd, tmp = tempfile.mkstemp(dir=_gold_dir(), prefix=f"{_safe_dataset_component(dataset_id)}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"dataset_id": dataset_id, "records": clean}, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, _gold_path(dataset_id))
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def write_records(dataset_id: str, records: list[dict[str, Any]]) -> None:
    """Locked atomic overwrite of the dataset's records."""
    with _locked(dataset_id):
        _write_records_unlocked(dataset_id, records)


def build_candidate_record(
    dataset_id: str, doc_id: str, parse_generation: Any, grouper_version: str,
    candidate: dict[str, Any], ocr_preview: str = "",
) -> dict[str, Any]:
    """Turn one ``discover_abstain_candidates`` entry into an UNLABELLED gold record for
    export. ``ocr_preview`` (the joined member OCR) is carried so the labeler can judge
    the crops in context without re-reading the store."""
    canonical = canonical_descriptor(
        dataset_id, doc_id, parse_generation, candidate.get("member_ids") or [], grouper_version
    )
    return {
        "candidate_key": candidate_key(canonical),
        "canonical": canonical,
        "reason": candidate.get("reason"),
        "page_num": candidate.get("page_num"),
        "crop_img_ids": list(candidate.get("crop_img_ids") or []),
        "ocr_preview": ocr_preview,
        "label": None,
        "labeler": None,
        "labeled_at": None,
        "generator_version": GENERATOR_VERSION,
        "exported_at": _now_iso(),
    }


def merge_exported_candidates(
    prior_records: list[dict[str, Any]], fresh_records: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """PURE re-export merge. Staleness is scoped PER DOCUMENT: a re-export covers only the
    documents present in ``fresh_records`` (``canonical.doc_id``), so records for any OTHER
    document are preserved verbatim — re-exporting one doc never drops another doc's
    labels. Within a re-exported document, only candidates that surface again survive
    (stale parse-generation candidates are dropped). A human label is carried onto a fresh
    record only when the FULL canonical descriptor matches (hash is an index, not identity
    — a collision cannot transplant a verdict). Returns the merged record list."""
    prior_by_key = {r["candidate_key"]: r for r in prior_records}
    refreshed_docs = {r["canonical"]["doc_id"] for r in fresh_records if r.get("canonical")}

    out = [
        r for r in prior_records
        if not r.get("canonical") or r["canonical"].get("doc_id") not in refreshed_docs
    ]  # other documents: untouched
    for fresh in fresh_records:
        old = prior_by_key.get(fresh["candidate_key"])
        if old and old.get("label") is not None and old.get("canonical") == fresh.get("canonical"):
            fresh = {**fresh, "label": old.get("label"), "labeler": old.get("labeler"),
                     "labeled_at": old.get("labeled_at")}
        out.append(fresh)
    return out


def persist_export(dataset_id: str, fresh_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Locked read-modify-write for an export run: read prior records, merge the fresh
    ones (per-doc scoped, label-preserving), write atomically. Returns the persisted set."""
    with _locked(dataset_id):
        merged = merge_exported_candidates(read_records(dataset_id), fresh_records)
        _write_records_unlocked(dataset_id, merged)
        return merged


def set_label(
    dataset_id: str, key: str, label: str | None, labeler: str | None = None
) -> bool:
    """Assign (or clear, with ``None``) the human verdict on one candidate. Rejects an
    unknown label rather than persisting garbage the metric would misread. Locked
    read-modify-write. Returns True when a record was updated."""
    if not _valid_label(label):
        raise ValueError(f"invalid abstain-candidate label {label!r}; expected one of {VALID_LABELS} or None")
    with _locked(dataset_id):
        records = read_records(dataset_id)
        updated = False
        for r in records:
            if r.get("candidate_key") == key:
                r["label"] = label
                r["labeler"] = labeler
                r["labeled_at"] = _now_iso() if label is not None else None
                updated = True
                break
        if updated:
            _write_records_unlocked(dataset_id, records)
    return updated


def labelled_records(dataset_id: str) -> list[dict[str, Any]]:
    """Records carrying a merge/split verdict — the P2-4b metric's input. ``unsure``,
    unlabelled, and any invalid hand-edited label are excluded (no ground truth)."""
    return [r for r in read_records(dataset_id) if r.get("label") in ("merge", "split")]


def gold_summary(dataset_id: str) -> dict[str, int]:
    """Counts for the Eval tab / a labeler's progress. ``invalid`` surfaces hand-edited
    labels outside VALID_LABELS so a typo ("Merge") is visible, not silently dropped."""
    records = read_records(dataset_id)
    counts = {"total": len(records), "merge": 0, "split": 0, "unsure": 0, "unlabelled": 0, "invalid": 0}
    for r in records:
        label = r.get("label")
        if label in ("merge", "split", "unsure"):
            counts[label] += 1
        elif label is None:
            counts["unlabelled"] += 1
        else:
            counts["invalid"] += 1
            logging.warning("artifact_gold: dataset %s has an invalid hand-edited label %r on %s",
                            dataset_id, label, r.get("candidate_key"))
    return counts
