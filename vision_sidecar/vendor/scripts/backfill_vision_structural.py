"""Re-cut the structural crops cut before invariant 208, with the writer itself (backfill B2, Go-lab register RC-28).

Structural crops cut before invariant 208 were cut at half scale; the reader no longer sends them, but their vectors
still retrieve on the wrong pixels. B2 makes each affected document's region-scope vision points what the writer
builds today from the stored chunks and the current source, page points untouched. Design:
``docs/develop/audits/prodbug_round4_20261025/design_RC28.md`` §16.14.

Per document the writer's own ``_build_vision_units`` is replayed on the stored chunks, in the ingest's own page
windows (``pdf_task_page_ranges``). Its region-scope units ``T`` are compared with the stored region-scope points
``S``: a structural id in both is re-cut, a region id in both is verified unchanged, ``T - S`` is minted and
``S - T`` is deleted, each deletion with the writer rule that excludes it. Groups get new vectors (pooled with the
writer's ``pool_group_vectors``) and member ids; nothing else of a group changes.

Read-only by default (no encoding)::

    python scripts/backfill_vision_structural.py [--collection C] [--doc DOC_ID] [--workers N]
    python scripts/backfill_vision_structural.py --apply [--limit N] [--log FILE]
    python scripts/backfill_vision_structural.py --rollback FILE
    python scripts/backfill_vision_structural.py --purge FILE

``--apply`` holds the document's enrichment lock (renewed before every write), saves every point it will change
(payload and all vectors), writes an ``intent`` line with each point's state, then writes in steps, each followed by a
``step`` line with the states it left: the encoded points (re-cut crops under a new object name, so the live object is
never overwritten), each group's vectors, then its member ids, and the deletes last; then a ``done`` line. Rollback
(``--rollback``, or a rerun meeting a document without ``done``) restores a document under its lock only when every
point is in a state its log records (a ``rolling_back`` line comes before its first write), and re-reads the result.
``--apply`` refuses while another journal in ``logs/`` has a document left open or refused; pass that journal as
``--log`` to resume it. ``--purge`` records that a document's rollback is given
up, then deletes its old structural crop objects and checks each is gone; run it only after the operator accepted the
result and the TCM visual graph was rebuilt. Until then ``storage_artifact_gc --apply`` must not run on these datasets.
Run it with no parse task active on the target datasets, and no document deleted or toggled meanwhile.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import pickle
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import xxhash  # noqa: E402

from rag.utils.vision_frame import CROP_VERSION, VISION_CROP_VERSION_FIELD  # noqa: E402
from rag.utils.vision_rag import (  # noqa: E402
    VISION_DENSE_VECTOR_FIELD,
    VISION_DENSE_VECTOR_NAME,
    VISION_GLOBAL_VECTOR_FIELD,
    VISION_GLOBAL_VECTOR_NAME,
    VISION_LATE_VECTOR_FIELD,
    VISION_LATE_VECTOR_NAME,
)

_VECTOR_NAMES = {VISION_DENSE_VECTOR_FIELD: VISION_DENSE_VECTOR_NAME, VISION_LATE_VECTOR_FIELD: VISION_LATE_VECTOR_NAME,
                 VISION_GLOBAL_VECTOR_FIELD: VISION_GLOBAL_VECTOR_NAME}
# Unit keys that are not payload the writer owns: the image, the encoder's bookkeeping, and availability (the
# document's toggle, applied per write). Every other key of a region unit must equal the stored point's.
_UNIT_INTERNAL = frozenset({"id", "image", "object_name", "available_int", "frame_crop_box", "frame_pad",
                            "frame_render_size"})
# Payload the encode step adds from the task, not from the unit.
_POINT_IDENTITY = frozenset({"doc_id", "kb_id", "docnm_kwd"})
ABSENT = "absent"
# Something broke or does not match the writer: the document is listed with its detail and the run exits 1.
FAILURES = frozenset({"crop_not_loaded", "region_differs", "unexplained_delete", "group_would_fall_back",
                      "chunk_without_page", "render_failed", "document_gone", "dataset_gone", "source_gone",
                      "write_failed", "lease_lost", "rollback_refused", "locked", "changed_since_scan",
                      "delete_failed",
                      # RC-267 (sol r1 F-B): a per-dataset collection that is not the dataset's current generation.
                      "not_the_datasets_current_generation"})


class LeaseLost(RuntimeError):
    """The document's lock lapsed: another owner may write, so this run stops touching the document."""


def is_structural(payload: dict) -> bool:
    return (payload.get("vision_scope_kwd") == "region"
            and str(payload.get("vision_region_chunk_id_kwd") or "").count("::") == 2)


def region_id(doc_id: str, chunk_id: str) -> str:
    return xxhash.xxh64(f"vision::{doc_id}::region::{chunk_id}".encode("utf-8", "surrogatepass")).hexdigest()


def versioned_object_name(point_id: str) -> str:
    return f"{point_id}.c{CROP_VERSION}"


def _plain(value):
    """JSON-normal form, so tuples from the writer compare equal to lists from the store."""
    return json.loads(json.dumps(value, sort_keys=True, default=str))


def point_state(payload: dict | None, vector: dict | None) -> str:
    """One point as stored, payload and every named vector, as a digest; ``absent`` for no point."""
    import numpy as np

    if payload is None:
        return ABSENT

    def norm(value):
        if hasattr(value, "indices"):
            return {"indices": list(value.indices), "values": [round(float(v), 5) for v in value.values]}
        return np.round(np.asarray(value, dtype=float), 5).tolist()

    body = {"payload": _plain(payload), "vector": {k: norm(v) for k, v in sorted((vector or {}).items())}}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def payload_digest(payload: dict | None) -> str:
    return hashlib.sha256(json.dumps(_plain(payload), sort_keys=True).encode()).hexdigest() if payload is not None else ABSENT


