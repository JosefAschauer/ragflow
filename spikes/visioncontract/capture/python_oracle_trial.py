"""Opt-in, container-only evidence harness; never a product implementation."""
import argparse
import asyncio
import copy
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import runpy
import signal
import sys
import tempfile
import traceback
from types import SimpleNamespace
from typing import Any
from canonical_diagnostics import DiagnosticOverflow, bounded_snapshot, compare_rows, observe_calls

LIMIT = 1024 * 1024
MAX_ITEMS = 32
VENDOR = Path("/sidecar/vendor")


class Overflow(DiagnosticOverflow):
    """Cannot be swallowed by the fork's best-effort exception handlers."""


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def bounded_read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError(f"Not a bounded regular input: {path}")
    with path.open("rb") as stream:
        blob = stream.read(LIMIT + 1)
    if len(blob) > LIMIT:
        raise Overflow("input exceeds 1 MiB")
    return blob


def deny(*args, **kwargs):
    raise RuntimeError("Unapproved side-effect interface")


class Closed:
    def __getattr__(self, name):
        raise RuntimeError(f"Unapproved interface: {name}")


@contextmanager
def deepdoc_model_lookup(model_service, record):
    """Exact fixture: DeepDOC is a built-in parser label, not a tenant-model ID.

    Keep the real composite-name resolver and its LookupError fallback intact.
    Any other lookup remains forbidden, with no credentials or model rows.
    """
    original = model_service.__dict__.get("get_by_id")
    had_own_method = "get_by_id" in model_service.__dict__
    def get_by_id(model_id):
        if model_id != "DeepDOC":
            raise RuntimeError("Unapproved tenant-model lookup")
        record("model.lookup", model_id=model_id, found=False,
               fixture="builtin-deepdoc-not-stored-v1")
        return False, None
    model_service.get_by_id = staticmethod(get_by_id)
    try:
        yield
    finally:
        if had_own_method:
            model_service.get_by_id = original
        else:
            delattr(model_service, "get_by_id")


class Recorder(Closed):
    def __init__(self, pdf):
        self.pdf = pdf
        self.objects = {}
        self.events = []
        self.points = []
        self.phase = "A"

    def event(self, operation, **payload):
        if len(self.events) >= 256:
            raise Overflow("event limit exceeded")
        self.events.append(dict(trial=self.phase, operation=operation, **payload))

    def put(self, *, bucket, fnm, binary, tenant_id=None):
        key = (bucket, fnm)
        if len(binary) > LIMIT or (key not in self.objects and len(self.objects) >= MAX_ITEMS):
            raise Overflow("object limit exceeded")
        if sum(map(len, self.objects.values())) + len(binary) > 8 * LIMIT:
            raise Overflow("object memory limit exceeded")
        self.objects[key] = bytes(binary)
        self.event("object.put", bucket=bucket, key=fnm, tenant_id=tenant_id,
                   img_id=f"{bucket}-{fnm}", bytes=len(binary), sha256=digest(binary))
        return True

    def get(self, bucket, fnm, **kwargs):
        if (bucket, fnm) == ("trial-source", "seam-mixed.pdf"):
            return self.pdf
        if (bucket, fnm) not in self.objects:
            raise RuntimeError(f"No captured backing object for {bucket}/{fnm}")
        return self.objects[(bucket, fnm)]

    def obj_exist(self, *, bucket, filename, **kwargs):
        return (bucket, filename) in self.objects

    def create_vision_idx(self, *args, **kwargs):
        self.event("collection.create_vision_idx", args=args, kwargs=kwargs)
        return True

    def insert(self, points, *args):
        if len(self.points) + len(points) > MAX_ITEMS:
            raise Overflow("vision point limit exceeded")
        start = len(self.points)
        self.points.extend(copy.deepcopy(points))
        self.event("vision.insert", args=args, start=start, count=len(points),
                   point_ids=[p["id"] for p in points])
        return ""

    def progress(self, *args, **kwargs):
        self.event("progress", args=args, kwargs=kwargs)


