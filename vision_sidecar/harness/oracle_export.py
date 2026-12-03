"""Gate V oracle harness: dump the throwaway stores into the replay/compare format.

Called at the end of oracle_run.py (same process, fork already initialised) and
runnable on its own (`python oracle_export.py <out dir> <seed.json>`) against a
stack that is still up. Output under <out>/export/:

  manifest.json          scope, source, ranges, counts, file index, sha256 of every file
  recording.json         what the Go replay reads (chunks and objects per range; see
                         internal/ingestion/forkrun/vision_replay_manual_test.go)
  objects/<bucket>/<key> every object's bytes (canonical and vision), exactly as stored
  text_points.json       text collection: ids and payloads (no vectors)
  vision_points.json     every other collection's ids and payloads, plus collection configs
  vectors.npz            float32 arrays keyed "<collection>|<point id>|<vector name>"
                         dense: (d,), multivector: (n, d), sparse: ".idx" int64 and ".val" float32

Vectors are read back through Qdrant's REST scroll, the same path the lab-side
dump uses, so both sides see the same float32 values.
"""
import hashlib
import json
import sys
from pathlib import Path

SCHEMA = "gate-v-oracle-recording/1"


def sha256(blob):
    return hashlib.sha256(blob).hexdigest()


def dump_points(client, collection, page=32, doc_id=None, key="doc_id"):
    """Every point of one collection (or of one document's, by the payload `key`: `doc_id`, or `id` for the doc-meta
    collection, whose point holds the document's id there): ({id: {"payload":..., "vectors": {name: kind}}},
    {array key: ndarray})."""
    import numpy as np
    from qdrant_client import models

    scroll_filter = None if doc_id is None else models.Filter(must=[models.FieldCondition(key=key, match=models.MatchValue(value=doc_id))])

    rows, arrays, offset = {}, {}, None
    while True:
        points, offset = client.scroll(collection_name=collection, limit=page, offset=offset, scroll_filter=scroll_filter, with_payload=True, with_vectors=True)
        for point in points:
            kinds = {}
            vectors = point.vector if isinstance(point.vector, dict) else {"": point.vector}
            for name, value in vectors.items():
                key = f"{collection}|{point.id}|{name}"
                if hasattr(value, "indices"):
                    arrays[key + ".idx"] = np.asarray(value.indices, dtype=np.int64)
                    arrays[key + ".val"] = np.asarray(value.values, dtype=np.float32)
                    kinds[name] = "sparse"
                else:
                    array = np.asarray(value, dtype=np.float32)
                    arrays[key] = array
                    kinds[name] = "multi" if array.ndim == 2 else "dense"
            rows[str(point.id)] = {"payload": point.payload, "vectors": kinds}
        if offset is None:
            return rows, arrays


def collection_config(client, collection):
    info = client.get_collection(collection)
    return json.loads(info.config.model_dump_json())


def list_objects(conn, physical):
    """(bucket, key, physical name) of every stored object, mapped back to the fork's logical names.

    The fork's single-bucket mode keeps <logical bucket>/<key> inside one physical bucket."""
    found = []
    for item in conn.list_objects(physical, recursive=True):
        bucket, _, key = item.object_name.partition("/")
        found.append((bucket, key, item.object_name))
    return sorted(found)


def write_export(out_dir, scope, client, conn, physical, phases, source_key, doc_filter=False):
    """Write the export directory from a Qdrant client and a MinIO client.

    The oracle passes its throwaway stores (everything in them is the recording); the lab-side dump passes the
    lab's with doc_filter=True, which keeps only this document's points and the objects the points and the
    document's inventory name (see lab_export.py)."""
    import numpy as np

    out = Path(out_dir) / "export"
    (out / "objects").mkdir(parents=True, exist_ok=True)
    text_collection = "ragflow_" + scope["tenant_id"]
    # The document-metadata collection (P-PARSERS T2 10.6, F-O3a): one point per document, filtered on its payload `id`.
    meta_collection = "ragflow_doc_meta_" + scope["tenant_id"]
    arrays, collections, text_rows, other_rows = {}, {}, {}, {}
    for item in client.get_collections().collections:
        if doc_filter and not (item.name in (text_collection, meta_collection) or item.name.startswith(text_collection + "_")):
            continue
        rows, vectors = dump_points(client, item.name, doc_id=scope["doc_id"] if doc_filter else None,
                                    key="id" if item.name == meta_collection else "doc_id")
        arrays.update(vectors)
        collections[item.name] = {"points": len(rows), "config": collection_config(client, item.name)}
        (text_rows if item.name == text_collection else other_rows)[item.name] = rows
    np.savez_compressed(out / "vectors.npz", **arrays)
    (out / "text_points.json").write_text(json.dumps(text_rows.get(text_collection, {}), sort_keys=True, ensure_ascii=False))
    (out / "vision_points.json").write_text(json.dumps({"collections": collections, "points": other_rows}, sort_keys=True, ensure_ascii=False))

    objects = []
    for bucket, key, physical_name in list_objects(conn, physical):
        if doc_filter and bucket != scope["kb_id"]:
            continue
        blob = conn.get_object(physical, physical_name).read()
        path = out / "objects" / bucket / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
        phase = "source" if (bucket, key) == tuple(source_key) else phases.get((bucket, key), "unlogged")
        objects.append({"bucket": bucket, "key": key, "size": len(blob), "sha256": sha256(blob), "phase": phase,
                        "file": f"objects/{bucket}/{key}"})
    return out, objects, collections, text_rows, other_rows


