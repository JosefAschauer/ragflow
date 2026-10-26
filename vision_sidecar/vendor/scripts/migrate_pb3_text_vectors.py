#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""One-off migration for invariant 184 (Go-lab register PB-3, remedy B).

A tokenized chunk row without evidence text (``is_chunk_row`` and not
``row_has_evidence_text``, common/string_utils.py) carries no text similarity
vectors. Rows written before invariant 184 still carry the vectors of the old
``"None"`` placeholder: every such row of a document has the same dense vector,
so they tie for any query and crowd out real candidates. This removes exactly
those vectors (``dense``, ``sparse``, ``text_lexical``) and keeps the payload.
Ordinary text collections only; vision and metadata collections are never read.

Dry run by default: scans and writes the selection file (one entry per point
with a digest of the fields the rule reads)::

    python scripts/migrate_pb3_text_vectors.py --selection sel.json [ragflow_<tenant> ...]

Stop the API and every task executor, take a Qdrant snapshot of the
collections, then::

    python scripts/migrate_pb3_text_vectors.py --apply --writes-paused --selection sel.json --backup vectors.jsonl

``--apply`` refuses a selection written by another version of the rule, and
any selected point that is missing or whose payload digest changed. It writes
every vector it deletes to the backup before deleting it, then checks that no
selected point keeps one. ``--restore vectors.jsonl`` puts them back.
"""

import argparse
import hashlib
import inspect
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import string_utils  # noqa: E402
from common.string_utils import is_chunk_row, row_has_evidence_text  # noqa: E402
from rag.utils.sparse_vector import DENSE_VECTOR_NAME, SPARSE_VECTOR_NAME  # noqa: E402
from rag.utils.text_lexical import TEXT_LEXICAL_VECTOR_NAME  # noqa: E402

TEXT_VECTOR_NAMES = [DENSE_VECTOR_NAME, SPARSE_VECTOR_NAME, TEXT_LEXICAL_VECTOR_NAME]
EVIDENCE_FIELDS = ["question_kwd", "content_with_weight", "artifact_label", "content_ltks"]


def predicate_sha256() -> str:
    """Digest of the rule's source, so a selection is applied only under the rule that made it."""
    source = "".join(inspect.getsource(f) for f in (
        string_utils.chunk_embedding_text, string_utils.has_evidence_text,
        string_utils.row_has_evidence_text, string_utils.is_chunk_row, string_utils.strip_markup))
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def evidence_sha256(payload: dict) -> str:
    fields = [payload.get(k) for k in EVIDENCE_FIELDS]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def without_evidence_text(payload: dict) -> bool:
    return is_chunk_row(payload) and not row_has_evidence_text(payload)


def _carries(value) -> bool:
    """A vector the point really carries: a dense vector, or a sparse vector with indices. A text
    point written without a model sparse vector holds an explicitly empty ``sparse``, which is
    no vector (and Qdrant refuses to write one back through ``update_vectors``)."""
    if value is None:
        return False
    indices = getattr(value, "indices", None)
    if indices is not None:
        return len(indices) > 0
    if isinstance(value, dict) and "indices" in value:
        return len(value["indices"]) > 0
    return len(value) > 0


def text_vectors(point) -> dict:
    vectors = getattr(point, "vector", None) or {}
    if not isinstance(vectors, dict):
        return {}
    return {name: vectors[name] for name in TEXT_VECTOR_NAMES if _carries(vectors.get(name))}


def collection_vector_names(client, collection: str) -> list[str]:
    """The text vector names the collection's schema has (a collection created before the lexical
    migration has no ``text_lexical``)."""
    params = client.get_collection(collection).config.params
    names = set((params.vectors or {}).keys()) if isinstance(params.vectors, dict) else set()
    names |= set((params.sparse_vectors or {}).keys())
    return [name for name in TEXT_VECTOR_NAMES if name in names]