def _read(conn, collection: str, point_ids) -> dict[str, tuple[str, str, dict | None]]:
    """``(state, payload digest, vectors)`` per point, ``(absent, absent, None)`` for a missing one."""
    point_ids = list(point_ids)
    if not point_ids:
        return {}
    records = conn.client.retrieve(collection, ids=[conn._to_qdrant_point_id(p) for p in point_ids], with_payload=True,
                                   with_vectors=True)
    found = {r.payload["id"]: (point_state(r.payload, r.vector), payload_digest(r.payload), r.vector) for r in records}
    return {pid: found.get(pid, (ABSENT, ABSENT, None)) for pid in point_ids}


def read_states(conn, collection: str, point_ids) -> dict[str, str]:
    return {pid: state for pid, (state, _payload, _vector) in _read(conn, collection, point_ids).items()}


def vectors_match(stored: dict | None, sent: dict) -> bool:
    """Whether a point's stored vectors are the ones a write sent (review r3). Every dense vector name is Cosine, so
    the store keeps each row's direction, not its length; sparse vectors are kept as sent, and an empty one is none."""
    import numpy as np

    def named(vectors):
        return {k: v for k, v in (vectors or {}).items()
                if v is not None and not (hasattr(v, "indices") and not list(v.indices))}

    def unit(rows):
        lengths = np.linalg.norm(rows, axis=-1, keepdims=True)
        return np.divide(rows, lengths, out=rows.copy(), where=lengths > 0)

    stored, sent = named(stored), named(sent)
    if set(stored) != set(sent):
        return False
    for name, value in sent.items():
        got = stored[name]
        if hasattr(value, "indices") or hasattr(got, "indices"):
            if not (hasattr(value, "indices") and hasattr(got, "indices")) or list(got.indices) != list(value.indices):
                return False
            if not np.allclose(np.asarray(got.values, dtype=float), np.asarray(value.values, dtype=float), atol=1e-5):
                return False
            continue
        a, b = np.asarray(got, dtype=float), np.asarray(value, dtype=float)
        if a.shape != b.shape or not np.allclose(unit(a), unit(b), atol=1e-5):
            return False
    return True


def _scroll(client, collection: str, doc_id: str) -> list:
    from qdrant_client import models

    flt = models.Filter(must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))])
    out, offset = [], None
    while True:
        points, offset = client.scroll(collection, scroll_filter=flt, limit=512, offset=offset, with_payload=True,
                                       with_vectors=False)
        out += points
        if offset is None:
            return out


def affected_documents(client, collection: str) -> list[str]:
    """Documents holding a structural point without the invariant-208 marker."""
    docs, offset = set(), None
    while True:
        points, offset = client.scroll(collection, limit=1024, offset=offset, with_vectors=False,
                                       with_payload=["doc_id", "vision_scope_kwd", "vision_region_chunk_id_kwd",
                                                     VISION_CROP_VERSION_FIELD])
        docs.update(p.payload.get("doc_id") for p in points
                    if is_structural(p.payload) and not p.payload.get(VISION_CROP_VERSION_FIELD))
        if offset is None:
            return sorted(d for d in docs if d)


def load_document(doc_id: str):
    """The document row as it is now, or None."""
    from api.db.services.document_service import DocumentService

    found, doc = DocumentService.get_by_id(doc_id)
    return doc if found else None


def document_source(doc_id: str, storage):
    """``(doc, kb, binary, reason)`` for one document."""
    from api.db.services.file2document_service import File2DocumentService
    from api.db.services.knowledgebase_service import KnowledgebaseService

    doc = load_document(doc_id)
    if doc is None:
        return None, None, None, "document_gone"
    if doc.type != "pdf":
        return doc, None, None, f"not_pdf ({doc.type})"
    found, kb = KnowledgebaseService.get_by_id(doc.kb_id)
    if not found:
        return doc, None, None, "dataset_gone"
    bucket, name = File2DocumentService.get_storage_address(doc_id=doc_id)
    binary = storage.get(bucket, name)
    if not binary:
        return doc, kb, None, "source_gone"
    return doc, kb, binary, ""


def writer_task(doc, kb) -> dict:
    # RC-267 (V9, invariant 291): the plan records the dataset's generation; the shared writer names its collection
    # from this stamp, and apply compares it with a strict re-read before writing.
    return {"type": doc.type, "parser_id": doc.parser_id, "parser_config": doc.parser_config,
            "kb_parser_config": kb.parser_config, "doc_id": doc.id, "kb_id": doc.kb_id, "tenant_id": kb.tenant_id,
            "name": doc.name, "language": kb.language, "vision_generation": int(kb.vision_generation)}


def chunk_first_page(chunk: dict, te) -> int | None:
    """The first page of a stored chunk: its pages, else its positions, else its source blocks' positions."""
    pages = [int(p) for p in chunk.get("page_num_int") or [] if str(p).lstrip("-").isdigit()]
    pages += [int(pos[0]) for pos in te._region_position_int(chunk)]
    if not pages:
        pages = [int(pos[0]) for block in te._parse_chunk_source_blocks(chunk) for pos in block.get("positions") or []]
    return min(pages) if pages else None


def _late(lates: dict, rid: str):
    """A stored late as the group writer accepts it (a non-empty 2-D array), else None."""
    import numpy as np

    late = lates.get(rid, {}).get("vision_late")
    array = np.asarray(late, dtype=np.float32) if late is not None else None
    return array if array is not None and array.ndim == 2 and array.shape[0] > 0 else None


