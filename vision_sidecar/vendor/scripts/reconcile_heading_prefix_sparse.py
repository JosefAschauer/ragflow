"""Reconcile the text ``sparse`` vector of heading-prefixed points (invariant 172).

Read-only by default: prints how many points carry ``heading_prefix_kwd`` and how many of them
differ from the canonical sparse encoding::

    python scripts/reconcile_heading_prefix_sparse.py ragflow_<tenant>

Writes ONLY the ``sparse`` named vector (payload, dense and other vectors are untouched) and skips
points that already equal the canonical vector, so it is resumable and safe to repeat. There is no
per-point fence: stop EVERY writer first (the API server and all task executors), then::

    python scripts/reconcile_heading_prefix_sparse.py ragflow_<tenant> --apply --writes-paused
    python scripts/reconcile_heading_prefix_sparse.py ragflow_<tenant> --verify     # must report 0 mismatches

``--apply`` refuses while any task-executor heartbeat is fresh (within WORKER_HEARTBEAT_TIMEOUT) or
while ``/api/v1/system/ping`` answers. Restart the services after ``--verify`` reports 0.
Vision and metadata collections are refused.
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
from rag.utils.heading_prefix_sparse_reconcile import (  # noqa: E402
    HeadingPrefixSparseReconciler,
    writers_quiet_problems,
)
from rag.utils.sparse_vector import DEFAULT_SPARSE_VOCAB_SIZE  # noqa: E402
from rag.utils.text_lexical_migration import is_ordinary_text_collection  # noqa: E402


def _client():
    from scripts.migrate_qdrant_text_lexical import _client as client

    return client()


def _redis():
    from rag.utils.redis_conn import REDIS_CONN

    return REDIS_CONN.REDIS


def _default_api_url() -> str:
    return f"http://127.0.0.1:{settings.HOST_PORT or 9380}/api/v1/system/ping"


def main(argv: list[str] | None = None, *, client_factory=None, redis_factory=None, ping=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("collections", nargs="+", help="Ordinary text collections")
    parser.add_argument("--apply", action="store_true", help="Rewrite the sparse vector of mismatched points")
    parser.add_argument("--verify", action="store_true", help="Re-encode every scoped point and count mismatches (exit 1 if any)")
    parser.add_argument("--writes-paused", action="store_true", help="Acknowledge that the API server and every executor are stopped")
    parser.add_argument("--doc-ids", nargs="*", default=None, help="Restrict to these document ids")
    parser.add_argument("--api-url", default=None, help="API ping URL checked by the --apply preflight")
    parser.add_argument("--batch-size", type=int, default=256)
    args = parser.parse_args(argv)
    if args.batch_size <= 0:
        parser.error("--batch-size must be positive")
    if args.apply and args.verify:
        parser.error("--apply and --verify are separate operations")
    if args.apply and not args.writes_paused:
        parser.error("--apply requires --writes-paused (stop the API server and every executor first)")
    if any(not name.startswith("ragflow_") or not is_ordinary_text_collection(name) for name in args.collections):
        parser.error("only ordinary text collections are allowed; Vision and metadata collections are protected")

    if client_factory is None:
        client_factory = _client
    client = client_factory()
    configured = int((getattr(settings, "QDRANT", {}) or {}).get("sparse_vocab_size") or DEFAULT_SPARSE_VOCAB_SIZE)
    if configured != DEFAULT_SPARSE_VOCAB_SIZE:
        print(f"ERROR: the live config hashes into {configured} slots, not {DEFAULT_SPARSE_VOCAB_SIZE}; fix sparse_vocab_size first.", file=sys.stderr)
        return 2

    if args.apply:
        redis = (redis_factory or _redis)()
        problems = writers_quiet_problems(redis, args.api_url or _default_api_url(), **({"ping": ping} if ping else {}))
        if problems:
            print("ERROR: writers are not quiet; refusing --apply:\n  " + "\n  ".join(problems), file=sys.stderr)
            return 3

    for name in args.collections:
        info = client.get_collection(name)
        if "sparse" not in (info.config.params.sparse_vectors or {}):
            parser.error(f"{name}: no named model sparse vector configured")

    report = {}
    mismatches = 0
    for name in args.collections:
        reconciler = HeadingPrefixSparseReconciler(client, name, DEFAULT_SPARSE_VOCAB_SIZE, doc_ids=args.doc_ids)
        counts = reconciler.apply(args.batch_size, writes_paused=True) if args.apply else reconciler.count(args.batch_size)
        report[name] = counts.__dict__
        mismatches += counts.mismatched
    print(json.dumps({"applied": args.apply, "verified": args.verify, "collections": report}, sort_keys=True))
    if args.verify and mismatches:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
