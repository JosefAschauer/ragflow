"""One isolated fork computation. Durable mutations belong to the Go caller."""
import asyncio
import base64
import binascii
import contextlib
import copy
import hashlib
import io
import json
import math
import os
import re
import sys
import threading
from collections import namedtuple

SCHEMA = "fork-canonical.v2"
PROFILE = "fork-python-v1"
# The sidecar's document limit, 512 MiB, set as the fork's DOC_MAXIMUM_SIZE
# (MAX_CONTENT_LENGTH, 128 MiB by default, common/settings.py:556): the stored
# TCM sources reach 270 MB; Go reads a source above 128 MiB under its
# large-source gate. Paired with Go's maxSource. The request carries the source
# base64 encoded plus the JSON envelope.
MAX_SOURCE = 512 * 1024 * 1024
MAX_INPUT = (MAX_SOURCE + 2) // 3 * 4 + 8 * 1024 * 1024
MAX_OUTPUT = 64 * 1024 * 1024
MAX_OBJECT_BYTES = 32 * 1024 * 1024
MAX_OBJECTS = 2048
MAX_CHUNKS = 10000
MAX_DEPTH = 64
LOCAL_LAYOUT_PARSERS = frozenset({"DeepDOC", "Docling"})
# A PDF task's pages lie inside the fork's MAXIMUM_PAGE_NUMBER; a document that is
# neither PDF nor table gets one task (0, MAXIMUM_TASK_PAGE_NUMBER) from new_task
# (common/constants.py:390-391, task_service.py:637-638, :690-691).
MAX_PDF_TASK_PAGE = 100000
# knowledgebase.vision_generation is a signed INT column (P-RC267); Go sends an int32.
MAX_VISION_GENERATION = 2147483647
NON_PDF_TASK_PAGES = (0, 100000000)


class BoundaryError(Exception):
    """A request/result is outside the approved boundary."""


class SideEffectDenied(BaseException):
    """Cannot be swallowed by fork best-effort handlers."""


class RecordedFailure(SideEffectDenied):
    """The parse's recorded failure, raised by compute. Its code was made by failure_code (or is parser_failure), so
    main reports it as it is: a recorded runtime_failure:<Name>:<module> keeps its diagnostic."""


def deny(*args, **kwargs):
    raise SideEffectDenied("side_effect_denied")


class Closed:
    def __getattr__(self, name):
        return deny


def sha256(blob):
    return hashlib.sha256(blob).hexdigest()


def fields(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise BoundaryError("envelope_fields")


def vision_generation(value, code="vision_generation"):
    """A dataset's vision generation as a request carries it (P-RC267 U4): a non-bool int in
    0..MAX_VISION_GENERATION, else BoundaryError(code). Never defaulted."""
    if type(value) is not int or not 0 <= value <= MAX_VISION_GENERATION:
        raise BoundaryError(code)
    return value


def generation_fields(value, expected):
    """fields() for a closed set that carries vision_generation: a missing key is refused by its name before the
    set check (D-U4-6), then the set, then the value. Returns the value."""
    if isinstance(value, dict) and "vision_generation" not in value:
        raise BoundaryError("vision_generation")
    fields(value, expected)
    return vision_generation(value["vision_generation"])


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value):
        raise BoundaryError("identifier")