def plan_document(doc_id: str, collection: str, *, conn, storage, te, ae) -> dict:
    """The read-only half of one document: what B2 would write, or why it refuses."""
    from api.db.services.task_service import pdf_task_page_ranges
    from common.constants import TaskStatus
    from deepdoc.parser import PdfParser
    from rag.nlp.search import index_name

    doc, kb, binary, reason = document_source(doc_id, storage)
    if reason:
        return {"doc_id": doc_id, "reason": reason}
    if str(doc.run) != TaskStatus.DONE.value:
        return {"doc_id": doc_id, "reason": "not_done"}
    task = writer_task(doc, kb)
    from rag.utils.vision_rag import parse_vision_collection_name, vision_index_name

    if collection != vision_index_name(kb.tenant_id, doc.kb_id, generation=task["vision_generation"]):
        # The legacy tenant-wide collection is not this writer's (apply asserts the per-dataset name): skipped, not a
        # failure. Any other name is an older generation (or another dataset's): a failure (sol r1 F-B).
        legacy = parse_vision_collection_name(collection)["kind"] == "legacy"
        return {"doc_id": doc_id, "reason": "legacy_collection" if legacy else "not_the_datasets_current_generation"}
    client = conn.client
    stored = [p.payload for p in _scroll(client, collection, doc_id)]
    page_points = [p for p in stored if p.get("vision_scope_kwd") == "page"]
    groups = [p for p in stored if p.get("vision_scope_kwd") == "group"]
    region_points = {p["id"]: p for p in stored if p.get("vision_scope_kwd") == "region"}

    digest = hashlib.sha256(binary).hexdigest()
    digests = {p.get("source_pdf_sha256") for p in page_points}
    if not digests - {None, ""}:
        return {"doc_id": doc_id, "reason": "no_source_digest"}
    if digests != {digest}:
        return {"doc_id": doc_id, "reason": "source_changed"}
    page_numbers = {int(p["page_num_int"][0]) for p in page_points}
    uncovered = sorted({int(p["page_num_int"][0]) for p in region_points.values() if is_structural(p)} - page_numbers)
    if uncovered:
        return {"doc_id": doc_id, "reason": f"uncovered_pages ({uncovered[:5]})"}

    chunks = [dict(p.payload, id=p.payload.get("id") or str(p.id)) for p in _scroll(client, index_name(kb.tenant_id), doc_id)]
    chunk_by_id = {c["id"]: c for c in chunks}
    failures: list[str] = []
    first_page = {}
    for chunk in chunks:
        first_page[chunk["id"]] = chunk_first_page(chunk, te)
        if first_page[chunk["id"]] is None and (chunk.get("img_id") or te._parse_chunk_source_blocks(chunk)):
            # Ingest gave it to one task; with no page anywhere, which one is unknowable, so nothing is guessed.
            failures.append(f"chunk_without_page {chunk['id']}")
    pages = PdfParser.total_page_number(doc.name, binary) or 0
    target: dict[str, dict] = {}
    frame_scale = te._vision_page_dpi(task) / 72
    for from_page, to_page in pdf_task_page_ranges({"parser_id": doc.parser_id, "parser_config": doc.parser_config,
                                                     "id": doc.id}, pages):
        # The chunks a task with pages [from_page, to_page) produced: those whose first page is in it.
        window = [c for c in chunks if first_page[c["id"]] is not None and from_page < first_page[c["id"]] <= to_page]
        if not window:
            continue
        try:
            units, frame_scale = asyncio.run(te._build_vision_units(dict(task, from_page=from_page, to_page=to_page),
                                                                    binary, window))
        except RuntimeError as exc:
            return {"doc_id": doc_id, "reason": f"render_failed ({exc})"}
        cut_chunks = set()
        for unit in units:
            if unit.get("vision_scope_kwd") != "region":
                _close(unit)
                continue
            target[unit["id"]] = unit
            if unit.get(VISION_CROP_VERSION_FIELD):
                cut_chunks.update(unit.get("source_chunk_ids_kwd") or [])
        # ``_load_region_vision_units`` skips a candidate whose crop does not load: an absence that is not the
        # writer's decision must never become a deletion (review r1 #6).
        for chunk in te._region_chunk_candidates(window):
            if chunk["id"] not in cut_chunks and region_id(doc_id, chunk["id"]) not in target:
                failures.append(f"crop_not_loaded {chunk['id']}")

    recut, verified, minted, deleted = [], 0, [], {}
    for pid, unit in target.items():
        payload = region_points.get(pid)
        if payload is None:
            minted.append(pid)
        elif unit.get(VISION_CROP_VERSION_FIELD):
            if payload.get(VISION_CROP_VERSION_FIELD):
                verified += 1
                _close(unit)
            else:
                recut.append(pid)
        else:
            # Both sides: a field the writer would not write is as much a difference as one it writes otherwise.
            differs = sorted(f for f in (set(unit) | set(payload)) - _UNIT_INTERNAL - _POINT_IDENTITY
                             if _plain(unit.get(f) or None) != _plain(payload.get(f) or None))
            if differs:
                failures.append(f"region_differs {pid}: {','.join(differs)}")
            verified += 1
            _close(unit)
    cut_by_target = {c for u in target.values() if u.get(VISION_CROP_VERSION_FIELD) for c in u["source_chunk_ids_kwd"]}
    for pid, payload in region_points.items():
        if pid in target:
            continue
        rid = str(payload.get("vision_region_chunk_id_kwd") or "")
        if is_structural(payload):
            chunk_id, block_id, _page = rid.split("::")
            blocks = {b["id"]: b for b in te._parse_chunk_source_blocks(chunk_by_id.get(chunk_id, {}))}
            block = blocks.get(block_id)
            deleted[pid] = "not_cut" if block is not None and te._is_visual_block(block) else "block_gone"
        elif rid in cut_by_target:
            deleted[pid] = "chunk_now_cut"
        else:
            failures.append(f"unexplained_delete {pid}")

    # Groups, resolved as the writer resolves them (``build_and_index_vision_groups``): a member without a point, a
    # group without any member point, or a kept member without a usable late falls back there, so it refuses here.
    renewed = set(recut) | set(minted)
    post_ids = (set(region_points) - set(deleted)) | set(target)
    group_plan = {}
    for group in groups:
        member_ids = list(group.get("source_chunk_ids_kwd") or [])
        resolved = [ae._minted_member_region_ids(ae._member_region_candidates(doc_id, chunk_by_id.get(m, {"id": m})),
                                                 post_ids) for m in member_ids]
        new_ids = [rid for rids in resolved if rids for rid in rids]
        kept = [rid for rid in new_ids if rid not in renewed]
        lates = conn.retrieve_vision_vectors(kept, collection) if kept else {}
        usable = all(_late(lates, rid) is not None for rid in kept)
        if any(r is None for r in resolved) or not new_ids or not usable:
            failures.append(f"group_would_fall_back {group['id']}")
            continue
        if new_ids != list(group.get("artifact_group_region_ids") or []) or set(new_ids) & renewed:
            group_plan[group["id"]] = [rids for rids in resolved if rids]

    touched = set(recut) | set(deleted) | set(group_plan) | set(minted)
    return {
        "doc_id": doc_id, "collection": collection, "kb_id": doc.kb_id, "task": task, "frame_scale": frame_scale,
        "reason": "", "failures": failures, "recut": recut, "minted": minted, "deleted": deleted,
        "verified": verified, "groups": group_plan,
        "units": {pid: target[pid] for pid in recut + minted},
        "display": {pid: region_points[pid]["display_img_id"] for pid in recut if region_points[pid].get("display_img_id")},
        "scan": read_states(conn, collection, sorted(touched)),
    }


