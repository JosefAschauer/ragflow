"""Re-encode stored Qdrant text ``sparse`` vectors into the current hash space (invariant 169).

Read-only by default: prints, per ordinary text collection, how many points are
still pending (not stamped with the target space)::

    python scripts/migrate_text_sparse_space.py                 # every text collection
    python scripts/migrate_text_sparse_space.py ragflow_<tenant>

Drain and stop the API and all executors, take a cold backup, and configure
``sparse_vocab_size: 4294967296`` for the maintenance process and future writers.
Apply only to explicitly named ordinary text collections with
``--apply --writes-paused --recreate-missing``, then run
``--verify --recreate-missing`` while writers remain stopped.
Restart writers with the new code/config only after verification succeeds.
Resumable and safe to repeat; no automatic writer fence is installed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from common import settings  # noqa: E402
from rag.utils.sparse_vector import DEFAULT_SPARSE_VOCAB_SIZE  # noqa: E402
from rag.utils.text_lexical_migration import is_ordinary_text_collection  # noqa: E402
from rag.utils.text_sparse_migration import TextSparseSpaceMigrator  # noqa: E402
from scripts.migrate_qdrant_text_lexical import _client  # noqa: E402


def successful_document_ids(collection_name: str) -> list[str]:
    """Only valid, fully parsed documents belonging to this tenant collection."""
    from api.db.db_models import Document, Knowledgebase
    from common.constants import TaskStatus
    from rag.nlp.search import index_name

    tenants = {kb.tenant_id for kb in Knowledgebase.select(Knowledgebase.tenant_id)}
    matching = [tenant for tenant in tenants if index_name(tenant) == collection_name]
    if len(matching) != 1:
        raise ValueError(f"{collection_name}: no unique tenant owner in SQL")
    return sorted(row.id for row in Document.select(Document.id).join(Knowledgebase, on=(Document.kb_id == Knowledgebase.id)).where(
        (Knowledgebase.tenant_id == matching[0]) & (Knowledgebase.status == "1") &
        (Document.status == "1") & (Document.run == TaskStatus.DONE.value) & (Document.progress >= 1)
    ))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("collections", nargs="*", help="Ordinary text collections (default: all)")
    parser.add_argument("--apply", action="store_true", help="Re-encode and stamp pending points")
    parser.add_argument("--verify", action="store_true", help="Read and compare stored sparse vectors with their payloads")
    parser.add_argument("--writes-paused", action="store_true", help="Acknowledge that the API and all writers are drained and stopped")
    parser.add_argument("--recreate-missing", action="store_true", help="Also create model sparse vectors for successful-document points lacking one")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args(argv)
    if args.batch_size <= 0:
        parser.error("--batch-size must be positive")
    if args.apply and args.verify:
        parser.error("--apply and --verify are separate operations")
    if args.apply and (not args.collections or not args.writes_paused):
        parser.error("--apply requires explicit collection names and --writes-paused")
    if any(not name.startswith("ragflow_") or not is_ordinary_text_collection(name) for name in args.collections):
        parser.error("only ordinary text collections are allowed; Vision and metadata collections are protected")

    client = _client()
    configured = int((getattr(settings, "QDRANT", {}) or {}).get("sparse_vocab_size") or DEFAULT_SPARSE_VOCAB_SIZE)
    if args.apply and configured != DEFAULT_SPARSE_VOCAB_SIZE:
        print(
            f"ERROR: the live config still hashes into {configured} slots; set sparse_vocab_size to "
            f"{DEFAULT_SPARSE_VOCAB_SIZE} with writers stopped before --apply, or stored and query vectors diverge.",
            file=sys.stderr,
        )
        return 2
    names = args.collections or sorted(c.name for c in client.get_collections().collections if c.name.startswith("ragflow_") and is_ordinary_text_collection(c.name))
    scopes = {name: successful_document_ids(name) for name in names}
    # Preflight the whole request before the first mutation, including existence
    # and the named-vector schema. Never partly migrate a mixed valid/invalid list.
    if args.apply or args.verify:
        for name in names:
            info = client.get_collection(name)
            if "sparse" not in (info.config.params.sparse_vectors or {}):
                parser.error(f"{name}: no named model sparse vector configured")
    report = {"target_vocab_size": DEFAULT_SPARSE_VOCAB_SIZE, "configured_vocab_size": configured, "collections": {}}
    for name in names:
        migrator = TextSparseSpaceMigrator(client, name, DEFAULT_SPARSE_VOCAB_SIZE, doc_ids=scopes[name], recreate_missing=args.recreate_missing)
        if args.apply:
            counts = migrator.apply(args.batch_size, writes_paused=True)
        elif args.verify:
            counts = migrator.verify(args.batch_size)
        else:
            counts = migrator.counts()
        report["collections"][name] = {"successful_documents": len(scopes[name]), **counts.__dict__}
    print(json.dumps({"applied": args.apply, "verified": args.verify, **report}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
