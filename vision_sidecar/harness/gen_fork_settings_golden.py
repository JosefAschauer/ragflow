"""Fork settings goldens for the Go ports (Gate F, slice F-a; plan v2 F2, v2.1-v2.3; review_f_a.md fixes).

Prints testdata/fork_settings_golden.json: per helper a list of cases (fields: header `case_fields`). The Go ports
(slice F-c) assert equality against that file; test_fork_settings_golden.py regenerates it and diffs.

How the fork's code runs here (review round 1 F11): nothing of the vendored tree is imported. Each helper's SOURCE is
cut by `ast` from the vendored file, whose sha256 must equal manifest.json first, and executed in one namespace whose
only outside names are stdlib objects and the stubs below. Statements are taken verbatim (line spans, dedented); a
helper that also touches the database or a store contributes only its pure statements, the cut ones are asserted by
their exact text (CUTS) so a vendored change to them fails generation. Blocks taken out of a route are asserted to
stand next to each other where the route runs them back to back. The generator is stdlib-only.

Stubs (the only crossings):
* `os`: an object whose `environ` is PRODUCTION_ENV (read-only `env` of production's ragflow_test, 2026-10-08), so
  `get_parser_config`'s sparse defaults and `_deployment_limit` see production's values, never this process's env.
  A case may override it (`env` in its input).
* `logging`: no-op, except that `logging.exception` collects a harness error the fork's own `except` swallowed.
* local `from ... import` statements inside extracted bodies resolve to the extracted objects only (IMPORTS);
  any other import raises.
* `RetCode`, `TaskStatus`, `FileType`, `FILE_NAME_LEN_LIMIT`: the vendored constants, read by `ast`.
* DocumentService: `update_parser_config` = its extracted pure part (`merge_parser_config`: merge, explicit raptor
  clear, `remove_keys`) applied to an in-memory row that is re-read (deep-copied) per call as the fork re-reads the
  row; `apply_enrichment_override_reset`, `_ENRICHMENT_CONFIG_KEYS`
  and `trigger_enrichment_backfill_on_config_change` extracted; the trigger's row re-read is the row after the write
  (or a per-case fixture) and `_maybe_queue_artifact_enrichment` is recorded, not run; `query` (duplicate names) and
  `get_by_kb_id` (propagation) are fixtures; `reparse_blocked` and `reset_document_for_reparse` are recorded, their
  refusal a per-case fixture. TenantService / model lookup for `_graphrag_effective_limits` and KnowledgebaseService
  for `apply_kb` are per-case fixtures. The vision store decision's counts and schema read (`_vision_save_decision`)
  are cut: `_vision_change_decision` runs on per-case counts and `has_global`.
* The reset's carried config write (RC-120, fork inv-232): a successful reset whose carried `parser_config` or
  `remove_keys` is truthy applies it to the row as `_write_reset_fields` does (`merge_parser_config`, extracted) and is
  recorded as an argument-less `DocumentService.update_parser_config` call right after the reset record; the reset
  record carries no config. An empty carry and a refused reset record and write nothing more. This is the one
  recording convention of the generator: the call and its effect are the fork's, recorded where the reset makes it.
* `update_doc_req` (the validated `UpdateDocumentReq`) is modelled from the raw body: `parser_config` is an object
  whose `ext` is the body's `parser_config.ext` (or {}) when the body carries a `parser_config` dict, else None.
  Validation itself (pydantic, RaptorConfig/ParserConfig validators) belongs to the validator worker (slice F-b);
  route-path cases whose input the fork's request model refuses are tagged `validated: false`.

Harness errors (F-a review finding 6): a case records an exception only when it declares the class (`raises`) and the
exception is the fork's own. NameError and ImportError (a name or module the stubs lack), an exception raised in
harness code, an AttributeError on a stub object, and a call a stub does not fit (stubs are variadic and bind the fork
callee's signature in a harness frame, `checked`) stop generation, also when the fork's own
`except Exception: logging.exception(...)` swallowed it.

Lab rules (F-a review findings 3, 4, 7): every case also runs under all lab rules of DEVIATIONS. A case whose result
they change carries `lab_output` and is marked with every rule that changes it alone or whose removal changes the
all-rules result; a case they do not change carries no mark. The r34 re-vendor (fork e2261192e) retired every
earlier rule, the RC-267 re-vendor retired RC-120 (the fork's reset now carries the config write). Active rules
(DEVIATIONS): RC-333 (the lab refuses a stage raise on a collection with points whatever its schema) and RC-538 (Go's
update_chunk_method port carries only the method defaults in its reset). A route case whose lab journal no rule
produces is a declared journal (DECLARED_JOURNALS: RC-539, RC-540): its `lab_output` is the fork's output with only
`calls` replaced, and generation stops unless the journals differ in the declared kind only.

Run: python -B harness/gen_fork_settings_golden.py > testdata/fork_settings_golden.json (host or lab runtime).
"""
import __future__
import ast
import asyncio
import builtins
import concurrent.futures
import copy
import dataclasses
import functools
import hashlib
import inspect
import json
import math
import pathlib
from pathlib import Path
import re
import sys
import textwrap
import types

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
VENDOR = SIDECAR / "vendor"
MANIFEST = SIDECAR / "manifest.json"
CORPUS = SIDECAR / "testdata" / "fork_settings_corpus.json"
ANNOTATIONS = __future__.annotations.compiler_flag  # signatures are not evaluated

PRODUCTION_ENV = {
    "VISION_SPARSE_MODE": "sentence_transformers",
    "VISION_SPARSE_MODEL": "naver/splade-v3-distilbert",
    "MAX_CONCURRENT_CHATS": "32",
    "MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK": "32",
}

FORK_PARSER_IDS = ["naive", "qa", "tag", "resume", "manual", "table", "paper", "book", "laws", "presentation", "one",
                   "knowledge_graph", "email", "picture"]

# The lab rules. Retired at the r34 re-vendor to fork e2261192e (inv-180..183), each superseded by the target:
# F-SET-1 (update_chunk_method merges deep_merge(defaults, flatten(stored)): stored keys win, nested defaults added,
# `ext` folded and removed), F-SET-10 (reparse_blocked before the first write), F-SET-11 (`audio` gets the base
# defaults; an unknown method is ValueError), F-SET-12 (update_parser_config's remove_keys deletes the reset keys
# from the row), F-SET-13 (only an explicitly cleared `raptor` deletes the stored one). The Go ports follow the fork.
# RC-120 retired with the RC-267 re-vendor (fork inv-232: every reset runs first and carries the config write).
DEVIATIONS = {
    "RC-333": {
        "fork": "_vision_change_decision refuses a raise of the effective stages to 3 on a collection with points only "
                "when the collection lacks the global vector (has_global false), with its own text, and allows it in "
                "place when the collection has the vector",
        "lab": "register RC-333: the raise is refused whatever the collection's schema (points indexed with 2 stages "
               "carry no global vector), with the lab text (lab refusal fork_vision_settings_stages_points)",
    },
    "RC-538": {
        "fork": "update_chunk_method's reset carries the config write: the method defaults, or the PATCH's merged "
                "parser_config the route passes (carry_config)",
        "lab": "register RC-538, the port boundary: Go's update_chunk_method port (chunkMethodSteps) plans only the "
               "method-defaults write; the PATCH's merged config is PlanDocumentPatch's write, so the port's reset "
               "carries only the defaults and the row keeps its config (the route cases are equal)",
    },
}
RULES = tuple(sorted(DEVIATIONS))
LAB = set()  # the lab rules active in the current run

# Declared journals: a route case whose lab journal is not a lab rule's result. `lab_output` is the fork's output
# with only `calls` replaced by the declared journal (Go's records), so `return` and `stored_after` stay the fork's.
# `kind` fixes the only difference allowed: "pure call" (the effectful calls are the fork's; only get_parser_config
# records differ) or "no-op write" (the effectful calls are the fork's plus DocumentService.update_parser_config
# records; get_parser_config records the same multiset).
DECLARED_JOURNALS = {
    "RC-539": {
        "fork": "the PATCH refused by reparse_blocked returns before update_chunk_method computes the method defaults",
        "lab": "register RC-539: Go computes the method defaults at plan time (chunkMethodSteps), so a refused "
               "PATCH has one more get_parser_config, a pure call",
        "kind": "pure call",
        "cases": {"document PATCH config path": {
            "chunk_method only, switch to book, reparse blocked": [
                {"call": "get_parser_config", "chunk_method": "book"}, {"call": "reparse_blocked", "refused": True}]}},
    },
    "RC-540": {
        "fork": "a present but empty parser_config merges to an empty config: the reset carries no write "
                "(_write_reset_fields writes only when parser_config or remove_keys is truthy)",
        "lab": "register RC-540: PlanDocumentPatch plans the merged-config write whenever parser_config is a present "
               "map, so Go records one more DocumentService.update_parser_config, a write of the empty merge that "
               "changes nothing",
        "kind": "no-op write",
        "cases": {"document PATCH config path": {
            "stored config empty, method switch with an empty parser_config": [
                {"call": "get_parser_config", "chunk_method": "book"}, {"call": "reparse_blocked"},
                {"call": "reset_document_for_reparse", "parser_id": "book", "pipeline_id": ""},
                {"call": "DocumentService.update_parser_config"}, {"call": "DocumentService.update_parser_config"}],
            "pipeline_id with an empty parser_config over a stored empty config": [
                {"call": "reparse_blocked"}, {"call": "reset_document_for_reparse", "pipeline_id": "p1"},
                {"call": "DocumentService.update_parser_config"}]}},
    },
}
DECLARED_USED = set()  # (id, helper, case) the cases consumed


def is_defaults_call(call):
    return call.get("call") == "get_parser_config"


def check_declared_journal(where, kind, fork_calls, journal):
    """Stop generation unless `journal` differs from the fork's calls exactly as `kind` allows."""
    if journal == fork_calls:
        raise SystemExit("%s: the declared journal equals the fork's" % where)
    effects = [c for c in journal if not is_defaults_call(c)]
    fork_effects = [c for c in fork_calls if not is_defaults_call(c)]
    defaults = sorted(json.dumps(c, sort_keys=True) for c in journal if is_defaults_call(c))
    fork_defaults = sorted(json.dumps(c, sort_keys=True) for c in fork_calls if is_defaults_call(c))
    if kind == "pure call":
        ok = effects == fork_effects
    elif kind == "no-op write":
        # The fork's effectful calls in their order, a subsequence of the journal's; every journal call left
        # over is the argument-less write record (so the fork's own write keeps its position).
        write = {"call": "DocumentService.update_parser_config"}
        rest = iter(effects)
        ok = (defaults == fork_defaults and len(effects) > len(fork_effects)
              and all(any(c == f for c in rest) for f in fork_effects)
              and [c for c in effects if c != write] == [c for c in fork_effects if c != write])
    else:
        raise SystemExit("%s: unknown declared kind %r" % (where, kind))
    if not ok:
        raise SystemExit("%s: the declared journal differs from the fork's beyond a %s" % (where, kind))


class FixtureError(Exception):
    """Raised on purpose by a per-case fixture (a failing store or listing)."""


HARNESS_FAULTS = []  # harness errors the fork's own `except Exception` swallowed in the current run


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
        if entry is None or entry["sha256"] != sha256(blob):
            raise SystemExit("vendored file %s does not match manifest.json" % rel)
        text = blob.decode("utf-8")
        SOURCES[rel] = (text, ast.parse(text, filename=rel))
    return SOURCES[rel]


def segment(rel, node):
    """The node's verbatim source lines, dedented."""
    text, _ = source(rel)
    return textwrap.dedent("".join(text.splitlines(keepends=True)[node.lineno - 1:node.end_lineno]))


def stmt_text(rel, node):
    return segment(rel, node).strip()


def if_test(rel, node):
    return ast.get_source_segment(source(rel)[0], node.test) if isinstance(node, ast.If) else None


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
    hits = [(i, n) for i, n in enumerate(func.body) if if_test(rel, n) == test_text]
    if len(hits) != 1:
        raise SystemExit("expected one `if %s:` in %s, found %d" % (test_text, func.name, len(hits)))
    return hits[0]


def stmt_index(rel, func, text):
    """The index of the top-level statement of `func` whose text is exactly `text`."""
    hits = [i for i, n in enumerate(func.body) if stmt_text(rel, n) == text]
    if len(hits) != 1:
        raise SystemExit("expected one `%s` in %s, found %d" % (text, func.name, len(hits)))
    return hits[0]


def expect(rel, node, text, what):
    if stmt_text(rel, node) != text:
        raise SystemExit("%s changed:\n%s" % (what, stmt_text(rel, node)))


NS = {"__name__": "fork_settings_extract"}
IMPORTS = {}  # module -> {name: object}, the only imports extracted code may perform


def _import(name, globals=None, locals=None, fromlist=(), level=0):
    if level == 0 and fromlist and name in IMPORTS and set(fromlist) <= set(IMPORTS[name]):
        return types.SimpleNamespace(**IMPORTS[name])
    raise ImportError("extracted fork code imported %s %s, which this harness does not provide" % (name, fromlist))


class _Os:
    def __init__(self, environ):
        self.environ = dict(environ)


def harness_error(exc):
    """True unless `exc` is the fork's own exception (see the module docstring)."""
    if isinstance(exc, FixtureError):
        return False
    if isinstance(exc, (NameError, ImportError)):
        return True
    tb = exc.__traceback__
    if tb is None:
        return True
    while tb.tb_next is not None:
        tb = tb.tb_next
    if not tb.tb_frame.f_code.co_filename.startswith("<vendor/"):
        return True
    if isinstance(exc, AttributeError):
        obj = getattr(exc, "obj", None)
        if obj is not None and (isinstance(obj, type) or type(obj).__module__ != "builtins"):
            return True
    return False


class _Logging:
    def exception(self, *args, **kwargs):
        exc = sys.exc_info()[1]
        if exc is not None and harness_error(exc):
            HARNESS_FAULTS.append(exc)

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class _StrMember(str):
    """A StrEnum member: equal to its value, with `.value`."""

    @property
    def value(self):
        return str(self)


def exec_code(code, label):
    exec(compile(code, "<vendor/%s>" % label, "exec", flags=ANNOTATIONS, dont_inherit=True), NS)


def define(piece, rel, name):
    node = top(rel, name)
    code = segment(rel, node)
    record(piece, rel, [node], code)
    exec_code(code, rel)
    return NS[name]


def define_decorated(piece, rel, name):
    """`define` for a decorated class or function: the piece starts at its first decorator."""
    node = top(rel, name)
    first = min([d.lineno for d in node.decorator_list] + [node.lineno])
    code = textwrap.dedent("".join(source(rel)[0].splitlines(keepends=True)[first - 1:node.end_lineno]))
    EXTRACTED[piece] = {"file": rel, "lines": [first, node.end_lineno], "sha256": sha256(code.encode())}
    exec_code(code, rel)
    return NS[name]


def wrap(piece, rel, signature, nodes, ret, kind="def"):
    """Define `signature` whose body is the verbatim `nodes` (re-indented), then `ret`; `kind` "async def" for a
    block that awaits."""
    code = "".join(segment(rel, n) for n in nodes)
    record(piece, rel, nodes, code)
    exec_code("%s %s:\n%s    %s\n" % (kind, signature, textwrap.indent(code, "    "), ret), rel)


def constants(rel, name, member=lambda value: value):
    """A class of literal constants (an Enum body) as a namespace of its values."""
    node = top(rel, name)
    values = {}
    for stmt in node.body:
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)):
            raise SystemExit("%s:%s is no longer a class of literal constants" % (rel, name))
        values[stmt.targets[0].id] = member(ast.literal_eval(stmt.value))
    record(name, rel, [node], segment(rel, node))
    return types.SimpleNamespace(**values)


def constant(rel, name):
    node = top(rel, name)
    record(name, rel, [node], segment(rel, node))
    return ast.literal_eval(node.value)


CUTS = {}
OCR_LANGUAGES = set()  # validation_utils.OcrLanguage's values, read by extract()


def cut(piece, rel, node, expected, reason):
    text = segment(rel, node).strip()
    if text != expected:
        raise SystemExit("cut statement of %s changed:\n%s" % (piece, text))
    CUTS.setdefault(piece, []).append({"statement": expected, "reason": reason})