def _close(unit: dict) -> None:
    image = unit.pop("image", None)
    if image is not None:
        try:
            image.close()
        except Exception:
            pass


def _drop_torn_tail(path: str) -> bool:
    """Cut a last line without its newline (the process died inside ``write``), so the next line starts clean.
    Every action starts only after its line's ``write`` returned, so the action after a torn line never began."""
    if not os.path.exists(path):
        return False
    with open(path, "rb+") as fh:
        data = fh.read()
        if not data or data.endswith(b"\n"):
            return False
        fh.truncate(data.rfind(b"\n") + 1)
        fh.flush()
        os.fsync(fh.fileno())
    return True


class JsonlLog:
    def __init__(self, path: str):
        self.path = path
        if _drop_torn_tail(path):
            print(f"journal {path}: dropped a torn last line (review r6: its action never began)", file=sys.stderr)
        self._file = open(path, "a", encoding="utf-8")

    def write(self, record: dict) -> None:
        self._file.write(json.dumps(record, sort_keys=True) + "\n")
        self._file.flush()
        os.fsync(self._file.fileno())

    def close(self) -> None:
        self._file.close()


def read_log(path: str) -> dict[str, list[dict]]:
    by_doc: dict[str, list[dict]] = {}
    if not os.path.exists(path):
        return by_doc
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    # The last piece is empty, or a torn line whose action never began: not read (review r6).
    for line in lines[:-1]:
        if line.strip():
            record = json.loads(line)
            by_doc.setdefault(record["doc_id"], []).append(record)
    return by_doc


# A write began and did not finish: roll back before anything else (``prestep``: review r4; ``rolling_back``: r5).
_OPEN = frozenset({"intent", "prestep", "step", "lease_lost", "rolling_back"})


def open_journals(directory: Path, exclude: str) -> list[str]:
    """The B2 journals in ``directory`` other than ``exclude`` with a document left open or refused (review r5): a
    new journal would neither resume such a document nor see its backup, and would save its half-written points as
    its "before"."""
    found = []
    for path in sorted(directory.glob("backfill_vision_structural*.jsonl")):
        if path.resolve() == Path(exclude).resolve():
            continue
        if any(records[-1]["op"] in _OPEN | {"rollback_refused"} for records in read_log(str(path)).values()):
            found.append(str(path))
    return found


# --- apply -------------------------------------------------------------------------------------------------------

def save_backup(client, collection: str, storage_ids: dict[str, str], path: str) -> dict[str, dict]:
    """Save every listed point as stored (payload and all named vectors, sparse included), fsynced, and read back."""
    records = client.retrieve(collection, ids=list(storage_ids.values()), with_payload=True, with_vectors=True) if storage_ids else []
    saved = {r.payload["id"]: {"payload": r.payload, "vector": r.vector} for r in records}
    with open(path, "xb") as fh:
        pickle.dump(saved, fh)
        fh.flush()
        os.fsync(fh.fileno())
    with open(path, "rb") as fh:
        if pickle.load(fh) != saved:
            raise RuntimeError(f"backup {path} does not read back")
    return saved


def _renew(lock) -> None:
    if not lock.renew():
        raise LeaseLost("the document's lock lapsed")


def _write_ahead(log: JsonlLog, backup: str, doc_id: str, vectors: dict[str, dict],
                 payloads: dict[str, list[str]] | None = None) -> None:
    """Before a vector write: the full vectors each point will hold once it lands, fsynced, then a ``prestep`` line
    (review r3). Rollback accepts a planned payload only with these vectors, so a foreign vector write is refused.
    ``payloads`` limits a point's vectors to the payload digests they can be stored with (RC-247 sol code r1 #2);
    without it, any planned payload of the point (journals written before RC-247 have none)."""
    path = f"{backup}.prestep{sum(1 for _ in Path(backup).parent.glob(Path(backup).name + '.prestep*'))}"
    with open(path, "wb") as fh:
        pickle.dump(vectors, fh)
        fh.flush()
        os.fsync(fh.fileno())
    record = {"op": "prestep", "doc_id": doc_id, "vectors": path}
    if payloads:
        record["payloads"] = payloads
    log.write(record)


