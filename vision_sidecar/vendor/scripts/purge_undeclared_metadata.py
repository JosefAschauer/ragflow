#!/usr/bin/env python3
"""Report (and optionally remove) document metadata keys the schema never declared.

Enforcement (`common.metadata_utils.enforce_metadata_schema`) stops undeclared
keys from being WRITTEN; it cannot un-write what a model already invented. One
dataset had accumulated 955 distinct keys under a schema declaring one, and
those stay until something removes them: `update_document_metadata` replaces
`meta_fields` wholesale, so every later write copies them forward.

Not every undeclared key is junk, which is why this reports by default and only
acts under --apply:

* `outline` is written by the PDF outline path, not by extraction.
* A `table` document's metadata keys are its COLUMN NAMES, produced by table
  aggregation — never model output. Those documents are skipped entirely.
* Keys can also be set by an operator through the API, by a connector import, or
  by the dataflow parser (email headers). This tool CANNOT tell those from
  invented ones, and --apply WILL remove them. That is the whole reason report
  mode is the default: read the list first.

The declared set is computed with the executors' own `build_metadata_config`, so
`built_in_metadata` counts as declared exactly as it does at parse time —
recomputing it here got that wrong for JSON-Schema-shaped configs and would have
deleted every built-in field.

Usage:
    python scripts/purge_undeclared_metadata.py --kb-id <id>
    python scripts/purge_undeclared_metadata.py --kb-id <id> --apply --keys k1,k2

`--apply` requires `--keys`: this tool cannot tell an invented key from an
operator-, connector- or backfill-written one, so the operator names what goes
after reading the report. Run against the live TCM dataset it reported only this
repo's OWN provenance fields — the historical mess was already gone.
"""

import argparse
import logging
import sys

from common import settings
from common.metadata_utils import turn2jsonschema
from rag.svr.task_executor_refactor.chunk_post_processor import build_metadata_config

settings.init_settings()

# force=True: init_settings() has already installed root handlers, so a plain
# basicConfig is a no-op and every report line would be swallowed at WARNING —
# a report tool that silently prints nothing is worse than one that fails.
logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)
logging.getLogger().setLevel(logging.INFO)

# Fields written by NON-extraction paths in this repo. Not a heuristic list — each
# entry has a writer:
#   outline    — the PDF outline path (rag/svr/task_executor.py, chunk_builder.py);
#                read back into the answer prompt.
#   text_*     — scripts/backfill_text_provenance.py (invariant #63).
# Keeping them here is what stopped a --apply run from deleting the provenance
# backfill on 55 documents: after the historical mess was cleared, OUR OWN fields
# were the only undeclared keys left in the store.
STRUCTURAL_KEYS = {
    "outline",
    "text_provenance",
    "text_image_coverage",
    "text_invisible_ratio",
    "text_font_variety",
    "text_pages_sampled",
}


def declared_keys(parser_config: dict) -> set[str]:
    """Exactly what the executors treat as declared — same function, no copy."""
    schema = turn2jsonschema(build_metadata_config(parser_config or {}))
    return set((schema or {}).get("properties") or {})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb-id", required=True)
    ap.add_argument("--apply", action="store_true", help="actually rewrite metadata (default: report only)")
    ap.add_argument(
        "--keys",
        default="",
        help="comma-separated keys to delete. REQUIRED with --apply: this tool cannot tell an "
        "invented key from an operator- or connector-set one, so the operator names them after "
        "reading the report.",
    )
    args = ap.parse_args()
    requested = {k.strip() for k in args.keys.split(",") if k.strip()}
    if args.apply and not requested:
        logging.error(
            "--apply needs --keys. Run without --apply first, read the report, then pass the keys "
            "you want removed. (Deleting everything undeclared would have wiped this repo's own "
            "text-provenance fields once the historical mess was already gone.)"
        )
        return 1

    from api.db.services.doc_metadata_service import DocMetadataService
    from api.db.services.document_service import DocumentService
    from api.db.services.knowledgebase_service import KnowledgebaseService

    ok, kb = KnowledgebaseService.get_by_id(args.kb_id)
    if not ok:
        logging.error("dataset %s not found", args.kb_id)
        return 1
    parser_config = kb.parser_config or {}
    declared = declared_keys(parser_config)
    if not declared:
        logging.error(
            "dataset %s declares no metadata schema — with nothing declared, every stored key "
            "would count as undeclared. Refusing to run.",
            kb.name,
        )
        return 1
    logging.info("dataset=%s declared=%s extraction_enabled=%s", kb.name, sorted(declared), parser_config.get("enable_metadata", False))

    docs, _total = DocumentService.get_by_kb_id(args.kb_id, 1, 0, "create_time", True, "", [], [], [])
    seen: dict[str, int] = {}
    affected_docs = changed = skipped_table = unlocked = write_failures = 0
    for doc in docs:
        doc_id = doc["id"]
        if str(doc.get("parser_id") or "").lower() == "table":
            skipped_table += 1
            continue
        # Locked across read AND write when acting: a parse task writing the same
        # document between this read and the rewrite would have its metadata
        # dropped (the write replaces the whole object).
        #
        # The lock FAILS OPEN for parsers — a stalled parse is worse than a lost
        # merge — but this tool DELETES, so here it fails CLOSED: without the
        # lock, a concurrent writer's key added after our read would be dropped
        # by the whole-object rewrite, and the operator never named it.
        with DocMetadataService.document_metadata_lock(doc_id) as locked:
            if args.apply and not locked:
                logging.error("%s: skipped — could not hold the metadata lock, refusing to rewrite", doc_id)
                unlocked += 1
                continue
            stored = DocMetadataService.get_document_metadata(doc_id)
            if not isinstance(stored, dict) or not stored:
                continue
            undeclared = [k for k in stored if k not in declared and k not in STRUCTURAL_KEYS]
            if requested:
                undeclared = [k for k in undeclared if k in requested]
            if not undeclared:
                continue
            affected_docs += 1
            for k in undeclared:
                seen[k] = seen.get(k, 0) + 1
            # Every key, never a sample: this list is the record an operator reads
            # before allowing --apply to delete anything.
            logging.info("%s (%s): %d undeclared key(s): %s", doc_id, doc.get("name", "")[:60], len(undeclared), sorted(undeclared))
            if args.apply:
                # Re-check ownership immediately before deleting: the lease is
                # fixed and unrenewed, so holding it at the read does not prove
                # we hold it now.
                if not locked.still_held():
                    logging.error("%s: skipped — metadata lock lease lapsed before the rewrite", doc_id)
                    unlocked += 1
                    continue
                kept = {k: v for k, v in stored.items() if k not in undeclared}
                # The write can fail AFTER its delete-and-insert fallback has
                # already deleted. Counting a False as success would report a
                # partially destructive operation as a clean rewrite.
                if not DocMetadataService.update_document_metadata(doc_id, kept):
                    logging.error("%s: metadata write FAILED — the row may now be missing; re-run before trusting this dataset", doc_id)
                    write_failures += 1
                    continue
                changed += 1

    logging.info(
        "%s %d distinct undeclared key(s) across %d document(s); rewritten: %d; table documents skipped: %d; skipped for lock: %d; WRITE FAILURES: %d",
        "REMOVED" if args.apply else "WOULD REMOVE",
        len(seen),
        affected_docs,
        changed,
        skipped_table,
        unlocked,
        write_failures,
    )
    if write_failures:
        logging.error("%d metadata write(s) failed; this run is NOT complete", write_failures)
        return 1
    if not args.apply and seen:
        logging.info("re-run with --apply to remove them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