def isolation():
    if not Path("/lab-python").is_dir() or Path(sys.prefix).resolve() != Path("/lab-python").resolve():
        raise RuntimeError("Use /lab-python/bin/python inside the reviewed container")
    mounts = {}
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields = line.split()
        mounts[fields[4]] = fields[5].split(",")
    if any("ro" not in mounts.get(path, []) for path in ("/sidecar", "/capture", "/lab-python", "/lab-assets")):
        raise RuntimeError("/sidecar, /capture, /lab-python and /lab-assets must be read-only mounts")
    # Preserve HOME's identity, but no caller secrets, endpoints, or proxy settings.
    inherited_home = os.environ.get("HOME")
    os.environ.clear()
    if inherited_home is not None:
        os.environ["HOME"] = inherited_home
    os.environ.update(PATH="/lab-python/bin:/usr/bin:/bin",
                      TMPDIR="/tmp", PYTHONDONTWRITEBYTECODE="1",
                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HOME="/tmp/hf",
                      NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data",
                      CUDA_VISIBLE_DEVICES="", DB_TYPE="mysql")
    sys.dont_write_bytecode = True
    def audit(event, args):
        if event in {"socket.connect", "socket.bind", "socket.getaddrinfo"}:
            raise RuntimeError("Network forbidden in evidence harness")
        if event == "open" and isinstance(args[0], (str, bytes)):
            path = os.fsdecode(args[0])
            resolved = Path(path).resolve()
            if resolved.is_relative_to("/oracle") or resolved.is_relative_to("/home/jo/rf/ragflow_p1"):
                raise RuntimeError("Production/snapshot reads forbidden")
            if resolved.is_relative_to("/lab-assets/conf") and resolved.name != "llm_factories.json":
                raise RuntimeError("Unapproved lab config read")
    sys.addaudithook(audit)