def finite_tree(value, depth=0):
    if depth > MAX_DEPTH:
        raise BoundaryError("json_depth")
    if isinstance(value, float) and not math.isfinite(value):
        raise BoundaryError("json_number")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise BoundaryError("json_key")
            finite_tree(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            finite_tree(item, depth + 1)


def is_epub(parser_id, doc_type, name):
    """The admitted EPUB: naive/general, upload type doc, an .epub name in any case
    (naive.chunk's branch, naive.py:1432). Plan, parse and index mode decide on it."""
    return (parser_id in {"naive", "general"} and doc_type == "doc"
            and isinstance(name, str) and name.lower().endswith(".epub"))


def describes_figures(parser_id, doc_type, name, parser_config, img2txt_id):
    """Whether the fork asks for the tenant's VISION default on this document: a DeepDOC parse describes its figures
    (by_deepdoc's figure call, vendored rag/app/naive.py:269-280, into vision_figure_parser_pdf_wrapper,
    deepdoc/parser/figure_parser.py:123-166) once get_tenant_default_model_by_type finds a default name. The name
    test is the fork's own `if not model_name` (tenant_model_service.py:458): no stripping, so a name of spaces only
    goes on to the fork's lookup. The EPUB branch never calls VisionFigureParser. Meaningful only for an admitted
    document; plan, admit and parse mode decide on it."""
    if is_epub(parser_id, doc_type, name):
        return False
    layout = (parser_config or {}).get("layout_recognize", "DeepDOC")
    return layout == "DeepDOC" and bool(img2txt_id)


def check_task_pages(task, epub):
    """A PDF task's (from_page, to_page] inside MAX_PDF_TASK_PAGE; an EPUB task is
    exactly the fork's NON_PDF_TASK_PAGES."""
    for key in ("from_page", "to_page"):
        if type(task.get(key)) is not int:
            raise BoundaryError("task_pages")
    if epub:
        if (task["from_page"], task["to_page"]) != NON_PDF_TASK_PAGES:
            raise BoundaryError("task_pages")
        return
    for key in ("from_page", "to_page"):
        if task[key] < 0 or task[key] > MAX_PDF_TASK_PAGE:
            raise BoundaryError("task_pages")
    if task["to_page"] <= task["from_page"]:
        raise BoundaryError("task_pages")


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise BoundaryError("duplicate_json_key")
        result[key] = value
    return result


def _constant(value):
    raise BoundaryError("json_number")


def read_request(stream):
    blob = stream.read(MAX_INPUT + 1)
    if len(blob) > MAX_INPUT:
        raise BoundaryError("input_limit")
    try:
        request = json.loads(blob.decode("utf-8"), object_pairs_hook=_pairs,
                             parse_constant=_constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise BoundaryError("invalid_json") from error
    finite_tree(request)
    fields(request, ("schema", "request_id", "scope", "profile", "source", "task", "image_model_config",
                     "image_model_unresolvable", "chat_model_config"))
    if request["schema"] != SCHEMA or request["profile"] != PROFILE:
        raise BoundaryError("schema_profile")
    identifier(request["request_id"])
    fields(request["scope"], ("tenant_id", "kb_id", "doc_id", "generation"))
    for value in request["scope"].values():
        identifier(value)
    binary = read_source(request["source"])
    name = request["source"]["name"]
    task = request["task"]
    if not isinstance(task, dict):
        raise BoundaryError("task")
    for key in ("tenant_id", "kb_id", "doc_id"):
        if task.get(key) != request["scope"][key]:
            raise BoundaryError("task_scope")
    if "generation" in task and task["generation"] != request["scope"]["generation"]:
        raise BoundaryError("task_scope")
    if task.get("name") != name or type(task.get("size")) is not int or task["size"] != len(binary):
        raise BoundaryError("task_source")
    identifier(task.get("id"))
    for key in ("parser_config", "kb_parser_config"):
        if not isinstance(task.get(key), dict):
            raise BoundaryError("task_config")
    epub = is_epub(task.get("parser_id"), task.get("type"), name)
    check_task_pages(task, epub)
    if not isinstance(task.get("language"), str) or not task["language"] or len(task["language"]) > 64:
        raise BoundaryError("task_language")
    if not isinstance(task.get("location"), str) or len(task["location"]) > 1024:
        raise BoundaryError("task_location")
    if type(task.get("pagerank")) not in (int, float) or not math.isfinite(task["pagerank"]):
        raise BoundaryError("task_pagerank")
    # Admitted paths: a naive/general PDF or EPUB; preserve all settings, never switch parser/model.
    if not epub and (task.get("parser_id") not in {"naive", "general"} or not name.lower().endswith(".pdf")):
        raise BoundaryError("unsupported_parser")
    config = task["parser_config"]
    # Local layout parsers with lab-provisioned resources; parser labels, never model rows. The EPUB
    # branch never reads the layout.
    if not epub and config.get("layout_recognize", "DeepDOC") not in LOCAL_LAYOUT_PARSERS:
        raise BoundaryError("unsupported_parser_model")
    # The chat model of the LLM extras: Go's model of the effective id, checked against the task (extras_inputs);
    # tag sets stay refused (unsupported_model_capability). The tenant's image model for figure description: Go's
    # decision, checked against the task (figure_inputs).
    from canonical_index import read_chat_slot, read_image_slot
    read_chat_slot(request)
    read_image_slot(request)
    return request, binary


def check_source_name(name):
    """A source name: 1-255 UTF-8 bytes, no `\\`, NUL or control character. `/` separates folder segments (the
    fork stores the full name); no segment is empty, `.` or `..`. Shared by every mode that reads a document name
    (plan mode through read_source, admit mode on the document row's name)."""
    if (not isinstance(name, str) or not 1 <= len(name.encode("utf-8")) <= 255
            or any(part in {"", ".", ".."} for part in name.split("/")) or any(c in name for c in '\\\x00')
            or any(ord(c) < 32 for c in name)):
        raise BoundaryError("source_name")


def read_source(source):
    """The original source binary, validated against its name, encoding and digest."""
    fields(source, ("name", "sha256", "bytes_b64"))
    check_source_name(source["name"])
    if not isinstance(source["bytes_b64"], str):
        raise BoundaryError("source_base64")
    try:
        binary = base64.b64decode(source["bytes_b64"], validate=True)
    except (ValueError, binascii.Error) as error:
        raise BoundaryError("source_base64") from error
    if base64.b64encode(binary).decode() != source["bytes_b64"]:
        raise BoundaryError("source_base64")
    if not binary or len(binary) > MAX_SOURCE:
        raise BoundaryError("source_limit")
    if not isinstance(source["sha256"], str) or source["sha256"] != sha256(binary):
        raise BoundaryError("source_digest")
    return binary


def metadata_extraction_enabled(parser_config, kb_parser_config):
    """The fork's metadata toggle (common/metadata_utils.py:604-632), copied
    because request validation runs before the fork is imported; a test pins
    it to the vendored function."""
    document_value = (parser_config or {}).get("enable_metadata", False)
    if document_value is False:
        return False
    if isinstance(kb_parser_config, dict) and "enable_metadata" in kb_parser_config:
        return bool(kb_parser_config.get("enable_metadata"))
    return bool(document_value)


class LLMExtras(namedtuple("LLMExtras", ("keywords", "questions", "metadata", "tags"))):
    """The fork's four LLM chunk extras gates in its order. needs_chat: the extras that call the tenant's chat model
    (tag sets also search other datasets and stay refused, `tag_kb`)."""
    __slots__ = ()

    @property
    def needs_chat(self):
        return self.keywords or self.questions or self.metadata


def llm_extras(parser_config, kb_parser_config):
    """The fork's run gates of the LLM chunk extras, each its exact expression (chunk_service.py:200-217). A metadata
    schema alone extracts nothing; with the toggle on and only built_in_metadata, the model is still built
    (chunk_post_processor.py:224-226)."""
    parser_config = parser_config or {}
    kb_parser_config = kb_parser_config or {}
    return LLMExtras(keywords=bool(parser_config.get("auto_keywords", 0)),
                     questions=bool(parser_config.get("auto_questions", 0)),
                     metadata=bool(metadata_extraction_enabled(parser_config, kb_parser_config)
                                   and (parser_config.get("metadata") or parser_config.get("built_in_metadata"))),
                     tags=bool(kb_parser_config.get("tag_kb_ids", [])))


# The longest chat model reference a verdict or a chat slot carries (the slot's ref bound).
MAX_CHAT_REF = 512


def chat_llm_id(parser_config, llm_id):
    """The chat model the fork's extras resolve: the document's parser_config.llm_id, else the task's (the tenant's)
    llm_id, by Python's `or` with no trimming (task_handler.py:995-996 overwrites the task's llm_id with it before
    build_chunks). Any type: the caller decides what it can carry."""
    return (parser_config or {}).get("llm_id") or llm_id


def verdict_chat_llm_id(value):
    """The effective id as a verdict carries it: a string of at most 512 characters, else "" (a non-string id or a
    longer one, which no model row can name; the plan then refuses `chat_llm_id` for an extras document)."""
    return value if isinstance(value, str) and len(value) <= MAX_CHAT_REF else ""


def unusable_chat_llm_id(value):
    """An effective id the verdict cannot carry: neither absent (None) nor a string of at most 512 characters."""
    return value is not None and verdict_chat_llm_id(value) == "" and value != ""


class ObjectCapture(Closed):
    """Exact bytes passed to the storage boundary, with no remote store."""
    def __init__(self, request, binary):
        self.request = request
        self.binary = binary
        self.objects = {}
        self.total = 0
        self.lock = threading.Lock()

    def put(self, *, bucket, fnm, binary, tenant_id=None):
        if bucket != self.request["scope"]["kb_id"] or tenant_id != self.request["scope"]["tenant_id"]:
            raise SideEffectDenied("object_scope")
        if not isinstance(fnm, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,255}", fnm):
            raise SideEffectDenied("object_key")
        if not isinstance(binary, (bytes, bytearray)):
            raise SideEffectDenied("object_bytes")
        blob = bytes(binary)
        key = (bucket, fnm)
        with self.lock:
            if key in self.objects:
                if self.objects[key] != blob:
                    raise SideEffectDenied("object_conflict")
                return True
            if len(self.objects) >= MAX_OBJECTS or self.total + len(blob) > MAX_OBJECT_BYTES:
                raise SideEffectDenied("object_limit")
            self.objects[key] = blob
            self.total += len(blob)
        return True

    def get(self, bucket, fnm, **kwargs):
        if (bucket, fnm) == ("canonical-source", self.request["source"]["name"]):
            return self.binary
        raise SideEffectDenied("object_read")

    def obj_exist(self, *, bucket, filename, tenant_id=None):
        if bucket != self.request["scope"]["kb_id"] or tenant_id != self.request["scope"]["tenant_id"]:
            raise SideEffectDenied("object_scope")
        return (bucket, filename) in self.objects

    def result(self):
        return [dict(bucket=bucket, key=key, bytes_b64=base64.b64encode(blob).decode(),
                     sha256=sha256(blob), size=len(blob))
                for (bucket, key), blob in sorted(self.objects.items())]


# The fork's document-metadata writers of a range, in the order it calls them (P-PARSERS T2 design D4): the PDF
# outline (chunk_builder), the model-extracted metadata (chunk_post_processor.generate_metadata) and the built-in fields
# (chunk_post_processor.apply_built_in_metadata).
METADATA_WRITERS = ("outline", "extracted", "built_in")


class MetadataCapture(Closed):
    """The fork's document-metadata writes of one parse, recorded in call order for Go's replay (P-PARSERS T2 D4):
    each {writer, meta}, and the schema of an extracted write. The two import-time bindings of DocMetadataService
    (chunk_builder's and chunk_post_processor's) write here through their views (MetadataView), under one lock.

    Each writer's read returns an empty base, so the fork's own merge yields exactly the writer's fresh input; Go
    applies each writer's rule against the stored record under its Kvrocks lock. Each writer writes at most once per
    parse (metadata_conflict); meta and schema are dicts (metadata_shape)."""
    def __init__(self, request):
        self.doc_id = request["scope"]["doc_id"]
        self.writes = []
        self.lock = threading.Lock()

    def scope(self, doc_id):
        if doc_id != self.doc_id:
            raise SideEffectDenied("metadata_scope")

    def record(self, doc_id, writer, meta, schema=None):
        self.scope(doc_id)
        if not isinstance(meta, dict) or (writer == "extracted" and not isinstance(schema, dict)):
            raise SideEffectDenied("metadata_shape")
        with self.lock:
            if any(write["writer"] == writer for write in self.writes):
                raise SideEffectDenied("metadata_conflict")
            write = {"writer": writer, "meta": copy.deepcopy(meta)}
            if writer == "extracted":
                write["schema"] = copy.deepcopy(schema)
            self.writes.append(write)
        return True


class MetadataView(Closed):
    """One import-time binding of DocMetadataService onto the capture: chunk_builder's records its update as the
    outline; chunk_post_processor's records merge_extracted_metadata as the extracted write (returning True, which
    the fork checks with `is False`) and its update as the built-in write. Any other method is denied."""
    def __init__(self, capture, update_writer, extracted=False):
        self._capture = capture
        self._update_writer = update_writer
        self._extracted = extracted

    @contextlib.contextmanager
    def document_metadata_lock(self, doc_id):
        self._capture.scope(doc_id)
        yield True

    def get_document_metadata(self, doc_id):
        self._capture.scope(doc_id)
        return {}

    def update_document_metadata(self, doc_id, meta_fields):
        return self._capture.record(doc_id, self._update_writer, meta_fields)

    def merge_extracted_metadata(self, doc_id, fresh, schema):
        if not self._extracted:
            return deny()
        return self._capture.record(doc_id, "extracted", fresh, schema)


FAILURE_SCHEMA = "fork-failure.v1"
# The failure document's message bound, in code points: a longer message keeps
# its start and is marked cut with "…" at the source.
MAX_FAILURE_MESSAGE = 2000
# Index mode's failure message: the fork's last negative-progress text of the run, for the failure document main
# writes; one holder through sys.modules["canonical"] (canonical_index.ProgressRecorder). Parse mode records into
# FAILURE instead.
FAILURE_MESSAGE: str | None = None
# Parse mode's failure latch (P-PARSERS T1 design 7.2): the first failure of the parse as one record of its boundary
# code and its message (None without one). A failure inside a figure job is recorded here and carried out of the
# fork's wait loop by the fork's own exception; compute reads the record, nothing else decides on it.
FAILURE: tuple[str, str | None] | None = None
_FAILURE_LOCK = threading.Lock()
# Parse mode's count, per chat extra, of the chunks whose model call ended in the chat client's error text
# (P-PARSERS T2 U12, a lab addition, deviation X8): None until the extras' chat slot is installed. The fork's own code
# still decides each chunk's fields; this only counts. One holder through sys.modules["canonical"].
EXTRAS = ("keywords", "questions", "metadata")
EXTRAS_FAILURES: dict[str, int] | None = None


def count_extras_failure(extra):
    """Count one chunk whose `extra` model call failed (thread-safe)."""
    with _FAILURE_LOCK:
        if EXTRAS_FAILURES is not None:
            EXTRAS_FAILURES[extra] += 1


def _failure_text(msg):
    """The fork's message as the failure document carries it: str(msg), cut to MAX_FAILURE_MESSAGE; None for no
    text. Never raises: recording cannot change a failure code."""
    try:
        if msg is None:
            return None
        text = msg if isinstance(msg, str) else str(msg)
        if not text:
            return None
        if len(text) > MAX_FAILURE_MESSAGE:
            text = text[:MAX_FAILURE_MESSAGE - 1] + "…"
        return text
    except Exception:
        return None


def record_failure_message(msg):
    """Index mode: record the fork's negative-progress text verbatim (the last one wins)."""
    global FAILURE_MESSAGE
    text = _failure_text(msg)
    if text is not None:
        FAILURE_MESSAGE = text


def record_failure(code, message=None):
    """Parse mode: record a failure. Thread-safe; the first record wins and keeps its code and its message together;
    a later call changes neither."""
    global FAILURE
    text = _failure_text(message)
    with _FAILURE_LOCK:
        if FAILURE is None:
            FAILURE = (code, text)


def raise_recorded_failure():
    """End the parse with the recorded failure's code, if one is recorded."""
    if FAILURE is not None:
        raise RecordedFailure(FAILURE[0])


def failure_document(code=None):
    """The fork-failure.v1 document (ASCII JSON) main writes beside `code`, or None. Parse mode: the recorded
    failure's message, only when `code` is the recorded code, so the code and the message come from one failure.
    Index mode (no record): its last negative-progress text."""
    record = FAILURE
    if record is not None:
        message = record[1] if record[0] == code else None
    else:
        message = FAILURE_MESSAGE
    if message is None:
        return None
    return (json.dumps({"schema": FAILURE_SCHEMA, "progress_msg": message},
                       separators=(",", ":")) + "\n").encode("ascii")


def progress(task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
    """The fork's set_progress signature; parser failure ends the job, nothing is written. The failure is recorded
    (code and message) for the failure document. The record is never read here: what progress raises does not
    depend on an earlier failure, so the fork's wait loop keeps its own cancel path (figure_parser.py:326-329)."""
    if prog is not None and prog < 0:
        record_failure("parser_failure", msg)
        raise SideEffectDenied("parser_failure")


def check_metadata_writes(writes):
    """document_metadata_writes' shape (design 4.3): 1 to 3 writes of known writers in METADATA_WRITERS order,
    each writer once, each exactly {writer, meta} plus schema exactly for extracted, meta and schema dicts."""
    order = [write.get("writer") if isinstance(write, dict) else None for write in writes] if isinstance(writes, list) else None
    if (order is None or not 1 <= len(order) <= len(METADATA_WRITERS) or any(writer not in METADATA_WRITERS for writer in order)
            or order != sorted(set(order), key=METADATA_WRITERS.index)):
        raise BoundaryError("document_metadata_writes")
    for write in writes:
        keys = {"writer", "meta", "schema"} if write["writer"] == "extracted" else {"writer", "meta"}
        if set(write) != keys or any(not isinstance(write[key], dict) for key in keys - {"writer"}):
            raise BoundaryError("document_metadata_writes")


def serialize_result(request, chunks, capture, provenance, document_metadata_writes=None, executed=None,
                     extras_failures=None):
    if not isinstance(chunks, list) or len(chunks) > MAX_CHUNKS:
        raise BoundaryError("chunk_limit")
    seen = set()
    images = {f"{bucket}-{key}" for bucket, key in capture.objects}
    for chunk in chunks:
        if not isinstance(chunk, dict):
            raise BoundaryError("chunk")
        if not isinstance(chunk.get("content_with_weight"), str):
            raise BoundaryError("chunk_content")
        chunk_id = chunk.get("id")
        identifier(chunk_id)
        if chunk_id in seen:
            raise BoundaryError("duplicate_chunk")
        seen.add(chunk_id)
        for key in ("doc_id", "kb_id"):
            if chunk.get(key) != request["scope"][key]:
                raise BoundaryError("chunk_scope")
        if "tenant_id" in chunk and chunk["tenant_id"] != request["scope"]["tenant_id"]:
            raise BoundaryError("chunk_scope")
        for key in ("img_id", "display_img_id"):
            if chunk.get(key) and chunk[key] not in images:
                raise BoundaryError("missing_image")
        # Rows from a non-empty effective children_delimiter need the fork's
        # hidden parent rows, which this boundary does not build.
        if "mom" in chunk or "mom_with_weight" in chunk:
            raise BoundaryError("delimiter_child")
    result = {key: request[key] for key in ("schema", "request_id", "scope", "profile")}
    result.update(source_sha256=request["source"]["sha256"], provenance=provenance,
                  chunks=chunks, objects=capture.result())
    if document_metadata_writes:
        check_metadata_writes(document_metadata_writes)
        result["document_metadata_writes"] = document_metadata_writes
    if extras_failures is not None:
        # U12: one count per chat extra, each a chunk count (one call per chunk and extra).
        if (not isinstance(extras_failures, dict) or set(extras_failures) != set(EXTRAS)
                or any(type(v) is not int or not 0 <= v <= len(chunks) for v in extras_failures.values())):
            raise BoundaryError("extras_failures")
        result["extras_failures"] = dict(extras_failures)
    if executed:
        if not isinstance(executed, list) or not all(
                isinstance(e, dict) and set(e) == {"program", "count"} and isinstance(e["program"], str)
                and e["program"] and type(e["count"]) is int and e["count"] > 0 for e in executed):
            raise BoundaryError("executed")
        result["executed"] = executed
    finite_tree(result)
    # Incremental encoding bounds output without silently clipping any field.
    parts = bytearray()
    for part in json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).iterencode(result):
        encoded = part.encode("utf-8")
        if len(parts) + len(encoded) > MAX_OUTPUT:
            raise BoundaryError("output_limit")
        parts.extend(encoded)
    return bytes(parts) + b"\n"


async def compute(request, binary):
    from canonical_bootstrap import build_recording_context, executed, load_chunk_service
    capture = ObjectCapture(request, binary)
    metadata = MetadataCapture(request)
    build, provenance = load_chunk_service(request, capture, metadata, progress)
    try:
        with build_recording_context():
            chunks = await build(binary)
    except Exception:
        # The fork's carrier of a recorded failure (a figure job's TaskCanceledException), or anything else after one.
        raise_recorded_failure()
        raise
    # A recorded failure whose carrier a handler swallowed still ends the parse.
    raise_recorded_failure()
    return serialize_result(request, chunks, capture, provenance, metadata.writes, executed(), EXTRAS_FAILURES)


def failure_code(error):
    """Fixed boundary codes or exception class/module, never exception messages.
    The fork's own failure text travels separately, in the stdout failure document."""
    if isinstance(error, RecordedFailure):
        # Recorded only by record_failure from parser_failure or a failure_code result: already a reported code.
        return str(error)
    if isinstance(error, (BoundaryError, SideEffectDenied)):
        code = str(error)
        return code if re.fullmatch(r"[a-z_]{1,64}", code) else "boundary_failure"
    if isinstance(error, ModuleNotFoundError):
        name = error.name or "unknown"
        if re.fullmatch(r"[A-Za-z0-9_.]{1,128}", name):
            return "missing_dependency:" + name
    name = type(error).__name__
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name):
        name = "unknown"
    # The deepest frame identifies the failing imported module without a source
    # path, line text, traceback, local values or exception message.
    module = "unknown"
    frame = error.__traceback__
    while frame is not None:
        candidate = frame.tb_frame.f_globals.get("__name__")
        module = candidate if isinstance(candidate, str) and re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*", candidate
        ) and len(candidate) <= 128 else "unknown"
        frame = frame.tb_next
    return "runtime_failure:" + name + ":" + module