def finish_manifest(out, scope, objects, collections, text_rows, other_rows, ranges, recording):
    recording["ranges"] = ranges
    (out / "recording.json").write_text(json.dumps(recording, sort_keys=True, ensure_ascii=False))
    text_collection = "ragflow_" + scope["tenant_id"]
    counts = {"text_points": len(text_rows.get(text_collection, {})),
              "vision_collections": {name: len(rows) for name, rows in other_rows.items()},
              "objects": {phase: sum(1 for o in objects if o["phase"] == phase) for phase in sorted({o["phase"] for o in objects})},
              "canonical_chunks": [len(r["chunks"]) for r in ranges]}
    manifest = {"schema": SCHEMA, "scope": scope, "counts": counts, "objects": objects, "collections": collections, "files": {}}
    for path in sorted(out.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            manifest["files"][str(path.relative_to(out))] = {"size": path.stat().st_size, "sha256": sha256(path.read_bytes())}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True))
    return manifest


def export(settings, spec, run_log, out_dir):
    from qdrant_client import QdrantClient

    client = QdrantClient(url="http://oracle-qdrant:6333", prefer_grpc=False, timeout=120, check_compatibility=False)
    scope = {key: spec[key] for key in ("tenant_id", "kb_id", "doc_id")}
    # Objects: bytes exactly as stored; the phase comes from the run log (canonical = put while the fork built
    # the chunks, vision = put by the vision step afterwards).
    phases = {(o["bucket"], o["key"]): o["phase"] for o in run_log["object_puts"]}
    storage = settings.STORAGE_IMPL
    out, objects, collections, text_rows, other_rows = write_export(
        out_dir, scope, client, storage.conn, storage.bucket, phases, (spec["kb_id"], spec["location"]))
    # An object belongs to the range that was running when it was put (a document's ranges run in turn).
    owner = {(o["bucket"], o["key"]): o.get("range", 0) for o in run_log["object_puts"]}
    ranges = []
    for index, item in enumerate(run_log["ranges"]):
        mine = [o for o in objects if owner.get((o["bucket"], o["key"])) == index]
        ranges.append({"task_id": item["task_id"], "from_page": item["from_page"], "to_page": item["to_page"],
                       "chunks": item["chunks"],
                       "canonical_objects": [o for o in mine if o["phase"] == "canonical"],
                       "vision_objects": [o for o in mine if o["phase"] == "vision"]})
    source = Path(spec["pdf"]).read_bytes()
    recording = {"schema": SCHEMA, "scope": scope,
                 "source": {"name": spec["doc_name"], "size": len(source), "sha256": sha256(source), "file": spec["pdf"]},
                 # What the Go replay checks against the lab before it writes anything.
                 "run_identity": {"ingestion_task_id": spec["ingestion_task_id"], "generation": spec["generation"],
                                  "ordinal": spec.get("ordinal", 0), "task_id": spec["task_id"]},
                 "doc_parser_config": spec["doc_parser_config"], "kb_parser_config": spec["kb_parser_config"],
                 # The task dict the fork's TaskHandler ran with (TaskService.get_task), for the replay's field check.
                 "task_dict": json.loads(json.dumps(run_log["task_dict"], default=str)),
                 # One per range (the replay compares the range's own window and ids).
                 "task_dicts": json.loads(json.dumps(run_log.get("task_dicts", {}), default=str))}
    return finish_manifest(out, scope, objects, collections, text_rows, other_rows, ranges, recording)


if __name__ == "__main__":
    sys.path.insert(0, "/sidecar/harness")
    import oracle_common
    settings, _ = oracle_common.bootstrap()
    spec = json.loads(Path(sys.argv[2]).read_text())
    log = json.loads((Path(sys.argv[1]) / "run_log.json").read_text())
    print(json.dumps(export(settings, spec, log, sys.argv[1])["counts"], indent=1))