def extract():
    NS.update({"__builtins__": dict(vars(builtins), __import__=_import), "deepcopy": copy.deepcopy, "copy": copy,
               "os": _Os(PRODUCTION_ENV), "logging": _Logging(), "math": math, "pathlib": pathlib, "re": re})

    api_utils = "api/utils/api_utils.py"
    define("deep_merge", api_utils, "deep_merge")
    define("get_parser_config", api_utils, "get_parser_config")
    define("remap_dictionary_keys", api_utils, "remap_dictionary_keys")

    NS["RetCode"] = constants("common/constants.py", "RetCode")
    NS["TaskStatus"] = constants("common/constants.py", "TaskStatus", _StrMember)
    NS["FileType"] = constants("api/db/__init__.py", "FileType")
    NS["FILE_NAME_LEN_LIMIT"] = constant("api/constants.py", "FILE_NAME_LEN_LIMIT")

    graphrag_config = "rag/graphrag/config.py"
    text, tree = source(graphrag_config)
    imports = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    if sorted(segment(graphrag_config, n).strip() for n in imports) != [
            "from __future__ import annotations", "from collections.abc import Mapping", "from typing import Any",
            "import math"]:
        raise SystemExit("rag/graphrag/config.py imports changed")
    from collections.abc import Mapping
    from typing import Any
    NS.update({"Mapping": Mapping, "Any": Any})
    module = [n for n in tree.body if n not in imports
              and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]  # docstring
    code = "".join(segment(graphrag_config, n) for n in module)
    record("rag/graphrag/config.py (module)", graphrag_config, module, code)
    exec_code(code, graphrag_config)

    vision_rag = "rag/utils/vision_rag.py"
    for name in ("VISION_PARSER_CONFIG_KEYS", "VISION_COLLECTION_SUFFIX", "vision_index_name", "vision_quantization",
                 "vision_token_pool", "vision_search_stages"):
        define(name, vision_rag, name)
    IMPORTS["rag.utils.vision_rag"] = {name: NS[name] for name in ("VISION_PARSER_CONFIG_KEYS", "vision_quantization",
                                                                   "vision_token_pool", "vision_search_stages")}
    # RC-357 (P-RC267 U8-G): the converge names the current generation's collection.
    for name in ("VISION_GENERATION_MAX", "_checked_generation"):
        define(name, vision_rag, name)
    IMPORTS["rag.utils.vision_rag"]["vision_index_name"] = NS["vision_index_name"]

    # RC-357 (P-RC267 U8-G): the converge rule. `_read_row` (the database) and the store are cut: a case scripts the
    # row reads, the reader's answers and the writer's, and the output records every call in order.
    converge = "api/db/services/vision_quantization_converge.py"
    sys.modules.setdefault(NS["__name__"], types.ModuleType(NS["__name__"]))  # dataclasses reads the class's module
    NS["dataclass"] = dataclasses.dataclass
    for name in ("CONVERGED", "UNCONVERGED", "UNKNOWN", "COLLECTION_LEVEL"):
        define(name, converge, name)
    define_decorated("ConvergeOutcome", converge, "ConvergeOutcome")
    define("_converge", converge, "_converge")
    CUTS["_converge"] = [
        {"statement": "_read_row(dataset_id)", "reason": "the dataset row (database): the case's `rows` script"},
        {"statement": "store.vision_quantization_state(collection) / store.set_vision_quantization(collection, mode)",
         "reason": "the Qdrant reader and writer: the case's `reads` and `writes` scripts"}]

    dataset_service = "api/apps/services/dataset_api_service.py"
    define("_deployment_limit", dataset_service, "_deployment_limit")
    define("_graphrag_effective_limits", dataset_service, "_graphrag_effective_limits")
    CUTS["_graphrag_effective_limits"] = [{"statement": "TenantService.get_by_id / get_model_config_from_provider_instance",
                                           "reason": "database and model registry reads: per-case fixtures"}]
    define("_flatten_parser_config_ext", dataset_service, "_flatten_parser_config_ext")
    define("_merge_parser_config", dataset_service, "_merge_parser_config")
    define("METHOD_INDEPENDENT_FORK_KEYS", dataset_service, "METHOD_INDEPENDENT_FORK_KEYS")
    define("_propagate_vision_settings_to_unparsed_documents", dataset_service,
           "_propagate_vision_settings_to_unparsed_documents")
    CUTS["_propagate_vision_settings_to_unparsed_documents"] = [
        {"statement": "DocumentService.get_by_kb_id(...)", "reason": "document listing: per-case fixture"},
        {"statement": "DocumentService.update_parser_config(doc[\"id\"], changed)",
         "reason": "runs the extracted pure part on the listed document's row"}]
    for name in ("_DATASET_EXT_FIELDS", "_dataset_ext_fields", "_auto_metadata_parser_fields",
                 "_effective_vision_stages", "_vision_schema_inputs", "_vision_off_change_is_inert",
                 "_vision_change_decision"):
        define(name, dataset_service, name)
    CUTS["_vision_change_decision"] = [
        {"statement": "_vision_save_decision(store, owner_tenant_id, dataset_id, generation, old_cfg, new_cfg)",
         "reason": "the two exact counts and the global-vector read (store, under the save's row lock), the "
                   "parse-active refusal of a bump (database): `current_points`, `legacy_points` and `has_global` "
                   "are per-case inputs"}]
    update_dataset = top(dataset_service, "update_dataset")

    # RC-357 (P-RC267 U8-G): the settings route's converge texts and result rule. `time.monotonic` is a fixed clock
    # (MONOTONIC_NOW), so a step that has not finished is past its deadline and is never waited for.
    for name in ("_VISION_CONVERGE_DEADLINE_S", "_VISION_COLLECTION_LEVEL", "_converge_failure_text",
                 "_converge_response_text", "_post_commit_result"):
        define(name, dataset_service, name)
    define_decorated("_ConvergeHandle", dataset_service, "_ConvergeHandle")
    NS["asyncio"] = asyncio
    NS["time"] = types.SimpleNamespace(monotonic=lambda: MONOTONIC_NOW)
    # RC-377 (sol r1 F-E): the PageRank failure text, an f-string inside update_dataset's `if error:` block.
    _, on_pagerank = stmt_with_test(dataset_service, update_dataset, "pagerank_changed")
    on_error = [n for n in on_pagerank.body if if_test(dataset_service, n) == "error"]
    if len(on_error) != 1 or len(on_error[0].body) != 2:
        raise SystemExit("update_dataset: the PageRank failure block changed")
    piece = "update_dataset PageRank failure text"
    cut(piece, dataset_service, on_error[0].body[0], 'KnowledgebaseService.update_by_id(kb.id, {"pagerank": kb.pagerank})',
        "the write-back (database); the lab writes back by compare-and-set (P-RC267 U8 A8)")
    returned = on_error[0].body[1]
    call = getattr(getattr(returned, "value", None), "value", None)
    if not (isinstance(returned, ast.Return) and isinstance(returned.value, ast.Await) and isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name) and call.func.id == "_post_commit_result"
            and isinstance(call.args[0], ast.Tuple) and len(call.args[0].elts) == 2
            and isinstance(call.args[0].elts[1], ast.JoinedStr)):
        raise SystemExit("update_dataset: the PageRank failure no longer returns _post_commit_result((False, f\"...\"))")
    text_node = call.args[0].elts[1]
    text_src = ast.get_source_segment(source(dataset_service)[0], text_node)
    EXTRACTED[piece] = {"file": dataset_service, "lines": [text_node.lineno, text_node.end_lineno],
                        "sha256": sha256(text_src.encode())}
    exec_code("def pagerank_not_applied_text(req, error):\n    return %s\n" % text_src, dataset_service)

    i_ext = stmt_index(dataset_service, update_dataset, 'ext_fields, ext_err = _dataset_ext_fields(req.pop("ext", {}))')
    ext_block = update_dataset.body[i_ext:i_ext + 5]
    expect(dataset_service, ext_block[1], "if ext_err:\n    return False, ext_err", "update_dataset ext refusal")
    expect(dataset_service, ext_block[2], 'auto_meta = req.pop("auto_metadata_config", {})', "update_dataset ext block")
    if if_test(dataset_service, ext_block[3]) != "auto_meta":
        raise SystemExit("update_dataset: the auto_metadata_config mapping no longer follows the ext pop")
    expect(dataset_service, ext_block[4], "req.update(ext_fields)", "update_dataset ext merge")
    piece = "update_dataset ext + auto_metadata_config block"
    cut(piece, dataset_service, update_dataset.body[i_ext + 5], "req = ensure_tenant_model_id_for_params(tenant_id, req)",
        "model-id resolution against the tenant's models (database); the statement right after the block")
    wrap(piece, dataset_service, "update_dataset_ext_block(req)", ext_block, "return req")
    i_pc, block = stmt_with_test(dataset_service, update_dataset, 'req.get("parser_config")')
    wrap("update_dataset parent_child + merge block", dataset_service, "update_dataset_parser_config_block(req, kb)",
         [block], "return req")
    i_guard, block = stmt_with_test(dataset_service, update_dataset,
                                    '"parser_config" in req and isinstance(req.get("parser_config"), dict)')
    wrap("update_dataset vision guard block", dataset_service,
         "update_dataset_vision_guard_block(req, kb, tenant_id, dataset_id)", [block], "return None")
    # RC-267: the merge and chunk-method blocks build `config_builder`, which the row-locked save (`prepare`, cut)
    # runs again on the locked row; between the guards and the chunk-method block the builder is cleared for a
    # request without a parser_config.
    expect(dataset_service, update_dataset.body[i_guard + 1],
           'if "parser_config" not in req or not isinstance(req.get("parser_config"), dict) or not '
           'req.get("parser_config"):\n    config_builder = None', "update_dataset config_builder reset")
    CUTS["update_dataset vision guard block"] = [
        {"statement": "if \"parser_config\" not in req or ...: config_builder = None; prepare(row, data)",
         "reason": "RC-267: the row-locked save re-runs config_builder on the locked row and decides the vision "
                   "change there (_vision_save_decision, database and store): the blocks here record the unlocked "
                   "merge on the dataset row"}]
    i_chunk, block = stmt_with_test(dataset_service, update_dataset,
                                    '(chunk_method := req.get("parser_id")) and chunk_method != kb.parser_id')
    wrap("update_dataset chunk-method block", dataset_service, "update_dataset_chunk_method_block(req, kb)",
         [block], "return req")
    if not (i_ext < i_pc and i_guard == i_pc + 1 and i_chunk == i_guard + 2):
        raise SystemExit("update_dataset: ext block, parser_config block, vision guards, the config_builder reset and "
                         "chunk-method block are no longer in this order, back to back")
    # F-SET-4 v2 §6: the embd_id block (availability, tenant_embd_id, the embedding guard) and the pagerank refusal
    # right after it, as one block: the guard answers before the pagerank refusal.
    i_embd, embd_block = stmt_with_test(dataset_service, update_dataset, '"embd_id" in req')
    i_pagerank = stmt_index(dataset_service, update_dataset,
                            'pagerank_changed = "pagerank" in req and req["pagerank"] != kb.pagerank')
    expect(dataset_service, update_dataset.body[i_pagerank + 1],
           'if pagerank_changed and os.environ.get("DOC_ENGINE", "elasticsearch") == "infinity":\n'
           '    return False, "\'pagerank\' can only be set when doc_engine is elasticsearch"', "update_dataset pagerank refusal")
    if not (i_chunk < i_embd and i_pagerank == i_embd + 1):
        raise SystemExit("update_dataset: the embd_id block and the pagerank refusal are no longer back to back "
                         "after the chunk-method block")
    wrap("update_dataset embedding guard + pagerank refusal", dataset_service,
         "update_dataset_embedding_guard_block(req, kb, tenant_id, dataset_id)",
         [embd_block] + update_dataset.body[i_pagerank:i_pagerank + 2], "return None", kind="async def")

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

    validation = "api/utils/validation_utils.py"
    for name in ("validate_immutable_fields", "validate_document_name", "validate_chunk_method"):
        define(name, validation, name)
    NS["validation_utils"] = types.SimpleNamespace(**{name: NS[name] for name in (
        "validate_immutable_fields", "validate_document_name", "validate_chunk_method")})
    for name in ("Base", "ParserConfig", "UpdateDocumentReq", "CreateDatasetReq", "UpdateDatasetReq"):
        node = top(validation, name)  # hashed, not run: they decide which inputs reach the helpers (`validated`)
        record("%s (validation, F-b)" % name, validation, [node], segment(validation, node))
    node = top(validation, "OcrLanguage")  # the typed ext check's language literal (`validated` of the UI bodies)
    if not (isinstance(node.value, ast.Subscript) and ast.unparse(node.value.value) == "Literal"):
        raise SystemExit("OcrLanguage is no longer a Literal")
    record("OcrLanguage (validation, F-b)", validation, [node], segment(validation, node))
    OCR_LANGUAGES.update(ast.literal_eval(node.value.slice))

    document_service_api = "api/apps/services/document_api_service.py"
    define("flatten_document_parser_config_ext", document_service_api, "flatten_document_parser_config_ext")
    define("merge_document_parser_config", document_service_api, "merge_document_parser_config")
    define("update_chunk_method", document_service_api, "update_chunk_method")
    CUTS["update_chunk_method"] = [{"statement": "reset_document_for_reparse(...)",
                                    "reason": "purges chunks, tasks and counters: recorded, refusal is a fixture; "
                                              "its carried config write is applied to the row and recorded right "
                                              "after it (_write_reset_fields)"}]
    define("validate_document_update_fields", document_service_api, "validate_document_update_fields")
    CUTS["validate_document_update_fields"] = [{"statement": "DocumentService.query(name=req[\"name\"], kb_id=doc.kb_id)",
                                                "reason": "duplicate-name lookup: per-case fixture `docs_from_name`"}]

    document_service = "api/db/services/document_service.py"
    upc = method(document_service, "DocumentService", "update_parser_config")
    if [d.id if isinstance(d, ast.Name) else ast.unparse(d) for d in upc.decorator_list] != [
            "classmethod", "DB.connection_context()"]:
        raise SystemExit("DocumentService.update_parser_config decorators changed")
    # RC-120: the merge moved to the module-level merge_parser_config (the reset's locked tail merges with it too).
    define("merge_parser_config", document_service, "merge_parser_config")
    merge_node = top(document_service, "merge_parser_config")
    expect(document_service, merge_node.body[-3],
           'if "raptor" in config and not config["raptor"] and stored.get("raptor"):\n    del stored["raptor"]',
           "merge_parser_config raptor clear")
    expect(document_service, merge_node.body[-2], "for key in remove_keys or ():\n    stored.pop(key, None)",
           "merge_parser_config remove_keys")
    _doc, early, lookup, missing, write = upc.body
    if not (isinstance(_doc, ast.Expr) and isinstance(_doc.value, ast.Constant)):
        raise SystemExit("DocumentService.update_parser_config no longer starts with its docstring")
    piece = "DocumentService.update_parser_config (pure part)"
    cut(piece, document_service, lookup, "e, d = cls.get_by_id(id)", "row read: the caller passes the row")
    cut(piece, document_service, missing, 'if not e:\n    raise LookupError(f"Document({id}) not found.")',
        "row read failure")
    expect(document_service, write,
           'cls.update_by_id(id, {"parser_config": merge_parser_config(d.parser_config, config, remove_keys)})',
           "update_parser_config write")
    CUTS[piece] = CUTS[piece] + [
        {"statement": "@DB.connection_context()", "reason": "database connection"},
        {"statement": "cls.update_by_id", "reason": "row write: runs verbatim against a harness `cls` whose "
                                                    "update_by_id stores the merged parser_config on the passed row"}]
    wrap(piece, document_service, "document_service_update_parser_config(cls, id, d, config, remove_keys=None)",
         [early, write], "return True")
    # RC-120: the reset's last step writes the carried config over the locked row (the reset stub applies it).
    write_reset = top(document_service_api, "_write_reset_fields")
    hits = [n for n in ast.walk(write_reset) if isinstance(n, ast.If)
            and if_test(document_service_api, n) == "parser_config or remove_keys"]
    if len(hits) != 1:
        raise SystemExit("_write_reset_fields: expected one `if parser_config or remove_keys:`")
    expect(document_service_api, hits[0], 'if parser_config or remove_keys:\n    fields["parser_config"] = '
           'merge_parser_config(dict(fresh.parser_config or {}), parser_config, remove_keys)',
           "_write_reset_fields config write")
    record("_write_reset_fields config write", document_service_api, hits,
           segment(document_service_api, hits[0]))
    keys = method(document_service, "DocumentService", "_ENRICHMENT_CONFIG_KEYS")
    reset = method(document_service, "DocumentService", "apply_enrichment_override_reset")
    trigger = method(document_service, "DocumentService", "trigger_enrichment_backfill_on_config_change")
    for node in (reset, trigger):
        if [ast.unparse(d) for d in node.decorator_list] != ["classmethod"]:
            raise SystemExit("DocumentService.%s decorators changed" % node.name)
    for piece, node in (("DocumentService._ENRICHMENT_CONFIG_KEYS", keys),
                        ("DocumentService.apply_enrichment_override_reset", reset),
                        ("DocumentService.trigger_enrichment_backfill_on_config_change", trigger)):
        code = segment(document_service, node)
        record(piece, document_service, [node], code)
        exec_code(code, document_service)
    CUTS["DocumentService.trigger_enrichment_backfill_on_config_change"] = [
        {"statement": "cls.get_by_id(doc_id)", "reason": "row re-read: the PATCH path's row after its write, or a "
                                                         "per-case fixture"},
        {"statement": "cls._maybe_queue_artifact_enrichment(...)",
         "reason": "the queue's own guards (version, in-flight task, lock) and the task insert: recorded with the "
                   "re-read row's enrichment keys, not run"}]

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
    i_validate = stmt_index(document_api, route,
                            "error_msg, error_code = validate_document_update_fields(update_doc_req, doc, req)")
    expect(document_api, route.body[i_validate + 1],
           "if error_msg:\n    return get_error_data_result(message=error_msg, code=error_code)",
           "document PATCH validation refusal")
    config_test = "update_doc_req.parser_config or update_doc_req.parser_config_reset_keys"
    blocks = [i for i, n in enumerate(route.body) if if_test(document_api, n) == config_test]
    if len(blocks) != 1:
        raise SystemExit("expected one `if %s:` in update_document (the merge), found %d" % (config_test, len(blocks)))
    index = blocks[0]
    flags = route.body[index - 4:index]
    if [segment(document_api, n).strip() for n in flags] != [
            "parser_config_template_group_changed = False", "parser_config_ocr_override_changed = False",
            "parser_config_remove_keys = []", "old_parser_config = dict(doc.parser_config or {})"]:
        raise SystemExit("document PATCH flag initialisation changed")
    precondition = route.body[index + 1:index + 4]
    expect(document_api, precondition[0], "chunk_method = update_doc_req.chunk_method", "document PATCH chunk_method")
    if not (isinstance(precondition[1], ast.Assign) and stmt_text(document_api, precondition[1]).startswith(
            "reparse_needed = (")):
        raise SystemExit("document PATCH: the reparse decision no longer follows the parser_config merge")
    expect(document_api, precondition[2], "if reparse_needed and (error := reparse_blocked(doc)):\n    return error",
           "document PATCH reparse precondition")
    # RC-59 (fork inv-219): the stop-additive check after the precondition is cut (CUTS below).
    cut("update_document (route)", document_api, route.body[index + 4],
        "if reparse_needed and not DocumentService.stop_additive_runs_for_reparse(doc):\n"
        "    return get_error_data_result(message=\"Could not stop the document's enrichment run; retry.\")",
        "the lab's parse, purge, marker pass and enrichment share the forkrun_<doc> lease, so a reset PATCH during an "
        "enrichment run is refused busy (GuardForkDocuments) instead of stopping the run (r36 decision O7)")
    # RC-120 (fork inv-232): the resets run before meta_fields, the rename and the config write, and carry the write.
    reset_setup = route.body[index + 5:index + 9]
    if [stmt_text(document_api, n) for n in reset_setup] != [
            "config_patch = bool(update_doc_req.parser_config or update_doc_req.parser_config_reset_keys)",
            'carried = {"parser_config": req["parser_config"], "remove_keys": parser_config_remove_keys} if config_patch '
            "else {}",
            "config_reset = parser_config_template_group_changed or parser_config_ocr_override_changed",
            "deferred_defaults = []  # a no-reset chunk_method PATCH's defaults write, made after metadata and rename"]:
        raise SystemExit("document PATCH: the reset setup (config_patch, carried, config_reset, deferred_defaults) "
                         "no longer follows the stop-additive check")
    reparse_index, reparse_block = stmt_with_test(document_api, route, '"pipeline_id" in req')
    if not i_validate < index - 4 or reparse_index != index + 9:
        raise SystemExit("document PATCH: validation, the parser_config block and the reset block are no longer in "
                         "this order with the reset block right after the reset setup")
    writes = route.body[index + 10:index + 12]
    if [if_test(document_api, n) for n in writes] != ['"meta_fields" in req', '"name" in req and req["name"] != doc.name']:
        raise SystemExit("document PATCH: the meta_fields and rename writes no longer stand between the reset block "
                         "and the config write")
    write_block, deferred_block = route.body[index + 12:index + 14]
    if if_test(document_api, write_block) != "config_patch" or if_test(document_api, deferred_block) != "not reparse_needed":
        raise SystemExit("document PATCH: the config write and the deferred defaults no longer follow the rename")
    wrap("update_document parser_config block", document_api,
         "update_document_parser_config_block(update_doc_req, req, doc)", flags + [route.body[index]],
         "return (parser_config_ocr_override_changed, parser_config_template_group_changed, "
         "parser_config_remove_keys, old_parser_config)")
    # The precondition answers its refusal or, when it passes, the route's reparse_needed (a bool), which the
    # config write reads (inv-224, RC-67: no enrichment backfill on a PATCH that resets the document).
    wrap("update_document reparse precondition", document_api,
         "update_document_reparse_precondition(req, update_doc_req, doc, parser_config_template_group_changed, "
         "parser_config_ocr_override_changed)", precondition, "return reparse_needed")
    # The reset block answers its refusal or, when it falls through, (config_patch, deferred_defaults), which the
    # config write reads.
    wrap("update_document reparse block", document_api,
         "update_document_reparse_block(req, update_doc_req, doc, tenant_id, parser_config_template_group_changed, "
         "parser_config_ocr_override_changed, parser_config_remove_keys)", reset_setup + [reparse_block],
         "return (config_patch, deferred_defaults)")
    wrap("update_document parser_config write", document_api,
         "update_document_parser_config_write(update_doc_req, req, doc, parser_config_remove_keys, old_parser_config, "
         "reparse_needed, config_patch, deferred_defaults)", [write_block, deferred_block], "return None")
    CUTS["update_document (route)"][:0] = [
        {"statement": "UpdateDocumentReq validation, ownership, null-name check, the `parser_id` file-type check, "
                      "meta_fields, rename write, enabled, response",
         "reason": "validator worker (F-b) and Go route (F-e); validate_document_update_fields, the config merge, "
                   "the reparse precondition, the config write and the reparse block run here, in the route's order"},
        {"statement": "reparse_blocked(doc)",
         "reason": "the prior-parse check (document run state and its tasks): recorded, its refusal a fixture"}]

    meta_route = top(document_api, "update_metadata_config")
    j, refuse = stmt_with_test(document_api, meta_route, '"metadata" not in req')
    attempt = meta_route.body[j + 1]
    if not (isinstance(attempt, ast.Try) and len(attempt.body) == 1 and len(attempt.handlers) == 1):
        raise SystemExit("update_metadata_config: the write no longer follows the metadata check")
    write = attempt.body[0]
    expect(document_api, write, 'DocumentService.update_parser_config(doc.id, {"metadata": req["metadata"]})',
           "update_metadata_config write")
    piece = "update_metadata_config write"
    cut(piece, document_api, attempt.handlers[0],
        'except Exception as e:\n    logging.error("error when update_parser_config", exc_info=e)\n'
        '    return get_json_result(code=RetCode.EXCEPTION_ERROR, message=repr(e))',
        "error response for a row that vanished (update_parser_config's LookupError)")
    wrap(piece, document_api, "update_metadata_config_write(req, doc)", [refuse, write], "return None")

    run_sync = top(document_api, "_run_sync")
    hits = [(parent, n) for parent in ast.walk(run_sync) if isinstance(getattr(parent, "body", None), list)
            for n in parent.body if if_test(document_api, n) == 'req.get("apply_kb")']
    if len(hits) != 1:
        raise SystemExit("expected one `if req.get(\"apply_kb\"):` in _run_sync, found %d" % len(hits))
    parent, apply_kb = hits[0]
    if if_test(document_api, parent) != 'str(req["run"]) == TaskStatus.RUNNING.value' or parent.body[0] is not apply_kb:
        raise SystemExit("_run_sync: apply_kb is no longer the first step of a RUNNING request")
    wrap("_run_sync apply_kb block", document_api, "apply_kb_block(req, doc)", [apply_kb], "return None")
    CUTS["_run_sync apply_kb block"] = [{"statement": "KnowledgebaseService.get_by_id(doc.kb_id)",
                                         "reason": "dataset read: per-case fixture"}]