def _vector_json(value):
    indices = getattr(value, "indices", None)
    if indices is not None:
        return {"indices": list(indices), "values": list(value.values)}
    return list(value)


def _vector_model(value):
    from qdrant_client import models
    if isinstance(value, dict):
        return models.SparseVector(indices=value["indices"], values=value["values"])
    return value


def select(client, collection: str, batch_size: int = 256) -> list[dict]:
    """The points of one collection that hold a text vector but have no evidence text."""
    rows, offset = [], None
    names = collection_vector_names(client, collection)
    while True:
        points, offset = client.scroll(collection_name=collection, limit=batch_size, offset=offset,
                                       with_payload=True, with_vectors=names)
        for point in points:
            payload = dict(point.payload or {})
            if without_evidence_text(payload) and text_vectors(point):
                if not payload.get("kb_id") or not payload.get("doc_id"):
                    # The delete is scoped by kb_id and doc_id; a row without them is reported, never selected.
                    print(json.dumps({"skipped_unscoped": {"collection": collection, "id": point.id}}), file=sys.stderr)
                    continue
                rows.append({"collection": collection, "id": point.id, "kb_id": payload.get("kb_id"),
                             "doc_id": payload.get("doc_id"), "evidence_sha256": evidence_sha256(payload)})
        if offset is None:
            return rows


def text_collections(client, names=None) -> list[str]:
    from rag.utils.text_lexical_migration import is_ordinary_text_collection
    if names:
        bad = [n for n in names if not n.startswith("ragflow_") or not is_ordinary_text_collection(n)]
        if bad:
            raise ValueError(f"only ordinary text collections are allowed: {bad}")
        return list(names)
    return sorted(c.name for c in client.get_collections().collections
                  if c.name.startswith("ragflow_") and is_ordinary_text_collection(c.name))


def dry_run(client, selection_path: str, names=None, batch_size: int = 256) -> dict:
    rows = []
    for collection in text_collections(client, names):
        rows.extend(select(client, collection, batch_size))
    counts = {}
    for row in rows:
        counts[row["collection"]] = counts.get(row["collection"], 0) + 1
    selection = {"predicate_sha256": predicate_sha256(), "rows": rows, "counts": counts}
    Path(selection_path).write_text(json.dumps(selection, ensure_ascii=False, sort_keys=True))
    return {"dry_run": True, "selection": selection_path, "counts": counts}


def _scoped_filter(rows: list[dict]):
    """``has_id`` of the batch inside its own kb_id and doc_id scope (the lab runner's filter)."""
    from qdrant_client import models
    kb_ids = sorted({str(r["kb_id"]) for r in rows if r.get("kb_id") is not None})
    doc_ids = sorted({str(r["doc_id"]) for r in rows if r.get("doc_id") is not None})
    return models.Filter(must=[
        models.HasIdCondition(has_id=[r["id"] for r in rows]),
        models.FieldCondition(key="kb_id", match=models.MatchAny(any=kb_ids)),
        models.FieldCondition(key="doc_id", match=models.MatchAny(any=doc_ids)),
    ])