def request_schema(blob):
    """The request's schema field, for mode dispatch; the selected reader
    validates the whole request afterwards."""
    try:
        value = json.loads(blob)
    except (ValueError, UnicodeError, RecursionError):
        return None
    return value.get("schema") if isinstance(value, dict) else None


def run_index_mode(blob):
    from canonical_bootstrap import allow_endpoint, executed, isolate
    from canonical_index import endpoints, index, read_index_request, serialize_index_result
    isolate("index")
    request, binary = read_index_request(blob)
    for host, port in endpoints(request):
        allow_endpoint(host, port)
    outcome = asyncio.run(index(request, binary))
    return serialize_index_result(request, outcome, executed())


def run_plan_mode(blob):
    from canonical_bootstrap import isolate
    from canonical_plan import plan, read_plan_request, serialize_plan_result
    isolate("plan")
    request, binary = read_plan_request(blob)
    return serialize_plan_result(request, plan(request, binary))


def run_enrich_mode(blob):
    from canonical_bootstrap import allow_endpoint, executed, isolate
    from canonical_enrich import endpoints, enrich, read_enrich_request, serialize_enrich_result
    isolate("enrich")
    request = read_enrich_request(blob)
    for host, port in endpoints(request):
        allow_endpoint(host, port)
    outcome = asyncio.run(enrich(request))
    return serialize_enrich_result(request, outcome, executed())