# ----- stubs -----------------------------------------------------------------------------------------------------

ROW_DEFAULTS = {"parser_id": "naive", "pipeline_id": "", "run": "DONE", "type": "pdf", "name": "<doc>.pdf",
                "chunk_num": 0, "token_num": 0, "progress": 1.0, "docs_from_name": []}


class Row:
    """A document row as the fork's services see it; parser_config is re-read per service call. `run` names a
    TaskStatus member."""

    def __init__(self, parser_config, **doc):
        fields = dict(ROW_DEFAULTS, **doc)
        fields["run"] = str(getattr(NS["TaskStatus"], fields["run"]))
        self.__dict__.update(fields)
        self.id = "<doc>"
        self.kb_id = "<kb>"
        self.stored = copy.deepcopy(parser_config)
        self.parser_config = copy.deepcopy(parser_config)  # the route's loaded row


def checked(fn):
    """A variadic stub with the fork callee's signature (`fn`'s): the arguments are bound in a harness frame, so a
    call the stub does not fit raises from harness code (a harness error, also inside the fork's own `except
    Exception`) instead of a TypeError in the fork's frame."""
    signature = inspect.signature(fn)

    @functools.wraps(fn)
    def stub(*args, **kwargs):
        signature.bind(*args, **kwargs)
        return fn(*args, **kwargs)
    return stub


def update_parser_config_pure(stored, config, remove_keys=None):
    """DocumentService.update_parser_config on a re-read copy of `stored`: (written, config after)."""
    fresh = types.SimpleNamespace(parser_config=copy.deepcopy(stored))

    @checked
    def update_by_id(pid, data):
        fresh.parser_config = data["parser_config"]
        return 1

    cls = type("DocumentService", (), {"update_by_id": staticmethod(update_by_id)})
    written = bool(NS["document_service_update_parser_config"](cls, "<doc>", fresh, config, remove_keys))
    return written, fresh.parser_config


def queue_recorder(calls, keys):
    @checked
    def _maybe_queue_artifact_enrichment(doc_row, doc):
        config = doc.parser_config or {}
        calls.append({"call": "DocumentService._maybe_queue_artifact_enrichment", "doc_row": doc_row,
                      "enrichment_config": {k: config[k] for k in keys if k in config}})
    return _maybe_queue_artifact_enrichment


def document_service(row, calls):
    keys = NS["_ENRICHMENT_CONFIG_KEYS"]

    @checked
    def update_parser_config(id, config, remove_keys=None):
        calls.append({"call": "DocumentService.update_parser_config"})
        written, after = update_parser_config_pure(row.stored, config, remove_keys)
        if written:
            row.stored = after

    @checked
    def apply_enrichment_override_reset(cls, parser_config, reset_keys):
        return NS["apply_enrichment_override_reset"](cls, parser_config, reset_keys)

    @checked
    def trigger(cls, doc_id, old_parser_config, new_parser_config):
        calls.append({"call": "DocumentService.trigger_enrichment_backfill_on_config_change"})
        return NS["trigger_enrichment_backfill_on_config_change"](cls, doc_id, old_parser_config, new_parser_config)

    @checked
    def get_by_id(pid):
        calls.append({"call": "DocumentService.get_by_id"})
        return True, types.SimpleNamespace(id=row.id, run=row.run, priority=0, parser_config=copy.deepcopy(row.stored))

    @checked
    def query(cols=None, reverse=None, order_by=None, **kwargs):
        calls.append(dict({"call": "DocumentService.query"}, **kwargs))
        return [types.SimpleNamespace(name=name) for name in row.docs_from_name]

    return type("DocumentService", (), {
        "_ENRICHMENT_CONFIG_KEYS": keys,
        "apply_enrichment_override_reset": classmethod(apply_enrichment_override_reset),
        "update_parser_config": staticmethod(update_parser_config),
        "trigger_enrichment_backfill_on_config_change": classmethod(trigger),
        "get_by_id": staticmethod(get_by_id),
        "_maybe_queue_artifact_enrichment": staticmethod(queue_recorder(calls, keys)),
        "query": staticmethod(query),
    })


REFUSAL = {"code": 102, "message": "<reset_document_for_reparse refused (fixture)>"}


def reset_recorder(calls, refuses, row=None):
    """The reset, recorded with its parser_id / pipeline_id. RC-120: on success its locked last step writes the
    carried parser_config / remove_keys over the row when either is truthy (`_write_reset_fields`:
    merge_parser_config, extracted), recorded as DocumentService.update_parser_config right after the reset."""
    @checked
    def reset_document_for_reparse(doc, tenant_id, parser_id=None, pipeline_id=None, parser_config=None,
                                   remove_keys=None):
        call = {"call": "reset_document_for_reparse"}
        if parser_id is not None:
            call["parser_id"] = parser_id
        if pipeline_id is not None:
            call["pipeline_id"] = pipeline_id
        if refuses:
            call["refused"] = True
        calls.append(call)
        if refuses:
            return copy.deepcopy(REFUSAL)
        if parser_config or remove_keys:
            calls.append({"call": "DocumentService.update_parser_config"})
            if row is not None:
                row.stored = NS["merge_parser_config"](dict(copy.deepcopy(row.stored or {})),
                                                       copy.deepcopy(parser_config), remove_keys)
        return None
    return reset_document_for_reparse


def blocked_recorder(calls, refuses):
    @checked
    def reparse_blocked(doc):
        calls.append(dict({"call": "reparse_blocked"}, **({"refused": True} if refuses else {})))
        return copy.deepcopy(REFUSAL) if refuses else None
    return reparse_blocked


def update_doc_req(req):
    pc = req.get("parser_config")
    parser_config = None
    if isinstance(pc, dict):
        parser_config = types.SimpleNamespace(ext=dict(pc["ext"]) if isinstance(pc.get("ext"), dict) else {})
    return types.SimpleNamespace(parser_config=parser_config,
                                 parser_config_reset_keys=req.get("parser_config_reset_keys"),
                                 pipeline_id=req.get("pipeline_id"), chunk_method=req.get("chunk_method"),
                                 chunk_count=req.get("chunk_count"), token_count=req.get("token_count"),
                                 progress=req.get("progress"))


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
        @checked
        def get_by_id(pid):
            calls.append({"call": "TenantService.get_by_id"})
            return (True, types.SimpleNamespace(llm_id=tenant["llm_id"])) if tenant["found"] else (False, None)

    @checked
    def get_model_config_from_provider_instance(tenant_id, model_type, model_name):
        calls.append({"call": "get_model_config_from_provider_instance", "model_type": model_type,
                      "llm_id": model_name})
        if "raise" in model:
            raise FixtureError(model["raise"])
        return dict(model)

    NS.update({"TenantService": TenantService, "LLMType": types.SimpleNamespace(CHAT="chat"),
               "get_model_config_from_provider_instance": get_model_config_from_provider_instance})
    with with_env(env):
        result = NS["_graphrag_effective_limits"](parser_config, "<tenant>")
    return {"result": result, "calls": calls}


def call_dataset_block(fn, req, kb):
    return NS[fn](req, types.SimpleNamespace(**kb))


def call_vision_guard(req, kb):
    """The guard block on the request after the merge block: None, or the refusal [false, message]."""
    return {"return": NS["update_dataset_vision_guard_block"](req, types.SimpleNamespace(**kb), "<tenant>", "<kb>")}


# The lab's stage refusal (internal/forksettings VisionChangeDecision, register RC-333).
VISION_STAGES_LAB_REFUSAL = (
    "Vision search stages cannot change to 3 while the dataset's vision collection holds %d point(s): points indexed "
    "with 2 stages carry no global vector, and Qdrant cannot add it to them. Delete the dataset's documents first "
    "(points left without a document need an operator cleanup), or create a new dataset with 3 stages. (lab refusal "
    "fork_vision_settings_stages_points)")


def call_vision_decision(old_cfg, new_cfg, current_points, legacy_points, has_global):
    """_vision_change_decision on the stored and the saved config, the two counts and the global-vector read (None:
    the save does not read it). Lab rule RC-333: where `has_global` decides the result (the stage step is reached),
    the raise is refused with the lab text whatever `has_global` says."""
    def decide(flag):
        return list(NS["_vision_change_decision"](old_cfg, new_cfg, current_points=current_points,
                                                  legacy_points=legacy_points, has_global=flag))
    decision = decide(has_global)
    if "RC-333" in LAB and decide(True) != decide(False):
        decision = ["refuse", VISION_STAGES_LAB_REFUSAL % current_points]
    return decision


MONOTONIC_NOW = 1000.0  # the route helpers' fixed clock