def apply_document(plan: dict, *, conn, storage, log: JsonlLog, backup_dir: Path, runtime, te, ae, lock_factory) -> str:
    """Write one planned document; returns its outcome."""
    from common.constants import TaskStatus
    from rag.svr.task_executor import vision_index_name

    from api.db.services.knowledgebase_service import KnowledgebaseService

    doc_id, kb_id, task = plan["doc_id"], plan["kb_id"], plan["task"]
    collection = plan["collection"]
    assert collection == vision_index_name(task["tenant_id"], kb_id, generation=task["vision_generation"])
    lock = lock_factory(doc_id, kb_id)
    if not lock.acquire():
        return "locked"
    try:
        doc = load_document(doc_id)
        if doc is None or str(doc.run) != TaskStatus.DONE.value:
            return "changed_since_scan"
        # RC-267 (V9): a strict re-read; a bump since the plan means the planned collection is no longer read.
        if KnowledgebaseService.get_vision_generation(kb_id) != task["vision_generation"]:
            return "changed_since_scan"

        vision_model, sparse_model = runtime(task)
        for pid in plan["recut"]:
            plan["units"][pid]["object_name"] = versioned_object_name(pid)
        units = [plan["units"][pid] for pid in plan["recut"] + plan["minted"]]
        points = asyncio.run(te._encode_vision_units(task, units, vision_model, sparse_model, plan["frame_scale"]))
        for point in points:
            # run_vision_sidecar's rule, read under the lock: a disabled document's points are stored unavailable.
            if str(doc.status) == "0":
                point["available_int"] = 0
            if point["id"] in plan["display"]:
                point["display_img_id"] = plan["display"][point["id"]]
        _renew(lock)
        # One file per attempt, never reused: a later attempt cannot overwrite an earlier intent's backup (review r5).
        backup = str(backup_dir / f"{doc_id}.{uuid.uuid4().hex}.pkl")
        saved = save_backup(conn.client, collection, {pid: conn._to_qdrant_point_id(pid) for pid in plan["scan"]
                                                      if plan["scan"][pid] != ABSENT}, backup)
        before = {pid: point_state(saved[pid]["payload"], saved[pid]["vector"]) if pid in saved else ABSENT
                  for pid in plan["scan"]}
        if before != plan["scan"]:
            return "changed_since_scan"
        new_groups = {gid: [rid for rids in members for rid in rids] for gid, members in plan["groups"].items()}
        # The payload each write will leave, recorded before it runs (review r2 #1): a write that lands before its
        # step line is still recognised. Its vectors are written ahead before each write (review r3).
        sent = {p["id"]: conn._make_point(collection, dict(p), kb_id)[2] for p in points}
        planned = {pid: [payload_digest(point.payload)] for pid, point in sent.items()}
        for gid, ids in new_groups.items():
            planned[gid] = [payload_digest(saved[gid]["payload"]),
                            payload_digest(dict(saved[gid]["payload"], artifact_group_region_ids=ids))]
        planned.update({pid: [ABSENT] for pid in plan["deleted"]})
        log.write({"op": "intent", "doc_id": doc_id, "kb_id": kb_id, "collection": collection, "backup": backup,
                   "before": before, "planned": planned, "minted": plan["minted"], "deleted": plan["deleted"],
                   "recut": {pid: saved[pid]["payload"].get("img_id") for pid in plan["recut"]}, "groups": new_groups})
        try:
            _write_ahead(log, backup, doc_id, {pid: point.vector for pid, point in sent.items()})
            # In the writer's insert batches: one upsert of a large document exceeds the store's request limit
            # (production apply 2026-10-29). Every point's vectors are written ahead above, so a stop between two
            # batches leaves each point in a recorded state.
            for batch in te._iter_vision_insert_batches(points):
                _renew(lock)
                errors = conn.insert(batch, collection, kb_id)
                if errors:
                    raise RuntimeError(f"insert: {errors}")
            log.write({"op": "step", "doc_id": doc_id, "states": read_states(conn, collection, [p["id"] for p in points])})
            _write_groups(conn, collection, doc_id, kb_id, plan["groups"], new_groups, vision_model, task, ae, log, lock,
                          ahead=lambda gid, vectors, drop=(), before_payload_only=False: _write_ahead(
                              log, backup, doc_id,
                              {gid: {name: value for name, value in dict(saved[gid]["vector"], **vectors).items()
                                     if name not in drop}},
                              # The map a later delete replaces is only ever stored with the old payload.
                              {gid: planned[gid][:1]} if before_payload_only else None))
            if plan["deleted"]:
                _renew(lock)
                conn.delete({"id": list(plan["deleted"]), "doc_id": doc_id}, collection, kb_id)
                log.write({"op": "step", "doc_id": doc_id, "states": read_states(conn, collection, plan["deleted"])})
        except LeaseLost:
            log.write({"op": "lease_lost", "doc_id": doc_id})
            return "lease_lost"
        except Exception as exc:
            print(f"  write failed for {doc_id}: {exc}; rolling back", flush=True)
            refused = rollback_document(conn, read_log(log.path)[doc_id], log, storage=storage, lock=lock)
            return "write_failed" + (f" (rollback refused: {refused[:5]})" if refused else "")
        log.write({"op": "done", "doc_id": doc_id, "recut": len(plan["recut"]), "minted": len(plan["minted"]),
                   "deleted": len(plan["deleted"]), "groups": len(new_groups)})
        return "written"
    finally:
        lock.release()


