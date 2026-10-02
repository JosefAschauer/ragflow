#!/usr/bin/env python3
"""Safely backfill Qdrant's ordinary TextRAG ``text_lexical`` vector.

Default invocation is read-only status/dry-run::

    python scripts/migrate_qdrant_text_lexical.py ragflow_<tenant>

After draining all writers, run the fenced backfill, inspect/verify it, then
explicitly complete it (which removes the durable writer fence)::

    python scripts/migrate_qdrant_text_lexical.py ragflow_<tenant> --apply --writes-paused
    python scripts/migrate_qdrant_text_lexical.py ragflow_<tenant> --verify
    python scripts/migrate_qdrant_text_lexical.py ragflow_<tenant> --complete --apply --writes-paused

If an interrupted run recorded ``failed``, investigate it, keep writers
drained, then use ``--resume --apply --writes-paused``.  This tool rejects
Vision and metadata collections before it connects to Qdrant.

If ordinary collection deletion was interrupted after durable intent was
recorded, finish only that pre-existing operation with::

    python scripts/migrate_qdrant_text_lexical.py ragflow_<tenant> --resume-delete --apply --writes-paused
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from qdrant_client import QdrantClient  # noqa: E402

from common import settings  # noqa: E402
from rag.utils.text_lexical_migration import (  # noqa: E402
    TextLexicalMigrationError,
    TextLexicalMigrator,
    is_ordinary_text_collection,
)


def _to_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _client() -> QdrantClient:
    # Match the repository's maintenance-script convention: configuration is
    # populated by init_settings(), not assumed to exist at import time.
    settings.init_settings()
    conf = getattr(settings, "QDRANT", {}) or {}
    scheme = "https" if _to_bool(conf.get("https", False)) else "http"
    url = conf.get("url") or f"{scheme}://{conf.get('host', 'qdrant')}:{int(conf.get('http_port', 6333))}"
    return QdrantClient(url=url, api_key=conf.get("api_key") or None, prefer_grpc=_to_bool(conf.get("prefer_grpc", False)), timeout=int(conf.get("timeout", 10)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("collection", help="Ordinary Qdrant TextRAG collection to migrate")
    parser.add_argument("--batch-size", type=int, default=256, help="Positive points-per-batch value; no hidden record limit")
    parser.add_argument("--apply", action="store_true", help="Establish the durable fence and run/resume backfill")
    parser.add_argument("--resume", action="store_true", help="Resume an explicitly investigated failed migration (requires --apply)")
    parser.add_argument("--resume-delete", action="store_true", help="Finish exact pre-existing deleting/delete_collection state (requires --apply)")
    parser.add_argument("--verify", action="store_true", help="Read exact readiness counts only")
    parser.add_argument("--complete", action="store_true", help="Remove fence only after a fresh exact verification (requires --apply)")
    parser.add_argument("--writes-paused", action="store_true", help="Explicit acknowledgement that all old writers are drained")
    args = parser.parse_args(argv)

    if not is_ordinary_text_collection(args.collection):
        parser.error("only ordinary text collections are allowed; Vision and ragflow_doc_meta_ collections are protected")
    if args.batch_size <= 0:
        parser.error("--batch-size must be a positive integer")
    if args.resume and not args.apply:
        parser.error("--resume requires --apply")
    if args.resume_delete and not args.apply:
        parser.error("--resume-delete requires --apply")
    if args.complete and not args.apply:
        parser.error("--complete requires --apply")
    if args.resume_delete and (args.resume or args.verify or args.complete):
        parser.error("--resume-delete cannot be combined with --resume, --verify, or --complete")
    if (args.apply or args.complete) and not args.writes_paused:
        parser.error("--apply/--complete require --writes-paused after draining writers")

    migrator = TextLexicalMigrator(_client(), args.collection)
    try:
        if args.resume_delete:
            deleted = migrator.resume_collection_deletion(writes_paused=True)
            print(json.dumps({"deletion_resumed": True, "collection_existed": deleted, "state_cleared": True}, sort_keys=True))
        elif args.complete:
            result = migrator.complete(writes_paused=True)
            print(json.dumps({"completed": True, "counts": result.__dict__}, sort_keys=True))
        elif args.apply:
            result = migrator.apply(batch_size=args.batch_size, writes_paused=True, resume=args.resume)
            print(json.dumps({"validated": True, "counts": result.__dict__, "next": "run --complete --apply --writes-paused after reviewing"}, sort_keys=True))
        elif args.verify:
            result = migrator.verify()
            print(json.dumps({"verified": True, "counts": result.__dict__}, sort_keys=True))
        else:
            print(json.dumps({"dry_run": True, **migrator.status()}, sort_keys=True))
    except TextLexicalMigrationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