class ScriptedError(Exception):
    """A converge fixture's scripted failure; its text is the case's."""


def script_step(script, kind):
    """The next scripted answer; a script that runs out is a harness fault (the fork's `except` would hide it)."""
    if not script:
        HARNESS_FAULTS.append(RuntimeError("the case's %s script ran out" % kind))
        raise HARNESS_FAULTS[-1]
    return script.pop(0)


def call_converge(dataset_id, rows, reads, writes):
    """_converge on scripted answers. `rows`: per row read {tenant_id, generation, parser_config} (as `_read_row`
    returns it), {gone: true} or {raises: text}; `reads`: per state read {state} (null: absent, a 404) or {raises};
    `writes`: per write {} or {raises}. Output: the outcome [state, mode, read, reason] and the calls in order."""
    calls, rows, reads, writes = [], list(rows), list(reads), list(writes)

    def read_row(ds):
        calls.append(["read_row", ds])
        step = script_step(rows, "rows")
        if "raises" in step:
            raise ScriptedError(step["raises"])
        if step.get("gone"):
            return None
        return step["tenant_id"], step["generation"], step["parser_config"]

    class Store:
        def vision_quantization_state(self, collection):
            calls.append(["read", collection])
            step = script_step(reads, "reads")
            if "raises" in step:
                raise ScriptedError(step["raises"])
            return step["state"]

        def set_vision_quantization(self, collection, mode):
            calls.append(["write", collection, mode])
            step = script_step(writes, "writes")
            if "raises" in step:
                raise ScriptedError(step["raises"])

    outcome = NS["_converge"](dataset_id, Store(), read_row, {"mode": None, "read": None})
    if rows or reads or writes:
        raise SystemExit("converge case: script left over (rows %r, reads %r, writes %r)" % (rows, reads, writes))
    return {"outcome": [outcome.state, outcome.mode, outcome.read, outcome.reason], "calls": calls}


def converge_handle(handle):
    """A submitted converge step: null (none submitted), {finished: false} (past the deadline, still running) or
    {finished: true, outcome: [state, mode, read, reason]}."""
    if handle is None:
        return None
    future = concurrent.futures.Future()
    if handle["finished"]:
        future.set_result(NS["ConvergeOutcome"](*handle["outcome"]))
    return NS["_ConvergeHandle"](future, MONOTONIC_NOW - NS["_VISION_CONVERGE_DEADLINE_S"])


def call_converge_response(handle, saved_parser_config, result):
    """_converge_response_text and _post_commit_result over one handle shape and one route result (`[true, data]` or
    `[false, message]`)."""
    text = asyncio.run(NS["_converge_response_text"](converge_handle(handle), saved_parser_config))
    after = asyncio.run(NS["_post_commit_result"](tuple(result), converge_handle(handle), saved_parser_config))
    return {"text": text, "result": list(after)}


def call_embedding_guard(req, kb, resolved, check, env=None):
    """The embd_id block and the pagerank refusal (update_dataset) on the validated request: the candidate is
    available and not a tenant model id, `resolved` is resolve_model_id's answer, `check` check_embedding's
    (status, result). `return` [false, message] is the refusal; `req` carries the tenant_embd_id the block set."""
    calls = []

    @checked
    def verify_embedding_availability(embd_id, tenant_id):
        calls.append({"call": "verify_embedding_availability", "embd_id": embd_id})
        return True, None

    class TenantModelService:
        @staticmethod
        @checked
        def get_by_id(pid):
            calls.append({"call": "TenantModelService.get_by_id", "id": pid})
            return False, None

    @checked
    def resolve_model_id(tenant_id, model_type, model_name):
        calls.append({"call": "resolve_model_id", "model_type": model_type, "model_name": model_name})
        return resolved

    @checked
    def check_embedding(dataset_id, tenant_id, req):
        calls.append({"call": "check_embedding", "req": copy.deepcopy(req)})
        return tuple(check)

    async def thread_pool_exec(fn, *args):
        return fn(*args)

    NS.update({"verify_embedding_availability": verify_embedding_availability, "TenantModelService": TenantModelService,
               "resolve_model_id": resolve_model_id, "check_embedding": check_embedding,
               "thread_pool_exec": thread_pool_exec, "LLMType": types.SimpleNamespace(CHAT="chat", EMBEDDING="embedding")})
    with with_env(env):
        returned = asyncio.run(NS["update_dataset_embedding_guard_block"](req, types.SimpleNamespace(**kb), "<tenant>",
                                                                           "<kb>"))
    return {"return": returned, "req": req, "calls": calls}


def call_propagation(parser_config, previous_parser_config, documents, listing_fails=False):
    calls = []
    rows = {d["id"]: copy.deepcopy(d.get("parser_config")) for d in documents}

    @checked
    def get_by_kb_id(kb_id, page_number, items_per_page, orderby, desc, keywords, run_status, types, suffix, name=None,
                     doc_ids=None, return_empty_metadata=False):
        calls.append({"call": "DocumentService.get_by_kb_id"})
        if listing_fails:
            raise FixtureError("document listing failed (fixture)")
        return copy.deepcopy(documents), len(documents)

    @checked
    def update_parser_config(id, config, remove_keys=None):
        calls.append({"call": "DocumentService.update_parser_config", "id": id, "config": copy.deepcopy(config)})
        written, after = update_parser_config_pure(rows[id], config, remove_keys)
        if written:
            rows[id] = after

    NS["DocumentService"] = type("DocumentService", (), {"get_by_kb_id": staticmethod(get_by_kb_id),
                                                         "update_parser_config": staticmethod(update_parser_config)})
    NS["_propagate_vision_settings_to_unparsed_documents"]("<kb>", parser_config,
                                                           previous_parser_config=previous_parser_config)
    return {"calls": calls, "stored_after": rows}


def call_update_parser_config(stored, config, remove_keys=None):
    written, after = update_parser_config_pure(stored, config, remove_keys)
    return {"written": written, "parser_config": after}


def call_trigger(old_parser_config, new_parser_config, refetched):
    calls, keys = [], NS["_ENRICHMENT_CONFIG_KEYS"]

    @checked
    def get_by_id(pid):
        calls.append({"call": "DocumentService.get_by_id"})
        if not refetched["found"]:
            return False, None
        return True, types.SimpleNamespace(id="<doc>", run=refetched["run"], priority=refetched.get("priority", 0),
                                           parser_config=copy.deepcopy(refetched["parser_config"]))

    cls = type("DocumentService", (), {"_ENRICHMENT_CONFIG_KEYS": keys, "get_by_id": staticmethod(get_by_id),
                                       "_maybe_queue_artifact_enrichment": staticmethod(queue_recorder(calls, keys))})
    NS["trigger_enrichment_backfill_on_config_change"](cls, "<doc>", old_parser_config, new_parser_config)
    return {"calls": calls}


def call_validate_fields(doc, req):
    calls = []
    row = Row({}, **doc)
    NS["DocumentService"] = document_service(row, calls)
    message, code = NS["validate_document_update_fields"](update_doc_req(req), row, req)
    return {"message": message, "code": code, "calls": calls}


class recording_defaults:
    """Record update_chunk_method's get_parser_config call (the method defaults under the stored keys, F-SET-1)."""

    def __init__(self, calls):
        self.calls = calls

    def __enter__(self):
        self.real = real = NS["get_parser_config"]

        @checked
        def get_parser_config(chunk_method, parser_config):
            self.calls.append({"call": "get_parser_config", "chunk_method": chunk_method})
            return real(chunk_method, parser_config)
        NS["get_parser_config"] = get_parser_config

    def __exit__(self, *exc):
        NS["get_parser_config"] = self.real


def call_document_patch(stored, doc, req, reset_refuses=False):
    """The route's config path in its own order: legacy RAPTOR normaliser on the raw body, (UpdateDocumentReq: F-b),
    validate_document_update_fields, the parser_config merge, the reparse precondition, the reset block (the resets
    carry the config write, RC-120), then (meta_fields and the rename: cut) the config write of a PATCH that did not
    reset and the deferred defaults."""
    calls, body = [], copy.deepcopy(req)
    row = Row(stored, **doc)
    NS["DocumentService"] = document_service(row, calls)
    NS["reparse_blocked"] = blocked_recorder(calls, reset_refuses)
    NS["reset_document_for_reparse"] = reset_recorder(calls, reset_refuses, row)
    ocr_changed = group_changed = False
    with recording_defaults(calls):
        NS["_normalize_legacy_raptor_config"](body)
        validated = update_doc_req(body)
        message, code = NS["validate_document_update_fields"](validated, row, body)
        if message:
            returned = {"code": code, "message": message}
        else:
            ocr_changed, group_changed, remove_keys, old = NS["update_document_parser_config_block"](validated, body,
                                                                                                     row)
            returned = NS["update_document_reparse_precondition"](body, validated, row, group_changed, ocr_changed)
            if isinstance(returned, bool):
                reparse_needed = returned
                returned = NS["update_document_reparse_block"](body, validated, row, "<tenant>", group_changed,
                                                               ocr_changed, remove_keys)
                if isinstance(returned, tuple):  # no refusal: (meta_fields, rename: cut), then the config write
                    config_patch, deferred_defaults = returned
                    returned = NS["update_document_parser_config_write"](validated, body, row, remove_keys, old,
                                                                         reparse_needed, config_patch,
                                                                         deferred_defaults)
    return {"return": returned, "ocr_override_changed": ocr_changed, "template_group_changed": group_changed,
            "calls": calls, "stored_after": row.stored}


def call_update_chunk_method(stored, doc, req, remove_keys, carry_config, reset_refuses=False):
    """update_chunk_method as the PATCH route calls it (document_api.py): its `remove_keys` (the PATCH's removed keys,
    a list) and `carry_config` (false when a config reset follows), `deferred_defaults` None (the route's list and
    its flush after the rename are the PATCH family's)."""
    calls = []
    row = Row(stored, **doc)
    NS["DocumentService"] = document_service(row, calls)
    NS["reset_document_for_reparse"] = reset_recorder(calls, reset_refuses, row)
    if "RC-538" in LAB:  # the port's reset carries only the method defaults (no parser_config in the request)
        carry_config = carry_config and not req.get("parser_config")
    with recording_defaults(calls):
        returned = NS["update_chunk_method"](copy.deepcopy(req), row, "<tenant>", remove_keys=remove_keys,
                                             carry_config=carry_config, deferred_defaults=None)
    return {"return": returned, "calls": calls, "stored_after": row.stored}


def call_metadata_put(stored, req):
    calls = []
    row = Row(stored)
    NS["DocumentService"] = document_service(row, calls)

    @checked
    def get_error_argument_result(message="Invalid arguments"):
        return {"code": NS["RetCode"].ARGUMENT_ERROR, "message": message}
    NS["get_error_argument_result"] = get_error_argument_result
    returned = NS["update_metadata_config_write"](req, row)
    return {"return": returned, "calls": calls, "stored_after": row.stored}


def call_apply_kb(stored, kb, req):
    calls = []
    row = Row(stored)

    class KnowledgebaseService:
        @staticmethod
        @checked
        def get_by_id(pid):
            calls.append({"call": "KnowledgebaseService.get_by_id"})
            return (True, types.SimpleNamespace(parser_config=copy.deepcopy(kb["parser_config"]))) if kb["found"] \
                else (False, None)

    NS["DocumentService"] = document_service(row, calls)
    NS["KnowledgebaseService"] = KnowledgebaseService
    NS["apply_kb_block"](req, row)
    return {"doc_parser_config": row.parser_config, "calls": calls, "stored_after": row.stored}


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

    def run(self, kwargs, rules):
        """The helper's result under `rules`: {output} | {exception}; harness errors raise."""
        HARNESS_FAULTS.clear()
        LAB.clear()
        LAB.update(rules)
        try:
            try:
                result = {"output": norm(self.call(**copy.deepcopy(kwargs)))}
            except Exception as exc:
                if HARNESS_FAULTS:
                    raise HARNESS_FAULTS[0]
                if harness_error(exc):
                    raise
                result = {"exception": {"type": type(exc).__name__, "str": str(exc), "match": "class"}}
            if HARNESS_FAULTS:
                raise HARNESS_FAULTS[0]
            return result
        finally:
            LAB.clear()

    def case(self, name, raises=None, validated=True, note=None, **kwargs):
        if any(c["name"] == name for c in self.cases):
            raise SystemExit("duplicate case %s / %s" % (self.name, name))
        entry = {"name": name, "input": norm(kwargs)}
        fork = self.run(kwargs, ())
        if fork.get("exception", {}).get("type") != raises:
            raise SystemExit("case %s / %s: expected %s, got %r" % (self.name, name, raises or "a result", fork))
        entry.update(fork)
        lab = self.run(kwargs, RULES)
        if lab != fork:
            marks = [rule for rule in RULES if self.run(kwargs, (rule,)) != fork
                     or self.run(kwargs, tuple(r for r in RULES if r != rule)) != lab]
            if not marks:
                raise SystemExit("case %s / %s: the lab rules change the result, but no single rule does" % (
                    self.name, name))
            entry["deviation"] = ", ".join(marks)
            if "output" not in lab:
                raise SystemExit("case %s / %s: a lab rule may change an output, never raise" % (self.name, name))
            entry["lab_output"] = lab["output"]
        for dev_id, declared in DECLARED_JOURNALS.items():
            journal = declared["cases"].get(self.name, {}).get(name)
            if journal is None:
                continue
            where = "case %s / %s (%s)" % (self.name, name, dev_id)
            if "deviation" in entry:
                raise SystemExit("%s: a lab rule already marks the case" % where)
            if not isinstance(fork.get("output"), dict) or "calls" not in fork["output"]:
                raise SystemExit("%s: a declared journal needs an output with calls" % where)
            check_declared_journal(where, declared["kind"], fork["output"]["calls"], journal)
            entry["deviation"] = dev_id
            entry["lab_output"] = dict(fork["output"], calls=copy.deepcopy(journal))
            DECLARED_USED.add((dev_id, self.name, name))
        if not validated:
            entry["validated"] = False
        if note:
            entry["note"] = note
        self.cases.append(entry)


def typed_ext_refusal(body):
    """`validated: false` for a UI body whose parser_config.ext the request model's typed ext check refuses
    (F-SET-2, inv-182): an OCR language code outside OcrLanguage, as the recorded bodies' tesseract `deu`."""
    ext = (body.get("parser_config") or {}).get("ext") or {}
    languages = [lang for key in ("ocr", "ocr_override") for lang in (ext.get(key) or {}).get("languages") or []]
    if any(lang not in OCR_LANGUAGES for lang in languages):
        return {"validated": False, "note": "the recorded body's OCR language %s is not an OcrLanguage: the typed "
                                            "parser_config.ext check refuses it (F-SET-2)" % languages}
    return {}


def naive_snapshot():
    """A full document snapshot of a fresh naive dataset (production env) plus the tenant llm_id."""
    snapshot = call_get_parser_config("naive", None)
    snapshot["llm_id"] = "chat-model@inst@Provider"
    return snapshot


CONVERGE_TENANT = "0123456789abcdef0123456789abcdef"
CONVERGE_DATASET = "fedcba9876543210fedcba9876543210"


