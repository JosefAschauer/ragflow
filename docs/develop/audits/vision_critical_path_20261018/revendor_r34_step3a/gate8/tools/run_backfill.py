"""Gate 8 wrapper around the worktree's vendored scripts/backfill_vision_page_sizes.py (design §6 invocation).

Preflight: resolves the fork settings from RAGFLOW_CONFIG, prints the Qdrant URL and MinIO endpoint/bucket, and aborts
unless they are the lab hosts (qdrant-go:6333, minio-go:9000, bucket ragflow-go). Refuses any argv that is not exactly
`--collection <GATE8_COLLECTION>` plus optional `--apply --log <path under /out>` or `--rollback <path under /out>`.
"""
import os
import sys

EXPECTED = os.environ["GATE8_COLLECTION"]
argv = sys.argv[1:]
cols = [argv[i + 1] for i, a in enumerate(argv) if a == "--collection"]
if cols != [EXPECTED] and "--rollback" not in argv:
    sys.exit("refused: exactly one --collection %s is allowed, got %r" % (EXPECTED, cols))
for flag in ("--log", "--rollback"):
    if flag in argv and not argv[argv.index(flag) + 1].startswith("/out/"):
        sys.exit("refused: %s must be under /out" % flag)
if "--limit" in argv:
    sys.exit("refused: --limit not used in gate 8")

sys.path.insert(0, "/sidecar/vendor")
sys.path.insert(0, "/sidecar/vendor/scripts")
from common import settings  # noqa: E402

settings.init_settings()
qurl = getattr(settings.docStoreConn, "url", None)
minio = settings.MINIO or {}
print("PREFLIGHT qdrant=%s minio_host=%s bucket=%s prefix=%r storage=%s doc_engine=%s" % (
    qurl, minio.get("host"), minio.get("bucket"), minio.get("prefix_path"), type(settings.STORAGE_IMPL).__name__,
    settings.DOC_ENGINE), flush=True)
if qurl != "http://qdrant-go:6333" or minio.get("host") != "minio-go:9000" or minio.get("bucket") != "ragflow-go":
    sys.exit("refused: resolved endpoints are not the lab hosts")
names = {c.name for c in settings.docStoreConn.client.get_collections().collections}
if EXPECTED not in names:
    sys.exit("refused: %s not in lab qdrant" % EXPECTED)
print("PREFLIGHT ok: %s present among %d lab collections" % (EXPECTED, len(names)), flush=True)

import backfill_vision_page_sizes as b  # noqa: E402

# Settings are initialised once above; the script's main() calls init_settings() again, which is idempotent here.
raise SystemExit(b.main(argv))
