"""Fork settings goldens for the Go ports (Gate F, slice F-a; plan v2 F2, v2.1-v2.3).

Prints testdata/fork_settings_golden.json: per helper a list of cases {name, input, output | exception}. The Go
ports (slice F-c) assert equality against that file; test_fork_settings_golden.py regenerates it and diffs.

How the fork's code runs here (review round 1 F11): nothing of the vendored tree is imported. Each helper's SOURCE is
cut by `ast` from the vendored file, whose sha256 must equal manifest.json first, and executed in one namespace whose
only outside names are stdlib objects and the stubs below. Statements are taken verbatim (line spans, dedented); a
helper that also touches the database or a store contributes only its pure statements, the cut ones are asserted by
their exact text (CUTS) so a vendored change to them fails generation. The generator is stdlib-only.

Stubs (the only crossings):
* `os`: an object whose `environ` is PRODUCTION_ENV (read-only `env` of production's ragflow_test, 2026-10-08), so
  `get_parser_config`'s sparse defaults and `_deployment_limit` see production's values, never this process's env.
  A case may override it (`env` in its input).
* `logging`: no-op.
* local `from ... import` statements inside extracted bodies resolve to the extracted objects only (IMPORTS);
  any other import raises.
* DocumentService: `update_parser_config` = its extracted pure part applied to an in-memory row that is re-read
  (deep-copied) per call as the fork re-reads the row; `apply_enrichment_override_reset` and `_ENRICHMENT_CONFIG_KEYS`
  extracted; `trigger_enrichment_backfill_on_config_change` and `reset_document_for_reparse` are recorded, not run
  (the reset's refusal is a per-case fixture). TenantService / model lookup for `_graphrag_effective_limits` are
  per-case fixtures.
* `update_doc_req` (the validated `UpdateDocumentReq`) is modelled from the raw body: `parser_config` is an object
  whose `ext` is the body's `parser_config.ext` (or {}) when the body carries a `parser_config` dict, else None.
  Validation itself (pydantic, RaptorConfig/ParserConfig validators) belongs to the validator worker (slice F-b);
  inputs here are what reaches each helper.

Run: python -B harness/gen_fork_settings_golden.py > testdata/fork_settings_golden.json (host or lab runtime).
"""
import ast
import builtins
import copy
import hashlib
import json
from pathlib import Path
import sys
import textwrap
import types

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
VENDOR = SIDECAR / "vendor"
MANIFEST = SIDECAR / "manifest.json"
CORPUS = SIDECAR / "testdata" / "fork_settings_corpus.json"
ANNOTATIONS = 0x1000000  # __future__.annotations.compiler_flag: signatures are not evaluated

PRODUCTION_ENV = {
    "VISION_SPARSE_MODE": "sentence_transformers",
    "VISION_SPARSE_MODEL": "naver/splade-v3-distilbert",
    "MAX_CONCURRENT_CHATS": "32",
    "MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK": "32",
}

FORK_PARSER_IDS = ["naive", "qa", "tag", "resume", "manual", "table", "paper", "book", "laws", "presentation", "one",
                   "knowledge_graph", "email", "picture"]

DEVIATIONS = {
    "F-SET-1": {
        "fork": "a document PATCH with chunk_method and no parser_config merges get_parser_config(method) over the "
                "stored document config (dfs_update): stored keys the defaults carry are overwritten and `raptor` is "
                "deleted when the defaults have none",
        "lab": "plan v2.2: the stored document config keeps its keys; only keys the new method's defaults add and "
               "the stored config lacks are added",
    },
    "F-SET-10": {
        "fork": "the document PATCH writes the merged config before the reparse reset can refuse",
        "lab": "plan v2: the reparse precondition is checked before writing; a refused PATCH writes nothing",
    },
    "F-SET-11": {
        "fork": "`audio` has no get_parser_config entry: KeyError (create, or a switch without parser_config)",
        "lab": "plan v2.3 V22-4: the lab answers a named error instead of the KeyError",
    },
}


# ----- source extraction -----------------------------------------------------------------------------------------

MANIFEST_FILES = json.loads(MANIFEST.read_text())["files"]
SOURCES = {}     # rel -> (text, tree)
EXTRACTED = {}   # piece -> {file, lines, sha256}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def source(rel):
    if rel not in SOURCES:
        blob = (VENDOR / rel).read_bytes()
        entry = MANIFEST_FILES.get(rel)
        if entry is None or entry["sha256"] != sha256(blob) or entry.get("dirty"):
            raise SystemExit("vendored file %s does not match manifest.json" % rel)
        text = blob.decode("utf-8")
        SOURCES[rel] = (text, ast.parse(text, filename=rel))
    return SOURCES[rel]


def segment(rel, node):
    """The node's verbatim source lines, dedented."""
    text, _ = source(rel)
    return textwrap.dedent("".join(text.splitlines(keepends=True)[node.lineno - 1:node.end_lineno]))


def record(piece, rel, nodes, code):
    EXTRACTED[piece] = {"file": rel, "lines": [nodes[0].lineno, nodes[-1].end_lineno],
                        "sha256": sha256(code.encode())}


def named(nodes, name):
    found = []
    for node in nodes:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            found.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            found.append(node)
    if len(found) != 1:
        raise SystemExit("expected one definition of %s, found %d" % (name, len(found)))
    return found[0]


def top(rel, name):
    return named(source(rel)[1].body, name)


def method(rel, cls, name):
    return named(top(rel, cls).body, name)


def stmt_with_test(rel, func, test_text):
    """The top-level `if` statement of `func` whose condition is exactly `test_text`."""
    text, _ = source(rel)
    hits = [(i, n) for i, n in enumerate(func.body)
            if isinstance(n, ast.If) and ast.get_source_segment(text, n.test) == test_text]
    if len(hits) != 1:
        raise SystemExit("expected one `if %s:` in %s, found %d" % (test_text, func.name, len(hits)))
    return hits[0]


NS = {"__name__": "fork_settings_extract"}
IMPORTS = {}  # module -> {name: object}, the only imports extracted code may perform


def _import(name, globals=None, locals=None, fromlist=(), level=0):
    if level == 0 and fromlist and name in IMPORTS and set(fromlist) <= set(IMPORTS[name]):
        return types.SimpleNamespace(**IMPORTS[name])
    raise ImportError("extracted fork code imported %s %s, which this harness does not provide" % (name, fromlist))


class _Os:
    def __init__(self, environ):
        self.environ = dict(environ)


class _Logging:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def exec_code(code, label):
    exec(compile(code, "<vendor/%s>" % label, "exec", flags=ANNOTATIONS, dont_inherit=True), NS)


def define(piece, rel, name):
    node = top(rel, name)
    code = segment(rel, node)
    record(piece, rel, [node], code)
    exec_code(code, rel)
    return NS[name]


def wrap(piece, rel, signature, nodes, ret):
    """Define `signature` whose body is the verbatim `nodes` (re-indented), then `ret`."""
    code = "".join(segment(rel, n) for n in nodes)
    record(piece, rel, nodes, code)
    exec_code("def %s:\n%s    %s\n" % (signature, textwrap.indent(code, "    "), ret), rel)


CUTS = {}


def cut(piece, rel, node, expected, reason):
    text = segment(rel, node).strip()
    if text != expected:
        raise SystemExit("cut statement of %s changed:\n%s" % (piece, text))
    CUTS.setdefault(piece, []).append({"statement": expected, "reason": reason})