def converge_cases(helper):
    """RC-357 (P-RC267 U8-G): the converge rule and the route's texts, prod's test_rc357_converge.py and
    test_rc357_route.py as the model."""
    h = helper("_converge_failure_text", ["api/apps/services/dataset_api_service.py:_converge_failure_text"],
               lambda mode, reason, read: NS["_converge_failure_text"](mode, reason, read),
               note="RC-357 D3: the committed-save text of a converge that did not end CONVERGED")
    for mode in ("none", "int8", "binary"):
        h.case("%s, not read" % mode, mode=mode, read=None,
               reason="the vision collection c could not be read (connection refused)")
        h.case("%s, mismatch" % mode, mode=mode, read="mismatch",
               reason="the vision collection c still reads 'mismatch' after a repeated write")
        h.case("%s, collection level" % mode, mode=mode, read="unknown-collection-level",
               reason="the vision collection c has a collection-level quantization config, which needs an operator fix")

    h = helper("_converge_response_text, _post_commit_result",
               ["api/apps/services/dataset_api_service.py:_converge_response_text, _post_commit_result, "
                "_converge_failure_text, _ConvergeHandle, _VISION_CONVERGE_DEADLINE_S"],
               call_converge_response,
               note="RC-357 D3: the route's text for a converge handle (null: none submitted; not finished: past the "
                    "deadline) and the result after a committed save (`[true, data]` or `[false, message]`)")
    saved = {"enable_vision_rag": True, "vision_quantization": "int8"}
    handles = [
        ("no handle", None, saved),
        ("CONVERGED", {"finished": True, "outcome": ["CONVERGED", "int8", "int8", "collection matches the row"]}, saved),
        ("UNCONVERGED", {"finished": True, "outcome": [
            "UNCONVERGED", "int8", "mismatch", "the vision collection c still reads 'mismatch' after a repeated write"]},
         saved),
        ("UNCONVERGED on a mode the saved config does not hold", {"finished": True, "outcome": [
            "UNCONVERGED", "binary", "none", "the vision collection c still reads 'none' after a repeated write"]}, saved),
        ("UNKNOWN, the reader failed", {"finished": True, "outcome": [
            "UNKNOWN", "int8", None, "the vision collection c could not be read (connection refused)"]}, saved),
        ("UNKNOWN, the first row read failed", {"finished": True, "outcome": [
            "UNKNOWN", None, None, "the dataset row could not be read (lost connection)"]}, saved),
        ("UNKNOWN, collection level", {"finished": True, "outcome": [
            "UNKNOWN", "int8", "unknown-collection-level",
            "the vision collection c has a collection-level quantization config, which needs an operator fix"]}, saved),
        ("not finished", {"finished": False}, saved),
        ("not finished, saved config without the key", {"finished": False}, {"enable_vision_rag": True}),
    ]
    for shape, handle, config in handles:
        h.case("%s, over a success" % shape, handle=handle, saved_parser_config=config, result=[True, {"id": "d"}])
        h.case("%s, over a failure" % shape, handle=handle, saved_parser_config=config,
               result=[False, "Database operation failed"])

    def row(generation, mode, **extra):
        return {"tenant_id": CONVERGE_TENANT, "generation": generation,
                "parser_config": dict({"enable_vision_rag": True, "vision_quantization": mode}, **extra)}

    h = helper("_converge", ["api/db/services/vision_quantization_converge.py:_converge, ConvergeOutcome",
                             "rag/utils/vision_rag.py:vision_index_name, vision_quantization"],
               call_converge,
               note="RC-357: the converge rule on scripted row reads, reader and writer answers; output the outcome "
                    "[state, mode, read, reason] and the calls in order")

    def converge_case(name, rows, reads=(), writes=()):
        h.case(name, dataset_id=CONVERGE_DATASET, rows=list(rows), reads=list(reads), writes=list(writes))

    absent, failed = {"state": None}, {"raises": "connection refused"}

    def state(value):
        return {"state": value}

    converge_case("collection absent", [row(0, "int8")], [absent])
    converge_case("collection equal", [row(0, "int8")], [state("int8")])
    converge_case("generation 1, collection equal", [row(1, "binary")], [state("binary")])
    converge_case("the reader fails", [row(0, "int8")], [failed])
    converge_case("the row read fails", [{"raises": "lost connection"}])
    converge_case("row gone", [{"gone": True}])
    converge_case("vision off: false", [row(0, "int8", enable_vision_rag=False)])
    converge_case("vision off: null", [row(0, "int8", enable_vision_rag=None)])
    converge_case("vision off: absent", [{"tenant_id": CONVERGE_TENANT, "generation": 0,
                                          "parser_config": {"vision_quantization": "int8"}}])
    converge_case("vision off: 0", [row(0, "int8", enable_vision_rag=0)])
    converge_case("vision off: empty config", [{"tenant_id": CONVERGE_TENANT, "generation": 0, "parser_config": {}}])
    converge_case("vision on: 1", [row(0, "int8", enable_vision_rag=1)], [state("int8")])
    converge_case("vision on: the string false", [row(0, "int8", enable_vision_rag="false")], [state("int8")])
    converge_case("collection level", [row(0, "int8")], [state("unknown-collection-level")])
    converge_case("differing mode: one write, then the read confirms", [row(0, "int8")] * 2,
                  [state("none"), state("int8")], [{}])
    converge_case("mismatch: one write, then the read confirms", [row(0, "binary")] * 2,
                  [state("mismatch"), state("binary")], [{}])
    converge_case("null mode reads none: one write", [row(0, None)] * 2, [state("int8"), state("none")], [{}])
    converge_case("absent mode reads none: equal", [{"tenant_id": CONVERGE_TENANT, "generation": 0,
                                                     "parser_config": {"enable_vision_rag": True}}], [state("none")])
    converge_case("an unknown mode reads none: equal", [row(0, "product")], [state("none")])
    converge_case("the write does not take: two writes, then UNCONVERGED", [row(0, "int8")] * 3,
                  [state("none")] * 3, [{}, {}])
    converge_case("the mode changed between passes: the stall count starts again",
                  [row(0, "int8")] * 2 + [row(0, "binary")] * 3, [state("none")] * 5, [{}] * 4)
    converge_case("the generation moved with the same mode: the stall count starts again",
                  [row(0, "int8")] * 2 + [row(1, "int8")] * 3, [state("none")] * 5, [{}] * 4)
    converge_case("the write fails but was applied", [row(0, "int8")] * 2, [state("none"), state("int8")],
                  [{"raises": "timed out"}])
    converge_case("the write fails and did not apply: written again, then the read confirms", [row(0, "int8")] * 3,
                  [state("none"), state("none"), state("int8")], [{"raises": "timed out"}, {}])
    converge_case("a bump before the write: the write gets a 404, the next pass reads the new generation",
                  [row(0, "int8"), row(1, "int8")], [state("none"), absent], [{"raises": "404 Not Found"}])
    converge_case("a row delete before the write: the next pass finds the row gone",
                  [row(0, "int8"), {"gone": True}], [state("none")], [{"raises": "404 Not Found"}])
    converge_case("a stale overwrite between passes: repaired, ends on the newest row",
                  [row(0, "int8"), row(0, "binary"), row(0, "binary")], [state("none"), state("int8"), state("binary")],
                  [{}, {}])
    converge_case("many new passes in a row: no cap",
                  [row(g, ("int8", "binary")[g % 2]) for g in range(7)],
                  [state("none")] * 6 + [state("int8")], [{}] * 6)
    converge_case("vision off on a later pass: the earlier read is kept",
                  [row(0, "int8"), row(0, "int8", enable_vision_rag=False)], [state("none")], [{}])
    converge_case("the row read fails on a later pass: the earlier mode and read are kept",
                  [row(0, "int8"), {"raises": "lost connection"}], [state("none")], [{}])
    converge_case("the reader fails on a later pass: the earlier read is kept", [row(0, "int8")] * 2,
                  [state("mismatch"), failed], [{}])
    converge_case("collection level on a later pass", [row(0, "int8")] * 2,
                  [state("none"), state("unknown-collection-level")], [{}])
    converge_case("collection level on the third pass: UNKNOWN before the stall rule", [row(0, "int8")] * 3,
                  [state("none"), state("none"), state("unknown-collection-level")], [{}, {}])

    h = helper("update_dataset PageRank failure text",
               ["api/apps/services/dataset_api_service.py:update_dataset (the PageRank failure text)"],
               lambda pagerank, error: NS["pagerank_not_applied_text"]({"pagerank": pagerank}, error),
               note="RC-377 (sol r1 F-E): the answer after a failed PageRank store call; the lab's reason is the "
                    "store error's text (P-RC267 U8 A10)")
    h.case("a positive value, a store error", pagerank=5, error="index not found")
    h.case("a positive value, the store refused", pagerank=50, error="the store refused the update")
    h.case("0, a store error", pagerank=0, error="connection reset")
    h.case("0, the store refused", pagerank=0, error="the store refused the update")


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
    h.case("audio, no config", chunk_method="audio", parser_config=None)
    h.case("audio, with config", chunk_method="audio", parser_config={"chunk_token_num": 256})
    h.case("general (Go id, untranslated)", chunk_method="general", parser_config=None, raises="ValueError",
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
    h.case("naive, parent_child null", chunk_method="naive", parser_config={"parent_child": None},
           raises="AttributeError")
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

    h = helper("update_dataset ext + auto_metadata_config block",
               ["api/apps/services/dataset_api_service.py:update_dataset (`ext_fields = req.pop(\"ext\", {})` .. "
                "`req.update(ext_fields)`)"],
               lambda req: NS["update_dataset_ext_block"](req),
               note="`req` is the validated partial dump (by alias, exclude_unset). Order: the ext envelope checked "
                    "(_dataset_ext_fields: only similarity_threshold / vector_similarity_weight, numbers in [0, 1], "
                    "else the refusal [false, message]), auto_metadata_config's metadata / built_in_metadata mapped "
                    "into parser_config (F-SET-14), then the accepted ext values set over the request")
    meta_fields = [{"key": "k1", "type": "string"}]
    h.case("no ext, no auto_metadata_config", req={"name": "ds", "description": "d"})
    h.case("ext similarity_threshold and vector_similarity_weight accepted as floats", req={
        "name": "ds", "ext": {"similarity_threshold": 0.5, "vector_similarity_weight": 1}})
    h.case("ext bounds are inclusive", req={"ext": {"similarity_threshold": 0, "vector_similarity_weight": 1.0}})
    h.case("ext empty", req={"name": "ds", "ext": {}})
    h.case("ext null", req={"name": "ds", "ext": None}, validated=False,
           note="the request model's ext is a dict: an explicit null never reaches the helper")
    h.case("ext not an object: refused", req={"ext": ["similarity_threshold"]}, validated=False,
           note="the request model's ext is a dict")
    h.case("ext unknown key: refused", req={"description": "body", "ext": {"description": "ext"}})
    h.case("ext unknown keys listed sorted", req={"ext": {"parser_id": "book", "parser_config": {},
                                                          "similarity_threshold": 0.5}})
    h.case("ext value above 1: refused", req={"ext": {"similarity_threshold": 1.5}})
    h.case("ext value below 0: refused", req={"ext": {"vector_similarity_weight": -0.1}})
    h.case("ext bool value: refused", req={"ext": {"similarity_threshold": True}})
    h.case("ext string value: refused", req={"ext": {"similarity_threshold": "0.5"}})
    h.case("ext refusal before the auto_metadata_config mapping", req={
        "auto_metadata_config": {"metadata": meta_fields}, "ext": {"parser_config": {"chunk_token_num": 128}}})
    h.case("validated auto_metadata_config: metadata mapped", req={"auto_metadata_config": {"metadata": meta_fields}})
    h.case("validated auto_metadata_config over a body parser_config", req={
        "parser_config": {"chunk_token_num": 256, "metadata": {"type": "object", "properties": {}}},
        "auto_metadata_config": {"metadata": meta_fields, "built_in_metadata": meta_fields}})
    h.case("auto_metadata_config with built_in_metadata only: metadata kept", req={
        "parser_config": {"metadata": [{"key": "old"}]}, "auto_metadata_config": {"built_in_metadata": meta_fields}})
    h.case("empty auto_metadata_config dump: no mapping", req={"auto_metadata_config": {}})
    h.case("auto_metadata_config with fields and enabled", validated=False, req={"auto_metadata_config": {
        "enabled": False, "fields": [{"name": "k1", "type": "string", "description": "d"}, {"name": "k2"}]}},
        note="the pre-F-SET-14 shape; the request model refuses it (extra keys); nothing is mapped")
    h.case("auto_metadata_config with ext values", req={
        "auto_metadata_config": {"metadata": meta_fields}, "ext": {"vector_similarity_weight": 0.3}})

    def ds_block(req, kb):
        return call_dataset_block("update_dataset_parser_config_block", req, kb)

    h = helper("update_dataset parser_config block",
               ["api/apps/services/dataset_api_service.py:update_dataset (`if req.get(\"parser_config\"):`)"],
               ds_block,
               note="parent_child flattening, only when the request carries parent_child or enable_children "
                    "(F-SET-5), then _merge_parser_config(kb.parser_config, incoming). "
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
    h.case("parent_child null", req={"parser_config": {"parent_child": None}}, kb={"parser_config": stored},
           validated=False)
    h.case("enable_children false without parent_child (the settings page's off)", req={"parser_config": {
        "enable_children": False, "children_delimiter": "\n"}}, kb={"parser_config": pc_on})
    h.case("enable_children true without parent_child", req={"parser_config": {"enable_children": True}},
           kb={"parser_config": pc_on})
    h.case("stored None", req={"parser_config": {"chunk_token_num": 256}}, kb={"parser_config": None})
    h.case("ext only", req={"parser_config": {"ext": {"toc_extraction": True, "ocr": {"mode": "explicit",
                                                                                      "languages": ["de"],
                                                                                      "scan_policy": "auto"}}}},
           kb={"parser_config": stored})

    # RC-119 (rc119_parent_child_design.md §2): the stored chunking shapes, each echoed back (a GET body with one
    # unrelated key changed) leaves the three keys untouched; the off branch stores a full parent_child object.
    def shape(drop=(), **keys):
        cfg = copy.deepcopy(stored)
        for k in drop:
            cfg.pop(k, None)
        cfg.update(keys)
        return cfg

    chunking_shapes = {
        "ON": shape(parent_child={"use_parent_child": True, "children_delimiter": "\n"}, enable_children=True,
                    children_delimiter="\n"),
        "OFF": shape(parent_child={"use_parent_child": False, "children_delimiter": "\n"}, enable_children=False,
                     children_delimiter=""),
        "OFF0": shape(drop=("enable_children",), parent_child={"use_parent_child": False, "children_delimiter": "\n"},
                      children_delimiter=""),
        "TCM": shape(parent_child={"use_parent_child": True, "children_delimiter": "\n"}, enable_children=False,
                     children_delimiter=""),
        "ASTRO": shape(drop=("parent_child",), enable_children=True, children_delimiter="\n"),
        "OFF5": shape(parent_child={"use_parent_child": False, "children_delimiter": "\n"}, enable_children=True,
                      children_delimiter=""),
    }
    for shape_name, cfg in chunking_shapes.items():
        echo = copy.deepcopy(cfg)
        echo["chunk_token_num"] = 256 if cfg.get("chunk_token_num") != 256 else 128
        h.case("RC-119 echo over stored " + shape_name, req={"parser_config": echo}, kb={"parser_config": cfg})
    h.case("RC-119 parent_child equal to the stored one over TCM (reads as an echo)",
           req={"parser_config": {"parent_child": {"use_parent_child": True, "children_delimiter": "\n"}}},
           kb={"parser_config": chunking_shapes["TCM"]})
    h.case("RC-119 settings page off over ASTRO: off object with the fallback delimiter",
           req={"parser_config": {"enable_children": False, "children_delimiter": "\n"}},
           kb={"parser_config": chunking_shapes["ASTRO"]})
    h.case("RC-119 parent_child off with its own delimiter",
           req={"parser_config": {"parent_child": {"use_parent_child": False, "children_delimiter": "|"}}},
           kb={"parser_config": pc_on})
    h.case("RC-119 parent_child off over a stored non-object parent_child",
           req={"parser_config": {"parent_child": {"use_parent_child": False}}},
           kb={"parser_config": shape(parent_child="\n\n", enable_children=True, children_delimiter="\n\n")})
    h.case("RC-119 parent_child off over a stored empty delimiter",
           req={"parser_config": {"parent_child": {"use_parent_child": False}}},
           kb={"parser_config": shape(parent_child={"use_parent_child": True, "children_delimiter": ""},
                                      enable_children=True, children_delimiter="\n")})
    for ui_name, body in UI.items():
        if ui_name.startswith("dataset settings save"):
            h.case("UI: " + ui_name, req={"parser_config": body["parser_config"]}, kb={"parser_config": stored},
                   **typed_ext_refusal(body))
    for name, pid, cfg in kb_shapes():
        h.case(name + " <- UI defaults save",
               req={"parser_config": UI["dataset settings save, defaults (naive, no vision)"]["parser_config"]},
               kb={"parser_config": cfg})

    def merged(parser_config, kb_parser_config):
        """The request as the vision guards see it: after the parent_child + merge block."""
        return NS["update_dataset_parser_config_block"]({"parser_config": copy.deepcopy(parser_config)},
                                                        types.SimpleNamespace(parser_config=copy.deepcopy(kb_parser_config)))

    h = helper("update_dataset embedding guard block",
               ["api/apps/services/dataset_api_service.py:update_dataset (`if \"embd_id\" in req:` and the pagerank "
                "refusal after it)"],
               call_embedding_guard,
               note="F-SET-4 v2 §6. `req` is the validated partial dump, `kb` the stored row (embd_id, tenant_embd_id, "
                    "chunk_num, pagerank). check_embedding is a fixture (its own behaviour: "
                    "testdata/embedding_check_golden.json); the Go guard runs these cases through the PUT "
                    "(internal/service/dataset TestForkGuardSettingsGolden)")
    candidate = "jina-embeddings-v4@jina-runtime@HuggingFace"
    builtin = {"embd_id": "BAAI/bge-large-zh-v1.5@Builtin", "tenant_embd_id": None, "chunk_num": 5, "pagerank": 0}
    dimension = "Embedding failure. The dimension (1024) of given embedding model is different from the original (2048)"
    switch = ("Embedding model switch failed: the average similarity between old and new vectors is below 0.9, "
              "indicating incompatible vector spaces.")
    data = {"summary": {"kb_id": "<kb>", "model": candidate, "sampled": 1, "valid": 1, "avg_cos_sim": 0.1,
                        "min_cos_sim": 0.1, "max_cos_sim": 0.1, "match_mode": "content_only"}, "results": []}
    h.case("changed model, the check returns a string reason", req={"embd_id": candidate}, kb=builtin,
           resolved="tm-1", check=[False, dimension])
    h.case("changed model, the check returns not_effective", req={"embd_id": candidate}, kb=builtin,
           resolved="tm-1", check=["not_effective", {"code": 10, "message": switch, "data": data}])
    h.case("changed model, the check passes", req={"embd_id": candidate}, kb=builtin, resolved="tm-1",
           check=[True, data])
    h.case("changed model, no chunks: no check", req={"embd_id": candidate}, kb=dict(builtin, chunk_num=0),
           resolved="tm-1", check=[False, "unreached"])
    h.case("another ref of the stored tenant model: unchanged, no check", req={"embd_id": "jina-embeddings-v4@HuggingFace"},
           kb=dict(builtin, embd_id=candidate, tenant_embd_id="tm-1"), resolved="tm-1", check=[False, "unreached"])
    h.case("the guard answers before the pagerank refusal", req={"embd_id": candidate, "pagerank": 3}, kb=builtin,
           resolved="tm-1", check=[False, dimension], env=dict(PRODUCTION_ENV, DOC_ENGINE="infinity"))
    h.case("a passing check, then the pagerank refusal", req={"embd_id": candidate, "pagerank": 3}, kb=builtin,
           resolved="tm-1", check=[True, data], env=dict(PRODUCTION_ENV, DOC_ENGINE="infinity"))

    h = helper("update_dataset vision guard block",
               ["api/apps/services/dataset_api_service.py:update_dataset (`if \"parser_config\" in req and "
                "isinstance(...)`)"],
               call_vision_guard,
               note="`req` is the request after the merge block (its input is not a request body: no `validated` "
                    "tag); `kb` the stored dataset (parser_config, chunk_num). `return` [false, message] is the "
                    "refusal. The model guard compares the full vision_retrieval_id (RC-267 P-1). The store decision "
                    "runs later, under the save's row lock (_vision_save_decision; its pure part is the "
                    "_vision_change_decision helper)")
    vid = "vis-model@inst@Provider"
    vision_stored = dict(copy.deepcopy(stored), enable_vision_rag=True, vision_retrieval_id=vid,
                         vision_sparse_mode="sentence_transformers", vision_sparse_model_id="naver/splade-v3-distilbert",
                         vision_quantization="none")
    with_chunks = {"parser_config": vision_stored, "chunk_num": 7}
    h.case("no parser_config", req={"name": "x"}, kb=with_chunks)
    h.case("parser_config null", req={"parser_config": None}, kb=with_chunks)
    h.case("enable on a dataset without chunks", req=merged({"enable_vision_rag": True, "vision_retrieval_id": vid},
                                                             stored), kb={"parser_config": stored, "chunk_num": 0})
    h.case("enable on a dataset with chunks: refused", req=merged({"enable_vision_rag": True,
                                                                   "vision_retrieval_id": vid}, stored),
           kb={"parser_config": stored, "chunk_num": 7})
    h.case("disable with chunks: refused", req=merged({"enable_vision_rag": False}, vision_stored), kb=with_chunks)
    h.case("model change with chunks: refused", req=merged({"vision_retrieval_id": "other-model@inst@Provider"},
                                                           vision_stored), kb=with_chunks)
    h.case("provider part change only, with chunks: refused (full id)",
           req=merged({"vision_retrieval_id": "vis-model@other@Provider2"}, vision_stored), kb=with_chunks)
    h.case("model change without chunks", req=merged({"vision_retrieval_id": "other-model@inst@Provider"},
                                                     vision_stored), kb={"parser_config": vision_stored, "chunk_num": 0})
    h.case("model cleared with chunks: not a model change", req=merged({"vision_retrieval_id": ""}, vision_stored),
           kb=with_chunks)
    h.case("sparse mode change with chunks: allowed", req=merged({"vision_sparse_mode": "bm25"}, vision_stored),
           kb=with_chunks)
    h.case("vision off, chunks, unrelated change", req=merged({"chunk_token_num": 256}, stored),
           kb={"parser_config": stored, "chunk_num": 7})
    h.case("stored config None, enable without chunks", req=merged({"enable_vision_rag": True,
                                                                    "vision_retrieval_id": vid}, None),
           kb={"parser_config": None, "chunk_num": 0})
    vision_ui = UI["dataset settings save, vision on + Docling + explicit OCR + quantization"]["parser_config"]
    defaults_ui = UI["dataset settings save, defaults (naive, no vision)"]["parser_config"]
    h.case("UI: vision on save over a naive dataset with chunks", req=merged(vision_ui, stored),
           kb={"parser_config": stored, "chunk_num": 7})
    h.case("UI: vision on save over a naive dataset without chunks", req=merged(vision_ui, stored),
           kb={"parser_config": stored, "chunk_num": 0})
    h.case("UI: vision on save over the same vision dataset", req=merged(vision_ui, merged(vision_ui, stored)[
        "parser_config"]), kb={"parser_config": merged(vision_ui, stored)["parser_config"], "chunk_num": 7})
    h.case("UI: defaults save over a vision dataset with chunks", req=merged(defaults_ui, vision_stored),
           kb=with_chunks)

    h = helper("_vision_change_decision",
               ["api/apps/services/dataset_api_service.py:_vision_change_decision",
                "api/apps/services/dataset_api_service.py:_vision_schema_inputs, _vision_off_change_is_inert, "
                "_effective_vision_stages",
                "rag/utils/vision_rag.py:vision_quantization, vision_search_stages"],
               call_vision_decision,
               note="RC-267 (invariant 291): the settings save's vision decision on the stored config (`old_cfg`), "
                    "the saved config (`new_cfg`), the current generation's exact point count, the dataset's legacy "
                    "points and the global-vector read (`has_global`, None when the save does not read it: it reads "
                    "it only for a stage raise on a collection with points). Output [decision, message]: none, "
                    "bump, in_place or refuse with its text")
    v_on = {"enable_vision_rag": True, "vision_retrieval_id": vid, "vision_quantization": "none",
            "vision_sparse_mode": "sentence_transformers", "vision_sparse_model_id": "naver/splade-v3-distilbert",
            "vision_search_stages": 2}
    v_off = dict(v_on, enable_vision_rag=False)
    v_on3 = dict(v_on, vision_search_stages=3)
    counts = (("no points", 0, 0), ("legacy points only", 0, 5), ("current points", 4, 0))
    # `raises_stages`: the effective stages go from 2 to 3, so with current points the save reads has_global.
    for change, old, new, raises_stages in (
            ("enable on to off", v_on, v_off, False),
            ("enable off to on", v_off, v_on, False),
            ("model", v_on, dict(v_on, vision_retrieval_id="other-model@inst@Provider"), False),
            ("model, provider part only", v_on, dict(v_on, vision_retrieval_id="vis-model@other@Provider2"), False),
            ("quantization", v_on, dict(v_on, vision_quantization="int8"), False),
            ("sparse mode", v_on, dict(v_on, vision_sparse_mode="off"), False),
            ("sparse model", v_on, dict(v_on, vision_sparse_model_id="other/splade"), False),
            ("stages 2 to 3", v_on, v_on3, True),
            ("stages 3 to 2", v_on3, v_on, False),
            ("enable off to on at 3 stages", dict(v_on3, enable_vision_rag=False), v_on3, True)):
        for count_name, current, legacy in counts:
            if raises_stages and current:
                for flag in (True, False):
                    h.case("%s, %s, global vector %s" % (change, count_name, "present" if flag else "absent"),
                           old_cfg=old, new_cfg=new, current_points=current, legacy_points=legacy, has_global=flag)
            else:
                h.case("%s, %s" % (change, count_name), old_cfg=old, new_cfg=new, current_points=current,
                       legacy_points=legacy, has_global=None)
    h.case("no change, current points", old_cfg=v_on, new_cfg=dict(v_on), current_points=4, legacy_points=0,
           has_global=None)
    h.case("non-V7 key change, current points", old_cfg=v_on, new_cfg=dict(v_on, vision_topk=10), current_points=4,
           legacy_points=0, has_global=None)
    h.case("inert: vision off, quantization change, current points", old_cfg=v_off,
           new_cfg=dict(v_off, vision_quantization="int8"), current_points=4, legacy_points=0, has_global=None)
    h.case("inert: vision off, stages change, current points", old_cfg=v_off,
           new_cfg=dict(v_off, vision_search_stages=3), current_points=4, legacy_points=0, has_global=None)
    h.case("not inert: vision off, model change, current points", old_cfg=v_off,
           new_cfg=dict(v_off, vision_retrieval_id="other-model@inst@Provider"), current_points=4, legacy_points=0,
           has_global=None)
    h.case("not inert: vision off, sparse change, no points", old_cfg=v_off,
           new_cfg=dict(v_off, vision_sparse_mode="off"), current_points=0, legacy_points=0, has_global=None)
    sparse_off = dict(v_on, vision_sparse_mode="off", vision_sparse_model_id="")
    for count_name, current, legacy in counts:
        h.case("sparse off to on, %s" % count_name, old_cfg=sparse_off, new_cfg=v_on, current_points=current,
               legacy_points=legacy, has_global=None)
    h.case("current and legacy points add up", old_cfg=v_on,
           new_cfg=dict(v_on, vision_retrieval_id="other-model@inst@Provider"), current_points=4, legacy_points=5,
           has_global=None)

    converge_cases(helper)

    def chunk_block(req, kb):
        return call_dataset_block("update_dataset_chunk_method_block", req, kb)

    h = helper("update_dataset chunk-method block",
               ["api/apps/services/dataset_api_service.py:update_dataset (`if (chunk_method := ...)`)",
                "api/apps/services/dataset_api_service.py:METHOD_INDEPENDENT_FORK_KEYS",
                "rag/utils/vision_rag.py:VISION_PARSER_CONFIG_KEYS"],
               chunk_block,
               note="`req.parser_id` is the dump's alias of chunk_method; ids are the fork's (G-N2: the UI echoes "
                    "`naive`, Go stores `general`)")
    vision_kb = copy.deepcopy(stored)
    vision_kb.update({"enable_vision_rag": True, "vision_retrieval_id": vid,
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
    h.case("same method echoed, config kept", req={"parser_id": "naive", "parser_config": {"chunk_token_num": 256}},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("switch to audio without parser_config", req={"parser_id": "audio"},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("switch to audio with parser_config", req={"parser_id": "audio", "parser_config": {"chunk_token_num": 256}},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("switch to tag (no method defaults)", req={"parser_id": "tag"},
           kb={"parser_id": "naive", "parser_config": vision_kb})
    h.case("stored Go id general, fork UI echoes naive (untranslated)", req={"parser_id": "naive"},
           kb={"parser_id": "general", "parser_config": vision_kb},
           note="the fork compares raw ids: untranslated, the echo reads as a change (G-N2); Go compares in the "
                "fork's vocabulary")
    h.case("stored config None", req={"parser_id": "qa"}, kb={"parser_id": "naive", "parser_config": None})
    # RC-239 (fork 540a3fffb): every method-independent fork key is carried as stored (false, null and a nested
    # object included); method-dependent and upstream-owned keys reset.
    rc239_kb = copy.deepcopy(vision_kb)
    rc239_kb.update({
        "symbol_domain": "tcm", "visual_graph_enabled": False, "visual_graph_adjacency_radius": 2,
        "visual_graph_align_k": 3, "visual_graph_cluster_size": 8, "visual_graph_clusters": 5,
        "visual_graph_harvest": True, "visual_graph_knn_k": 6, "visual_graph_neighbor_k": 4,
        "visual_graph_scope": "dataset", "visual_graph_text_k": 7, "visual_graph_text_vision_budget": 0.5,
        "vision_score_threshold": 0.4, "vision_global_prefetch_k": 64, "vision_iou_threshold": 0.3,
        "vision_patch_percentile": 90, "vision_patch_snap": False, "vision_use_toolkit": False,
        "vision_search_stages": 3, "vision_pool_strategy": "gaussian", "vision_pool_max_rows": 0,
        "vision_autocrop": False, "vision_autocrop_threshold": 0.0, "ocr": {"mode": "force", "langs": ["en"]},
        "ocr_override": None, "mineru_lang": "English", "tag_kb_ids": ["kb-tags"], "chunk_token_num": 128})
    h.case("RC-239: method change keeps every method-independent fork key", req={"parser_id": "book"},
           kb={"parser_id": "naive", "parser_config": rc239_kb})
    h.case("RC-239: method change, parser_config null", req={"parser_id": "book", "parser_config": None},
           kb={"parser_id": "naive", "parser_config": rc239_kb})
    h.case("RC-239: switch to tag (no method defaults) keeps them", req={"parser_id": "tag"},
           kb={"parser_id": "naive", "parser_config": rc239_kb})
    h.case("RC-239: only some keys stored, none filled", req={"parser_id": "qa"},
           kb={"parser_id": "naive", "parser_config": {"symbol_domain": "", "visual_graph_scope": None}})
    for name, pid, cfg in kb_shapes():
        other = "book" if pid == "naive" else "naive"
        h.case(name + " -> " + other, req={"parser_id": other}, kb={"parser_id": pid, "parser_config": cfg})

    h = helper("METHOD_INDEPENDENT_FORK_KEYS", ["api/apps/services/dataset_api_service.py:METHOD_INDEPENDENT_FORK_KEYS"],
               lambda: NS["METHOD_INDEPENDENT_FORK_KEYS"], note="a frozenset, recorded sorted (RC-239)")
    h.case("value")

    h = helper("VISION_PARSER_CONFIG_KEYS", ["rag/utils/vision_rag.py:VISION_PARSER_CONFIG_KEYS"],
               lambda: NS["VISION_PARSER_CONFIG_KEYS"], note="a frozenset, recorded sorted")
    h.case("value")

    # RC-247 (invariant 262): the stage comparison of the update's stage step. Python's int() of an infinite float
    # raises OverflowError, which neither function catches; JSON cannot carry that input, so the Go unit tests pin it.
    stage_values = (("absent", None), ("null", None), ("2", 2), ("3", 3), ("1", 1), ("4", 4), ("0", 0), ("-3", -3),
                    ("true", True), ("false", False), ("float 3.7 truncates", 3.7), ("float 2.9 truncates", 2.9),
                    ("float 3.0", 3.0), ("float 0.0", 0.0), ("str 3", "3"), ("str padded", " 3\n"), ("str +3", "+3"),
                    ("str underscore", "0_3"), ("str 3.0", "3.0"), ("str empty", ""), ("str word", "three"),
                    ("big int", 10 ** 30), ("list", [3]), ("empty list", []), ("object", {"v": 3}))
    h = helper("vision_search_stages", ["rag/utils/vision_rag.py:vision_search_stages"],
               lambda parser_config: NS["vision_search_stages"](parser_config))
    h.case("config None", parser_config=None)
    for name, value in stage_values:
        h.case(name, parser_config={} if name == "absent" else {"vision_search_stages": value})
    h = helper("_effective_vision_stages", ["api/apps/services/dataset_api_service.py:_effective_vision_stages",
                                            "rag/utils/vision_rag.py:vision_search_stages"],
               lambda cfg: NS["_effective_vision_stages"](cfg, NS["vision_search_stages"]),
               note="the stages a dataset ingests with: its setting while vision is on, else 2")
    for flag_name, flag in (("vision on", True), ("vision 1", 1), ("vision str", "yes"), ("vision off", False),
                            ("vision null", None), ("vision 0", 0), ("vision empty str", ""), ("vision absent", "absent")):
        for name, value in (("3", 3), ("2", 2), ("str 3", "3"), ("4", 4), ("absent", "absent")):
            cfg = {}
            if flag != "absent":
                cfg["enable_vision_rag"] = flag
            if value != "absent":
                cfg["vision_search_stages"] = value
            h.case("%s, stages %s" % (flag_name, name), cfg=cfg)

    snap = naive_snapshot()
    h = helper("_propagate_vision_settings_to_unparsed_documents",
               ["api/apps/services/dataset_api_service.py:_propagate_vision_settings_to_unparsed_documents",
                "rag/utils/vision_rag.py:VISION_PARSER_CONFIG_KEYS",
                "api/db/services/document_service.py:DocumentService.update_parser_config"],
               call_propagation,
               note="update_dataset calls it with the reloaded dataset config and previous_parser_config = the "
                    "config before the update. `documents` is the listing fixture {id, chunk_num, progress, "
                    "parser_config}; every write goes through update_parser_config's pure part on that document's "
                    "row (F-SET-13). Plan v2 F5 step 3 ports this rule")
    vision_on = dict(copy.deepcopy(stored), enable_vision_rag=True, vision_retrieval_id=vid, vision_quantization="int8")

    def listed(doc_id, parser_config, chunk_num=0, progress=0.0):
        return {"id": doc_id, "chunk_num": chunk_num, "progress": progress, "parser_config": parser_config}

    no_raptor = {k: v for k, v in snap.items() if k != "raptor"}
    h.case("vision enabled: an unparsed document gets the changed keys", parser_config=vision_on,
           previous_parser_config=stored, documents=[listed("d1", snap)])
    h.case("parsed, running and chunked documents keep their snapshot", parser_config=vision_on,
           previous_parser_config=stored, documents=[listed("d1", snap, 3, 1.0), listed("d2", snap, 0, 0.5),
                                                     listed("d3", snap, 2, 0.0)])
    h.case("failed document (progress -1) is updated", parser_config=vision_on, previous_parser_config=stored,
           documents=[listed("d1", snap, 0, -1.0)])
    h.case("progress null reads as 0", parser_config=vision_on, previous_parser_config=stored,
           documents=[listed("d1", snap, 0, None)])
    h.case("document already holding the values: no write", parser_config=vision_on, previous_parser_config=stored,
           documents=[listed("d1", dict(copy.deepcopy(snap), enable_vision_rag=True, vision_retrieval_id=vid,
                                        vision_quantization="int8"))])
    h.case("only the keys that differ are written", parser_config=vision_on, previous_parser_config=stored,
           documents=[listed("d1", dict(copy.deepcopy(snap), enable_vision_rag=True))])
    h.case("document-level opt-out is overridden", parser_config=vision_on, previous_parser_config=stored,
           documents=[listed("d1", dict(copy.deepcopy(snap), enable_vision_rag=False))])
    h.case("document without raptor", parser_config=vision_on, previous_parser_config=stored,
           documents=[listed("d1", no_raptor)])
    h.case("document with an empty raptor", parser_config=vision_on, previous_parser_config=stored,
           documents=[listed("d1", dict(copy.deepcopy(no_raptor), raptor={}))])
    h.case("document config null", parser_config=vision_on, previous_parser_config=stored,
           documents=[listed("d1", None)])
    h.case("mixed documents", parser_config=vision_on, previous_parser_config=stored,
           documents=[listed("d1", snap), listed("d2", snap, 4, 1.0), listed("d3", no_raptor, 0, -1.0)])
    h.case("no change against the previous config: no listing", parser_config=vision_on,
           previous_parser_config=vision_on, documents=[listed("d1", snap)])
    h.case("non-vision change: no listing", parser_config=dict(copy.deepcopy(stored), chunk_token_num=1024),
           previous_parser_config=stored, documents=[listed("d1", snap)])
    h.case("previous None: every present vision key propagates", parser_config=vision_on,
           previous_parser_config=None, documents=[listed("d1", snap)])
    h.case("key the previous config lacks compares unequal", parser_config=vision_on, previous_parser_config={},
           documents=[listed("d1", vision_on)])
    h.case("vision disabled", parser_config=stored, previous_parser_config=vision_on,
           documents=[listed("d1", dict(copy.deepcopy(snap), enable_vision_rag=True, vision_retrieval_id=vid,
                                        vision_quantization="int8"))])
    h.case("listing fails: nothing written", parser_config=vision_on, previous_parser_config=stored,
           documents=[listed("d1", snap)], listing_fails=True)
    for name, pid, cfg in doc_shapes():
        h.case(name + " <- vision enabled on its dataset", parser_config=vision_on, previous_parser_config=stored,
               documents=[listed("d1", cfg)])

    h = helper("merge_document_parser_config",
               ["api/apps/services/document_api_service.py:merge_document_parser_config"],
               lambda existing, submitted, validated_ext=None: NS["merge_document_parser_config"](
                   existing, submitted, validated_ext))
    h.case("existing None", existing=None, submitted={"a": 1})
    h.case("submitted None", existing={"a": 1}, submitted=None)
    h.case("submitted ext merged top level, not kept as a key", existing={"a": 1, "ocr_override": {"mode": "auto"}},
           submitted={"b": 2, "ext": {"ocr_override": {"mode": "explicit", "languages": ["deu"]}}},
           validated_ext={"ocr_override": {"mode": "explicit", "languages": ["deu"]}})
    h.case("ext wins over the same submitted key", existing={}, submitted={"a": 1, "ext": {"a": 2}},
           validated_ext={"a": 2})
    h.case("nested merge keeps stored knobs", existing={"raptor": {"use_raptor": True, "max_token": 256}},
           submitted={"raptor": {"max_token": 512}})
    h.case("stored legacy ext folded, the stored top level wins", existing={"a": 1, "ext": {"a": 2, "b": 3}},
           submitted={"c": 4})
    h.case("submitted ext wins over a stored legacy ext", existing={"ext": {"a": 2}}, submitted={"ext": {"a": 5}},
           validated_ext={"a": 5})
    h.case("submitted ext not a dict, no validated ext", existing={"a": 1}, submitted={"ext": "x", "b": 2})
    h.case("stored ext not a dict is dropped", existing={"a": 1, "ext": ["x"]}, submitted={"b": 2})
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
    h.case("config without raptor keeps the stored raptor", stored={"a": 1, "raptor": {"use_raptor": True}},
           config={"a": 2})
    h.case("config with empty raptor deletes the stored raptor", stored={"raptor": {"use_raptor": True}},
           config={"raptor": {}})
    h.case("config with null raptor stores null", stored={"raptor": {"use_raptor": True}}, config={"raptor": None})
    h.case("empty raptor over a row without raptor is stored", stored={"a": 1}, config={"raptor": {}})
    h.case("null raptor over a row without raptor is stored", stored={"a": 1}, config={"raptor": None})
    h.case("scalar over dict", stored={"ocr": {"mode": "auto"}}, config={"ocr": "auto"})
    h.case("dict over scalar", stored={"ocr": "auto"}, config={"ocr": {"mode": "auto"}})
    h.case("stored without raptor, config without raptor", stored={"a": 1}, config={"a": 2})
    h.case("stored empty raptor, config without raptor", stored={"a": 1, "raptor": {}}, config={"a": 2})
    h.case("config with false raptor stores false", stored={"raptor": {"use_raptor": True}},
           config={"raptor": False})
    h.case("config with empty raptor over a stored empty raptor", stored={"raptor": {}}, config={"raptor": {}})
    h.case("remove_keys without a config: written", stored={"a": 1, "ext": {"b": 2}}, config={}, remove_keys=["ext"])
    h.case("remove_keys after the merge", stored={"a": 1, "k": 1}, config={"k": 2, "c": 3}, remove_keys=["k", "absent"])
    h.case("no config and no remove_keys: no write", stored={"a": 1}, config=None, remove_keys=[])

    h = helper("update_metadata_config write",
               ["api/apps/restful_apis/document_api.py:update_metadata_config (`if \"metadata\" not in req:` and "
                "the update_parser_config call)"],
               call_metadata_put,
               note="PUT /datasets/<id>/documents/<doc>/metadata/config writes {metadata} through "
                    "update_parser_config (F-SET-13 reach). The lab refuses this route on fork datasets until the "
                    "metadata gate (plan v2.3 V22-2); the cases pin the shared merge port")
    h.case("metadata missing: refused", stored=snap, req={})
    h.case("metadata list over a snapshot with raptor", stored=snap,
           req={"metadata": [{"key": "k1", "description": "d", "enum": ["a"]}]})
    h.case("metadata schema dict", stored=snap, req={"metadata": {"type": "object", "properties": {}}})
    h.case("metadata null", stored=snap, req={"metadata": None})
    h.case("stored without raptor", stored=no_raptor, req={"metadata": []})
    h.case("stored with an empty raptor", stored=dict(copy.deepcopy(no_raptor), raptor={}), req={"metadata": []})
    for name, pid, cfg in list(doc_shapes())[:10]:
        h.case(name + " <- metadata config", stored=cfg, req={"metadata": [{"key": "k1"}]})

    h = helper("_run_sync apply_kb block",
               ["api/apps/restful_apis/document_api.py:_run_sync (`if req.get(\"apply_kb\"):`)"],
               call_apply_kb,
               note="the first step of a RUNNING parse request: copies the dataset's llm_id, enable_metadata and "
                    "metadata into the document's loaded config and writes that whole config (plan v2.1 F18). `kb` "
                    "is the dataset fixture {found, parser_config}")
    kb_meta = dict(copy.deepcopy(stored), llm_id="chat@inst@Provider", enable_metadata=True,
                   metadata=[{"key": "k1", "description": "d"}])
    h.case("apply_kb absent", stored=snap, kb={"found": True, "parser_config": kb_meta}, req={"run": "1"})
    h.case("apply_kb false", stored=snap, kb={"found": True, "parser_config": kb_meta}, req={"run": "1",
                                                                                             "apply_kb": False})
    h.case("apply_kb copies the three keys", stored=snap, kb={"found": True, "parser_config": kb_meta},
           req={"run": "1", "apply_kb": True})
    h.case("dataset without the keys", stored=snap, kb={"found": True, "parser_config": {}},
           req={"run": "1", "apply_kb": True})
    h.case("document without raptor", stored=no_raptor, kb={"found": True, "parser_config": kb_meta},
           req={"run": "1", "apply_kb": True})
    h.case("dataset not found", stored=snap, kb={"found": False, "parser_config": None},
           req={"run": "1", "apply_kb": True}, raises="LookupError")
    h.case("dataset config null", stored=snap, kb={"found": True, "parser_config": None},
           req={"run": "1", "apply_kb": True}, raises="AttributeError")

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
    h.case("dotted capital I is no mode (str.lower full mapping)", config={"mode": "EXPL\U00000130C\U00000130T"})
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
    h.case("values beyond 64 bits are echoed (int() is unbounded)", parser_config={
        "llm_id": "chat@inst@Provider", "graphrag": {
            "entity_extract_context_window_tokens": 2 ** 64, "entity_extract_max_completion_tokens": 2 ** 63,
            "entity_extract_max_prompt_tokens": 2 ** 70, "entity_extract_max_concurrent_requests": 2 ** 65,
            "entity_extract_max_parallel_documents": 2 ** 66}}, tenant=tenant, model={"max_tokens": 8192})
    h.case("model context beyond 64 bits", parser_config={"llm_id": "chat@inst@Provider", "graphrag": {
        "entity_extract_max_completion_tokens": 0, "entity_extract_max_prompt_tokens": 0}},
        tenant=tenant, model={"max_tokens": 2 ** 70})
    h.case("model context beyond the float range: the resolver raises, fallback",
           parser_config={"llm_id": "chat@inst@Provider"}, tenant=tenant, model={"max_tokens": 10 ** 400})
    h.case("deployment limit beyond 64 bits, auto concurrency", parser_config={"llm_id": "chat@inst@Provider",
           "graphrag": {"entity_extract_max_concurrent_requests": 0}}, tenant=tenant, model=model,
           env={"MAX_CONCURRENT_CHATS": "99999999999999999999999", "MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK": "1_000"})
    h.case("Unicode decimal digits (int() reads category Nd)", parser_config={"llm_id": "chat@inst@Provider",
           "graphrag": {"entity_extract_context_window_tokens": "\U00000661\U00000666\U00000660\U00000660\U00000660",
                        "entity_extract_max_completion_tokens": "\U0000ff11\U0000ff12\U0000ff10\U0000ff10",
                        "entity_extract_max_prompt_tokens": "\U000000b2"}},
           tenant=tenant, model={"max_tokens": "\U0000ff13\U0000ff12\U0000ff10\U0000ff10\U0000ff10"},
           env={"MAX_CONCURRENT_CHATS": "\U0000ff11\U0000ff16", "MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK": "\U0001d7d0"})
    h.case("digit string over int()'s 4300-digit limit", parser_config={"llm_id": "chat@inst@Provider", "graphrag": {
        "entity_extract_max_completion_tokens": "1" * 4301, "entity_extract_max_prompt_tokens": "1" * 4300}},
        tenant=tenant, model=model)
    for name, pid, cfg in kb_shapes():
        h.case(name, parser_config=cfg, tenant=tenant, model=model)

    h = helper("validate_document_update_fields",
               ["api/apps/services/document_api_service.py:validate_document_update_fields",
                "api/utils/validation_utils.py:validate_immutable_fields, validate_document_name, "
                "validate_chunk_method"],
               call_validate_fields,
               note="the document PATCH's checks against the stored row, after UpdateDocumentReq (F-b). `doc` is "
                    "the row fixture over header.document_fixture_defaults; `docs_from_name` the duplicate-name "
                    "lookup's rows (the database compares names case-insensitively, the check exactly). Output: the "
                    "(message, code) pair, None/None when the PATCH proceeds")
    pdf = {"name": "a.pdf", "chunk_num": 5, "token_num": 50, "progress": 0.3}
    h.case("no checked field", doc=pdf, req={"enabled": 1})
    h.case("chunk_count equal", doc=pdf, req={"chunk_count": 5})
    h.case("chunk_count differs", doc=pdf, req={"chunk_count": 6})
    h.case("token_count differs", doc=pdf, req={"token_count": 0})
    h.case("progress within float tolerance", doc=pdf, req={"progress": 0.30000000000000004})
    h.case("progress differs", doc=pdf, req={"progress": 0.5})
    h.case("immutable fields before the name", doc=pdf, req={"chunk_count": 9, "name": "b.txt"})
    h.case("same name: no lookup", doc=pdf, req={"name": "a.pdf"})
    h.case("rename, same extension", doc=pdf, req={"name": "b.pdf"})
    h.case("rename, extension differs only in case", doc=pdf, req={"name": "b.PDF"})
    h.case("rename, extension with a dotted capital I changes it (str.lower full mapping)",
           doc=dict(pdf, name="old.gif"), req={"name": "new.G\U00000130F"})
    h.case("rename, extension equal under str.lower's final sigma", doc=dict(pdf, name="old.\U000003c3\U000003b1\U000003c2"),
           req={"name": "new.\U000003a3\U00000391\U000003a3"})
    h.case("rename changes the extension", doc=pdf, req={"name": "b.txt"})
    h.case("rename drops the extension", doc=pdf, req={"name": "b"})
    h.case("name of 255 bytes", doc=pdf, req={"name": "\u00e9" * 125 + "a.pdf"})
    h.case("name over 255 bytes", doc=pdf, req={"name": "\u00e9" * 126 + ".pdf"})
    h.case("duplicate name", doc=dict(pdf, docs_from_name=["b.pdf"]), req={"name": "b.pdf"})
    h.case("lookup hit in another case is no duplicate", doc=dict(pdf, docs_from_name=["B.pdf"]), req={"name": "b.pdf"})
    h.case("name before chunk_method", doc=pdf, req={"name": "b.txt", "chunk_method": ""})
    h.case("chunk_method empty string", doc=pdf, req={"chunk_method": ""})
    h.case("chunk_method empty string on a picture", doc=dict(pdf, type="visual", name="a.png"), req={"chunk_method": ""})
    h.case("chunk_method null on a pdf", doc=pdf, req={"chunk_method": None})
    h.case("chunk_method null on a picture", doc=dict(pdf, type="visual", name="a.png"), req={"chunk_method": None})
    h.case("chunk_method absent on a picture", doc=dict(pdf, type="visual", name="a.png"), req={"name": "a.png"})
    for doc_type, name, fixed, other in (("visual", "a.png", "picture", "naive"), ("aural", "a.mp3", "audio", "naive"),
                                         ("doc", "a.pptx", "presentation", "naive"), ("doc", "a.ppt", "presentation", "book"),
                                         ("doc", "a.pages", "presentation", "naive"), ("doc", "a.eml", "email", "naive"),
                                         ("doc", "a.msg", "email", "naive")):
        h.case("%s %s: %s kept" % (doc_type, name, fixed), doc=dict(pdf, type=doc_type, name=name),
               req={"chunk_method": fixed})
        h.case("%s %s: switch to %s refused" % (doc_type, name, other), doc=dict(pdf, type=doc_type, name=name),
               req={"chunk_method": other})
    h.case("upper-case .PPTX is not matched", doc=dict(pdf, type="doc", name="a.PPTX"), req={"chunk_method": "naive"})
    h.case("pdf: any method", doc=pdf, req={"chunk_method": "picture"})

    h = helper("DocumentService.trigger_enrichment_backfill_on_config_change",
               ["api/db/services/document_service.py:DocumentService.trigger_enrichment_backfill_on_config_change",
                "api/db/services/document_service.py:DocumentService._ENRICHMENT_CONFIG_KEYS"],
               call_trigger,
               note="the per-document enrichment backfill decision: a change of one of the 3 keys between old and "
                    "new, then the re-read row (`refetched` fixture {found, run, priority, parser_config}) must be "
                    "DONE; `calls` ends with the recorded _maybe_queue_artifact_enrichment (its own guards are not "
                    "run) and the enrichment keys of the row it decides on")
    done = {"found": True, "run": "3", "priority": 0, "parser_config": {"artifact_enrichment_enabled": False}}
    h.case("no change: no re-read", old_parser_config={"artifact_enrichment_enabled": True, "a": 1},
           new_parser_config={"artifact_enrichment_enabled": True, "a": 2}, refetched=done)
    h.case("both empty", old_parser_config=None, new_parser_config=None, refetched=done)
    h.case("opt out on a DONE document: queued", old_parser_config={"artifact_enrichment_enabled": True},
           new_parser_config={"artifact_enrichment_enabled": False}, refetched=done)
    h.case("absent -> false is a change", old_parser_config={}, new_parser_config={"artifact_enrichment_enabled": False},
           refetched=done)
    h.case("key removed (reset) is a change", old_parser_config={"artifact_enrichment_vlm_model": "vlm@inst@Provider"},
           new_parser_config={}, refetched=dict(done, parser_config={"artifact_enrichment_vlm_model": "vlm@inst@Provider"}))
    h.case("heading-prefix change", old_parser_config={}, new_parser_config={"artifact_heading_prefix_enabled": True},
           refetched=dict(done, parser_config={"artifact_heading_prefix_enabled": True}))
    h.case("change on a running document: not queued", old_parser_config={},
           new_parser_config={"artifact_enrichment_enabled": True}, refetched=dict(done, run="1"))
    h.case("change on an unstarted document: not queued", old_parser_config={},
           new_parser_config={"artifact_enrichment_enabled": True}, refetched=dict(done, run="0"))
    h.case("run stored as an int", old_parser_config={}, new_parser_config={"artifact_enrichment_enabled": True},
           refetched=dict(done, run=3))
    h.case("document gone on re-read", old_parser_config={}, new_parser_config={"artifact_enrichment_enabled": True},
           refetched={"found": False})
    h.case("priority null reads as 0", old_parser_config={}, new_parser_config={"artifact_enrichment_enabled": True},
           refetched=dict(done, priority=None))
    h.case("non-enrichment change only", old_parser_config={"layout_recognize": "DeepDOC"},
           new_parser_config={"layout_recognize": "Docling"}, refetched=done)

    def patch_case(h, name, stored, req, doc=None, reset_refuses=False, **kwargs):
        h.case(name, stored=stored, doc=doc or {"parser_id": "naive"}, req=req, reset_refuses=reset_refuses, **kwargs)

    h = helper("update_chunk_method", ["api/apps/services/document_api_service.py:update_chunk_method"],
               call_update_chunk_method,
               note="called as the PATCH route calls it: `remove_keys` the PATCH's removed keys (a list), "
                    "`carry_config` false only when a config reset follows on the same method, no "
                    "deferred_defaults. `calls` are the reset (its carried write recorded right after it), "
                    "get_parser_config and DocumentService.update_parser_config calls; stored_after is the row")

    def chunk_case(name, stored, req, doc=None, reset_refuses=False, remove_keys=(), carry_config=True, **kwargs):
        patch_case(h, name, stored, req, doc, reset_refuses, remove_keys=list(remove_keys), carry_config=carry_config,
                   **kwargs)

    docling_vision = dict(copy.deepcopy(snap), layout_recognize="Docling", enable_vision_rag=True,
                          vision_retrieval_id=vid, chunk_token_num=1024)
    chunk_case("same method, no parser_config", docling_vision, {"chunk_method": "naive"})
    chunk_case("method change, no parser_config", docling_vision, {"chunk_method": "book"})
    chunk_case("method change with parser_config: the reset carries the write", docling_vision,
               {"chunk_method": "book", "parser_config": {"chunk_token_num": 256}})
    chunk_case("same method, case differs", docling_vision, {"chunk_method": "Naive", "parser_config": {"a": 1}},
               validated=False, note="`Naive` (and the extra key) are refused by UpdateDocumentReq")
    chunk_case("same method, document on a pipeline", docling_vision,
               {"chunk_method": "naive", "parser_config": {"chunk_token_num": 256}},
               doc={"parser_id": "naive", "pipeline_id": "p1"})
    chunk_case("same method, document on a pipeline, a config reset follows", docling_vision,
               {"chunk_method": "naive", "parser_config": {"chunk_token_num": 256}},
               doc={"parser_id": "naive", "pipeline_id": "p1"}, carry_config=False)
    chunk_case("method change, reset refuses", docling_vision, {"chunk_method": "book"}, reset_refuses=True)
    chunk_case("switch to tag, no parser_config: raptor deleted", docling_vision, {"chunk_method": "tag"})
    chunk_case("switch to audio, no parser_config", docling_vision, {"chunk_method": "audio"})
    chunk_case("stored config empty, method change", {}, {"chunk_method": "book"})
    chunk_case("method change over a partial raptor: nested defaults added", {"raptor": {"use_raptor": False}},
               {"chunk_method": "naive"}, doc={"parser_id": "book"})
    chunk_case("stored legacy ext folded and removed", dict(copy.deepcopy(docling_vision),
                                                           ext={"toc_extraction": True, "layout_recognize": "x"}),
               {"chunk_method": "naive"})

    h = helper("document PATCH config path",
               ["api/apps/restful_apis/document_api.py:update_document (normaliser, validate_document_update_fields, "
                "parser_config block, reparse block)",
                "api/apps/services/document_api_service.py:update_chunk_method",
                "api/db/services/document_service.py:DocumentService.trigger_enrichment_backfill_on_config_change"],
               call_document_patch,
               note="the fork route's config path in its order: _normalize_legacy_raptor_config(raw body); "
                    "[UpdateDocumentReq, F-b]; validate_document_update_fields (a refusal is `return` {code, "
                    "message}); parser_config block (merge, enrichment reset, ocr_override and template-group change); "
                    "the reparse precondition (reparse_blocked); the reset block (pipeline_id / chunk_method / "
                    "config-triggered reset; each reset carries the config write, RC-120, recorded right after it); "
                    "[meta_fields, rename: cut]; on a PATCH that did not reset, the config write and its backfill "
                    "trigger (its re-read is the row after the write), then the deferred method defaults. `doc` is "
                    "the row before the PATCH over "
                    "header.document_fixture_defaults (`run` a TaskStatus member); `reset_refuses` the fixture for an "
                    "active parse")
    dialog = UI["chunk dialog submit, unchanged naive, inherit OCR"]
    enriched = dict(copy.deepcopy(snap), artifact_enrichment_enabled=True,
                    artifact_enrichment_vlm_model="vlm-model@inst@Provider", artifact_heading_prefix_enabled=True)
    for ui_name, body in UI.items():
        if ui_name.startswith("chunk dialog"):
            patch_case(h, "UI: " + ui_name, snap, body, **typed_ext_refusal(body))
        elif ui_name.startswith("enrichment"):
            patch_case(h, "UI: " + ui_name, enriched, body, **typed_ext_refusal(body))
    patch_case(h, "UI: enrichment override dialog, reset to inherit, document running", enriched,
               UI["enrichment override dialog, reset to inherit"], doc={"parser_id": "naive", "run": "RUNNING"})
    explicit_de = {"mode": "explicit", "languages": ["de"], "scan_policy": "auto"}
    patch_case(h, "ocr_override absent -> explicit", snap, {"parser_config": {"ocr_override": explicit_de}})
    patch_case(h, "ocr_override absent -> inherit", snap,
               {"parser_config": {"ocr_override": {"mode": "inherit", "languages": [], "scan_policy": "auto"}}})
    patch_case(h, "ocr_override absent -> auto via ext", snap,
               {"parser_config": {"ext": {"ocr_override": {"mode": "auto", "languages": [], "scan_policy": "auto"}}}})
    explicit_doc = dict(copy.deepcopy(snap), ocr_override=explicit_de)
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
    patch_case(h, "ocr_override change, reset refuses", snap, {"parser_config": {"ocr_override": explicit_de}},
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
               note="layout_recognize is outside the reset allow-list and stays")
    patch_case(h, "enrichment reset with a parser_config change", enriched,
               {"parser_config": {"chunk_token_num": 256}, "parser_config_reset_keys": ["artifact_heading_prefix_enabled"]})
    patch_case(h, "enrichment reset of keys the document lacks", snap,
               {"parser_config_reset_keys": ["artifact_enrichment_enabled"]})
    patch_case(h, "pipeline_id set", snap, {"pipeline_id": "p1", "chunk_method": "naive"})
    patch_case(h, "pipeline_id empty clears", snap, {"pipeline_id": ""}, doc={"parser_id": "naive", "pipeline_id": "p1"})
    # inv-224 (RC-67, r36): a config change on a PATCH that resets queues no enrichment backfill.
    patch_case(h, "pipeline_id with a config change: no backfill trigger", enriched,
               {"pipeline_id": "p1", "parser_config": {"artifact_enrichment_enabled": False}})
    patch_case(h, "same chunk_method on a pipeline document with a config change: no backfill trigger", enriched,
               {"chunk_method": "naive", "parser_config": {"artifact_enrichment_enabled": False}},
               doc={"parser_id": "naive", "pipeline_id": "p1"})
    patch_case(h, "enrichment config change without a reset: backfill trigger", enriched,
               {"parser_config": {"artifact_enrichment_enabled": False}})
    patch_case(h, "pipeline_id with a config change, reset refuses", snap,
               {"pipeline_id": "p1", "parser_config": {"chunk_token_num": 256}}, reset_refuses=True)
    patch_case(h, "chunk_method only, same method", dict(copy.deepcopy(snap), layout_recognize="Docling",
                                                         enable_vision_rag=True, vision_retrieval_id=vid),
               {"chunk_method": "naive"})
    patch_case(h, "chunk_method only, switch to book", snap, {"chunk_method": "book"})
    patch_case(h, "chunk_method only, switch to resume", snap, {"chunk_method": "resume"}, validated=False,
               note="`resume` is not in UpdateDocumentReq's chunk_method allow-list")
    patch_case(h, "chunk_method only, switch to tag", snap, {"chunk_method": "tag"})
    patch_case(h, "chunk_method only, switch to audio", snap, {"chunk_method": "audio"})
    patch_case(h, "chunk_method with empty parser_config: the merged config is written, no defaults", snap,
               {"chunk_method": "naive", "parser_config": {}},
               note="`{}` validates to a (truthy) model, so the config block replaces req.parser_config with the "
                    "non-empty merged config and update_chunk_method writes no method defaults")
    patch_case(h, "stored config empty, chunk_method with empty parser_config", {},
               {"chunk_method": "naive", "parser_config": {}},
               note="the merged config is empty, so update_chunk_method writes the method defaults over the empty row")
    patch_case(h, "stored config empty, method switch with an empty parser_config", {},
               {"chunk_method": "book", "parser_config": {}},
               note="the merged config is empty, so the method switch's reset carries the method defaults")
    patch_case(h, "pipeline_id with an empty parser_config over a stored empty config", {},
               {"pipeline_id": "p1", "parser_config": {}},
               note="the carried config and remove_keys are empty: the reset writes no config")
    patch_case(h, "same chunk_method on a pipeline document with an ocr_override change: two resets", snap,
               {"chunk_method": "naive", "parser_config": {"ocr_override": explicit_de}},
               doc={"parser_id": "naive", "pipeline_id": "p1"},
               note="update_chunk_method's pipeline reset carries nothing (carry_config false), the config reset after "
                    "it carries the write")
    patch_case(h, "chunk_method only, switch to book, reparse blocked", snap, {"chunk_method": "book"},
               reset_refuses=True, note="the precondition refuses before update_chunk_method computes the defaults")
    patch_case(h, "chunk_method empty string: refused", snap, {"chunk_method": ""})
    patch_case(h, "picture document, method change refused", snap, {"chunk_method": "naive"},
               doc={"parser_id": "picture", "type": "visual", "name": "a.png"})
    patch_case(h, "rename with a config change", snap, {"name": "renamed.pdf", "parser_config": {"chunk_token_num": 256}})
    patch_case(h, "empty parser_config, no method", snap, {"parser_config": {}})
    patch_case(h, "no parser_config, no method", snap, {"name": "renamed.pdf"})
    patch_case(h, "stored config empty", {}, dialog)
    patch_case(h, "stored legacy ext removed by a config change (F-SET-6)", dict(copy.deepcopy(snap),
               ext={"toc_extraction": True, "chunk_token_num": 64}), {"parser_config": {"chunk_token_num": 256}})
    patch_case(h, "stored legacy ext removed by a chunk_method-only PATCH", dict(copy.deepcopy(snap),
               ext={"toc_extraction": True}), {"chunk_method": "book"})
    for name, pid, cfg in doc_shapes():
        patch_case(h, name + " <- UI dialog", cfg, dict(copy.deepcopy(dialog), chunk_method=pid),
                   doc={"parser_id": pid})
    for name, pid, cfg in list(doc_shapes())[:10]:
        patch_case(h, name + " <- chunk_method only", cfg, {"chunk_method": pid}, doc={"parser_id": pid})
    return helpers


def main():
    extract()
    helpers = build()
    for dev_id, declared in DECLARED_JOURNALS.items():
        for helper_name, cases in declared["cases"].items():
            for case_name in cases:
                if (dev_id, helper_name, case_name) not in DECLARED_USED:
                    raise SystemExit("%s: declared case %s / %s does not exist" % (dev_id, helper_name, case_name))
    deviations = {dev_id: dict(rule, kind="rule") for dev_id, rule in DEVIATIONS.items()}
    deviations.update({dev_id: {"fork": d["fork"], "lab": d["lab"], "kind": "declared journal (%s)" % d["kind"]}
                       for dev_id, d in DECLARED_JOURNALS.items()})
    sources = sorted({e["file"] for e in EXTRACTED.values()})
    out = {
        "header": {
            "generator": "vision_sidecar/harness/gen_fork_settings_golden.py",
            "manifest_source_head": json.loads(MANIFEST.read_text())["source_head"],
            "sources": {rel: MANIFEST_FILES[rel]["sha256"] for rel in sources},
            "extracted": EXTRACTED,
            "cuts": CUTS,
            "drift": "header.sources (whole-file digests, equal to manifest.json) is the regenerate trigger: any "
                     "change to one of these files needs a regenerated golden. header.extracted holds the sha256 of "
                     "each executed or hashed piece: a regenerated golden names the ports to re-check by the pieces "
                     "whose hash moved (the Go test records and compares them)",
            "case_fields": {
                "input / output": "the helper's arguments and its normalised result (JSON, sort_keys)",
                "exception": "the fork's own exception: {type, str, match: class}. Go asserts its presence and "
                             "class only (ValueError -> the port's named unknown-method error, AttributeError -> a "
                             "named error); `str` is CPython's message, never compared",
                "deviation": "the header.deviations entries that change this case: a rule (kind `rule`) that "
                             "changes it alone or whose removal changes the all-rules result, or the declared journal "
                             "(kind `declared journal`) that names it",
                "lab_output": "the result under all lab rules, or the fork's output with `calls` replaced by the "
                              "declared journal; present exactly on deviation cases; Go asserts it instead of output",
                "validated": "false on a route-path case whose input the fork's request model (UpdateDocumentReq / "
                             "UpdateDatasetReq) refuses before the helper runs: the record is the helper's behaviour, "
                             "not the route's (cross-checked in the lab runtime by test_fork_settings_golden.py)",
            },
            "document_fixture_defaults": ROW_DEFAULTS,
            "env": {"values": PRODUCTION_ENV,
                    "origin": "production ragflow_test read-only env, 2026-10-08 (VISION_SPARSE_* drive "
                              "get_parser_config's sparse defaults; MAX_CONCURRENT_* _deployment_limit)"},
            "corpus": {"file": "vision_sidecar/testdata/fork_settings_corpus.json",
                       "sha256": sha256(CORPUS.read_bytes()), "synthetic_values": SYNTHETIC},
            "deviations": deviations,
            "parser_ids": "every input uses the fork's parser ids (naive, not general); see the "
                          "get_parser_config `general` case",
            "reset_refusal_fixture": REFUSAL,
        },
        "helpers": {h.name: {"sources": h.sources, "note": h.note, "cases": h.cases} for h in helpers},
    }
    sys.stdout.write(json.dumps(out, indent=1, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