async def trials(report, pdf, rows, args):
    import numpy as np
    import peewee
    # The actual source is imported as a module, never extracted or rewritten.
    # Block SQL even if a parser calls an imported service outside executor globals.
    peewee.Database.execute_sql = deny
    peewee.Database.connect = deny
    sys.path.insert(0, "/sidecar")
    from lab_imports import activate, origins
    report["vendor_verification"] = activate(resource_base="/lab-assets")
    report["resolved_origins"] = origins()
    os.chdir(VENDOR)
    sys.argv = ["python_oracle_trial"]
    loaded = runpy.run_path(str(VENDOR / "test/unit_test/rag/svr/test_task_executor.py"),
                           run_name="oracle_import_stubs_only")
    te = loaded["task_executor"]
    if Path(te.__file__).resolve() != VENDOR / "rag/svr/task_executor.py":
        raise RuntimeError("Wrong task executor source")
    from rag.svr.task_executor_refactor.recording_context import recording_context_manager
    from api.db.services.tenant_model_service import TenantModelService
    recorder = Recorder(pdf)
    report["mutations"] = recorder.events
    report["vision_points"] = recorder.points
    te.settings.STORAGE_IMPL = recorder
    te.settings.docStoreConn = recorder
    te.settings.retriever = Closed()
    te.settings.DOC_MAXIMUM_SIZE = LIMIT
    te.REDIS_CONN = Closed()
    for name in ("DocumentService", "TaskService", "KnowledgebaseService",
                 "DocMetadataService", "PipelineOperationLogService"):
        setattr(te, name, Closed())
    te.File2DocumentService = SimpleNamespace(
        get_storage_address=lambda **_: ("trial-source", "seam-mixed.pdf"))
    def not_canceled(*values):
        recorder.event("cancellation.read", args=values, result=False)
        return False
    te.has_canceled = not_canceled
    def metadata_update(doc_id, value):
        recorder.event("sql.document_metadata.update", doc_id=doc_id, value=value)
        return True
    te.DocMetadataService = SimpleNamespace(
        document_metadata_lock=lambda *_: nullcontext(),
        get_document_metadata=lambda *_: {},
        update_document_metadata=metadata_update)
    te.set_progress = recorder.progress
    te.close_connection = deny
    te.LLMBundle = deny
    async def cleanup(*values):
        recorder.event("cleanup_partial_document_index", scope=values)
    te.cleanup_partial_document_index = cleanup

    class Toy:
        def encode_visual_pages(self, images):
            if len(images) > MAX_ITEMS:
                raise Overflow("embedding batch exceeds vision point bound")
            vectors = []
            for index, image in enumerate(images):
                pixels = image.tobytes()
                seed = hashlib.sha256(pixels).digest()
                recorder.event("embedding.input", index=index, mode=image.mode,
                               size=list(image.size), bytes=len(pixels),
                               sha256=seed.hex())
                vectors.append(np.array([[v / 255.0 for v in seed[:8]]], dtype=np.float32))
            return vectors, 0

        def pool_multivector_toolkit(self, vector, **kwargs):
            return np.mean(vector, axis=0)

        def pool_multivector(self, vector):
            return np.mean(vector, axis=0).tolist()

    async def runtime(_task):
        return Toy(), None
    te.resolve_vision_runtime = runtime
    config = {"layout_recognize": "DeepDOC", "chunk_token_num": args.chunk_tokens,
              "delimiter": "\n", "auto_keywords": 0, "auto_questions": 0,
              "enable_vision_rag": True, "vision_search_stages": 2,
              "vision_page_dpi": 144, "vision_adaptive_scope": False,
              "vision_use_toolkit": False}
    task = dict(id="bounded-oracle-trial", doc_id=rows[0]["doc_id"],
                tenant_id="trial-tenant", kb_id="trial-kb", name="seam-mixed.pdf",
                type=te.FileType.PDF.value, size=len(pdf), location="trial-source",
                parser_id="naive", parser_config=config, kb_parser_config={},
                from_page=0, to_page=8, language=args.language, pagerank=0, llm_id="")
    report["task"] = copy.deepcopy(task)
    report["effective_vision_config"] = te._effective_vision_parser_config(task)
    report["effective_chunk_config"] = te.merge_ocr_parser_config_from_kb(
        task, parser_config=te.merge_table_parser_config_from_kb(task))
    async def sidecar(chunks):
        await te.run_vision_sidecar(task, pdf, chunks, recorder.progress,
            task_tenant_id=task["tenant_id"], task_dataset_id=task["kb_id"],
            task_doc_id=task["doc_id"], inserted_text_chunks=True)
        return chunks
    a_chunks = copy.deepcopy(rows)
    report["trial_A"] = {"status": "running",
                         "chunks_pre_sidecar": copy.deepcopy(a_chunks),
                         "chunks": a_chunks}
    try:
        await sidecar(a_chunks)
        report["trial_A"]["status"] = "complete"
    except Exception as error:
        report["trial_A"].update(status="failed", error=f"{type(error).__name__}: {error}")
    recorder.phase = "B"
    if args.trial_b:
        report["trial_B"] = {"status": "running", "paired_parser_parity": False}
        try:
            diagnostics = report["trial_B"]["diagnostics"] = {"calls": [], "recording_hooks": {}}
            class CaptureContext(te.NullRecordingContext):
                def record(self, key, value):
                    if key in {"chunk_config", "parser_config_after_merge", "raw_chunks", "docs_after_prep"}:
                        diagnostics["recording_hooks"][key] = bounded_snapshot(value)
            naive = te.FACTORY["naive"]
            targets = [(naive.Pdf, "__call__", "rag.app.naive.Pdf.__call__"),
                       (naive.Pdf, "_line_tag", "deepdoc.parser.pdf_parser._line_tag"),
                       (naive.Pdf, "crop", "deepdoc.parser.pdf_parser.crop"),
                       (naive, "naive_merge", "rag.nlp.naive_merge"),
                       (naive, "normalize_source_blocks", "rag.nlp.normalize_source_blocks"),
                       (naive, "tokenize_chunks", "rag.nlp.tokenize_chunks"),
                       (te, "parse_chunk_id", "rag.utils.chunk_identity.parse_chunk_id")]
            with deepdoc_model_lookup(TenantModelService, recorder.event), recording_context_manager(CaptureContext()), observe_calls(targets, diagnostics["calls"]):
                chunks, binary = await te.build_chunks(copy.deepcopy(task), recorder.progress)
            if binary != pdf or not chunks:
                raise RuntimeError("build_chunks returned no chunks or a different PDF")
            if len(chunks) > MAX_ITEMS:
                raise Overflow("parser chunk limit exceeded")
            report["trial_B"]["chunks_pre_sidecar"] = copy.deepcopy(chunks)
            report["trial_B"]["chunks"] = chunks
            report["canonical_comparison"] = compare_rows(rows, chunks)
            await sidecar(chunks)
            report["trial_B"]["status"] = "complete"
        except Exception as error:
            report["trial_B"].update(
                status="partial", error=f"{type(error).__name__}: {error}",
                traceback=traceback.format_list(
                    traceback.extract_tb(error.__traceback__, limit=-8)))
    else:
        report["trial_B"] = {"status": "not_requested", "paired_parser_parity": False}
    report["objects"] = [{"bucket": b, "key": k, "img_id": f"{b}-{k}",
                           "bytes": len(v), "sha256": digest(v)}
                          for (b, k), v in recorder.objects.items()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-isolated-oracle-trial", action="store_true", required=True)
    parser.add_argument("--output-name", default="python-oracle-trial.json")
    parser.add_argument("--trial-b", action="store_true")
    parser.add_argument("--language", choices=("English", "Chinese"), default="English")
    parser.add_argument("--chunk-tokens", type=int, choices=(128, 256, 512), default=128)
    args = parser.parse_args()
    if (Path(args.output_name).name != args.output_name or not args.output_name.endswith(".json")
            or len(args.output_name) > 80):
        parser.error("output-name must be a simple .json filename")
    isolation()
    output = Path("/output") / args.output_name
    # Reserve before any import: exclusive creation refuses even existing symlinks.
    with output.open("x", encoding="utf-8") as stream:
        report: dict[str, Any] = dict(status="partial", model_stub=True, embedding_dimensions=8,
                      quality_claim=False, paired_parser_parity=False,
                      limitations=["Go proposed insertion rows, not persisted readback",
                                   "Go settings/stage availability is explicit; declared settings do not prove resolved defaults/resource equivalence",
                                   "No captured source image objects; referenced missing objects fail closed",
                                   "No ranking, grounding, citation, or production parity claim",
                                   "Import-only GraphRAG stubs reused from fork tests"])
        try:
            pdf = bounded_read(Path("/capture/seam-mixed.pdf"))
            raw = bounded_read(Path("/capture/mixed_pdf.json"))
            capture = json.loads(raw)
            if capture["source_name"] != "seam-mixed.pdf" or capture["source_kind"] != "pdf":
                raise ValueError("unexpected capture identity")
            rows = [row for batch in capture["insert_batches"] for row in batch]
            if not rows or len(rows) > MAX_ITEMS or len({r["doc_id"] for r in rows}) != 1:
                raise ValueError("invalid row count or mixed document identity")
            if any(not r.get("id") or r.get("img_id") for r in rows):
                raise ValueError("missing chunk ID or uncaptured backing image object")
            report.update(source_pdf_sha256=digest(pdf), capture_sha256=digest(raw))
            report["go_diagnostics"] = bounded_snapshot({
                "effective_settings": capture.get("effective_settings"),
                "parser_output": capture.get("parser_output"),
                "chunkconstruction_output": capture.get("chunkconstruction_output"),
                "capture_metadata": capture.get("capture_metadata"),
                "availability": {key: key in capture for key in (
                    "effective_settings", "parser_output", "chunkconstruction_output")},
            })
            # Import-time config is deliberately disposable, never fork conf/.
            with tempfile.TemporaryDirectory(prefix="oracle-trial-", dir="/tmp") as tmp:
                config = Path(tmp) / "service_conf.yaml"
                config.write_text("mysql:\n  name: oracle_trial\n  host: 127.0.0.1\n  port: 1\n  user: trial\n  password: trial\n", encoding="utf-8")
                os.environ["RAGFLOW_CONFIG"] = str(config)
                from io import BytesIO
                import pdfplumber
                with pdfplumber.open(BytesIO(pdf)) as document:
                    if not 1 <= len(document.pages) <= 8:
                        raise Overflow("PDF page limit exceeded")
                    if any(p.width > 2000 or p.height > 2000 for p in document.pages):
                        raise Overflow("PDF page dimensions exceed bound")
                def deadline(*_):
                    raise TimeoutError("150 second harness deadline exceeded")
                signal.signal(signal.SIGALRM, deadline)
                signal.alarm(150)
                asyncio.run(trials(report, pdf, rows, args))
                report["status"] = "evidence_only"
        except (Exception, DiagnosticOverflow) as error:
            report.update(status="failed", error=f"{type(error).__name__}: {error}")
        finally:
            signal.alarm(0)
            sources = {}
            for module in list(sys.modules.values()):
                source = getattr(module, "__file__", None)
                if source and source.startswith(str(VENDOR) + "/"):
                    path = Path(source)
                    if path.is_file() and path.suffix == ".py":
                        sources[str(path)] = digest(path.read_bytes())
            for name in ("rag/svr/task_executor.py", "test/unit_test/rag/svr/test_task_executor.py"):
                path = VENDOR / name
                if path.is_file():
                    sources[str(path)] = digest(path.read_bytes())
            report["fork_source_sha256"] = sources
            encoded = json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            if len(encoded.encode()) + 1 > LIMIT:
                raise Overflow("JSON summary exceeds 1 MiB; reserved output left empty")
            stream.write(encoded + "\n")
    return 0 if report["status"] == "evidence_only" and report.get("trial_A", {}).get("status") == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
