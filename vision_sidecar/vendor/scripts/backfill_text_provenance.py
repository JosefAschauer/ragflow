#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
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
"""Record how each document's text was obtained, as document metadata.

Reads the stored files and classifies them with
:mod:`deepdoc.parser.text_provenance`, then writes the verdict AND its
measurements into ``meta_fields`` so every downstream question — which chunks
to trust, how to weight text against vision evidence, how to slice an eval —
can be answered per provenance without re-reading a corpus or reparsing it.

The measurements travel with the verdict on purpose: a corpus can be re-sliced
on a different rule later without being read again.

Usage:
    python scripts/backfill_text_provenance.py <kb_id> [--apply]

Without ``--apply`` it only reports what it would write.
"""

import argparse
import logging
import sys
import tempfile
from collections import Counter
from pathlib import Path

from common import settings

settings.init_settings()

from api.db.services.doc_metadata_service import DocMetadataService  # noqa: E402
from api.db.services.document_service import DocumentService  # noqa: E402
from api.db.services.file2document_service import File2DocumentService  # noqa: E402
from deepdoc.parser.text_provenance import classify_pdf  # noqa: E402

# Formats whose text is the document itself — there is no image layer for it to
# have been read from, so classification would be a category error.
NATIVE_TEXT_SUFFIXES = {".epub", ".txt", ".md", ".html", ".htm", ".docx", ".doc", ".csv", ".json"}


def classify_document(doc: dict) -> dict | None:
    name = doc.get("name") or ""
    suffix = Path(name).suffix.lower()
    if suffix in NATIVE_TEXT_SUFFIXES:
        # Asserted from the container format, never measured — say so, rather
        # than writing fabricated zeros into the same fields that elsewhere
        # hold real measurements.
        return {"provenance": "assumed_native", "image_coverage": None, "invisible_text_ratio": None, "font_variety": None, "pages_sampled": 0}
    if suffix != ".pdf":
        return None
    bucket, key = File2DocumentService.get_storage_address(doc_id=doc["id"])
    blob = settings.STORAGE_IMPL.get(bucket, key)
    with tempfile.NamedTemporaryFile(suffix=".pdf") as handle:
        handle.write(blob)
        handle.flush()
        return classify_pdf(Path(handle.name))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kb_id")
    parser.add_argument("--apply", action="store_true", help="write meta_fields (default: report only)")
    args = parser.parse_args()

    docs, page = [], 1
    while True:
        batch = DocumentService.get_by_kb_id(args.kb_id, page, 200, "create_time", True, "", [], [], [])[0]
        if not batch:
            break
        docs.extend(batch)
        page += 1
    ready = [doc for doc in docs if int(doc.get("progress", 0) or 0) >= 1]
    verdicts: Counter = Counter()
    written = 0

    for doc in ready:
        try:
            result = classify_document(doc)
        except Exception:
            logging.exception("text-provenance: classification failed for %s", doc.get("name"))
            verdicts["error"] += 1
            continue
        if result is None:
            verdicts["skipped"] += 1
            continue
        verdicts[result["provenance"]] += 1
        print(
            f"{result['provenance']:>14}  cov={str(result['image_coverage']):<5} "
            f"invis={str(result['invisible_text_ratio']):<5} fonts={str(result['font_variety']):<3} {doc.get('name', '')[:56]}"
        )
        if not args.apply:
            continue

        # The writer REPLACES meta_fields wholesale, and the bulk reader
        # returns {} for a docstore error as readily as for a document with no
        # metadata. Re-read this one document instead: a failure here raises
        # and skips the write, where trusting an empty bulk read would quietly
        # replace an operator's `domain` field — which symbol-domain routing
        # depends on — with nothing.
        # Locked across the read AND the write: every writer of this object
        # replaces it wholesale, so an unlocked backfill can erase a parse task's
        # metadata (and be erased by one).
        with DocMetadataService.document_metadata_lock(doc["id"]) as locked:
            # The lock fails OPEN for parsers — a stalled parse is worse than a
            # lost merge — but this is a whole-object read/replace, so proceeding
            # unlocked can erase a concurrent extraction write. A backfill can
            # always be re-run; a destroyed field cannot.
            if not locked:
                logging.error("text-provenance: skipping %s — could not hold the metadata lock", doc.get("name"))
                verdicts["error"] += 1
                continue
            try:
                existing = dict(DocMetadataService.get_document_metadata(doc["id"]) or {})
            except Exception:
                logging.exception("text-provenance: metadata read failed for %s; refusing to overwrite", doc.get("name"))
                verdicts["error"] += 1
                continue

            existing.update(
                {
                    "text_provenance": result["provenance"],
                    "text_image_coverage": result["image_coverage"],
                    "text_invisible_ratio": result["invisible_text_ratio"],
                    "text_font_variety": result["font_variety"],
                    "text_pages_sampled": result["pages_sampled"],
                }
            )
            if not locked.still_held():
                logging.error("text-provenance: skipping %s — metadata lock lease lapsed before the write", doc.get("name"))
                verdicts["error"] += 1
                continue
            ok = DocMetadataService.update_document_metadata(doc["id"], existing) or DocMetadataService.insert_document_metadata(doc["id"], existing)
        if ok:
            written += 1
        else:
            logging.error("text-provenance: metadata write failed for %s", doc.get("name"))
            verdicts["error"] += 1

    print(f"\n{dict(verdicts)}")
    print(f"meta_fields written: {written}/{len(ready)}" if args.apply else "dry run — pass --apply to write meta_fields")
    if verdicts["error"]:
        print(f"FAILED for {verdicts['error']} document(s) — see the log", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