def apply(client, selection_path: str, backup_path: str, batch_size: int = 256, *, writes_paused: bool = False) -> dict:
    from qdrant_client import models
    if not writes_paused:
        raise RuntimeError("apply requires writes_paused=True after stopping the API and every task executor")
    selection = json.loads(Path(selection_path).read_text())
    if selection.get("predicate_sha256") != predicate_sha256():
        raise RuntimeError("the selection was written under another version of the evidence-text rule; re-run the dry run")
    if Path(backup_path).exists():
        raise RuntimeError(f"backup {backup_path} exists; refusing to overwrite it")
    by_collection = {}
    for row in selection["rows"]:
        by_collection.setdefault(row["collection"], []).append(row)
    text_collections(client, list(by_collection))
    deleted = {}
    with open(backup_path, "w", encoding="utf-8") as backup:
        for collection, rows in sorted(by_collection.items()):
            names = collection_vector_names(client, collection)
            for start in range(0, len(rows), batch_size):
                batch = rows[start:start + batch_size]
                ids = [r["id"] for r in batch]
                points = {p.id: p for p in client.retrieve(collection_name=collection, ids=ids, with_payload=True,
                                                           with_vectors=names)}
                for row in batch:
                    point = points.get(row["id"])
                    if point is None:
                        raise RuntimeError(f"{collection}: selected point {row['id']} is missing")
                    payload = dict(point.payload or {})
                    if (evidence_sha256(payload) != row["evidence_sha256"] or not without_evidence_text(payload)
                            or str(payload.get("kb_id")) != str(row["kb_id"]) or str(payload.get("doc_id")) != str(row["doc_id"])):
                        raise RuntimeError(f"{collection}: point {row['id']} changed since the selection")
                for row in batch:
                    vectors = text_vectors(points[row["id"]])
                    backup.write(json.dumps({"collection": collection, "id": row["id"],
                                             "vectors": {k: _vector_json(v) for k, v in vectors.items()}}) + "\n")
                backup.flush()
                client.delete_vectors(collection_name=collection, vectors=names,
                                      points=models.FilterSelector(filter=_scoped_filter(batch)), wait=True)
                left = [p.id for p in client.retrieve(collection_name=collection, ids=ids, with_payload=False,
                                                      with_vectors=names) if text_vectors(p)]
                if left:
                    raise RuntimeError(f"{collection}: points still carry text vectors after the delete: {left[:5]}")
                deleted[collection] = deleted.get(collection, 0) + len(ids)
    return {"applied": True, "backup": backup_path, "deleted": deleted}


def restore(client, backup_path: str, *, writes_paused: bool = False) -> dict:
    from qdrant_client import models
    if not writes_paused:
        raise RuntimeError("restore requires writes_paused=True: a newer write would be overwritten")
    restored = {}
    with open(backup_path, encoding="utf-8") as backup:
        for line in backup:
            entry = json.loads(line)
            if not entry["vectors"]:
                continue
            client.update_vectors(collection_name=entry["collection"], wait=True, points=[models.PointVectors(
                id=entry["id"], vector={k: _vector_model(v) for k, v in entry["vectors"].items()})])
            restored[entry["collection"]] = restored.get(entry["collection"], 0) + 1
    return {"restored": restored}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("collections", nargs="*", help="ordinary text collections for the dry run (default: all)")
    parser.add_argument("--selection", help="selection file: written by the dry run, read by --apply")
    parser.add_argument("--apply", action="store_true", help="delete the selected points' text vectors")
    parser.add_argument("--backup", help="JSON-lines file the deleted vectors are written to (required by --apply)")
    parser.add_argument("--restore", metavar="BACKUP", help="put the vectors of a backup file back")
    parser.add_argument("--writes-paused", action="store_true",
                        help="acknowledge that the API and every task executor are stopped (required by --apply/--restore)")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args(argv)
    if args.batch_size <= 0:
        parser.error("--batch-size must be positive")
    if args.restore and (args.apply or args.selection):
        parser.error("--restore is a separate operation")
    if args.apply and not (args.selection and args.backup):
        parser.error("--apply requires --selection and --backup")
    if (args.apply or args.restore) and not args.writes_paused:
        parser.error("--apply and --restore require --writes-paused (stop the API and every task executor first)")
    if args.apply and args.collections:
        parser.error("--apply takes its collections from the selection file")
    if not args.restore and not args.selection:
        parser.error("--selection is required")

    from common import settings
    settings.init_settings()
    client = settings.docStoreConn.client
    if args.restore:
        report = restore(client, args.restore, writes_paused=True)
    elif args.apply:
        report = apply(client, args.selection, args.backup, args.batch_size, writes_paused=True)
    else:
        report = dry_run(client, args.selection, args.collections, args.batch_size)
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
