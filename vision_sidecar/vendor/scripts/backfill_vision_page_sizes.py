"""Store each vision page point's image size, without re-encoding (invariant 206, Go-lab register RC-28).

Page points written before invariant 206 lack ``image_width``/``image_height``, so patch grounding never selects
them. The size is that of the page's stored encoder image, which every page point names in ``img_id``
(``<kb_id>-<point id>``). Design: ``docs/develop/audits/prodbug_round4_20261025/design_RC28.md`` §4.

Deploy the invariant-206 reader first: on an older reader a sized page is grounded with a guessed patch grid.

Read-only by default; prints per collection what it would write::

    python scripts/backfill_vision_page_sizes.py                                  # every *_vision collection
    python scripts/backfill_vision_page_sizes.py --collection ragflow_<tenant>_<kb>_vision
    python scripts/backfill_vision_page_sizes.py --apply [--limit N] [--log FILE]
    python scripts/backfill_vision_page_sizes.py --rollback FILE

``--apply`` writes both keys with the field-scoped payload path (``set_payload_fields``: kb/doc-scoped, merge-only,
never a vector). It logs an ``intent`` line before each write and a ``done`` line with the prior values after it.
A rerun skips points that are sized already. ``--rollback`` restores the logged prior of each point whose current
size is still the one this script wrote. Run it with no parse task active on the target datasets.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

SIZE_FIELDS = ("image_width", "image_height")
_SCROLL_FIELDS = ["id", "kb_id", "doc_id", "img_id", "page_num_int", *SIZE_FIELDS]


def _int(value) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def is_sized(payload: dict) -> bool:
    return all(_int(payload.get(field)) > 0 for field in SIZE_FIELDS)


def derived_page_image_id(payload: dict) -> str:
    import xxhash

    pages = payload.get("page_num_int") or []
    if not pages:
        return ""
    unit = xxhash.xxh64(f"vision::{payload.get('doc_id')}::{int(pages[0])}".encode("utf-8", "surrogatepass")).hexdigest()
    return f"{payload.get('kb_id')}-{unit}"


def image_size(storage, img_id: str):
    """``((width, height), "")`` of the stored object, from its header, or ``(None, reason)``.

    The storage ``get`` logs and swallows store errors and answers None, as for a missing key, so a None read is
    told apart with ``obj_exist``: ``missing_object`` (no such key, or the store answered neither) or
    ``unreadable_object`` (the key exists, the read failed). A body PIL cannot open is ``undecodable_object``
    with its exception.
    """
    from PIL import Image

    bucket, _, name = img_id.partition("-")
    if not bucket or not name:
        return None, "malformed_img_id"
    binary = storage.get(bucket, name)
    if not binary:
        return None, "unreadable_object" if storage.obj_exist(bucket, name) else "missing_object"
    try:
        with Image.open(io.BytesIO(binary)) as image:
            width, height = image.size
    except (OSError, ValueError) as exc:
        return None, f"undecodable_object ({type(exc).__name__}: {exc})"
    if width <= 0 or height <= 0:
        return None, "empty_image"
    return (width, height), ""


def _size_prior(payload: dict) -> dict:
    """The size keys' values before a write, in ``set_payload_fields``' prior shape."""
    return {"present": {k: payload[k] for k in SIZE_FIELDS if k in payload}, "missing": [k for k in SIZE_FIELDS if k not in payload]}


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


def backfill(conn, storage, collections: list[str], *, apply: bool = False, limit: int = 0, log: JsonlLog | None = None,
             out=sys.stdout) -> Counter:
    total = Counter()
    samples = []
    written = 0
    for collection in collections:
        counts = Counter()
        for payload in page_points(conn.client, collection):
            if apply and limit and written >= limit:  # stop the scan; no further reads
                counts["stopped_at_limit"] = 1
                break
            counts["page_points"] += 1
            if is_sized(payload):
                counts["already_sized"] += 1
                continue
            img_id = str(payload.get("img_id") or "")
            if not img_id:
                counts["empty_img_id"] += 1
                continue
            if img_id != derived_page_image_id(payload):
                counts["img_id_mismatch"] += 1
            size, reason = image_size(storage, img_id)
            if size is None:
                counts[reason.split(" ", 1)[0]] += 1
                print(f"  {reason}: {collection} {payload.get('id')} {img_id}", file=out)
                continue
            width, height = size
            if len(samples) < 10:
                samples.append((collection, payload.get("id"), img_id, width, height))
            if not apply:
                counts["would_write"] += 1
                continue
            kb_id, doc_id, point_id = str(payload.get("kb_id") or ""), str(payload.get("doc_id") or ""), str(payload.get("id") or "")
            _, current = conn._fetch_scoped_payload(collection, kb_id, point_id, doc_id)
            if current is None:
                counts["refused"] += 1
                continue
            if is_sized(current):  # a re-parse with the fixed writer stored it since the scroll
                counts["sized_since_scan"] += 1
                continue
            record = {"collection": collection, "kb_id": kb_id, "doc_id": doc_id, "id": point_id, "w": width, "h": height}
            log.write({"op": "intent", **record, "prior": _size_prior(current)})
            prior = conn.set_payload_fields(collection, kb_id, point_id, {"image_width": width, "image_height": height}, doc_id)
            if prior is None:
                counts["refused"] += 1
                continue
            log.write({"op": "done", **record, "prior": prior})
            counts["written"] += 1
            written += 1
        print(f"{collection}: {dict(counts)}", file=out, flush=True)
        total.update(counts)
        if apply and limit and written >= limit:
            break
    for sample in samples:
        print("  sample", *sample, file=out)
    print(f"TOTAL: {dict(total)}", file=out, flush=True)
    return total


def rollback(conn, log_path: str, *, out=sys.stdout) -> Counter:
    intents, priors = {}, {}
    with open(log_path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            record = json.loads(line)
            key = (record["collection"], record["id"])
            if record["op"] == "intent":
                intents[key] = record
            elif record["op"] == "done":
                priors[key] = record.get("prior") or {}
    counts = Counter()
    for key, record in intents.items():
        collection, point_id = key
        kb_id, doc_id = record["kb_id"], record["doc_id"]
        # The done line's prior is set_payload_fields' own read; the intent line's is the re-fetch just before the
        # write (equal unless something wrote in between). Without either, the scan saw no size keys.
        prior = priors.get(key) or record.get("prior") or {"present": {}, "missing": list(SIZE_FIELDS)}
        present, missing = dict(prior.get("present") or {}), list(prior.get("missing") or [])
        _, current = conn._fetch_scoped_payload(collection, kb_id, point_id, doc_id)
        if current is None:
            counts["point_gone"] += 1
            continue
        if _size_prior(current) == {"present": present, "missing": missing}:
            counts["already_restored"] += 1  # an earlier rollback finished this point, or the write never landed
            continue
        at_logged_size = (_int(current.get("image_width")), _int(current.get("image_height"))) == (record["w"], record["h"])
        # An earlier rollback restored the present keys and then failed on the delete: only the delete is left.
        # (The writer never stores a value that equals a prior `present` one: it writes positive sizes only where
        # a key was missing or not positive.)
        resume_delete = bool(present) and all(current.get(k) == v for k, v in present.items())
        if not at_logged_size and not resume_delete:
            counts["changed_since"] += 1  # a later writer owns the value now
            continue
        if present and not resume_delete and conn.set_payload_fields(collection, kb_id, point_id, present, doc_id) is None:
            counts["refused"] += 1
            print(f"  refused restore: {collection} {point_id}", file=out)
            continue
        if missing and not conn.delete_payload_fields(collection, kb_id, point_id, missing, doc_id):
            counts["refused"] += 1
            print(f"  refused delete: {collection} {point_id}", file=out)
            continue
        counts["restored"] += 1
    print(f"ROLLBACK: {dict(counts)}", file=out, flush=True)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--collection", action="append", default=[], help="A vision collection (repeatable; default: all)")
    parser.add_argument("--apply", action="store_true", help="Write the sizes (default: dry run)")
    parser.add_argument("--limit", type=int, default=0, help="Write at most N points (with --apply)")
    parser.add_argument("--log", default="", help="JSONL log for --apply (default: logs/backfill_vision_page_sizes_<time>.jsonl)")
    parser.add_argument("--rollback", default="", metavar="LOG", help="Restore the prior values logged in LOG")
    args = parser.parse_args(argv)
    if args.apply and args.rollback:
        parser.error("--apply and --rollback exclude each other")
    if args.limit < 0:
        parser.error("--limit must not be negative")

    from common import settings

    settings.init_settings()
    conn = settings.docStoreConn
    if not hasattr(conn, "set_payload_fields") or not hasattr(conn, "_fetch_scoped_payload"):
        print("ERROR: the configured document store is not Qdrant", file=sys.stderr)
        return 2
    if args.rollback:
        return 1 if rollback(conn, args.rollback)["refused"] else 0
    from api.db.services.knowledgebase_service import KnowledgebaseService

    # RC-267: only the legacy collections and each dataset's current generation (older ones are the sweep's).
    listed = args.collection or [c.name for c in conn.client.get_collections().collections if c.name.endswith("_vision")]
    collections = sorted(KnowledgebaseService.current_vision_collections(listed))
    if args.collection and set(collections) != set(args.collection):  # sol r1 F-I: an explicit old generation refuses
        raise SystemExit(f"--collection names no dataset's current vision collection: {sorted(set(args.collection) - set(collections))}")
    log = None
    if args.apply:
        log_path = args.log or str(ROOT_DIR / "logs" / f"backfill_vision_page_sizes_{time.strftime('%Y%m%dT%H%M%S')}.jsonl")
        log = JsonlLog(log_path)
        print(f"log: {log_path}")
    try:
        total = backfill(conn, settings.STORAGE_IMPL, collections, apply=args.apply, limit=args.limit, log=log)
    finally:
        if log:
            log.close()
    return 1 if total["refused"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