def _write_groups(conn, collection, doc_id, kb_id, group_members, new_groups, vision_model, task, ae, log, lock,
                  *, ahead) -> None:
    """Vectors and member ids only (design §16.14 step 6): pooled from the members' new lates by the writer's helper.
    The pooled vectors are written ahead (``ahead``, review r3); each write is followed by a ``step`` line with the
    state it left, the vectors-only state included (review r2 #1)."""
    import numpy as np
    from qdrant_client import models

    from rag.svr.task_executor import _effective_vision_parser_config

    if not group_members:
        return
    parser_config = _effective_vision_parser_config(task)
    # RC-247 U2b: a group pooled without a global vector must not keep one from its old membership.
    collection_has_global = conn.collection_has_vision_global(collection)
    lates = conn.retrieve_vision_vectors(sorted({rid for ids in new_groups.values() for rid in ids}), collection)
    for gid, members in group_members.items():
        member_lates = []
        for rids in members:
            arrays = [_late(lates, rid) for rid in rids]
            if any(a is None for a in arrays):
                raise RuntimeError(f"group {gid}: a member has no stored late")
            member_lates.append(np.vstack(arrays))
        vectors = {_VECTOR_NAMES[k]: v for k, v in ae.pool_group_vectors(member_lates, vision_model, parser_config).items()}
        drop_global = collection_has_global and VISION_GLOBAL_VECTOR_NAME not in vectors
        ahead(gid, vectors, before_payload_only=drop_global)
        _renew(lock)
        conn.client.update_vectors(collection, wait=True, points=[models.PointVectors(
            id=conn._to_qdrant_point_id(gid), vector=vectors)])
        log.write({"op": "step", "doc_id": doc_id, "states": read_states(conn, collection, [gid])})
        if drop_global:
            # update_vectors keeps every named vector it is not sent. The map the delete leaves is written
            # ahead too, so a stop between the delete and its step line still rolls back (sol r2 N4).
            ahead(gid, vectors, drop={VISION_GLOBAL_VECTOR_NAME})
            _renew(lock)
            conn.client.delete_vectors(collection, vectors=[VISION_GLOBAL_VECTOR_NAME], wait=True,
                                       points=models.PointIdsList(points=[conn._to_qdrant_point_id(gid)]))
            log.write({"op": "step", "doc_id": doc_id, "states": read_states(conn, collection, [gid])})
        _renew(lock)
        if conn.set_payload_fields(collection, kb_id, gid, {"artifact_group_region_ids": new_groups[gid]}, doc_id) is None:
            raise RuntimeError(f"group {gid}: payload not written")
        log.write({"op": "step", "doc_id": doc_id, "states": read_states(conn, collection, [gid])})


# --- rollback and purge ------------------------------------------------------------------------------------------

def _object_exists(storage, img_id: str, kb_id: str) -> bool:
    return storage.obj_exist(kb_id, img_id[len(kb_id) + 1:]) if img_id.startswith(f"{kb_id}-") else True


# The writer's insert cap (task_executor._iter_vision_insert_batches) under Qdrant's 32 MiB request limit.
_RESTORE_MAX_BYTES = 24 * 1024 * 1024


def _restore_batches(points: list, max_bytes: int | None = None):
    """Saved points in upserts under the store's request limit, each sized as the JSON the client sends (review r7).
    A stop between two batches leaves every point restored or in the state rollback accepted, so it is resumable."""
    max_bytes = max_bytes or _RESTORE_MAX_BYTES
    batch, size = [], 0
    for point in points:
        point_size = len(point.model_dump_json())
        if batch and size + point_size > max_bytes:
            yield batch
            batch, size = [], 0
        batch.append(point)
        size += point_size
    if batch:
        yield batch


def rollback_document(conn, records: list[dict], log: JsonlLog | None, *, storage, lock) -> list[str]:
    """Restore one document's saved points and delete its minted ids, only if every point is in a state this
    document's log records (a recorded state, or a planned payload with the vectors written ahead for it), holding ``lock`` (renewed before
    each write); then re-read every point. Returns the refused point ids (empty on success)."""
    from qdrant_client import models

    def refuse(points, why):
        if log:
            log.write({"op": "rollback_refused", "doc_id": doc_id, "why": why, "points": points})
        return points or [why]

    intent_at = max(i for i, r in enumerate(records) if r["op"] == "intent")
    intent = records[intent_at]
    collection, doc_id, kb_id = intent["collection"], intent["doc_id"], intent["kb_id"]
    # A purge of this attempt began. Refused without a journal line, so the purge stays retryable (review r5).
    if any(r["op"] in ("purging", "purged") for r in records[intent_at + 1:]):
        return ["purged"]
    allowed = {pid: {state} for pid, state in intent["before"].items()}
    for record in records[intent_at + 1:]:
        for pid, state in record.get("states", {}).items():
            allowed.setdefault(pid, set()).add(state)
    planned = intent.get("planned", {})
    ahead: dict[str, list[tuple[dict, list | None]]] = {}
    for record in records[intent_at + 1:]:
        if record["op"] == "prestep":
            with open(record["vectors"], "rb") as fh:
                for pid, vectors in pickle.load(fh).items():
                    ahead.setdefault(pid, []).append((vectors, (record.get("payloads") or {}).get(pid)))
    with open(intent["backup"], "rb") as fh:
        saved = pickle.load(fh)
    current = _read(conn, collection, allowed)

    def landed(pid) -> bool:
        """A planned write that landed before its step line: its payload and the vectors written ahead for it."""
        state, payload, vector = current[pid]
        if payload not in planned.get(pid, []):
            return False
        return state == ABSENT or any(vectors_match(vector, sent) and (payloads is None or payload in payloads)
                                      for sent, payloads in ahead.get(pid, []))

    refused = sorted(pid for pid, states in allowed.items() if current[pid][0] not in states and not landed(pid))
    if refused:
        return refuse(refused, "state_not_recorded")
    old_objects = [img for img in intent["recut"].values() if img]
    old_objects += [saved[pid]["payload"].get("img_id") or "" for pid in intent["deleted"] if pid in saved]
    missing = [img for img in old_objects if not _object_exists(storage, img, kb_id)]
    if missing:
        return refuse(missing, "object_missing")
    present_minted = [pid for pid in intent["minted"] if current[pid][0] != ABSENT]
    # Before the first restore write: an interrupted rollback stays open for resume and is never purged (review r5).
    if log:
        log.write({"op": "rolling_back", "doc_id": doc_id})
    try:
        if present_minted:
            _renew(lock)
            conn.client.delete(collection, points_selector=[conn._to_qdrant_point_id(p) for p in present_minted], wait=True)
        restore = [models.PointStruct(id=conn._to_qdrant_point_id(pid), vector=point["vector"], payload=point["payload"])
                   for pid, point in saved.items()]
        for batch in _restore_batches(restore):
            _renew(lock)
            conn.client.upsert(collection, wait=True, points=batch)
    except LeaseLost:
        if log:
            log.write({"op": "lease_lost", "doc_id": doc_id})
        return ["lease_lost"]
    bad = sorted(pid for pid, state in read_states(conn, collection, intent["before"]).items()
                 if state != intent["before"][pid])
    if bad:
        return refuse(bad, "restore_differs")
    if log:
        log.write({"op": "rolled_back", "doc_id": doc_id})
    return []