def extract():
    NS.update({"__builtins__": dict(vars(builtins), __import__=_import), "deepcopy": copy.deepcopy,
               "os": _Os(PRODUCTION_ENV), "logging": _Logging()})

    api_utils = "api/utils/api_utils.py"
    define("deep_merge", api_utils, "deep_merge")
    define("get_parser_config", api_utils, "get_parser_config")
    define("remap_dictionary_keys", api_utils, "remap_dictionary_keys")

    graphrag_config = "rag/graphrag/config.py"
    text, tree = source(graphrag_config)
    imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    if sorted(segment(graphrag_config, n).strip() for n in imports) != [
            "from __future__ import annotations", "from collections.abc import Mapping", "from typing import Any",
            "import math"]:
        raise SystemExit("rag/graphrag/config.py imports changed")
    import math
    from collections.abc import Mapping
    from typing import Any
    NS.update({"math": math, "Mapping": Mapping, "Any": Any})
    module = [n for n in tree.body if n not in imports
              and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]  # docstring
    code = "".join(segment(graphrag_config, n) for n in module)
    record("rag/graphrag/config.py (module)", graphrag_config, module, code)
    exec_code(code, graphrag_config)

    dataset_service = "api/apps/services/dataset_api_service.py"
    define("_deployment_limit", dataset_service, "_deployment_limit")
    define("_graphrag_effective_limits", dataset_service, "_graphrag_effective_limits")
    CUTS["_graphrag_effective_limits"] = [{"statement": "TenantService.get_by_id / get_model_config_from_provider_instance",
                                           "reason": "database and model registry reads: per-case fixtures"}]
    define("_flatten_parser_config_ext", dataset_service, "_flatten_parser_config_ext")
    define("_merge_parser_config", dataset_service, "_merge_parser_config")
    update_dataset = top(dataset_service, "update_dataset")
    _, block = stmt_with_test(dataset_service, update_dataset, 'req.get("parser_config")')
    wrap("update_dataset parent_child + merge block", dataset_service, "update_dataset_parser_config_block(req, kb)",
         [block], "return req")
    _, block = stmt_with_test(dataset_service, update_dataset,
                              '(chunk_method := req.get("parser_id")) and chunk_method != kb.parser_id')
    wrap("update_dataset chunk-method block", dataset_service, "update_dataset_chunk_method_block(req, kb)",
         [block], "return req")

    vision_rag = "rag/utils/vision_rag.py"
    define("VISION_PARSER_CONFIG_KEYS", vision_rag, "VISION_PARSER_CONFIG_KEYS")
    IMPORTS["rag.utils.vision_rag"] = {"VISION_PARSER_CONFIG_KEYS": NS["VISION_PARSER_CONFIG_KEYS"]}

    chunk_post = "rag/svr/task_executor_refactor/chunk_post_processor.py"
    define("_parser_config_compilation_template_group_ids", chunk_post,
           "_parser_config_compilation_template_group_ids")
    IMPORTS["rag.svr.task_executor_refactor.chunk_post_processor"] = {
        "_parser_config_compilation_template_group_ids": NS["_parser_config_compilation_template_group_ids"]}

    ocr = "rag/utils/ocr_config.py"
    define("normalize_ocr_config", ocr, "normalize_ocr_config")
    define("document_ocr_override_changed", ocr, "document_ocr_override_changed")

    metadata_utils = "common/metadata_utils.py"
    for name in ("metadata_schema", "_is_json_schema", "_is_metadata_list", "turn2jsonschema"):
        define(name, metadata_utils, name)

    document_service_api = "api/apps/services/document_api_service.py"
    define("merge_document_parser_config", document_service_api, "merge_document_parser_config")
    define("update_chunk_method", document_service_api, "update_chunk_method")
    CUTS["update_chunk_method"] = [{"statement": "reset_document_for_reparse(...)",
                                    "reason": "purges chunks, tasks and counters: recorded, refusal is a fixture"}]

    document_service = "api/db/services/document_service.py"
    upc = method(document_service, "DocumentService", "update_parser_config")
    if [d.id if isinstance(d, ast.Name) else ast.unparse(d) for d in upc.decorator_list] != [
            "classmethod", "DB.connection_context()"]:
        raise SystemExit("DocumentService.update_parser_config decorators changed")
    early, lookup, missing, dfs, apply, raptor, write = upc.body
    piece = "DocumentService.update_parser_config (pure part)"
    cut(piece, document_service, lookup, "e, d = cls.get_by_id(id)", "row read: the caller passes the row")
    cut(piece, document_service, missing, 'if not e:\n    raise LookupError(f"Document({id}) not found.")',
        "row read failure")
    cut(piece, document_service, write, 'cls.update_by_id(id, {"parser_config": d.parser_config})',
        "row write: the caller stores d.parser_config")
    CUTS[piece].append({"statement": "@DB.connection_context()", "reason": "database connection"})
    wrap(piece, document_service, "document_service_update_parser_config(d, config)",
         [early, dfs, apply, raptor], "return True")
    keys = method(document_service, "DocumentService", "_ENRICHMENT_CONFIG_KEYS")
    reset = method(document_service, "DocumentService", "apply_enrichment_override_reset")
    for piece, node in (("DocumentService._ENRICHMENT_CONFIG_KEYS", keys),
                        ("DocumentService.apply_enrichment_override_reset", reset)):
        code = segment(document_service, node)
        record(piece, document_service, [node], code)
        exec_code(code, document_service)

    document_api = "api/apps/restful_apis/document_api.py"
    for name in ("_normalize_legacy_raptor_config", "_compilation_template_group_id_changed",
                 "_normalize_parser_config_compilation_template_group_ids"):
        define(name, document_api, name)
    route = [n for n in source(document_api)[1].body if isinstance(n, ast.AsyncFunctionDef)
             and any(isinstance(s, ast.Expr) and segment(document_api, s).strip() == "_normalize_legacy_raptor_config(req)"
                     for s in n.body)]
    if len(route) != 1:
        raise SystemExit("expected one route calling _normalize_legacy_raptor_config(req)")
    route = route[0]
    index, config_block = stmt_with_test(document_api, route,
                                         "update_doc_req.parser_config or update_doc_req.parser_config_reset_keys")
    flags = route.body[index - 2:index]
    if [segment(document_api, n).strip() for n in flags] != [
            "parser_config_template_group_changed = False", "parser_config_ocr_override_changed = False"]:
        raise SystemExit("document PATCH flag initialisation changed")
    wrap("update_document parser_config block", document_api,
         "update_document_parser_config_block(update_doc_req, req, doc)", flags + [config_block],
         "return parser_config_ocr_override_changed, parser_config_template_group_changed")
    _, reparse_block = stmt_with_test(document_api, route, '"pipeline_id" in req')
    wrap("update_document reparse block", document_api,
         "update_document_reparse_block(req, update_doc_req, doc, tenant_id, parser_config_template_group_changed, "
         "parser_config_ocr_override_changed)", [reparse_block], "return None")
    CUTS["update_document (route)"] = [
        {"statement": "validation (UpdateDocumentReq, validate_document_update_fields), ownership, name, "
                      "meta_fields, enabled, file-type check, response",
         "reason": "validator worker (F-b) and Go route (F-e); only the config and reparse blocks run here"}]


# ----- stubs -----------------------------------------------------------------------------------------------------

class Row:
    """A document row as the fork's services see it; parser_config is re-read per service call."""

    def __init__(self, parser_config, parser_id="naive", pipeline_id=""):
        self.id = "<doc>"
        self.parser_id = parser_id
        self.pipeline_id = pipeline_id
        self.stored = copy.deepcopy(parser_config)
        self.parser_config = copy.deepcopy(parser_config)  # the route's loaded row


