"""Gate V acceptance-3 oracle: the vendored fork's own TaskHandler, unadapted, for one range.

Plan v3.1 R3-2/R3-3. Runs in the lab Python runtime (outside the sidecar boundary)
against throwaway MySQL, Redis, Qdrant and MinIO. The fork's own `init_settings`
and `init_database_tables` build the stores' clients and schema; the rows the
TaskHandler path reads are seeded from a spec (docs/develop/audits/go_vision_points_20261007/slice5_notes.md);
the range's task is built by hand as queue_tasks builds one; and the fork's own
`TaskManager.run_refactored_task` (TE_RUN_MODE=0) runs it with the executor's own
limiters, set_progress and has_canceled. The only additions are pass-through
observers (storage puts with a phase label, a deep copy of build_chunks' return,
progress messages): they never change an argument or a result.

    python oracle_run.py /oracle-in/seed.json [/oracle-out]

Exit 0 only if the task completed (task progress 1.0) and the export was written.
Run it only while no lab vision range is in flight (operator rule: one range at a
time on the shared Jina runtime); oracle.sh checks the lab's ingestion tasks.
"""
import asyncio
import copy
import hashlib
import json
import logging
import os
import resource
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, "/sidecar/harness")
import oracle_common  # noqa: E402  (sets the environment before any heavy import)


# The fork's OpenAI client refuses an empty key; the lab sidecar sends this placeholder in stub mode
# (canonical_index.CHAT_KEY_PLACEHOLDER), the stub ignores it.
CHAT_STUB_KEY = "lab-chat-stub-no-key"


def ledger_id(ingestion_task_id, generation, ordinal, from_page, to_page):
    """Go's runner.ledgerID: the lab's fork task id for a range. Using it as the oracle's task id makes
    every task-id-bearing field comparable by construction when the replay uses the same run identity."""
    raw = f"{ingestion_task_id}\x00{generation}\x00{ordinal}\x00{from_page}\x00{to_page}".encode()
    return hashlib.sha256(raw).hexdigest()[:32]