def rollback(conn, log_path: str, *, storage, lock_factory, out=sys.stdout) -> Counter:
    counts = Counter()
    log = JsonlLog(log_path)
    try:
        for doc_id, records in read_log(log_path).items():
            if not any(r["op"] == "intent" for r in records) or records[-1]["op"] == "rolled_back":
                continue
            lock = lock_factory(doc_id, next(r["kb_id"] for r in records if "kb_id" in r))
            if not lock.acquire():
                counts["locked"] += 1
                print(f"  rollback skipped for {doc_id}: locked", file=out)
                continue
            try:
                refused = rollback_document(conn, records, log, storage=storage, lock=lock)
            finally:
                lock.release()
            counts["refused" if refused else "rolled_back"] += 1
            if refused:
                print(f"  rollback refused for {doc_id}: {refused[:10]}", file=out)
    finally:
        log.close()
    print(f"ROLLBACK: {dict(counts)}", file=out, flush=True)
    return counts


def purge(log_path: str, storage, *, out=sys.stdout) -> Counter:
    """Delete the old structural crop objects of finished documents. A ``purging`` line comes first, so a later
    rollback refuses the document; a deleted region point's object is its chunk's crop and is never deleted here."""
    counts = Counter()
    log = JsonlLog(log_path)
    try:
        for doc_id, records in read_log(log_path).items():
            # The latest attempt only (review r5): an earlier attempt's purge does not govern a later one.
            starts = [i for i, r in enumerate(records) if r["op"] == "intent"]
            records = records[starts[-1]:] if starts else []
            ops = [r["op"] for r in records]
            if "purged" in ops:
                continue
            if "done" not in ops or ops[-1] not in ("done", "purging"):
                counts["not_done"] += 1
                continue
            intent = records[0]
            with open(intent["backup"], "rb") as fh:
                saved = pickle.load(fh)
            kb_id = intent["kb_id"]
            old = [img for img in intent["recut"].values() if img]
            old += [saved[pid]["payload"].get("img_id") or "" for pid, reason in intent["deleted"].items()
                    if reason != "chunk_now_cut" and pid in saved]
            old = [img for img in old if img.startswith(f"{kb_id}-")]
            log.write({"op": "purging", "doc_id": doc_id, "objects": old})
            failed = []
            for img_id in old:
                name = img_id[len(kb_id) + 1:]
                # ``rm`` and ``obj_exist`` read a storage error as success/absence; only a proven absence counts.
                try:
                    storage.rm(kb_id, name)
                    gone = storage.obj_missing(kb_id, name)
                except Exception as exc:
                    print(f"  purge {img_id}: {exc}", file=out)
                    gone = False
                if not gone:
                    failed.append(img_id)
            counts["objects_deleted"] += len(old) - len(failed)
            counts["delete_failed"] += len(failed)
            log.write({"op": "purged" if not failed else "purging", "doc_id": doc_id, "failed": failed})
    finally:
        log.close()
    print(f"PURGE: {dict(counts)}", file=out, flush=True)
    return counts


# --- run ---------------------------------------------------------------------------------------------------------

_WORKER: dict = {}


def _worker_init() -> None:
    import ctypes
    import signal

    # A worker dies with the main process (Linux PR_SET_PDEATHSIG = 1), as in backfill B1.
    ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)
    from common import settings
    from rag.svr import task_executor
    from rag.svr.task_executor_refactor import artifact_enrichment

    settings.init_settings()
    _WORKER.update(conn=settings.docStoreConn, storage=settings.STORAGE_IMPL, te=task_executor, ae=artifact_enrichment)


def _worker_plan(job: tuple[str, str, bool]) -> dict:
    doc_id, collection, keep_images = job
    plan = plan_document(doc_id, collection, **_WORKER)
    if not keep_images:
        for unit in plan.get("units", {}).values():
            _close(unit)
    return plan


def report(plan: dict, counts: Counter, out) -> None:
    doc_id = plan["doc_id"]
    if plan["reason"]:
        counts[plan["reason"].split(" ")[0]] += 1
        print(f"  doc {doc_id}: refused: {plan['reason']}", file=out, flush=True)
        return
    deleted = Counter(plan["deleted"].values())
    counts.update(recut=len(plan["recut"]), minted=len(plan["minted"]), verified=plan["verified"],
                  groups=len(plan["groups"]), **{f"deleted_{k}": v for k, v in deleted.items()})
    print(f"  doc {doc_id}: recut {len(plan['recut'])} minted {len(plan['minted'])} verified {plan['verified']} "
          f"deleted {dict(deleted)} groups {len(plan['groups'])}", file=out, flush=True)
    for failure in plan["failures"]:
        counts[failure.split(" ")[0]] += 1
        print(f"  FAILED {doc_id}: {failure}", file=out, flush=True)


def resume(conn, log: JsonlLog, *, storage, lock_factory, out) -> bool:
    """Roll back every document a previous run left between intent and done; False when one cannot be."""
    for doc_id, records in read_log(log.path).items():
        if records[-1]["op"] == "rollback_refused":
            print(f"refused: an earlier rollback was refused for {doc_id}; resolve it first", file=out)
            return False
        if records[-1]["op"] not in _OPEN:
            continue
        lock = lock_factory(doc_id, next(r["kb_id"] for r in records if "kb_id" in r))
        if not lock.acquire():
            print(f"refused: {doc_id} needs a rollback but is locked", file=out)
            return False
        try:
            refused = rollback_document(conn, records, log, storage=storage, lock=lock)
        finally:
            lock.release()
        print(f"  resumed {doc_id}: {'rollback refused' if refused else 'rolled back'}", file=out, flush=True)
        if refused:
            return False
    return True