def document_service(row, calls):
    def update_parser_config(doc_id, config):
        calls.append({"call": "DocumentService.update_parser_config"})
        fresh = types.SimpleNamespace(parser_config=copy.deepcopy(row.stored))
        if NS["document_service_update_parser_config"](fresh, config):
            row.stored = copy.deepcopy(fresh.parser_config)

    def trigger(doc_id, old_parser_config, new_parser_config):
        calls.append({"call": "DocumentService.trigger_enrichment_backfill_on_config_change"})

    return type("DocumentService", (), {
        "_ENRICHMENT_CONFIG_KEYS": NS["_ENRICHMENT_CONFIG_KEYS"],
        "apply_enrichment_override_reset": classmethod(NS["apply_enrichment_override_reset"]),
        "update_parser_config": staticmethod(update_parser_config),
        "trigger_enrichment_backfill_on_config_change": staticmethod(trigger),
    })


REFUSAL = {"code": 102, "message": "<reset_document_for_reparse refused (fixture)>"}


def reset_recorder(calls, refuses):
    def reset_document_for_reparse(doc, tenant_id, parser_id=None, pipeline_id=None):
        call = {"call": "reset_document_for_reparse"}
        if parser_id is not None:
            call["parser_id"] = parser_id
        if pipeline_id is not None:
            call["pipeline_id"] = pipeline_id
        calls.append(call)
        return copy.deepcopy(REFUSAL) if refuses else None
    return reset_document_for_reparse


def update_doc_req(req):
    pc = req.get("parser_config")
    parser_config = None
    if isinstance(pc, dict):
        parser_config = types.SimpleNamespace(ext=dict(pc["ext"]) if isinstance(pc.get("ext"), dict) else {})
    return types.SimpleNamespace(parser_config=parser_config,
                                 parser_config_reset_keys=req.get("parser_config_reset_keys"),
                                 pipeline_id=req.get("pipeline_id"), chunk_method=req.get("chunk_method"))


# ----- callers (one per helper) -----------------------------------------------------------------------------------

def with_env(env):
    class Env:
        def __enter__(self):
            self.saved = NS["os"]
            if env is not None:
                NS["os"] = _Os(env)

        def __exit__(self, *exc):
            NS["os"] = self.saved
    return Env()


def call_get_parser_config(chunk_method, parser_config, env=None):
    with with_env(env):
        return NS["get_parser_config"](chunk_method, parser_config)


def call_graphrag(parser_config, tenant, model, env=None):
    calls = []

    class TenantService:
        @staticmethod
        def get_by_id(tenant_id):
            calls.append({"call": "TenantService.get_by_id"})
            return (True, types.SimpleNamespace(llm_id=tenant["llm_id"])) if tenant["found"] else (False, None)

    def get_model_config_from_provider_instance(tenant_id, model_type, llm_id):
        calls.append({"call": "get_model_config_from_provider_instance", "model_type": model_type,
                      "llm_id": llm_id})
        if "raise" in model:
            raise LookupError(model["raise"])
        return dict(model)

    NS.update({"TenantService": TenantService, "LLMType": types.SimpleNamespace(CHAT="chat"),
               "get_model_config_from_provider_instance": get_model_config_from_provider_instance})
    with with_env(env):
        result = NS["_graphrag_effective_limits"](parser_config, "<tenant>")
    return {"result": result, "calls": calls}


def call_dataset_block(fn, req, kb):
    return NS[fn](req, types.SimpleNamespace(**kb))


def call_update_parser_config(stored, config):
    row = types.SimpleNamespace(parser_config=stored)
    written = NS["document_service_update_parser_config"](row, config)
    return {"written": bool(written), "parser_config": row.parser_config}


DEFAULTS_CALLS = []  # get_parser_config calls of the last document call, also when it raised


class recording_defaults:
    """Record update_chunk_method's get_parser_config call: it is the F-SET-1 write of method defaults."""

    def __init__(self, calls):
        self.calls = calls

    def __enter__(self):
        DEFAULTS_CALLS.clear()
        self.real = real = NS["get_parser_config"]

        def get_parser_config(chunk_method, parser_config):
            call = {"call": "get_parser_config", "chunk_method": chunk_method}
            self.calls.append(call)
            DEFAULTS_CALLS.append(call)
            return real(chunk_method, parser_config)
        NS["get_parser_config"] = get_parser_config

    def __exit__(self, *exc):
        NS["get_parser_config"] = self.real


def call_document_patch(stored, doc, req, reset_refuses=False):
    """The route's config path in its own order: legacy RAPTOR normaliser on the raw body, (validation: F-b), the
    parser_config block, then the reparse block."""
    calls = []
    row = Row(stored, **doc)
    NS["DocumentService"] = document_service(row, calls)
    NS["reset_document_for_reparse"] = reset_recorder(calls, reset_refuses)
    with recording_defaults(calls):
        NS["_normalize_legacy_raptor_config"](req)
        validated = update_doc_req(req)
        ocr_changed, group_changed = NS["update_document_parser_config_block"](validated, req, row)
        returned = NS["update_document_reparse_block"](req, validated, row, "<tenant>", group_changed, ocr_changed)
    return {"return": returned, "ocr_override_changed": ocr_changed, "template_group_changed": group_changed,
            "calls": calls, "stored_after": row.stored}


def call_update_chunk_method(stored, doc, req, reset_refuses=False):
    calls = []
    row = Row(stored, **doc)
    NS["DocumentService"] = document_service(row, calls)
    NS["reset_document_for_reparse"] = reset_recorder(calls, reset_refuses)
    with recording_defaults(calls):
        returned = NS["update_chunk_method"](req, row, "<tenant>")
    return {"return": returned, "calls": calls, "stored_after": row.stored}


def call_template_normalise(parser_config):
    touched = NS["_normalize_parser_config_compilation_template_group_ids"](parser_config)
    return {"return": touched, "parser_config": parser_config}


def call_raptor_normalise(req):
    NS["_normalize_legacy_raptor_config"](req)
    return req


# ----- corpus ----------------------------------------------------------------------------------------------------

CORPUS_DATA = json.loads(CORPUS.read_text())
UI = {name: entry["body"] for name, entry in CORPUS_DATA["ui_bodies"].items()}

SYNTHETIC = {
    "rule": "production shapes are filled by JSON type: null None, int 1, float 0.5, bool true, str \"s\"; lists "
            "hold one value per element shape; overrides keep value-branching keys on their common path",
    "bool false": ["enable_vision_rag", "use_parent_child"],
    "str by key": {"type": "object", "mode": "auto", "scan_policy": "auto", "vision_sparse_mode": "off",
                   "layout_recognize": "DeepDOC"},
}


def synth(shape, key=None):
    if isinstance(shape, dict):
        return {k: synth(v, k) for k, v in shape.items()}
    if isinstance(shape, list):
        return [synth(element, key) for element in shape[1:]]
    if shape == "null":
        return None
    if shape == "bool":
        return key not in SYNTHETIC["bool false"]
    if shape == "int":
        return 1
    if shape == "float":
        return 0.5
    if shape == "str":
        return SYNTHETIC["str by key"].get(key, "s")
    raise SystemExit("unknown shape leaf %r" % shape)


def kb_shapes():
    for i, entry in enumerate(CORPUS_DATA["production_kb_shapes"], 1):
        yield "production KB shape %02d (%s)" % (i, entry["parser_id"]), entry["parser_id"], synth(entry["shape"])


def doc_shapes():
    for i, entry in enumerate(CORPUS_DATA["production_doc_shapes"], 1):
        yield ("production document shape %02d (%s, %d documents)" % (i, entry["parser_id"], entry["documents"]),
               entry["parser_id"], synth(entry["shape"]))


# ----- cases -----------------------------------------------------------------------------------------------------

