"""Gate V oracle harness: shared bootstrap (environment, service conf, fork settings).

Harness code, not sidecar code: it runs the vendored fork unmodified in the lab
Python runtime, against throwaway stores, with none of the sidecar's adapters
(no audit hook, no ORM guard, no gateway). It lives under vision_sidecar/ so
that the vendor tree stays untouched (plan v3.1, R3-2/R3-3/R3-11).

Layout inside the oracle runner container (docker/compose.gate-v-oracle.yml):
  /sidecar (read-only)         this directory's parent: lab_imports.py, vendor/
  /oracle-in (read-only)       seed.json, source.pdf, models.json
  /oracle-out (writable)       evidence and exports
  /run/oracle-secrets          throwaway store credentials (never copied to evidence)
"""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

SECRETS = Path("/run/oracle-secrets")
IN_DIR = Path("/oracle-in")
OUT_DIR = Path("/oracle-out")
VENDOR = Path("/sidecar/vendor")

# The lab's own service conf (config_go/service_conf.go-lab.yaml) names the
# connection keys; index mode sets production's text sparse triple for the whole
# call (canonical_bootstrap.QDRANT_TEXT_SPARSE, Gate SV-c), so the recording runs
# with it too. Only the destination differs.
QDRANT_TEXT_SPARSE = {"sparse_model": "token", "sparse_vocab_size": 2 ** 32, "text_index_tokenizer": "multilingual"}
QDRANT_CONF = {"host": "oracle-qdrant", "http_port": 6333, "timeout": 60, **QDRANT_TEXT_SPARSE}
# The lab's minio section: single default bucket, no prefix.
MINIO_BUCKET = "ragflow-go"

# R3-9: the thread settings isolate() applies to the lab's sidecar, so the
# recording computes with the same numerics as the lab run.
FORK_ENV = dict(
    HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HOME="/lab-hf", HF_HUB_DISABLE_TELEMETRY="1",
    DOCLING_OUTPUT_DIR="/tmp/docling", TESSERACT_CMD="/usr/bin/tesseract", CUDA_VISIBLE_DEVICES="", DEVICE="cpu",
    NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data",
    LITELLM_LOCAL_MODEL_COST_MAP="True", DB_TYPE="mysql",
    OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2", MKL_NUM_THREADS="2", TOKENIZERS_PARALLELISM="false",
    PYTHONDONTWRITEBYTECODE="1", HOME="/tmp", TMPDIR="/tmp",
    # The fork's own switches. EMBEDDING_BATCH_SIZE and DOC_BULK_SIZE are what the lab's index
    # request carries (Go Runner: 16 and 4, production's values), not the fork's defaults (16, 32).
    DOC_ENGINE="qdrant", TE_RUN_MODE="0", STORAGE_IMPL="MINIO", EMBEDDING_BATCH_SIZE="16", DOC_BULK_SIZE="4")


def secret(name):
    return (SECRETS / name).read_text().strip()


def conf_text():
    """The throwaway service conf; every destination is a throwaway store."""
    return json.dumps({
        "ragflow": {"host": "0.0.0.0", "http_port": 9380},
        "mysql": {"name": "oracle_rag", "user": "root", "password": secret("oracle-mysql"), "host": "oracle-mysql",
                  "port": 3306, "max_connections": 50, "stale_timeout": 300, "max_allowed_packet": 67108864},
        "minio": {"user": secret("oracle-minio-user"), "password": secret("oracle-minio-password"),
                  "host": "oracle-minio:9000", "bucket": MINIO_BUCKET, "prefix_path": "", "secure": False, "verify": True},
        "redis": {"db": 1, "username": "", "password": secret("oracle-redis"), "host": "oracle-redis:6379"},
        "qdrant": dict(QDRANT_CONF),
    }, indent=1)  # JSON is YAML


def redacted_conf():
    conf = json.loads(conf_text())
    for section in ("mysql", "minio", "redis"):
        for key in ("password", "user"):
            if key in conf[section]:
                conf[section][key] = "<throwaway>"
    return conf


def wait_for_stores(timeout=180):
    """Plain probes (no fork code) until MySQL, Redis, Qdrant and MinIO answer."""
    import pymysql
    import valkey

    deadline = time.time() + timeout
    probes = {
        "mysql": lambda: pymysql.connect(host="oracle-mysql", user="root", password=secret("oracle-mysql"),
                                         database="oracle_rag", connect_timeout=3).close(),
        "redis": lambda: valkey.Valkey(host="oracle-redis", password=secret("oracle-redis"), socket_timeout=3).ping() or None,
        "qdrant": lambda: urllib.request.urlopen("http://oracle-qdrant:6333/collections", timeout=3).read(),
        "minio": lambda: urllib.request.urlopen("http://oracle-minio:9000/minio/health/live", timeout=3).read(),
    }
    pending = dict(probes)
    while pending and time.time() < deadline:
        for name in list(pending):
            try:
                pending[name]()
                del pending[name]
            except Exception:
                pass
        if pending:
            time.sleep(2)
    if pending:
        raise SystemExit("throwaway stores not ready: " + ", ".join(sorted(pending)))


def bootstrap():
    """Environment, service conf, vendored-fork import wiring and the fork's own init_settings.

    Returns the fork's `common.settings` module. Order matters: the fork reads
    its database section when common.settings is imported and connects when
    api.db.db_models is imported.
    """
    os.environ.update(FORK_ENV)
    for name in ("TE_RUN_MODE",):
        os.environ[name] = FORK_ENV[name]
    conf_dir = Path("/tmp/oracle-conf")
    conf_dir.mkdir(mode=0o700, exist_ok=True)
    conf = conf_dir / "service_conf.yaml"
    conf.write_text(conf_text(), encoding="utf-8")
    conf.chmod(0o600)
    os.environ["RAGFLOW_CONFIG"] = str(conf)
    wait_for_stores()
    sys.path.insert(0, "/sidecar")
    import lab_imports
    verified = lab_imports.activate(resource_base="/lab-assets")
    os.chdir(lab_imports.VENDOR)
    sys.argv = ["oracle"]
    from common import settings
    settings.init_settings()
    settings.check_and_install_torch()
    return settings, verified


def jsonable(value):
    """Best-effort JSON form of ORM values and bytes (for evidence only)."""
    import datetime
    import decimal

    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (bytes, bytearray)):
        return {"bytes": len(value)}
    raise TypeError(type(value).__name__)


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False, default=jsonable), encoding="utf-8")