def run_abstain_mode(blob):
    from canonical_abstain import abstain, endpoints, read_abstain_request, serialize_abstain_result
    from canonical_bootstrap import allow_endpoint, isolate
    isolate("abstain")
    request = read_abstain_request(blob)
    for host, port in endpoints(request):
        allow_endpoint(host, port)
    return serialize_abstain_result(request, asyncio.run(abstain(request)))


def run_vg_mode(blob):
    from canonical_bootstrap import allow_endpoint, isolate
    from canonical_vg import build, endpoints, read_vg_request, serialize_vg_result
    isolate("visual_graph")
    request = read_vg_request(blob)
    for host, port in endpoints(request):
        allow_endpoint(host, port)
    return serialize_vg_result(asyncio.run(build(request)))


def main():
    output_fd = os.dup(1)
    error_fd = os.dup(2)
    result_started = False
    try:
        # Suppress Python and native library logs before fork imports.
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
        from canonical_bootstrap import arm_input_deadline, isolate
        # Input is read before the mode's isolation is chosen: bounded by size
        # and by its own deadline; isolate() then installs the mode's limits.
        arm_input_deadline()
        # Each mode enforces its own cap; the read must reach the largest one.
        from canonical_index import INDEX_MAX_INPUT
        blob = sys.stdin.buffer.read(max(MAX_INPUT, INDEX_MAX_INPUT) + 1)
        schema = request_schema(blob)
        if schema == "fork-index.v1":
            result = run_index_mode(blob)
        elif schema == "fork-plan.v1":
            result = run_plan_mode(blob)
        elif schema == "fork-enrich.v1":
            result = run_enrich_mode(blob)
        elif schema == "fork-vg.v1":
            result = run_vg_mode(blob)
        elif schema == "fork-abstain.v1":
            result = run_abstain_mode(blob)
        else:
            isolate()
            request, binary = read_request(io.BytesIO(blob))
            # Parse mode's endpoints: the image model's and the chat model's, each only when its slot carries a config.
            from canonical_bootstrap import allow_endpoint
            from canonical_index import chat_endpoint, image_endpoint
            for endpoint in (image_endpoint(request), chat_endpoint(request)):
                if endpoint is not None:
                    allow_endpoint(*endpoint)
            result = asyncio.run(compute(request, binary))
        with os.fdopen(output_fd, "wb", closefd=False) as stream:
            result_started = True
            stream.write(result)
        return 0
    except BaseException as error:
        # Never echo arbitrary exception text, paths, document content or config.
        code = failure_code(error)
        os.write(error_fd, ("canonical: " + code + "\n").encode())
        # The fork's message, after the code and only on a stdout no result byte
        # reached; a failing document write never costs the code.
        if not result_started:
            try:
                document = failure_document(code)
                if document is not None:
                    with os.fdopen(output_fd, "wb", closefd=False) as stream:
                        stream.write(document)
            except BaseException:
                pass
        return 1
    finally:
        os.close(output_fd)
        os.close(error_fd)


if __name__ == "__main__":
    # The bootstrap imports this module for shared boundary types.
    sys.modules["canonical"] = sys.modules[__name__]
    raise SystemExit(main())