def jsonable(value):
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    raise TypeError("not JSON-serialisable: %r" % type(value))


def norm(value):
    return json.loads(json.dumps(value, sort_keys=True, default=jsonable, allow_nan=False))


class Helper:
    def __init__(self, name, sources, call, note=None):
        self.name, self.sources, self.call, self.note = name, sources, call, note
        self.cases = []

    def case(self, name, deviation=None, note=None, **kwargs):
        if any(c["name"] == name for c in self.cases):
            raise SystemExit("duplicate case %s / %s" % (self.name, name))
        entry = {"name": name, "input": norm(kwargs)}
        try:
            entry["output"] = norm(self.call(**copy.deepcopy(kwargs)))
        except Exception as exc:  # the fork's own exception is the recorded result
            entry["exception"] = {"type": type(exc).__name__, "str": str(exc)}
        if deviation:
            entry["deviation"] = deviation
        if note:
            entry["note"] = note
        self.cases.append(entry)


def naive_snapshot():
    """A full document snapshot of a fresh naive dataset (production env) plus the tenant llm_id."""
    snapshot = call_get_parser_config("naive", None)
    snapshot["llm_id"] = "chat-model@inst@Provider"
    return snapshot


def build():
    helpers = []

    def helper(*args, **kwargs):
        h = Helper(*args, **kwargs)
        helpers.append(h)
        return h

    h = helper("deep_merge", ["api/utils/api_utils.py:deep_merge"], lambda default, custom: NS["deep_merge"](default, custom))
    h.case("docstring example", default={"a": 1, "nested": {"x": 10, "y": 20}}, custom={"b": 2, "nested": {"y": 99, "z": 30}})
    h.case("dict replaced by a scalar", default={"config": {"mode": "auto"}}, custom={"config": "manual"})
    h.case("scalar replaced by a dict", default={"config": "manual"}, custom={"config": {"mode": "auto"}})
    h.case("list replaced, not merged", default={"l": [1, 2], "d": {"l": ["a"]}}, custom={"l": [3], "d": {"l": []}})
    h.case("empty custom", default={"a": {"b": 1}}, custom={})
    h.case("empty nested dict keeps the default", default={"raptor": {"use_raptor": True}}, custom={"raptor": {}})
    h.case("None overrides", default={"a": 1, "b": {"c": 2}}, custom={"a": None, "b": None})
    h.case("three levels", default={"a": {"b": {"c": 1, "d": 2}}}, custom={"a": {"b": {"d": 3, "e": 4}, "f": 5}})

    h = helper("get_parser_config", ["api/utils/api_utils.py:get_parser_config", "api/utils/api_utils.py:deep_merge"],
               call_get_parser_config,
               note="Fork parser ids (`naive`, not Go's `general`): Go translates with entity.LegacyParserID before "
                    "calling the port (plan v2.1 G-N2). Env: header.env unless the case sets `env`.")
    for pid in FORK_PARSER_IDS:
        h.case("%s, no config" % pid, chunk_method=pid, parser_config=None)
    h.case("audio, no config (F-SET-11)", chunk_method="audio", parser_config=None, deviation="F-SET-11")
    h.case("audio, with config (F-SET-11)", chunk_method="audio", parser_config={"chunk_token_num": 256},
           deviation="F-SET-11")
    h.case("general (Go id, untranslated)", chunk_method="general", parser_config=None,
           note="a Go port fed Go's id must translate first (G-N2)")
    h.case("None method -> naive", chunk_method=None, parser_config=None)
    h.case("empty method -> naive", chunk_method="", parser_config=None)
    h.case("naive, empty config", chunk_method="naive", parser_config={})
    h.case("naive, partial config", chunk_method="naive",
           parser_config={"chunk_token_num": 1024, "layout_recognize": "Docling", "toc_extraction": True})
    h.case("naive, raptor partial", chunk_method="naive", parser_config={"raptor": {"use_raptor": False}})
    h.case("naive, parent_child on with delimiter", chunk_method="naive",
           parser_config={"parent_child": {"use_parent_child": True, "children_delimiter": "\n\n"}})
    h.case("naive, parent_child on without delimiter", chunk_method="naive",
           parser_config={"parent_child": {"use_parent_child": True}})
    h.case("naive, parent_child empty dict", chunk_method="naive", parser_config={"parent_child": {}})
    h.case("naive, parent_child null", chunk_method="naive", parser_config={"parent_child": None})
    h.case("book, config without parent_child", chunk_method="book", parser_config={"layout_recognize": "Docling"})
    h.case("tag, config (no method defaults)", chunk_method="tag", parser_config={"chunk_token_num": 128})
    h.case("knowledge_graph, config", chunk_method="knowledge_graph", parser_config={"entity_types": ["x"]})
    h.case("naive, vision on with model", chunk_method="naive",
           parser_config={"enable_vision_rag": True, "vision_retrieval_id": "vis-model@inst@Provider",
                          "vision_sparse_mode": "off"})
    h.case("naive, ext kept as a key", chunk_method="naive", parser_config={"ext": {"ocr": {"mode": "auto"}}})
    h.case("naive, env unset", chunk_method="naive", parser_config=None, env={})
    h.case("naive, re-applied to its own output (backfill idempotence)", chunk_method="naive",
           parser_config=call_get_parser_config("naive", None))
    for name, pid, cfg in kb_shapes():
        h.case(name, chunk_method=pid, parser_config=cfg)
        h.case(name + " re-applied", chunk_method=pid, parser_config=call_get_parser_config(pid, cfg))

    h = helper("remap_dictionary_keys", ["api/utils/api_utils.py:remap_dictionary_keys"],
               lambda source_data, key_aliases=None: NS["remap_dictionary_keys"](source_data, key_aliases))
    h.case("dataset row", source_data={"id": "<kb>", "name": "ds", "parser_id": "naive", "embd_id": "emb@F",
                                       "chunk_num": 3, "doc_num": 1, "token_num": 9, "parser_config": {"a": 1}})
    h.case("custom aliases replace the default map", source_data={"parser_id": "naive", "a": 1},
           key_aliases={"a": "b"})
    h.case("empty aliases fall back to the default map", source_data={"parser_id": "naive"}, key_aliases={})
    h.case("empty row", source_data={})

    h = helper("_flatten_parser_config_ext", ["api/apps/services/dataset_api_service.py:_flatten_parser_config_ext"],
               lambda parser_config: NS["_flatten_parser_config_ext"](parser_config),
               note="mutates and returns its argument")
    h.case("None", parser_config=None)
    h.case("not a dict", parser_config=["a"])
    h.case("no ext", parser_config={"a": 1})
    h.case("ext flattened, overrides top level", parser_config={"a": 1, "ocr": {"mode": "auto"},
                                                                "ext": {"a": 2, "toc_extraction": True,
                                                                        "ocr": {"mode": "explicit"}}})
    h.case("ext not a dict is dropped", parser_config={"a": 1, "ext": ["x"]})
    h.case("ext null is dropped", parser_config={"a": 1, "ext": None})
    h.case("nested ext inside ext", parser_config={"ext": {"ext": {"b": 1}, "c": 2}})
    h.case("ext replaces raptor wholesale", parser_config={"raptor": {"use_raptor": True, "max_token": 256},
                                                           "ext": {"raptor": {"scope": "dataset"}}})
    h.case("raptor.ext aliases present in raptor removed", parser_config={
        "raptor": {"clustering_threshold": 0.2, "clustering_method": "gmm", "tree_builder": "raptor",
                   "ext": {"clustering_threshold": 0.1, "clustering_method": "ahc", "tree_builder": "psi",
                           "scope": "file", "other": 1}}})
    h.case("raptor.ext aliases absent from raptor kept", parser_config={"raptor": {"use_raptor": True,
                                                                                   "ext": {"scope": "file"}}})
    h.case("raptor.ext not a dict", parser_config={"raptor": {"scope": "file", "ext": "x"}})
    for name, pid, cfg in kb_shapes():
        h.case(name, parser_config=cfg)

    h = helper("_merge_parser_config", ["api/apps/services/dataset_api_service.py:_merge_parser_config"],
               lambda stored, incoming: NS["_merge_parser_config"](stored, incoming))
    h.case("stored None", stored=None, incoming={"a": 1})
    h.case("keys are never removed", stored={"a": 1, "b": {"c": 1, "d": 2}}, incoming={"b": {"c": 3}})
    h.case("legacy stored ext flattened", stored={"a": 1, "ext": {"a": 5, "toc_extraction": True}},
           incoming={"chunk_token_num": 256})
    h.case("incoming ext overrides stored top level", stored={"ocr": {"mode": "auto", "languages": []}},
           incoming={"ext": {"ocr": {"mode": "explicit", "languages": ["deu"]}}})
    h.case("stored raptor.ext aliases removed after merge", stored={
        "raptor": {"use_raptor": True, "ext": {"clustering_threshold": 0.1, "scope": "file"}}},
        incoming={"raptor": {"clustering_threshold": 0.3}})
    h.case("stored empty, incoming empty", stored={}, incoming={})

    def ds_block(req, kb):
        return call_dataset_block("update_dataset_parser_config_block", req, kb)

    h = helper("update_dataset parser_config block",
               ["api/apps/services/dataset_api_service.py:update_dataset (`if req.get(\"parser_config\"):`)"],
               ds_block,
               note="parent_child flattening (F-SET-5) then _merge_parser_config(kb.parser_config, incoming). "
                    "`req` stands for the validated partial dump; UI bodies are fed as sent (the validator's "
                    "RaptorConfig.normalize_legacy_fields runs before this block in the fork, F-b).")
    stored = call_get_parser_config("naive", None)
    pc_on = copy.deepcopy(stored)
    pc_on.update({"parent_child": {"use_parent_child": True, "children_delimiter": "\n\n"},
                  "children_delimiter": "\n\n", "enable_children": True})
    h.case("no parser_config: untouched", req={"name": "x"}, kb={"parser_config": stored})
    h.case("empty parser_config: untouched", req={"parser_config": {}}, kb={"parser_config": stored})
    h.case("parent_child absent over stored parent-child on (F-SET-5)", req={"parser_config": {"chunk_token_num": 256}},
           kb={"parser_config": pc_on})
    h.case("parent_child on", req={"parser_config": {"parent_child": {"use_parent_child": True,
                                                                      "children_delimiter": "\n\n"}}},
           kb={"parser_config": stored})
    h.case("parent_child on, no delimiter", req={"parser_config": {"parent_child": {"use_parent_child": True}}},
           kb={"parser_config": stored})
    h.case("parent_child off over stored on", req={"parser_config": {"parent_child": {"use_parent_child": False}}},
           kb={"parser_config": pc_on})
    h.case("parent_child null", req={"parser_config": {"parent_child": None}}, kb={"parser_config": stored})
    h.case("stored None", req={"parser_config": {"chunk_token_num": 256}}, kb={"parser_config": None})
    h.case("ext only", req={"parser_config": {"ext": {"toc_extraction": True, "ocr": {"mode": "explicit",
                                                                                      "languages": ["deu"],
                                                                                      "scan_policy": "auto"}}}},
           kb={"parser_config": stored})
    for ui_name, body in UI.items():
        if ui_name.startswith("dataset settings save"):
            h.case("UI: " + ui_name, req={"parser_config": body["parser_config"]}, kb={"parser_config": stored})
    for name, pid, cfg in kb_shapes():
        h.case(name + " <- UI defaults save",
               req={"parser_config": UI["dataset settings save, defaults (naive, no vision)"]["parser_config"]},
               kb={"parser_config": cfg})

    def chunk_block(req, kb):
        return call_dataset_block("update_dataset_chunk_method_block", req, kb)

    h = helper("update_dataset chunk-method block",
               ["api/apps/services/dataset_api_service.py:update_dataset (`if (chunk_method := ...)`)",
                "rag/utils/vision_rag.py:VISION_PARSER_CONFIG_KEYS"],
               chunk_block,
               note="`req.parser_id` is the dump's alias of chunk_method; ids are the fork's (G-N2: the UI echoes "
                    "`naive`, Go stores `general`)")
    vision_kb = copy.deepcopy(stored)
    vision_kb.update({"enable_vision_rag": True, "vision_retrieval_id": "vis-model@inst@Provider",
                      "vision_quantization": "int8", "artifact_enrichment_enabled": True, "layout_recognize": "Docling",
                      "toc_extraction": True})
    h.case("method change without parser_config keeps vision keys", req={"parser_id": "book"},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("method change with parser_config: config untouched", req={"parser_id": "book",
                                                                      "parser_config": {"chunk_token_num": 256}},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("same method, empty parser_config deleted", req={"parser_id": "naive", "parser_config": {}},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("no method, empty parser_config deleted", req={"parser_config": {}},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("same method echoed, config kept", req={"parser_id": "naive", "parser_config": {"a": 1}},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("switch to audio without parser_config (F-SET-11)", req={"parser_id": "audio"},
           kb={"parser_id": "naive", "parser_config": vision_kb}, deviation="F-SET-11")
    h.case("switch to audio with parser_config", req={"parser_id": "audio", "parser_config": {"a": 1}},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("switch to tag (no method defaults)", req={"parser_id": "tag"},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("stored Go id general, fork UI echoes naive (untranslated)", req={"parser_id": "naive"},
           kb={"parser_id": "general", "parser_config": vision_kb},
           note="the fork compares raw ids: untranslated, the echo reads as a change (G-N2); Go compares in the "
                "fork's vocabulary")
    h.case("stored config None", req={"parser_id": "qa"}, kb={"parser_id": "naive", "parser_config": None})
    for name, pid, cfg in kb_shapes():
        other = "book" if pid == "naive" else "naive"
        h.case(name + " -> " + other, req={"parser_id": other}, kb={"parser_id": pid, "parser_config": cfg})

    h = helper("VISION_PARSER_CONFIG_KEYS", ["rag/utils/vision_rag.py:VISION_PARSER_CONFIG_KEYS"],
               lambda: NS["VISION_PARSER_CONFIG_KEYS"], note="a frozenset, recorded sorted")
    h.case("value")

    h = helper("merge_document_parser_config",
               ["api/apps/services/document_api_service.py:merge_document_parser_config"],
               lambda existing, submitted, validated_ext=None: NS["merge_document_parser_config"](
                   existing, submitted, validated_ext))
    h.case("existing None", existing=None, submitted={"a": 1})
    h.case("submitted None", existing={"a": 1}, submitted=None)
    h.case("ext merged top level and kept as a key", existing={"a": 1, "ocr_override": {"mode": "auto"}},
           submitted={"b": 2, "ext": {"ocr_override": {"mode": "explicit", "languages": ["deu"]}}},
           validated_ext={"ocr_override": {"mode": "explicit", "languages": ["deu"]}})
    h.case("ext wins over the same submitted key", existing={}, submitted={"a": 1, "ext": {"a": 2}},
           validated_ext={"a": 2})
    h.case("nested merge keeps stored knobs", existing={"raptor": {"use_raptor": True, "max_token": 256}},
           submitted={"raptor": {"max_token": 512}})
    h.case("UI dialog body over a naive snapshot", existing=naive_snapshot(),
           submitted=UI["chunk dialog submit, unchanged naive, inherit OCR"]["parser_config"],
           validated_ext=UI["chunk dialog submit, unchanged naive, inherit OCR"]["parser_config"]["ext"])

    h = helper("DocumentService.update_parser_config (pure part)",
               ["api/db/services/document_service.py:DocumentService.update_parser_config"],
               call_update_parser_config,
               note="the row read/write and LookupError are cut (header.cuts); `written` false = the early return")
    h.case("empty config: no write", stored={"a": 1}, config={})
    h.case("None config: no write", stored={"a": 1}, config=None)
    h.case("nested merge, new keys added", stored={"a": 1, "raptor": {"use_raptor": True, "max_token": 256}},
           config={"b": 2, "raptor": {"max_token": 512}})
    h.case("config without raptor deletes the stored raptor", stored={"a": 1, "raptor": {"use_raptor": True}},
           config={"a": 2})
    h.case("config with empty raptor deletes the stored raptor", stored={"raptor": {"use_raptor": True}},
           config={"raptor": {}})
    h.case("scalar over dict", stored={"ocr": {"mode": "auto"}}, config={"ocr": "auto"})
    h.case("dict over scalar", stored={"ocr": "auto"}, config={"ocr": {"mode": "auto"}})
    h.case("stored without raptor, config without raptor", stored={"a": 1}, config={"a": 2})

    h = helper("_normalize_legacy_raptor_config",
               ["api/apps/restful_apis/document_api.py:_normalize_legacy_raptor_config"], call_raptor_normalise,
               note="runs on the raw PATCH body before validation; returns None, output is the body after")
    h.case("no parser_config", req={"name": "x"})
    h.case("raptor not a dict", req={"parser_config": {"raptor": None}})
    h.case("threshold only", req={"parser_config": {"raptor": {"threshold": 0.2}}})
    h.case("threshold and clustering_threshold: canonical kept", req={"parser_config": {
        "raptor": {"threshold": 0.2, "clustering_threshold": 0.3}}})
    h.case("ext aliases lifted when absent", req={"parser_config": {"raptor": {
        "ext": {"clustering_threshold": 0.2, "clustering_method": "ahc", "tree_builder": "psi", "scope": "dataset",
                "other": 1}}}})
    h.case("ext alias present in raptor: canonical wins, ext entry dropped", req={"parser_config": {"raptor": {
        "clustering_method": "gmm", "ext": {"clustering_method": "ahc"}}}})
    h.case("ext not a dict", req={"parser_config": {"raptor": {"ext": ["x"], "scope": "file"}}})
    h.case("ext null", req={"parser_config": {"raptor": {"ext": None, "threshold": 0.1}}})
    h.case("UI dialog body", req=UI["chunk dialog submit, unchanged naive, inherit OCR"])

    h = helper("_parser_config_compilation_template_group_ids",
               ["rag/svr/task_executor_refactor/chunk_post_processor.py:_parser_config_compilation_template_group_ids"],
               lambda parser_config: NS["_parser_config_compilation_template_group_ids"](parser_config))
    h.case("string", parser_config={"compilation_template_group_id": " g1 "})
    h.case("list with duplicates, blanks, non-strings", parser_config={
        "compilation_template_group_id": ["g2", " g1", "g2", "", 3, None, "g1 "]})
    h.case("null", parser_config={"compilation_template_group_id": None})
    h.case("int", parser_config={"compilation_template_group_id": 5})
    h.case("ext form", parser_config={"ext": {"compilation_template_group_id": ["g1"]}})
    h.case("top level wins over ext", parser_config={"compilation_template_group_id": [],
                                                    "ext": {"compilation_template_group_id": ["g1"]}})
    h.case("absent", parser_config={"a": 1})
    h.case("not a dict", parser_config=None)

    h = helper("_normalize_parser_config_compilation_template_group_ids",
               ["api/apps/restful_apis/document_api.py:_normalize_parser_config_compilation_template_group_ids"],
               call_template_normalise, note="returns `touched`; normalises in place")
    h.case("absent: untouched", parser_config={"a": 1})
    h.case("string to list", parser_config={"compilation_template_group_id": "g1"})
    h.case("duplicates removed", parser_config={"compilation_template_group_id": ["g1", "g1", " g2 "]})
    h.case("ext only: top level and ext both set", parser_config={"ext": {"compilation_template_group_id": "g1"}})
    h.case("both: top level wins, ext rewritten", parser_config={"compilation_template_group_id": ["g2"],
                                                                "ext": {"compilation_template_group_id": "g1"}})
    h.case("not a dict", parser_config="x")

    h = helper("_compilation_template_group_id_changed",
               ["api/apps/restful_apis/document_api.py:_compilation_template_group_id_changed"],
               lambda old_config, new_config: NS["_compilation_template_group_id_changed"](old_config, new_config))
    h.case("absent vs empty list", old_config={}, new_config={"compilation_template_group_id": []})
    h.case("string vs equal list", old_config={"compilation_template_group_id": "g1"},
           new_config={"compilation_template_group_id": ["g1"]})
    h.case("same ids reordered", old_config={"compilation_template_group_id": ["g1", "g2"]},
           new_config={"compilation_template_group_id": ["g2", "g1"]})
    h.case("added id", old_config={"compilation_template_group_id": ["g1"]},
           new_config={"compilation_template_group_id": ["g1", "g2"]})
    h.case("duplicates only", old_config={"compilation_template_group_id": ["g1"]},
           new_config={"compilation_template_group_id": ["g1", "g1"]})
    h.case("legacy ext vs top level", old_config={"ext": {"compilation_template_group_id": ["g1"]}},
           new_config={"compilation_template_group_id": ["g1"]})

    h = helper("normalize_ocr_config", ["rag/utils/ocr_config.py:normalize_ocr_config"],
               lambda config: NS["normalize_ocr_config"](config))
    h.case("None", config=None)
    h.case("explicit", config={"mode": "explicit", "languages": ["deu"], "scan_policy": "force"})
    h.case("case and whitespace", config={"mode": " AUTO ", "languages": [" deu ", "deu", "", 5], "scan_policy": "NEVER"})
    h.case("unknown values fall back", config={"mode": "x", "languages": "deu", "scan_policy": "x"})
    h.case("inherit kept", config={"mode": "inherit"})

    h = helper("document_ocr_override_changed", ["rag/utils/ocr_config.py:document_ocr_override_changed"],
               lambda old_parser_config, submitted_parser_config: NS["document_ocr_override_changed"](
                   old_parser_config, submitted_parser_config),
               note="the PATCH passes the MERGED config as `submitted`; absent == inherit")
    inherit = {"mode": "inherit", "languages": [], "scan_policy": "auto"}
    explicit = {"mode": "explicit", "languages": ["deu"], "scan_policy": "auto"}
    h.case("not submitted", old_parser_config={"ocr_override": explicit}, submitted_parser_config={"a": 1})
    h.case("absent -> inherit", old_parser_config={}, submitted_parser_config={"ocr_override": inherit})
    h.case("absent -> null", old_parser_config={}, submitted_parser_config={"ocr_override": None})
    h.case("absent -> auto", old_parser_config={}, submitted_parser_config={"ocr_override": {"mode": "auto"}})
    h.case("inherit -> explicit", old_parser_config={"ocr_override": inherit},
           submitted_parser_config={"ocr_override": explicit})
    h.case("explicit -> same explicit", old_parser_config={"ocr_override": explicit},
           submitted_parser_config={"ocr_override": dict(explicit)})
    h.case("explicit -> explicit other language", old_parser_config={"ocr_override": explicit},
           submitted_parser_config={"ocr_override": dict(explicit, languages=["fra"])})
    h.case("auto -> auto with defaults spelled out", old_parser_config={"ocr_override": {"mode": "auto"}},
           submitted_parser_config={"ocr_override": {"mode": "AUTO", "languages": [], "scan_policy": "auto"}})
    h.case("old not a dict", old_parser_config=None, submitted_parser_config={"ocr_override": explicit})
    h.case("submitted not a dict", old_parser_config={}, submitted_parser_config=["ocr_override"])

    h = helper("turn2jsonschema", ["common/metadata_utils.py:turn2jsonschema", "common/metadata_utils.py:metadata_schema",
                                   "common/metadata_utils.py:_is_json_schema", "common/metadata_utils.py:_is_metadata_list"],
               lambda obj: NS["turn2jsonschema"](obj),
               note="document list (document_api.py:936-937) calls it only when parser_config.metadata is truthy")
    h.case("UI empty schema dict", obj={"type": "object", "properties": {}, "additionalProperties": False})
    h.case("$schema dict", obj={"$schema": "x", "a": 1})
    h.case("metadata list", obj=[{"key": "k1", "description": "d1", "enum": ["a", "b"]},
                                 {"key": "k2", "descriptions": "d2"}, {"key": "k3", "enum": []},
                                 {"key": "k4", "enum": None, "description": None}])
    h.case("list item without key", obj=[{"key": "k1"}, {"description": "d"}])
    h.case("auto_metadata_config fields (name, not key)", obj=[{"name": "k1", "type": "string", "description": "d",
                                                               "examples": None, "restrict_values": False}])
    h.case("non-schema dict", obj={"a": 1})
    h.case("empty list", obj=[])
    h.case("enum not a list", obj=[{"key": "k1", "enum": "a"}])
    for name, pid, cfg in kb_shapes():
        if cfg.get("metadata"):
            h.case(name, obj=cfg["metadata"])
    for name, pid, cfg in doc_shapes():
        if cfg.get("metadata"):
            h.case(name, obj=cfg["metadata"])

    h = helper("graphrag_effective_limits",
               ["api/apps/services/dataset_api_service.py:_graphrag_effective_limits",
                "api/apps/services/dataset_api_service.py:_deployment_limit", "rag/graphrag/config.py (module)"],
               call_graphrag,
               note="dataset GET's top-level graphrag_effective_limits for the owner tenant; `tenant` and `model` "
                    "are the database/model-registry fixtures, `calls` what the fork asked them")
    tenant = {"found": True, "llm_id": "tenant-chat@inst@Provider"}
    model = {"max_tokens": 128000}
    h.case("llm_id in config", parser_config={"llm_id": "chat@inst@Provider"}, tenant=tenant, model=model)
    h.case("llm_id from the tenant", parser_config={}, tenant=tenant, model=model)
    h.case("parser_config None", parser_config=None, tenant=tenant, model=model)
    h.case("no llm_id anywhere", parser_config={"llm_id": " "}, tenant={"found": True, "llm_id": ""}, model=model)
    h.case("tenant not found", parser_config={}, tenant={"found": False, "llm_id": ""}, model=model)
    h.case("model lookup raises", parser_config={"llm_id": "gone@inst@Provider"}, tenant=tenant,
           model={"raise": "model not found"})
    h.case("max_tokens 0", parser_config={"llm_id": "chat@inst@Provider"}, tenant=tenant, model={"max_tokens": 0})
    h.case("max_tokens missing", parser_config={"llm_id": "chat@inst@Provider"}, tenant=tenant, model={})
    h.case("manual graphrag limits", parser_config={"llm_id": "chat@inst@Provider", "graphrag": {
        "entity_extract_context_window_tokens": 32000, "entity_extract_max_completion_tokens": 2000,
        "entity_extract_max_prompt_tokens": 20000, "entity_extract_max_concurrent_requests": 64,
        "entity_extract_max_parallel_documents": 2}}, tenant=tenant, model=model)
    h.case("auto graphrag limits", parser_config={"llm_id": "chat@inst@Provider", "graphrag": {
        "entity_extract_max_completion_tokens": 0, "entity_extract_max_prompt_tokens": 0,
        "entity_extract_max_concurrent_requests": 0, "entity_extract_max_parallel_documents": 0}},
        tenant=tenant, model={"max_tokens": 8192})
    h.case("graphrag values of other types", parser_config={"llm_id": "chat@inst@Provider", "graphrag": {
        "entity_extract_context_window_tokens": "4096", "entity_extract_max_completion_tokens": None,
        "entity_extract_max_prompt_tokens": -5, "entity_extract_max_concurrent_requests": 2.7}},
        tenant=tenant, model=model)
    h.case("graphrag null", parser_config={"llm_id": "chat@inst@Provider", "graphrag": None}, tenant=tenant,
           model=model)
    h.case("env unset", parser_config={"llm_id": "chat@inst@Provider"}, tenant=tenant, model=model, env={})
    h.case("env invalid", parser_config={"llm_id": "chat@inst@Provider"}, tenant=tenant, model=model,
           env={"MAX_CONCURRENT_CHATS": "x", "MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK": "0"})
    for name, pid, cfg in kb_shapes():
        h.case(name, parser_config=cfg, tenant=tenant, model=model)

    def patch_case(h, name, stored, req, doc=None, reset_refuses=False, note=None):
        """Deviations are read from what the fork did, not from the request."""
        h.case(name, note=note, stored=stored, doc=doc or {"parser_id": "naive"}, req=req,
               reset_refuses=reset_refuses)
        entry, deviations = h.cases[-1], []
        if DEFAULTS_CALLS:
            deviations.append("F-SET-1")
        if entry.get("exception") == {"type": "KeyError", "str": "'audio'"}:
            deviations.append("F-SET-11")
        out = entry.get("output")
        if out and out["return"] == REFUSAL:
            names = [c["call"] for c in out["calls"]]
            if "DocumentService.update_parser_config" in names[:names.index("reset_document_for_reparse")]:
                deviations.append("F-SET-10")
        if deviations:
            entry["deviation"] = ", ".join(deviations)

    h = helper("update_chunk_method", ["api/apps/services/document_api_service.py:update_chunk_method"],
               call_update_chunk_method,
               note="`calls` are the reset and DocumentService.update_parser_config calls; stored_after is the row")
    snap = naive_snapshot()
    docling_vision = dict(copy.deepcopy(snap), layout_recognize="Docling", enable_vision_rag=True,
                          vision_retrieval_id="vis-model@inst@Provider", chunk_token_num=1024)
    patch_case(h, "same method, no parser_config (F-SET-1)", docling_vision, {"chunk_method": "naive"})
    patch_case(h, "method change, no parser_config (F-SET-1)", docling_vision, {"chunk_method": "book"})
    patch_case(h, "method change with parser_config: reset only", docling_vision,
               {"chunk_method": "book", "parser_config": {"chunk_token_num": 256}})
    patch_case(h, "same method, case differs", docling_vision, {"chunk_method": "Naive", "parser_config": {"a": 1}})
    patch_case(h, "same method, document on a pipeline", docling_vision,
               {"chunk_method": "naive", "parser_config": {"a": 1}}, doc={"parser_id": "naive", "pipeline_id": "p1"})
    patch_case(h, "method change, reset refuses", docling_vision, {"chunk_method": "book"}, reset_refuses=True)
    patch_case(h, "switch to tag, no parser_config: raptor deleted (F-SET-1)", docling_vision, {"chunk_method": "tag"})
    patch_case(h, "switch to audio, no parser_config (F-SET-1, F-SET-11)", docling_vision,
               {"chunk_method": "audio"})

    h = helper("document PATCH config path",
               ["api/apps/restful_apis/document_api.py:update_document (normaliser, parser_config block, reparse block)",
                "api/apps/services/document_api_service.py:update_chunk_method"],
               call_document_patch,
               note="the fork route's config path in its order: _normalize_legacy_raptor_config(raw body); "
                    "[validation, F-b]; parser_config block (merge, enrichment reset, ocr_override and template-group "
                    "change, write, backfill trigger); reparse block (pipeline_id / chunk_method / config-triggered "
                    "reset). `doc` is the row before the PATCH; `reset_refuses` the fixture for an active parse")
    dialog = UI["chunk dialog submit, unchanged naive, inherit OCR"]
    for ui_name, body in UI.items():
        if ui_name.startswith(("chunk dialog", "enrichment")):
            patch_case(h, "UI: " + ui_name, snap, body)
    patch_case(h, "ocr_override absent -> explicit", snap,
               {"parser_config": {"ocr_override": {"mode": "explicit", "languages": ["deu"], "scan_policy": "auto"}}})
    patch_case(h, "ocr_override absent -> inherit", snap,
               {"parser_config": {"ocr_override": {"mode": "inherit", "languages": [], "scan_policy": "auto"}}})
    patch_case(h, "ocr_override absent -> auto via ext", snap,
               {"parser_config": {"ext": {"ocr_override": {"mode": "auto", "languages": [], "scan_policy": "auto"}}}})
    explicit_doc = dict(copy.deepcopy(snap), ocr_override={"mode": "explicit", "languages": ["deu"],
                                                           "scan_policy": "auto"})
    patch_case(h, "ocr_override explicit -> not submitted", explicit_doc, {"parser_config": {"chunk_token_num": 256}})
    patch_case(h, "ocr_override explicit -> inherit", explicit_doc,
               {"parser_config": {"ocr_override": {"mode": "inherit", "languages": [], "scan_policy": "auto"}}})
    patch_case(h, "ocr_override explicit -> null", explicit_doc, {"parser_config": {"ocr_override": None}})
    patch_case(h, "ocr_override change with same chunk_method", snap,
               {"chunk_method": "naive", "parser_config": {"ocr_override": {"mode": "auto", "languages": [],
                                                                            "scan_policy": "force"}}})
    patch_case(h, "ocr_override change with method change", snap,
               {"chunk_method": "book", "parser_config": {"ocr_override": {"mode": "auto", "languages": [],
                                                                           "scan_policy": "force"}}})
    patch_case(h, "ocr_override change, reset refuses (F-SET-10)", snap,
               {"parser_config": {"ocr_override": {"mode": "explicit", "languages": ["deu"], "scan_policy": "auto"}}},
               reset_refuses=True)
    patch_case(h, "template group list", snap, {"parser_config": {"compilation_template_group_id": ["g1", "g2"]}})
    patch_case(h, "template group string", snap, {"parser_config": {"compilation_template_group_id": "g1"}})
    grouped = dict(copy.deepcopy(snap), compilation_template_group_id=["g1", "g2"])
    patch_case(h, "template group duplicates of the stored ids", grouped,
               {"parser_config": {"compilation_template_group_id": ["g1", "g2", "g1"]}})
    patch_case(h, "template group reordered", grouped,
               {"parser_config": {"compilation_template_group_id": ["g2", "g1"]}})
    patch_case(h, "template group via ext", snap, {"parser_config": {"ext": {"compilation_template_group_id": "g3"}}})
    patch_case(h, "legacy raptor threshold in the body", snap,
               {"parser_config": {"raptor": {"threshold": 0.3, "ext": {"scope": "dataset"}}}})
    patch_case(h, "no raptor in the body keeps the stored raptor", snap, {"parser_config": {"chunk_token_num": 256}})
    patch_case(h, "enrichment reset keys", dict(copy.deepcopy(snap), artifact_enrichment_enabled=False,
                                                artifact_enrichment_vlm_model="vlm@inst@Provider",
                                                layout_recognize="Docling"),
               {"parser_config_reset_keys": ["artifact_enrichment_enabled", "layout_recognize"]},
               note="the keys are removed from the merged dict only: update_parser_config re-reads the row and its "
                    "dfs_update never deletes, so the stored row keeps them (candidate fork defect, Gate F-a report)")
    patch_case(h, "pipeline_id set", snap, {"pipeline_id": "p1", "chunk_method": "naive"})
    patch_case(h, "pipeline_id empty clears", snap, {"pipeline_id": ""}, doc={"parser_id": "naive", "pipeline_id": "p1"})
    patch_case(h, "chunk_method only, same method (F-SET-1)", dict(copy.deepcopy(snap), layout_recognize="Docling",
                                                                   enable_vision_rag=True,
                                                                   vision_retrieval_id="vis-model@inst@Provider"),
               {"chunk_method": "naive"})
    patch_case(h, "chunk_method only, switch to book (F-SET-1)", snap, {"chunk_method": "book"})
    patch_case(h, "chunk_method only, switch to resume (F-SET-1)", snap, {"chunk_method": "resume"})
    patch_case(h, "chunk_method only, switch to audio (F-SET-1, F-SET-11)", snap, {"chunk_method": "audio"})
    patch_case(h, "chunk_method with empty parser_config: the merged config is written, no defaults", snap,
               {"chunk_method": "naive", "parser_config": {}},
               note="`{}` validates to a (truthy) model, so the config block replaces req.parser_config with the "
                    "non-empty merged config and update_chunk_method writes no method defaults")
    patch_case(h, "stored config empty, chunk_method with empty parser_config (F-SET-1)", {},
               {"chunk_method": "naive", "parser_config": {}})
    patch_case(h, "empty parser_config, no method", snap, {"parser_config": {}})
    patch_case(h, "no parser_config, no method", snap, {"name": "renamed"})
    patch_case(h, "stored config empty", {}, dialog)
    for name, pid, cfg in doc_shapes():
        patch_case(h, name + " <- UI dialog", cfg, dict(copy.deepcopy(dialog), chunk_method=pid),
                   doc={"parser_id": pid})
    for name, pid, cfg in list(doc_shapes())[:10]:
        patch_case(h, name + " <- chunk_method only (F-SET-1)", cfg, {"chunk_method": pid}, doc={"parser_id": pid})
    return helpers


def main():
    extract()
    helpers = build()
    sources = sorted({e["file"] for e in EXTRACTED.values()})
    out = {
        "header": {
            "generator": "vision_sidecar/harness/gen_fork_settings_golden.py",
            "manifest_source_head": json.loads(MANIFEST.read_text())["source_head"],
            "sources": {rel: MANIFEST_FILES[rel]["sha256"] for rel in sources},
            "extracted": EXTRACTED,
            "cuts": CUTS,
            "env": {"values": PRODUCTION_ENV,
                    "origin": "production ragflow_test read-only env, 2026-10-08 (VISION_SPARSE_* drive "
                              "get_parser_config's sparse defaults; MAX_CONCURRENT_* _deployment_limit)"},
            "corpus": {"file": "vision_sidecar/testdata/fork_settings_corpus.json",
                       "sha256": sha256(CORPUS.read_bytes()), "synthetic_values": SYNTHETIC},
            "deviations": DEVIATIONS,
            "parser_ids": "every input uses the fork's parser ids (naive, not general); see the "
                          "get_parser_config `general` case",
            "reset_refusal_fixture": REFUSAL,
        },
        "helpers": {h.name: {"sources": h.sources, "note": h.note, "cases": h.cases} for h in helpers},
    }
    sys.stdout.write(json.dumps(out, indent=1, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
