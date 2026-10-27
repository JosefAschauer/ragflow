"""Apply wrapper for two vendored maintenance scripts (r34 design §6, advisor verdicts A and B). Same preflight as
dry.py. Admits exactly: ensure_qdrant_filter_indexes [--apply]; backfill_vision_page_sizes [--apply --log /out/…] or
[--rollback /out/…]; migrate_pb3_text_vectors --apply --selection /out/… --backup /out/… --writes-paused or
--restore /out/… --writes-paused (operator 2026-10-27: lab restart whenever needed). Everything else is refused."""
import importlib
import sys

name, argv = sys.argv[1], sys.argv[2:]
ALLOWED = {
    "ensure_qdrant_filter_indexes": {"--apply"},
    "backfill_vision_page_sizes": {"--apply", "--log", "--rollback"},
    "migrate_pb3_text_vectors": {"--apply", "--selection", "--backup", "--restore", "--writes-paused"},
}
PATH_FLAGS = ("--log", "--rollback", "--selection", "--backup", "--restore")
if name not in ALLOWED:
    sys.exit("refused: %r has no reviewed apply" % name)
flags = {a for a in argv if a.startswith("--")}
if not flags <= ALLOWED[name]:
    sys.exit("refused: flags %s" % sorted(flags - ALLOWED[name]))
for flag in PATH_FLAGS:
    if flag in argv and not argv[argv.index(flag) + 1].startswith("/out/"):
        sys.exit("refused: %s must be under /out" % flag)
if name == "backfill_vision_page_sizes" and "--apply" in argv and "--log" not in argv:
    sys.exit("refused: backfill --apply needs --log")
if any(not a.startswith("--") and (argv.index(a) == 0 or argv[argv.index(a) - 1] not in PATH_FLAGS)
       for a in argv):
    sys.exit("refused: positional arguments (the apply covers every collection)")

sys.path.insert(0, "/sidecar/vendor")
sys.path.insert(0, "/sidecar/vendor/scripts")
from common import settings  # noqa: E402

settings.init_settings()
qurl = getattr(settings.docStoreConn, "url", None)
qconf = getattr(settings, "QDRANT", {}) or {}
minio = settings.MINIO or {}
print("PREFLIGHT qdrant=%s qdrant_conf=%s:%s minio_host=%s bucket=%s" % (
    qurl, qconf.get("host"), qconf.get("http_port"), minio.get("host"), minio.get("bucket")), flush=True)
if qurl != "http://qdrant-go:6333" or minio.get("host") != "minio-go:9000" or minio.get("bucket") != "ragflow-go":
    sys.exit("refused: resolved endpoints are not the lab hosts")
if qconf.get("url") or qconf.get("host") != "qdrant-go":
    sys.exit("refused: QDRANT conf is not the lab host")
raise SystemExit(importlib.import_module(name).main(argv))
