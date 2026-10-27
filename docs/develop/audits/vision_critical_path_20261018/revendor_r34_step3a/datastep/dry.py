"""Dry-run wrapper for the vendored maintenance scripts (r34 design §6). Preflight: the resolved Qdrant and MinIO
endpoints must be the lab hosts. Refuses every write flag; any path argument must be under /out."""
import importlib
import sys

SCRIPTS = {"backfill_vision_page_sizes", "ensure_qdrant_filter_indexes", "reconcile_heading_prefix_sparse",
           "migrate_pb3_text_vectors"}
name, argv = sys.argv[1], sys.argv[2:]
if name not in SCRIPTS:
    sys.exit("refused: unknown script %r" % name)
for flag in ("--apply", "--rollback", "--restore", "--writes-paused", "--log", "--backup"):
    if flag in argv:
        sys.exit("refused: %s (dry runs only)" % flag)
if "--selection" in argv and not argv[argv.index("--selection") + 1].startswith("/out/"):
    sys.exit("refused: --selection must be under /out")

sys.path.insert(0, "/sidecar/vendor")
sys.path.insert(0, "/sidecar/vendor/scripts")
from common import settings  # noqa: E402

settings.init_settings()
qurl = getattr(settings.docStoreConn, "url", None)
qconf = getattr(settings, "QDRANT", {}) or {}
minio = settings.MINIO or {}
print("PREFLIGHT qdrant=%s qdrant_conf=%s minio_host=%s bucket=%s" % (
    qurl, qconf.get("url") or "%s:%s" % (qconf.get("host"), qconf.get("http_port")), minio.get("host"),
    minio.get("bucket")), flush=True)
if qurl != "http://qdrant-go:6333" or minio.get("host") != "minio-go:9000" or minio.get("bucket") != "ragflow-go":
    sys.exit("refused: resolved endpoints are not the lab hosts")
if (qconf.get("url") or "") not in ("", "http://qdrant-go:6333") or (not qconf.get("url") and qconf.get("host") != "qdrant-go"):
    sys.exit("refused: QDRANT conf is not the lab host")
raise SystemExit(importlib.import_module(name).main(argv))
