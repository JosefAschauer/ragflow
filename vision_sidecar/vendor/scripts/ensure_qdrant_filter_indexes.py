"""Build the filter payload indexes on existing Qdrant collections (invariant 200, Go-lab register RC-10).

New collections get these indexes when they are created. Existing ones get them only from this script, in a
quiet window chosen by the operator (decision D-B2): building an index on a large on-disk collection reads every
point's payload, so it is not done inside a request.

Read-only by default: prints, per text and vision collection, the filter indexes it lacks::

    python scripts/ensure_qdrant_filter_indexes.py                    # every ragflow_ collection
    python scripts/ensure_qdrant_filter_indexes.py ragflow_<tenant>

``--apply`` builds the missing indexes one field at a time (``wait=True``) and prints how long each took.
Results do not change, only how Qdrant plans the filter; the build is safe to repeat. Check free memory first
(``free -g``): the build reads the payload of every point. Metadata collections are skipped.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def run(conn, *, apply: bool = False, collections: list[str] | None = None, build_timeout: int = 3600) -> int:
    names = collections or sorted(c.name for c in conn.client.get_collections().collections if c.name.startswith("ragflow_"))
    failures = 0
    for name in names:
        fields = [field for field, _schema in conn._filter_index_fields(name)]
        if not fields:
            continue
        existing = set((getattr(conn.client.get_collection(name), "payload_schema", None) or {}).keys())
        missing = [field for field in fields if field not in existing]
        if not missing:
            print(f"{name}: complete")
            continue
        if not apply:
            print(f"{name}: missing {', '.join(missing)}")
            continue
        started = time.monotonic()
        created, failed = conn.ensure_filter_indexes(name, build_timeout=build_timeout)
        failures += len(failed)
        print(f"{name}: created {', '.join(created) or '-'}; failed {', '.join(failed) or '-'} "
              f"({time.monotonic() - started:.1f} s)")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("collections", nargs="*", help="Collections (default: all text and vision collections)")
    parser.add_argument("--apply", action="store_true", help="Build the missing indexes")
    parser.add_argument("--build-timeout", type=int, default=3600, help="Seconds one index build may take (default 3600)")
    args = parser.parse_args(argv)
    if args.build_timeout <= 0:
        parser.error("--build-timeout must be positive")

    from common import settings

    settings.init_settings()
    conn = settings.docStoreConn
    if not hasattr(conn, "ensure_filter_indexes"):
        print("ERROR: the configured document store is not Qdrant", file=sys.stderr)
        return 2
    return run(conn, apply=args.apply, collections=args.collections or None, build_timeout=args.build_timeout)


if __name__ == "__main__":
    raise SystemExit(main())
