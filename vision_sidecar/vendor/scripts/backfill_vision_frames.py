"""Store each vision page point's ``vision_frame``, without re-encoding (invariant 208 backfill B1, Go-lab register RC-28).

Page points written before invariant 208 have no frame, so no parser position is mapped onto their image and no
positional crop is sent. A frame is written only where the writer's own pipeline, replayed on the source PDF,
reproduces the stored page image **byte for byte**: render (``_render_vision_units``), frame gate
(``page_frame_support``), upright, autocrop at the KB threshold, aspect padding, and ``image2id``'s JPEG encoder.
The writer has two branches, autocrop on and off, and the setting at ingest is not recorded, so the current
setting's branch is tried first, then the other; the bytes prove which one ran. Design:
``docs/develop/audits/prodbug_round4_20261025/design_RC28.md`` §16.4 and §16.13.

Read-only by default; prints per collection what it would write and why each other page gets no frame::

    python scripts/backfill_vision_frames.py                                  # every *_vision collection
    python scripts/backfill_vision_frames.py --collection ragflow_<tenant>_<kb>_vision
    python scripts/backfill_vision_frames.py --apply [--limit N] [--log FILE]
    python scripts/backfill_vision_frames.py --rollback FILE

``--apply`` writes only ``vision_frame`` with the field-scoped payload path (``set_payload_fields``: kb/doc-scoped,
merge-only, never a vector), with an ``intent`` line before and a ``done`` line after each write. A rerun skips
framed points. ``--rollback`` deletes the field from each logged point whose current frame is still the one this
script wrote. Run it with no parse task active on the target datasets.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import logging
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PIL import Image  # noqa: E402

from rag.utils.page_orientation import sideways_line_structure  # noqa: E402
from rag.utils.vision_frame import DEEPDOC_RASTER_DPI, FRAME_PARSERS, VISION_FRAME_FIELD, page_frame_support  # noqa: E402

# Invariant 316 (RC-417): until it, a page was called sideways on ink variance alone, and DeepDoc turned it before
# OCR, so its stored positions are in the turned raster. The current test may call the same page upright and admit
# it; a frame for the unturned render would then not fit those positions. Only a reparse rebuilds them.
TURNED_AT_PARSE = "variance_sideways_at_parse (RC-417: reparse)"
VARIANCE_PROBE_FAILED = "variance_probe_failed"

_SCROLL_FIELDS = ["id", "kb_id", "doc_id", "img_id", "page_num_int", "source_pdf_sha256", VISION_FRAME_FIELD]
_DEFAULT_RENDER_WINDOW = 12  # the ingest's default ``task_page_size``: pages per render child, memory only
# Something broke, as opposed to a page the writer itself would not frame: listed per point and the run exits 1.
FAILURES = frozenset({
    "render_failed", "page_not_rendered", "frame_not_composed", "malformed_img_id", "unreadable_object",
    "missing_object", "document_gone", "dataset_gone", "source_gone", "variance_probe_failed",
})


def derived_page_image_id(payload: dict) -> str:
    return f"{payload.get('kb_id')}-{payload.get('id')}"


def page_points(client, collection: str):
    from qdrant_client import models

    page_filter = models.Filter(must=[models.FieldCondition(key="vision_scope_kwd", match=models.MatchValue(value="page"))])
    offset = None
    while True:
        points, offset = client.scroll(collection, scroll_filter=page_filter, limit=256, offset=offset,
                                       with_payload=_SCROLL_FIELDS, with_vectors=False)
        for point in points:
            yield point.payload or {}
        if offset is None:
            return


def _encode_like_writer(image) -> bytes:
    """The bytes ``image2id`` stores for ``image`` (its own encoder, with a capturing ``put``)."""
    from rag.utils.base64_image import image2id

    captured = {}

    def put(bucket, fnm, binary, **_kwargs):
        captured["binary"] = binary
        return True

    asyncio.run(image2id({"image": image}, put, "replay", "replay"))
    return captured["binary"]


def _legacy_autocrop_threshold(raw) -> float:
    """The threshold the writer used before RC-247: a stored 0 read as 0.95 (``or 0.95``)."""
    try:
        value = float(raw or 0.95)
    except (TypeError, ValueError):
        value = 0.95
    return max(0.0, min(value, 1.0))


def autocrop_thresholds(parser_config: dict, snapshot_config: dict | None, *, te) -> list[float]:
    """Each distinct threshold a stored page may have been cropped with, the overlaid (dataset) value first.

    The threshold a page was cropped with is not recorded (RC-247 U1b): before RC-247 the writer read the document
    snapshot, after it the dataset; and before RC-247 a stored 0 cropped at 0.95 (sol r2 N3). The stored bytes decide.
    """
    thresholds = []
    for config in (parser_config or {}, snapshot_config or {}):
        for value in (te.vision_autocrop_threshold(config), _legacy_autocrop_threshold(config.get("vision_autocrop_threshold"))):
            if value not in thresholds:
                thresholds.append(value)
    return thresholds


def reproduce_page(image, parser_config: dict, stored: bytes, *, te,
                   snapshot_config: dict | None = None) -> tuple[dict | None, list, str]:
    """``(unit, sizes, reason)``: the writer's page unit (frame steps recorded) whose stored bytes equal ``stored``,
    or None, the image size of each branch tried, and ``"ambiguous_frame"`` when matching branches disagree.

    ``image`` is the render of a page that passed the frame gate. Both autocrop branches are writer outputs; the
    current setting's branch is tried first. The autocrop branch is tried once per candidate threshold
    (``autocrop_thresholds``).
    """
    from deepdoc.parser.landscape import upright_landscape_for_encoder

    encoder_image = upright_landscape_for_encoder(image, logging.getLogger("vision_frame_backfill"))
    if encoder_image is not image:  # a frame page is portrait; the writer records no frame for a rotated copy
        return None, [], ""
    current = bool(te.vision_autocrop(parser_config) and te.vision_use_toolkit(parser_config) and te.is_toolkit_available())
    cropped = [dict(parser_config, vision_autocrop_threshold=t) for t in autocrop_thresholds(parser_config, snapshot_config, te=te)]
    if not te.is_toolkit_available():
        branches = [None]
    else:
        branches = [*cropped, None] if current else [None, *cropped]
    sizes, matches = [], []
    for crop_config in branches:
        unit = {"id": "replay", "image": image, "frame_render_size": image.size}
        if crop_config is not None:
            te._autocrop_vision_units([unit], crop_config)
        te._pad_unit_images_to_aspect_limit([unit])
        sizes.append(unit["image"].size)
        if _encode_like_writer(unit["image"]) == stored:
            matches.append(unit)
    # Equal bytes do not prove one frame: cropping a uniform margin and padding it back can give the same pixels
    # with another crop box (RC-247 sol code r1 #3). Every branch is tried; branches that match with different
    # geometry leave the frame unproven.
    if len({_frame_geometry(unit) for unit in matches}) > 1:
        return None, sizes, "ambiguous_frame"
    return (matches[0] if matches else None), sizes, ""


def _frame_geometry(unit: dict) -> tuple:
    """The page frame a branch implies. A crop box covering the whole render is no crop, and a (0, 0) pad is no pad:
    autocrop reports a full-image box on a full-bleed page where the no-crop branch reports none."""
    width, height = unit.get("frame_render_size") or unit["image"].size
    crop = tuple(unit["frame_crop_box"]) if unit.get("frame_crop_box") is not None else None
    if crop == (0, 0, width, height):
        crop = None
    pad = tuple(unit["frame_pad"]) if unit.get("frame_pad") is not None else (0, 0)
    return crop, pad, unit["image"].size


def frames_for_document(binary: bytes, task: dict, payloads: list[dict], stored_object, *, te) -> dict:
    """``{point id: (frame or None, reason)}`` for one document's unframed page points.

    ``stored_object(img_id)`` answers ``(bytes, "")`` or ``(None, reason)``.
    """
    results = {}
    parser = te._vision_frame_parser(task)
    by_page = defaultdict(list)
    for payload in payloads:
        pages = payload.get("page_num_int") or []
        if not pages:
            results[payload["id"]] = (None, "no_page_number")
            continue
        by_page[int(pages[0])].append(payload)
    if parser not in FRAME_PARSERS:
        reason = page_frame_support(None, parser)
        return results | {p["id"]: (None, reason) for group in by_page.values() for p in group}
    parser_config = te._effective_vision_parser_config(task)
    scale = te._vision_page_dpi(task) / 72
    window = int((task.get("parser_config") or {}).get("task_page_size") or _DEFAULT_RENDER_WINDOW)
    pages = sorted(by_page)
    windows = defaultdict(list)
    for page in pages:
        windows[(page - 1) // window].append(page)
    for group in windows.values():
        try:
            units, geometry = te._render_vision_units(binary, dict(task, from_page=group[0] - 1, to_page=group[-1]))
        except RuntimeError as exc:
            for page in group:
                results |= {p["id"]: (None, f"render_failed ({exc})") for p in by_page[page]}
            continue
        images = {page_no: image for page_no, image, _doc_type, _text in units}
        turned = turned_at_parse(binary, [p for p in group if images.get(p) is not None
                                          and not page_frame_support(geometry.get(p), parser)])
        for page in group:
            image = images.get(page)
            if page in turned:
                results |= {p["id"]: (None, turned[page]) for p in by_page[page]}
                continue
            for payload in by_page[page]:
                results[payload["id"]] = _frame_for_point(payload, image, geometry.get(page), parser, parser_config,
                                                          scale, stored_object, te=te,
                                                          snapshot_config=task.get("parser_config") or {})
    return results


def turned_at_parse(binary: bytes, pages: list[int]) -> dict[int, str]:
    """``{page: refusal reason}`` for the 1-based ``pages`` the pre-316 test may have turned at parse time.

    The pre-316 test called a raster sideways when its column-ink variance exceeded its row-ink variance. It is replayed
    on the frame probe's raster (``pdf_render_isolated._page_geometry``: DeepDoc's dpi, antialiased). A page whose
    measurement fails is refused too: without it the parse-time orientation is unknown.
    """
    if not pages:
        return {}
    import pdfplumber

    log = logging.getLogger("vision_frame_backfill")
    refused = {}
    try:
        with pdfplumber.open(io.BytesIO(binary)) as pdf:
            for page in pages:
                try:
                    raster = pdf.pages[page - 1].to_image(resolution=DEEPDOC_RASTER_DPI, antialias=True).annotated
                    _sideways, row_var, col_var = sideways_line_structure(raster)
                except Exception:
                    log.exception("turned_at_parse: page %d", page)
                    refused[page] = VARIANCE_PROBE_FAILED
                    continue
                if row_var < col_var:
                    refused[page] = TURNED_AT_PARSE
    except Exception:
        # Opening or closing the PDF failed: no page's measurement is trusted.
        log.exception("turned_at_parse: the PDF")
        return dict.fromkeys(pages, VARIANCE_PROBE_FAILED)
    return refused


def _frame_for_point(payload, image, geometry, parser, parser_config, scale, stored_object, *, te, snapshot_config=None):
    if image is None:
        return None, "page_not_rendered"
    reason = page_frame_support(geometry, parser)
    if reason:
        return None, reason
    img_id = str(payload.get("img_id") or "")
    if img_id != derived_page_image_id(payload):
        return None, "img_id_mismatch"
    stored, reason = stored_object(img_id)
    if stored is None:
        return None, reason
    unit, sizes, ambiguity = reproduce_page(image, parser_config, stored, te=te, snapshot_config=snapshot_config)
    if ambiguity:
        return None, ambiguity
    if unit is None:
        if not sizes:
            return None, "rotated_for_encoder"
        with Image.open(io.BytesIO(stored)) as stored_image:
            stored_size = stored_image.size
        return None, "not_reproduced_same_size" if stored_size in sizes else "not_reproduced_size_differs"
    width, height = unit["image"].size
    record = {"id": payload["id"], "img_id": img_id, "image_width": width, "image_height": height}
    te._attach_page_frame(record, unit, scale)
    if VISION_FRAME_FIELD not in record:
        return None, "frame_not_composed"
    return record[VISION_FRAME_FIELD], ""


def stored_object_reader(storage):
    def read(img_id: str):
        bucket, _, name = img_id.partition("-")
        if not bucket or not name:
            return None, "malformed_img_id"
        binary = storage.get(bucket, name)
        if not binary:
            return None, "unreadable_object" if storage.obj_exist(bucket, name) else "missing_object"
        return binary, ""

    return read


def document_source(doc_id: str, storage):
    """``(binary, task, "")`` for one document, or ``(None, None, reason)``."""
    from api.db.services.document_service import DocumentService
    from api.db.services.file2document_service import File2DocumentService
    from api.db.services.knowledgebase_service import KnowledgebaseService

    found, doc = DocumentService.get_by_id(doc_id)
    if not found:
        return None, None, "document_gone"
    if doc.type != "pdf":
        return None, None, f"not_pdf ({doc.type})"
    found, kb = KnowledgebaseService.get_by_id(doc.kb_id)
    if not found:
        return None, None, "dataset_gone"
    bucket, name = File2DocumentService.get_storage_address(doc_id=doc_id)
    binary = storage.get(bucket, name)
    if not binary:
        return None, None, "source_gone"
    task = {"type": doc.type, "parser_config": doc.parser_config, "kb_parser_config": kb.parser_config,
            "doc_id": doc.id, "kb_id": doc.kb_id, "name": doc.name}
    return binary, task, ""


class JsonlLog:
    def __init__(self, path: str):
        self.path = path
        self._file = open(path, "a", encoding="utf-8")

    def write(self, record: dict) -> None:
        self._file.write(json.dumps(record, sort_keys=True) + "\n")
        self._file.flush()
        os.fsync(self._file.fileno())

    def close(self) -> None:
        self._file.close()


def replay_document(doc_id: str, payloads: list[dict], *, source, stored_object, te) -> dict:
    """The read-only half of one document: ``{"reason"}`` when it cannot be replayed, else its parser and a
    ``(frame or None, reason)`` per point.

    Byte equality proves the frame for the CURRENT source file. Only a point whose ``source_pdf_sha256`` is that
    file's digest has chunk positions from that file (review r1 #1), so a point without a digest, or with another
    one, is refused before any replay.
    """
    binary, task, reason = source(doc_id)
    if binary is None:
        return {"reason": reason}
    digest = hashlib.sha256(binary).hexdigest()
    results = {p["id"]: (None, "source_changed" if p.get("source_pdf_sha256") else "no_source_digest")
               for p in payloads if p.get("source_pdf_sha256") != digest}
    bound = [p for p in payloads if p["id"] not in results]
    return {"parser": te._vision_frame_parser(task),
            "results": results | frames_for_document(binary, task, bound, stored_object, te=te)}


_WORKER: dict = {}


def _worker_init() -> None:
    import ctypes
    import signal

    # A worker dies with the main process (Linux PR_SET_PDEATHSIG = 1): stopping the run must not leave replays going.
    ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)
    from common import settings
    from rag.svr import task_executor

    settings.init_settings()
    storage = settings.STORAGE_IMPL
    _WORKER.update(source=lambda doc_id: document_source(doc_id, storage), stored_object=stored_object_reader(storage),
                   te=task_executor)


def _worker_replay(job: tuple[str, list[dict]]) -> dict:
    return replay_document(*job, **_WORKER)


def backfill(conn, storage, collections: list[str], *, te, apply: bool = False, limit: int = 0,
             log: JsonlLog | None = None, source=None, workers: int = 1, out=sys.stdout) -> Counter:
    """``workers`` > 1 replays documents in that many spawned processes (read-only); writes stay in this process, in
    document order."""
    source = source or (lambda doc_id: document_source(doc_id, storage))
    stored_object = stored_object_reader(storage)
    pool = None
    if workers > 1:
        import concurrent.futures
        import multiprocessing

        pool = concurrent.futures.ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                                                      initializer=_worker_init)

        def replay_all(jobs):
            return pool.map(_worker_replay, jobs)
    else:

        def replay_all(jobs):
            return (replay_document(*job, source=source, stored_object=stored_object, te=te) for job in jobs)
    total = Counter()
    written = 0
    try:
        for collection in collections:
            written = _backfill_collection(conn, collection, total, written, apply=apply, limit=limit, log=log,
                                           replay_all=replay_all, out=out)
            if apply and limit and written >= limit:
                break
    finally:
        if pool:
            pool.shutdown(cancel_futures=True)
    print(f"TOTAL: {dict(total)}", file=out, flush=True)
    return total


def _backfill_collection(conn, collection, total, written, *, apply, limit, log, replay_all, out) -> int:
    counts, parsers = Counter(), Counter()
    by_doc = defaultdict(list)
    for payload in page_points(conn.client, collection):
        counts["page_points"] += 1
        if payload.get(VISION_FRAME_FIELD):
            counts["already_framed"] += 1
            continue
        by_doc[str(payload.get("doc_id") or "")].append(payload)
    for (doc_id, payloads), replayed in zip(by_doc.items(), replay_all(list(by_doc.items()))):
        if apply and limit and written >= limit:
            counts["stopped_at_limit"] = 1
            break
        if "reason" in replayed:
            results = {p["id"]: (None, replayed["reason"]) for p in payloads}
        else:
            parsers[replayed["parser"]] += len(payloads)
            results = replayed["results"]
        failures = defaultdict(list)
        for payload in payloads:
            frame, reason = results[payload["id"]]
            if frame is None:
                key = reason.split(" (", 1)[0]
                counts[key] += 1
                if key in FAILURES:
                    failures[reason].append(payload["id"])
                continue
            if not apply:
                counts["would_write"] += 1
                continue
            if limit and written >= limit:
                counts["stopped_at_limit"] = 1
                break
            outcome = _write_frame(conn, collection, doc_id, payload, frame, log)
            counts[outcome] += 1
            if outcome == "written":
                written += 1
        print(f"  doc {doc_id}: {sum(1 for f, _ in results.values() if f)} / {len(payloads)} framed", file=out, flush=True)
        for reason, point_ids in failures.items():
            print(f"  FAILED {collection} doc {doc_id}: {reason}: points {point_ids}", file=out, flush=True)
    print(f"{collection}: {dict(counts)} parsers {dict(parsers)}", file=out, flush=True)
    total.update(counts)
    return written


def _write_frame(conn, collection: str, doc_id: str, payload: dict, frame: dict, log: JsonlLog) -> str:
    kb_id, point_id = str(payload.get("kb_id") or ""), str(payload.get("id") or "")
    _, now = conn._fetch_scoped_payload(collection, kb_id, point_id, doc_id)
    if now is None:
        return "refused"
    if now.get(VISION_FRAME_FIELD):  # a re-parse wrote it since the scan
        return "framed_since_scan"
    if any(now.get(key) != payload.get(key) for key in ("source_pdf_sha256", "img_id", "page_num_int")):
        return "changed_since_scan"  # a re-parse replaced the point; the replay proved the old one
    record = {"collection": collection, "kb_id": kb_id, "doc_id": doc_id, "id": point_id, "frame": frame}
    log.write({"op": "intent", **record})
    prior = conn.set_payload_fields(collection, kb_id, point_id, {VISION_FRAME_FIELD: frame}, doc_id)
    if prior is None:
        return "refused"
    log.write({"op": "done", **record, "prior": prior})
    return "written"


def run_failed(total: Counter) -> bool:
    """A refused write or an operational failure (``FAILURES``) fails the run; a page the writer would not frame does not."""
    return bool(total["refused"] or any(total[reason] for reason in FAILURES))


def rollback(conn, log_path: str, *, out=sys.stdout) -> Counter:
    intents = {}
    with open(log_path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                record = json.loads(line)
                if record["op"] == "intent":
                    intents[(record["collection"], record["id"])] = record
    counts = Counter()
    for (collection, point_id), record in intents.items():
        _, current = conn._fetch_scoped_payload(collection, record["kb_id"], point_id, record["doc_id"])
        if current is None:
            counts["point_gone"] += 1
        elif VISION_FRAME_FIELD not in current:
            counts["already_restored"] += 1  # an earlier rollback finished it, or the write never landed
        elif current[VISION_FRAME_FIELD] != record["frame"]:
            counts["changed_since"] += 1  # a re-parse owns the frame now
        elif conn.delete_payload_fields(collection, record["kb_id"], point_id, [VISION_FRAME_FIELD], record["doc_id"]):
            counts["restored"] += 1
        else:
            counts["refused"] += 1
            print(f"  refused delete: {collection} {point_id}", file=out)
    print(f"ROLLBACK: {dict(counts)}", file=out, flush=True)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--collection", action="append", default=[], help="A vision collection (repeatable; default: all)")
    parser.add_argument("--apply", action="store_true", help="Write the frames (default: dry run)")
    parser.add_argument("--limit", type=int, default=0, help="Write at most N points (with --apply)")
    parser.add_argument("--log", default="", help="JSONL log for --apply (default: logs/backfill_vision_frames_<time>.jsonl)")
    parser.add_argument("--rollback", default="", metavar="LOG", help="Delete the frames logged in LOG")
    parser.add_argument("--workers", type=int, default=1,
                        help="Replay documents in N processes (read-only; each spawns its own render child)")
    args = parser.parse_args(argv)
    if args.apply and args.rollback:
        parser.error("--apply and --rollback exclude each other")
    if args.limit < 0:
        parser.error("--limit must not be negative")
    if args.workers < 1:
        parser.error("--workers must be at least 1")

    from common import settings

    settings.init_settings()
    conn = settings.docStoreConn
    if not hasattr(conn, "set_payload_fields") or not hasattr(conn, "_fetch_scoped_payload"):
        print("ERROR: the configured document store is not Qdrant", file=sys.stderr)
        return 2
    if args.rollback:
        return 1 if rollback(conn, args.rollback)["refused"] else 0
    from rag.svr import task_executor

    from api.db.services.knowledgebase_service import KnowledgebaseService

    # RC-267: only the legacy collections and each dataset's current generation (older ones are the sweep's).
    listed = args.collection or [c.name for c in conn.client.get_collections().collections if c.name.endswith("_vision")]
    collections = sorted(KnowledgebaseService.current_vision_collections(listed))
    if args.collection and set(collections) != set(args.collection):  # sol r1 F-I: an explicit old generation refuses
        raise SystemExit(f"--collection names no dataset's current vision collection: {sorted(set(args.collection) - set(collections))}")
    log = None
    if args.apply:
        log_path = args.log or str(ROOT_DIR / "logs" / f"backfill_vision_frames_{time.strftime('%Y%m%dT%H%M%S')}.jsonl")
        log = JsonlLog(log_path)
        print(f"log: {log_path}")
    try:
        total = backfill(conn, settings.STORAGE_IMPL, collections, te=task_executor, apply=args.apply, limit=args.limit,
                         log=log, workers=args.workers)
    finally:
        if log:
            log.close()
    return 1 if run_failed(total) else 0


if __name__ == "__main__":
    raise SystemExit(main())