class Observer:
    """Pass-through evidence: which objects were stored when, what the fork said."""

    def __init__(self, windows):
        self.phase = "canonical"
        self.object_puts = []
        self.object_gets = []
        self.progress = []
        self.current = -1
        self.task_dicts = {}
        self.ranges = [{"task_id": w["task_id"], "from_page": w["from_page"], "to_page": w["to_page"], "chunks": None} for w in windows]

    def begin_range(self, index):
        """Objects and chunks are attributed to the range being run (a document's ranges run one after the other)."""
        self.current = index
        self.phase = "canonical"

    @property
    def range(self):
        return self.ranges[self.current]

    def storage(self, inner):
        observer = self

        class Proxy:
            def __getattr__(self, name):
                return getattr(inner, name)

            def put(self, *args, **kwargs):
                names = ("bucket", "fnm", "binary")
                values = dict(zip(names, args))
                values.update({k: v for k, v in kwargs.items() if k in names})
                result = inner.put(*args, **kwargs)
                blob = bytes(values["binary"])
                observer.object_puts.append({"bucket": values["bucket"], "key": values["fnm"], "size": len(blob),
                                             "sha256": hashlib.sha256(blob).hexdigest(), "phase": observer.phase, "range": observer.current,
                                             "result": repr(result)[:80]})
                return result

            def get(self, *args, **kwargs):
                observer.object_gets.append({"bucket": args[0] if args else kwargs.get("bucket"),
                                             "key": args[1] if len(args) > 1 else kwargs.get("fnm") or kwargs.get("filename"),
                                             "phase": observer.phase})
                return inner.get(*args, **kwargs)

        return Proxy()

    def chunk_builder(self, chunk_service_class):
        observer = self
        original = chunk_service_class.build_chunks

        async def build_chunks(service, *args, **kwargs):
            chunks = await original(service, *args, **kwargs)
            # build_chunks' return is the canonical chunk set; embedding adds vectors to
            # these dicts in place afterwards, so keep a copy taken now.
            snapshot = copy.deepcopy(chunks)
            json.dumps(snapshot, allow_nan=False)
            observer.range["chunks"] = snapshot
            observer.phase = "vision"
            return chunks

        chunk_service_class.build_chunks = build_chunks

    def set_progress(self, original):
        observer = self

        def set_progress(task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
            observer.progress.append({"t": round(time.time(), 3), "prog": prog, "msg": msg})
            return original(task_id, from_page, to_page, prog, msg)

        return set_progress


def seed(spec, models, models_ns):
    """Seed the rows the TaskHandler path reads; returns the recorded rows (secrets replaced)."""
    from api.db.db_models import (DB, Document, File, File2Document, Knowledgebase, Tenant, TenantModel,
                                  TenantModelInstance, TenantModelProvider, User, UserTenant)

    key_file = Path("/run/secrets/model-api-key")
    lab_key = key_file.read_text().strip() if key_file.exists() else ""
    tenant_id, user_id, kb_id, doc_id = spec["tenant_id"], spec["user_id"], spec["kb_id"], spec["doc_id"]
    rows = {}

    def create(model, **fields):
        model.create(**fields)
        with DB.connection_context():
            primary = model._meta.primary_key
            rows.setdefault(model._meta.table_name, []).append(
                model.select().where(primary == fields[primary.name]).dicts().get())

    provider, instance = models["provider"], models["instance"]
    create(User, id=user_id, nickname="oracle", password=None, email=f"{user_id}@oracle.invalid", status="1", is_superuser=False)
    create(Tenant, id=tenant_id, name="oracle", parser_ids="naive:General", credit=512, status="1", **spec["tenant"])
    create(UserTenant, id=spec["user_tenant_id"], user_id=user_id, tenant_id=tenant_id, role="owner", invited_by=user_id, status="1")
    # Provider, instance and model rows are production's (read-only copy) with the tenant remapped to the lab's
    # tenant, the instance base_url rewritten to the lab's egress alias and the key replaced by the lab key file.
    create(TenantModelProvider, id=provider["id"], provider_name=provider["provider_name"], tenant_id=tenant_id)
    extra = json.loads(instance["extra"])
    extra["base_url"] = spec["model_base_url"]
    create(TenantModelInstance, id=instance["id"], instance_name=spec.get("instance_name", instance["instance_name"]),
           provider_id=provider["id"], api_key=lab_key, status=instance["status"], extra=json.dumps(extra))
    for model in models["models"]:
        create(TenantModel, id=model["id"], model_name=model["model_name"], provider_id=provider["id"],
               instance_id=instance["id"], model_type=model["model_type"], status=model["status"], extra=model["extra"])
    chat = models.get("chat")
    if chat:
        # Gate T: the tenant's chat model is the local chat stub (rows as the lab's, from lab_chat_setup.py);
        # its base_url is the stub's URL. The tenant's llm_id (spec["tenant"]) names it.
        create(TenantModelProvider, id=chat["provider"]["id"], provider_name=chat["provider"]["provider_name"], tenant_id=tenant_id)
        chat_extra = json.loads(chat["instance"]["extra"])
        chat_extra["base_url"] = spec["chat_base_url"]
        create(TenantModelInstance, id=chat["instance"]["id"], instance_name=chat["instance"]["instance_name"],
               provider_id=chat["provider"]["id"], api_key=CHAT_STUB_KEY, status=chat["instance"]["status"], extra=json.dumps(chat_extra))
        create(TenantModel, id=chat["model"]["id"], model_name=chat["model"]["model_name"], provider_id=chat["provider"]["id"],
               instance_id=chat["instance"]["id"], model_type=chat["model"]["model_type"], status=chat["model"]["status"],
               extra=chat["model"]["extra"])
    chat2 = models.get("chat2")
    if chat2:
        # P-PARSERS T2 O2: a second chat model under the same provider and instance, with another llm_name, named by
        # the document's parser_config.llm_id (the extras' effective id); the tenant's llm_id still names the first.
        if not chat:
            raise SystemExit("models.json: a chat2 block needs the chat block")
        create(TenantModel, id=chat2["model"]["id"], model_name=chat2["model"]["model_name"], provider_id=chat["provider"]["id"],
               instance_id=chat["instance"]["id"], model_type=chat2["model"]["model_type"], status=chat2["model"]["status"],
               extra=chat2["model"]["extra"])
    create(Knowledgebase, id=kb_id, tenant_id=tenant_id, name=spec["kb_name"], language=spec["language"],
           embd_id=spec["kb_embd_id"], tenant_embd_id=models_ns["embedding_model_id"], permission="me", created_by=user_id,
           doc_num=1, parser_id=spec["parser_id"], parser_config=spec["kb_parser_config"], pagerank=0, status="1")
    pdf = Path(spec["pdf"]).read_bytes()
    create(Document, id=doc_id, kb_id=kb_id, parser_id=spec["parser_id"], parser_config=spec["doc_parser_config"],
           source_type="local", type="pdf", created_by=user_id, name=spec["doc_name"], location=spec["location"],
           size=len(pdf), suffix="pdf", run="0", status="1", progress=0, content_hash="")
    # A dataset upload: File in the KB's folder (source_type "knowledgebase"), linked by File2Document;
    # File2DocumentService.get_storage_address then answers (doc.kb_id, doc.location).
    create(File, id=spec["file_id"], parent_id=spec["kb_folder_id"], tenant_id=tenant_id, created_by=user_id,
           name=spec["doc_name"], location=spec["location"], size=len(pdf), type="pdf", source_type="knowledgebase")
    create(File2Document, id=spec["f2d_id"], file_id=spec["file_id"], document_id=doc_id)
    for table in rows.values():
        for row in table:
            for secret_field in ("api_key", "password"):
                if secret_field in row and row[secret_field]:
                    row[secret_field] = "REDACTED"
    rows["tenant_model_instance"][0]["api_key"] = "REDACTED(lab key file)" if lab_key else "(empty: no /run/secrets/model-api-key)"
    if chat:
        rows["tenant_model_instance"][1]["api_key"] = "REDACTED(stub placeholder %s)" % CHAT_STUB_KEY
    return rows, lab_key


def build_task_row(spec, window, count):
    """The task row of one range as queue_tasks builds it (task_service.queue_tasks): ids, page window, digest,
    begin_at, progress 0; chunking-config digest over the sorted config fields exactly as queue_tasks hashes it.
    The first call also begins the document and seeds the pending-task counter with the number of ranges."""
    import xxhash
    from datetime import datetime

    from api.db.db_utils import bulk_insert_into_db
    from api.db.db_models import Task
    from api.db.services.document_service import DocumentService
    from api.db.services.task_service import seed_doc_chunking_counter

    task = {"id": window["task_id"], "doc_id": spec["doc_id"], "progress": 0.0, "from_page": window["from_page"],
            "to_page": window["to_page"], "begin_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    chunking_config = DocumentService.get_chunking_config(spec["doc_id"])
    hasher = xxhash.xxh64()
    for field in sorted(chunking_config.keys()):
        if field == "parser_config":
            for key in ["raptor", "graphrag"]:
                if key in chunking_config[field]:
                    del chunking_config[field][key]
        hasher.update(str(chunking_config[field]).encode("utf-8"))
    for field in ["doc_id", "from_page", "to_page"]:
        hasher.update(str(task.get(field, "")).encode("utf-8"))
    task["digest"] = hasher.hexdigest()
    task["priority"] = 0
    bulk_insert_into_db(Task, [dict(task)], True)
    if window["ordinal"] == 0:
        DocumentService.begin2parse(spec["doc_id"])
        assert seed_doc_chunking_counter(spec["doc_id"], count), "Can't access Redis."
    return task


class ChatStubRun:
    """Gate T: bracket the recording with one run of the local chat stub (harness/chat_stub.py control API).
    spec: {"url": "http://chat-stub:18090", "run": label, "spec": {mode, fail, fixtures}} or None."""

    def __init__(self, config):
        self.config = config

    def _call(self, method, path, body=None):
        import urllib.request
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.config["url"] + path, data=data, method=method)
        return json.loads(urllib.request.urlopen(request, timeout=60).read())

    def begin(self):
        if self.config:
            print("CHAT STUB begin", json.dumps(self._call("PUT", "/_run/" + self.config["run"], self.config.get("spec", {}))), flush=True)

    def end(self):
        return self._call("DELETE", "/_run/" + self.config["run"]) if self.config else None


def chat_client_defaults():
    """What the fork's OpenAI-compatible chat client resolves with the environment of this run: the three
    bounds LLM_TIMEOUT_SECONDS / LLM_MAX_RETRIES / LLM_BASE_DELAY (Gate T, equal on the lab and the oracle)."""
    from rag.llm.chat_model import OpenAI_APIChat

    client = OpenAI_APIChat("k", "m", "http://127.0.0.1:1/v1")
    return {"env": {k: os.environ.get(k) for k in ("LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES", "LLM_BASE_DELAY")},
            "timeout_seconds": client.client.timeout, "max_retries": client.max_retries, "base_delay": client.base_delay}


async def run_task(executor, observer, spec, task_id):
    """The fork's handle_task body for TE_RUN_MODE=0, minus the queue: collect()'s task assembly and
    TaskManager.run_refactored_task, with the failure handling handle_task applies."""
    from common.llm_request_context import normalize_llm_user_id, reset_llm_request_context, set_llm_request_context
    from rag.svr.task_executor_refactor.task_manager import TaskManager

    from api.db.services.task_service import TaskService

    task = TaskService.get_task(task_id)
    if not task:
        raise RuntimeError("get_task returned nothing: the task row was not receivable")
    task["task_type"] = ""  # collect(): task_type = msg.get("task_type", "") and queue_tasks messages carry none
    observer.task_dicts[task_id] = {k: v for k, v in task.items()}
    ctx_token = set_llm_request_context(user_id=normalize_llm_user_id(task.get("user_id")))
    failure = None
    try:
        await TaskManager.run_refactored_task(task, executor.chat_limiter, executor.minio_limiter, executor.chunk_limiter,
                                              executor.embed_limiter, executor.kg_limiter, observer.set_progress(executor.set_progress),
                                              executor.has_canceled)
    except Exception as error:
        failure = "".join(traceback.format_exception(error))
        try:
            executor.set_progress(task_id, prog=-1, msg=f"[Exception]: {error}")
        except Exception:
            logging.exception("set_progress after failure")
    finally:
        reset_llm_request_context(ctx_token)
    return failure


def main():
    spec = json.loads(Path(sys.argv[1]).read_text())
    out = Path(sys.argv[2] if len(sys.argv) > 2 else oracle_common.OUT_DIR)
    out.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(out / "oracle_run.log")])
    started = time.time()
    evidence = {"spec": spec, "conf": oracle_common.redacted_conf(), "env": dict(sorted(oracle_common.FORK_ENV.items()))}
    settings, verified = oracle_common.bootstrap()
    evidence["settings"] = {"DOC_ENGINE": settings.DOC_ENGINE, "DOC_ENGINE_QDRANT": settings.DOC_ENGINE_QDRANT,
                            "QDRANT": settings.QDRANT, "STORAGE_IMPL_TYPE": settings.STORAGE_IMPL_TYPE,
                            "MINIO": {k: v for k, v in settings.MINIO.items() if k not in ("user", "password")},
                            "DOC_BULK_SIZE": settings.DOC_BULK_SIZE, "EMBEDDING_BATCH_SIZE": settings.EMBEDDING_BATCH_SIZE,
                            "PARALLEL_DEVICES": settings.PARALLEL_DEVICES}
    # The lab's index mode runs with DOC_ENGINE_QDRANT true and production's text sparse triple (Gate SV-c): the
    # recording uses the same one constant.
    import canonical_bootstrap
    assert oracle_common.QDRANT_TEXT_SPARSE == canonical_bootstrap.QDRANT_TEXT_SPARSE
    assert settings.DOC_ENGINE_QDRANT and settings.QDRANT == oracle_common.QDRANT_CONF, settings.QDRANT
    import torch
    evidence["threads"] = {"torch": torch.get_num_threads(), **{k: os.environ[k] for k in
                           ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")}}
    evidence["vendor_manifest"] = {"verified": bool(verified)}

    from api.db.db_models import init_database_tables
    init_database_tables()
    # Single-bucket mode: the fork never creates the bucket ("we don't have permission to create buckets");
    # an operator provisions it. Same bucket name as the lab's service conf.
    storage = settings.STORAGE_IMPL
    if not storage.conn.bucket_exists(storage.bucket):
        storage.conn.make_bucket(storage.bucket)
    evidence["minio_bucket_provisioned"] = storage.bucket

    models = json.loads(Path(spec["models_json"]).read_text())
    models_ns = {"embedding_model_id": models["models"][0]["id"]}
    pdf = Path(spec["pdf"]).read_bytes()
    # One window per range (a fork task each, queue_tasks): "ranges" for a multi-range document, else the single
    # from_page/to_page. The task id is the lab's ledger id of (run identity, ordinal, window).
    raw_windows = spec.get("ranges") or [{"from_page": spec["from_page"], "to_page": spec["to_page"]}]
    windows = []
    for ordinal, window in enumerate(raw_windows):
        ordinal = ordinal if spec.get("ranges") else spec.get("ordinal", 0)
        windows.append({"ordinal": ordinal, "from_page": window["from_page"], "to_page": window["to_page"],
                        "task_id": ledger_id(spec["ingestion_task_id"], spec["generation"], ordinal, window["from_page"], window["to_page"])})
    spec["task_id"] = windows[0]["task_id"]
    # Gate T: flush the fork's Redis (its LLM answer cache lives there) before the recording; the stack is
    # throwaway, so this records the starting state rather than changing it.
    from rag.utils.redis_conn import REDIS_CONN
    evidence["redis_flush"] = {"keys_before": REDIS_CONN.REDIS.dbsize()}
    REDIS_CONN.REDIS.flushdb()
    evidence["redis_flush"]["keys_after"] = REDIS_CONN.REDIS.dbsize()
    evidence["chat_client_defaults"] = chat_client_defaults()
    rows, _ = seed(spec, models, models_ns)
    # The source where the fork reads it: (kb_id, location), as a dataset upload stores it.
    settings.STORAGE_IMPL.put(spec["kb_id"], spec["location"], pdf)
    task_rows = [build_task_row(spec, window, len(windows)) for window in windows]
    evidence["seeded_rows"] = rows
    evidence["task_rows"] = task_rows
    oracle_common.write_json(out / "seed_evidence.json", evidence)

    import rag.svr.task_executor as executor
    from rag.svr.task_executor_refactor.chunk_service import ChunkService

    observer = Observer(windows)
    settings.STORAGE_IMPL = observer.storage(settings.STORAGE_IMPL)
    observer.chunk_builder(ChunkService)
    stub = ChatStubRun(spec.get("chat_stub"))
    stub.begin()
    run_started = time.time()

    async def run_ranges():
        for index, window in enumerate(windows):
            observer.begin_range(index)
            failure = await run_task(executor, observer, spec, window["task_id"])
            if failure:
                return failure
        return None

    failure = asyncio.run(run_ranges())
    run_seconds = time.time() - run_started
    stub_summary = stub.end()

    from api.db.db_models import DB, Document, Knowledgebase, SystemSettings, Task
    with DB.connection_context():
        final = {"tasks": [Task.select().where(Task.id == w["task_id"]).dicts().get() for w in windows],
                 "document": {k: v for k, v in Document.select().where(Document.id == spec["doc_id"]).dicts().get().items()
                              if k != "thumbnail"},
                 "knowledgebase": Knowledgebase.select().where(Knowledgebase.id == spec["kb_id"]).dicts().get(),
                 "system_settings": list(SystemSettings.select().dicts())}
    final["task"] = final["tasks"][0]
    redis_keys = sorted(k.decode() if isinstance(k, bytes) else k for k in executor.REDIS_CONN.REDIS.scan_iter("*"))
    run_log = {"task_id": spec["task_id"], "ranges": observer.ranges, "object_puts": observer.object_puts,
               "object_gets": observer.object_gets, "progress": observer.progress, "failure": failure,
               "run_seconds": round(run_seconds, 1), "total_seconds": round(time.time() - started, 1),
               "task_dict": observer.task_dicts[spec["task_id"]], "task_dicts": observer.task_dicts, "final": final,
               "redis_keys": redis_keys, "chat_stub": stub_summary,
               "peak_rss_mib": {"self": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
                                "children": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}}
    oracle_common.write_json(out / "run_log.json", run_log)
    ok = failure is None and all(t["progress"] == 1.0 for t in final["tasks"]) and all(r["chunks"] is not None for r in observer.ranges)
    print("TASK", "OK" if ok else "FAILED", "progress", [t["progress"] for t in final["tasks"]], "seconds", run_log["run_seconds"], flush=True)
    if stub_summary:
        print("CHAT STUB", json.dumps(stub_summary, sort_keys=True), flush=True)
    if not ok:
        print((failure or "no failure text; see progress messages in run_log.json")[-3000:], file=sys.stderr)
        raise SystemExit(1)

    import oracle_export
    manifest = oracle_export.export(settings, spec, run_log, out)
    print(json.dumps(manifest["counts"], indent=1), flush=True)
    if stub_summary and stub_summary.get("misses"):
        print("chat stub misses: %d (zero required)" % stub_summary["misses"], file=sys.stderr)
        raise SystemExit(4)


if __name__ == "__main__":
    main()