def run(conn, storage, collections: list[str], *, te, ae, apply: bool, docs: list[str], limit: int, log, workers: int,
        runtime=None, lock_factory=None, out=sys.stdout) -> Counter:
    total = Counter()
    if apply and not resume(conn, log, storage=storage, lock_factory=lock_factory, out=out):
        total["rollback_refused"] += 1
        return total
    # Discovered after the resume: a rolled-back document is affected again and is redone in this run.
    jobs = [(d, c, apply) for c in collections for d in affected_documents(conn.client, c) if not docs or d in docs]
    pool = None
    if workers > 1:
        import concurrent.futures
        import multiprocessing

        pool = concurrent.futures.ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                                                      initializer=_worker_init)
        plans = pool.map(_worker_plan, jobs)
    else:
        worker = {"conn": conn, "storage": storage, "te": te, "ae": ae}
        plans = (plan_document(d, c, **worker) for d, c, _ in jobs)
    written = 0
    backup_dir = Path(log.path).with_suffix(".backup") if log else None
    if backup_dir:
        backup_dir.mkdir(exist_ok=True)
    try:
        for plan in plans:
            report(plan, total, out)
            if not apply or plan["reason"] or plan["failures"] or (limit and written >= limit):
                continue
            if not (plan["recut"] or plan["minted"] or plan["deleted"] or plan["groups"]):
                continue
            outcome = apply_document(plan, conn=conn, storage=storage, log=log, backup_dir=backup_dir, runtime=runtime,
                                     te=te, ae=ae, lock_factory=lock_factory)
            total[outcome.split(" ")[0]] += 1
            print(f"  doc {plan['doc_id']}: {outcome}", file=out, flush=True)
            written += outcome == "written"
    finally:
        if pool:
            pool.shutdown(cancel_futures=True)
    print(f"TOTAL: {dict(total)}", file=out, flush=True)
    return total


def run_failed(total: Counter) -> bool:
    return any(total[k] for k in FAILURES)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--collection", action="append", default=[], help="A vision collection (repeatable; default: all)")
    parser.add_argument("--doc", action="append", default=[], help="Only this document (repeatable)")
    parser.add_argument("--apply", action="store_true", help="Write (default: dry run, no encoding)")
    parser.add_argument("--limit", type=int, default=0, help="Write at most N documents (with --apply)")
    parser.add_argument("--log", default="", help="JSONL log for --apply (default: logs/backfill_vision_structural_<time>.jsonl)")
    parser.add_argument("--rollback", default="", metavar="LOG", help="Restore the points saved in LOG")
    parser.add_argument("--purge", default="", metavar="LOG", help="Delete the old crop objects of LOG's finished documents")
    parser.add_argument("--workers", type=int, default=1, help="Plan documents in N processes (read-only)")
    args = parser.parse_args(argv)
    if sum(map(bool, (args.apply, args.rollback, args.purge))) > 1:
        parser.error("--apply, --rollback and --purge exclude each other")
    if args.limit < 0 or args.workers < 1:
        parser.error("--limit must not be negative and --workers must be at least 1")

    from common import settings

    settings.init_settings()
    conn = settings.docStoreConn
    if not hasattr(conn, "_to_qdrant_point_id"):
        print("ERROR: the configured document store is not Qdrant", file=sys.stderr)
        return 2
    from rag.utils.redis_conn import RedisDistributedLock
    from rag.utils.vision_rag import artifact_enrichment_lock_key

    def lock_factory(doc_id, kb_id):
        return RedisDistributedLock(artifact_enrichment_lock_key(kb_id, doc_id), timeout=1800, blocking_timeout=0)

    storage = settings.STORAGE_IMPL
    if args.rollback:
        counts = rollback(conn, args.rollback, storage=storage, lock_factory=lock_factory)
        return 1 if counts["refused"] or counts["locked"] else 0
    if args.purge:
        counts = purge(args.purge, storage)
        return 1 if counts["not_done"] or counts["delete_failed"] else 0
    from rag.svr import task_executor
    from rag.svr.task_executor_refactor import artifact_enrichment

    models: dict = {}

    def runtime(task):
        if task["kb_id"] not in models:
            models[task["kb_id"]] = asyncio.run(task_executor.resolve_vision_runtime(task))
        return models[task["kb_id"]]

    from api.db.services.knowledgebase_service import KnowledgebaseService

    # RC-267: only the legacy collections and each dataset's current generation (older ones are the sweep's).
    collections = args.collection or sorted(KnowledgebaseService.current_vision_collections(
        [c.name for c in conn.client.get_collections().collections if c.name.endswith("_vision")]))
    log = None
    if args.apply:
        log_path = args.log or str(ROOT_DIR / "logs" / f"backfill_vision_structural_{time.strftime('%Y%m%dT%H%M%S')}.jsonl")
        stale = open_journals(ROOT_DIR / "logs", log_path)
        if stale:
            print(f"ERROR: a document is left open or refused in {stale}; resolve it, or pass that journal as --log",
                  file=sys.stderr)
            return 2
        log = JsonlLog(log_path)
        print(f"log: {log_path}")
    try:
        total = run(conn, storage, collections, te=task_executor, ae=artifact_enrichment, apply=args.apply,
                    docs=args.doc, limit=args.limit, log=log, workers=args.workers, runtime=runtime,
                    lock_factory=lock_factory)
    finally:
        if log:
            log.close()
    return 1 if run_failed(total) else 0


if __name__ == "__main__":
    raise SystemExit(main())
