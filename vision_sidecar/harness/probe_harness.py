"""Probe mode test harness (WP9 U3, PROBE.md): the probe worker's child launcher, the golden cases and the fork's own
functions the goldens are computed from.

The launcher is test_canonical_query's (model construction replaced by the golden generator's stubs, nothing else)
starting `canonical_probe.main()` instead of the query worker. With the flag `reference` the worker's
`retrieve_legs` is replaced by the fork's own job retrievals, cut by `ast` from the vendored
api/apps/restful_apis/coverage_api.py and evaluation_api.py (`_retrieve`; their modules cannot be imported in the
lab runtime) and run in the worker's world: same binding, same Dealer, same stubs, same fake gateway. A request id
starting with "cov" runs coverage_api._retrieve, "eval" evaluation_api._retrieve.

The pure-frame references are the vendored functions: `ground_rank`, `load_symbol_map_probes`,
`load_symbol_map_vocabulary_gaps` and the lexicon (rag/utils, importable), and `_score_retrieval`, `_chunk_docs`,
`_configured_symbol_map_dirs`, `_symbol_map_dirs`, `_available_symbol_maps` cut from the vendored route modules.
"""
import ast
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
VENDOR = SIDECAR / "vendor"
EVALUATION_API = "api/apps/restful_apis/evaluation_api.py"
COVERAGE_API = "api/apps/restful_apis/coverage_api.py"
MAP_FIXTURES = SIDECAR / "testdata" / "probe_maps"
# The coverage and evaluation jobs' frame parameters (wp9_design.md §3.2 "Job payload"): page 1, page_size 10,
# top_k 10, threshold 0.0, weight 0.3, the route's defaults for the rest.
JOB_PARAMS = {"page": 1, "size": 10, "similarity_threshold": 0.0, "vector_similarity_weight": 0.3, "knn_top_k": 10,
              "knn_num_candidates": 2048, "highlight": False, "rerank_candidates_count": None,
              "include_knowledge_compilation": True}
TOKEN = "token-a-0123456789abcdef"


def cut(rel, names, namespace):
    """The vendored functions `names` of `rel`, executed in `namespace` (their outside names); returns them."""
    text = (VENDOR / rel).read_text(encoding="utf-8")
    nodes: list[ast.stmt] = [n for n in ast.parse(text).body
                             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names]
    assert sorted(getattr(n, "name") for n in nodes) == sorted(names), (rel, names)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(VENDOR / rel), "exec"), namespace)
    return [namespace[name] for name in names]


def launcher():
    """test_canonical_query's launcher, starting the probe worker (and, with `reference`, the fork's _retrieve)."""
    from test_canonical_query import LAUNCHER
    tail = "raise SystemExit(cq.main())\n"
    assert LAUNCHER.endswith(tail)
    return LAUNCHER[:-len(tail)] + REFERENCE_PATCH + "import canonical_probe as cp\nif \"reference\" in FLAGS:\n" \
        "    cp.ProbeWorker.retrieve_legs = reference_retrieve_legs\nraise SystemExit(cp.main())\n"


REFERENCE_PATCH = r'''

async def reference_retrieve_legs(self, request, legs):
    # The fork's own job retrieval (coverage_api._retrieve or evaluation_api._retrieve, cut from the vendored
    # source) in this worker's world, with the embedding model the worker builds.
    import ast as _ast
    from pathlib import Path as _Path
    from lab_imports import VENDOR as _VENDOR
    from rag.app.tag import label_question
    from api.db.services.vision_pipeline import _expand_query_with_symbols
    assert legs["retrieval_by_children"] is False
    which = "coverage" if request["request_id"].startswith("cov") else "evaluation"
    rel = "api/apps/restful_apis/%s_api.py" % which
    text = (_VENDOR / rel).read_text(encoding="utf-8")
    node = next(n for n in _ast.parse(text).body if isinstance(n, _ast.AsyncFunctionDef) and n.name == "_retrieve")
    namespace = {"settings": self.modules["settings"], "label_question": label_question,
                 "_expand_query_with_symbols": _expand_query_with_symbols, "COVERAGE_TOP_K": 10, "EVAL_TOP_K": 10}
    exec(compile(_ast.Module(body=[node], type_ignores=[]), rel, "exec"), namespace)
    binding = cq.current()
    kb_ids = [kb["id"] for kb in request["kbs"]]
    kb = binding.rows[kb_ids[0]]
    embd_mdl = self.modules["llm_service"].LLMBundle(
        kb.tenant_id, dict(request["models"]["embedding"], api_key=self.keys["model"], model_type="embedding"))
    kbs = [binding.rows[kb_id] for kb_id in kb_ids]
    domains = legs["symbol_domains"]
    args = (request["params"]["question"], embd_mdl, list(request["tenant_ids"]), kb_ids, kbs)
    if which == "coverage":
        assert domains is None
        chunks = await namespace["_retrieve"](*args)
    else:
        chunks = await namespace["_retrieve"](*args, symbol_domains=set(domains) if domains is not None else None)
    for chunk in chunks:
        chunk.pop("vector", None)
    return {"chunks": chunks}

'''


def retrieve_frame(port, rid, kbs, legs, question, vision=False):
    """A probe `retrieve` frame: the query test's frame builder with the job parameters, plus `legs`."""
    from test_canonical_query import retrieve
    frame = retrieve(port, rid, kbs, token=TOKEN, vision=vision, question=question, **JOB_PARAMS)
    frame["legs"] = legs
    return frame


def retrieve_cases():
    """(name, request id, kbs, legs, question): the jobs' three retrievals (W4, W5) over the fake world's text and
    vision datasets. The `tcm` domain is the operator map mounted at /config/symbol_maps (the api's mount)."""
    from harness import q1_fake_gateway as fg
    none = {"symbol_domains": None, "retrieval_by_children": False}
    tcm = {"symbol_domains": ["tcm"], "retrieval_by_children": False}
    cases = []
    for label, kbs in (("text", [fg.KB1]), ("vision", [fg.KBV]), ("text, children", [fg.KB1])):
        cases += [("W4 coverage, %s" % label, "cov-%s" % label.replace(", ", "-"), kbs, none, fg.QUESTION),
                  ("evaluation without domains, %s" % label, "eval-none-%s" % label.replace(", ", "-"), kbs, none,
                   fg.QUESTION),
                  ("W5 evaluation with domains {tcm}, %s" % label, "eval-tcm-%s" % label.replace(", ", "-"), kbs, tcm,
                   fg.QUESTION)]
    return cases


def case_world(name):
    """The fake gateway world flags of a case: the vision points for the vision dataset; parent/child chunks for
    the children cases (where retrieval_by_children would replace the children by their parent)."""
    if name.endswith("vision"):
        return {"vision": True}
    if name.endswith("children"):
        return {"children": True}
    return {}


def is_vision(name):
    return name.endswith("vision")


STORE_KINDS = ("query", "scroll", "retrieve")


def store_reads(recorded):
    """The store reads of one request (kind, collection, digest of the body), in order: the expanded question and
    the alias leg change them even where the fake world's scores do not follow the query."""
    import hashlib
    return [{"kind": r["kind"], "collection": r["collection"],
             "body_sha256": hashlib.sha256(json.dumps(r["body"], sort_keys=True).encode()).hexdigest()}
            for r in recorded if r["kind"] in STORE_KINDS]


# ---------------------------------------------------------------- pure-frame goldens
GROUND_CASES = [
    ("ASCII word boundary at a hyphen", [{"content_with_weight": "the yin-yang symbol"}], ["yin"]),
    ("ASCII inside a word does not ground", [{"content_with_weight": "a yinyang symbol"}], ["yin"]),
    ("Unicode \\w before an ASCII term", [{"content_with_weight": "éyin and more"}], ["yin"]),
    ("casefold of an ASCII term", [{"content_with_weight": "Straße"}], ["STRASSE"]),
    ("single non-ASCII character is exact (sharp s)", [{"content_with_weight": "STRASSE"}], ["ß"]),
    ("single non-ASCII character is exact (omega)", [{"content_with_weight": "ω is small"}], ["Ω"]),
    ("single non-ASCII character found", [{"content_with_weight": "Ω is large"}], ["Ω"]),
    ("multi-character non-ASCII by casefold substring", [{"content_with_weight": "x督脉y"}], ["督脉"]),
    ("content key precedence: empty first key skipped",
     [{"content_with_weight": "", "content": "yin here", "content_ltks": "nothing"}], ["yin"]),
    ("content key precedence: first non-empty key wins",
     [{"content_with_weight": "nothing", "content": "yin here"}], ["yin"]),
    ("second chunk, branch from source_branch",
     [{"content_with_weight": "none"}, {"content_with_weight": "yin", "source_branch": "vision+text"}], ["yang", "yin"]),
    ("branch from modality", [{"content_with_weight": "yin", "modality": "vision"}], ["yin"]),
    ("branch default text", [{"content_with_weight": "yin", "source_branch": "  ", "modality": "text"}], ["yin"]),
    ("no chunks", [], ["yin"]),
    ("non-string content skipped", [{"content_with_weight": 7, "content": "yin"}], ["yin"]),
]

BOOK = "Neurobiology of Acupuncture.pdf"


def _chunk(doc, pages, region=None, field="page_num", **extra):
    chunk = {"docnm_kwd": doc, "doc_id": "id-" + doc[:4]}
    if pages is not None:
        chunk[field] = pages
    if region is not None:
        chunk["image_id"] = region
    chunk.update(extra)
    return chunk


def _case(*citations, negatives=()):
    def cite(item):
        doc, page, region = (list(item) + [None, None])[:3]
        return {"doc": doc, "page": page, "region": region}
    return {"question": "q", "gold_citations": [cite(c) for c in citations], "negatives": [cite(c) for c in negatives]}


# The vendored page-scoring tests (vendor/test/unit_test/api/test_eval_page_level_scoring.py) as chunk lists, plus
# W15's normalised citation values: (name, case sent, chunks, raw case the fork stored or None).
SCORE_CASES = [
    ("span: page 81 of a chunk on 81-82", _case((BOOK, 81)), [_chunk(BOOK, [81, 82])], None),
    ("span: page 82 of a chunk on 81-82", _case((BOOK, 82)), [_chunk(BOOK, [81, 82])], None),
    ("right book, wrong page", _case((BOOK, 90)), [_chunk(BOOK, [11])], None),
    ("several citations into one book", _case((BOOK, 88), (BOOK, 90), (BOOK, 91)), [_chunk(BOOK, [90])], None),
    ("gold without a page", _case((BOOK, None)), [_chunk(BOOK, [11])], None),
    ("chunk without pages is reported", _case((BOOK, 90)), [_chunk(BOOK, None)], None),
    ("mrr at the first page-level hit", _case((BOOK, 90)),
     [_chunk("other.pdf", [1]), _chunk(BOOK, [11]), _chunk(BOOK, [90])], None),
    ("crop scored on the crop", _case((BOOK, 90, "img-7")), [_chunk(BOOK, [90], region="IMG-7")], None),
    ("crop: text on the same page", _case((BOOK, 90, "img-7")), [_chunk(BOOK, [90], region="")], None),
    ("text citation not held to a region", _case((BOOK, 90)), [_chunk(BOOK, [90], region="img-7")], None),
    ("ladder: crop without pages", _case((BOOK, 90, "img-7")), [_chunk(BOOK, [], region="img-7")], None),
    ("tiers divide by the same count", _case((BOOK, 1), (BOOK, 2), ("other.pdf", 5)), [_chunk(BOOK, [1, 2])], None),
    ("normalised-equal gold counted once", _case(("Chopin.pdf", 90), ("chopin.pdf", 90)),
     [_chunk("chopin.pdf", [90])], None),
    ("pages from page_num_int", _case((BOOK, 151)), [_chunk(BOOK, [151, 152, 152], field="page_num_int")], None),
    ("pages from positions", _case((BOOK, 90)), [_chunk(BOOK, None, positions=[[90, 34, 359, 189, 274]])], None),
    ("scalar page and string page", _case((BOOK, 12)), [_chunk(BOOK, 12), _chunk(BOOK, "12")], None),
    ("crop from img_id", _case((BOOK, 90, "img-7")), [_chunk(BOOK, [90], img_id="img-7")], None),
    ("negative false positive only where judged", _case((BOOK, 1), negatives=[(BOOK, 5)]),
     [_chunk(BOOK, []), _chunk(BOOK, [5])], None),
    ("document identity by title prefix and id", _case(("neurobiology of acupuncture_ in - zeng.pdf", None)),
     [{"document_name": "Neurobiology of Acupuncture.pdf", "document_id": "D1", "page": 3}], None),
    ("no positives", _case(), [_chunk(BOOK, [1])], None),
    ("no chunks", _case((BOOK, 1)), [], None),
    # W15c: a NaN page is sent as null; the fork's int(nan) ValueError gives None as well.
    ("W15c NaN page sent as null", _case((BOOK, None)), [_chunk(BOOK, [11])],
     {"question": "q", "gold_citations": [{"doc": BOOK, "page": float("nan"), "region": None}], "negatives": []}),
    # W15d: non-finite doc and region are sent as their str() form, which the fork lower-cases and scores.
    ("W15d Infinity doc and NaN region sent as text", _case(("inf", 3, "nan")),
     [_chunk("inf", [3], region="NaN")],
     {"question": "q", "gold_citations": [{"doc": float("inf"), "page": 3, "region": float("nan")}], "negatives": []}),
]
# W15b: a ±Infinity page: the fork's _gold_citations raises OverflowError (not caught by its ValueError/TypeError
# handler); the job records str(exc) in the case's error row. Go records the row without a frame.
OVERFLOW_PAGES = (float("inf"), float("-inf"))


# Malformed stored cases (review r1 #1): the fork's evaluation runner records {"question", "error": str(exc)} for a case
# its _gold_citations cannot read. (name, raw stored case, the case Go sends: malformed parts unprojected, a
# non-finite malformed value replaced by a finite one of the same type, parts after the first malformed one dropped.)
_NAN, _INF = float("nan"), float("inf")
RUNNER_CASES = [
    ("citations a string", {"question": "q1", "gold_citations": "abc", "negatives": []},
     {"question": "q1", "gold_citations": "abc", "negatives": []}),
    ("a string citation after a valid one", {"question": "q2", "gold_citations": [{"doc": "b.pdf", "page": 1}, "x"],
                                             "negatives": []},
     {"question": "q2", "gold_citations": [{"doc": "b.pdf", "page": 1, "region": None}, "x"], "negatives": []}),
    ("a list citation", {"question": "q3", "gold_citations": [["b.pdf"]]},
     {"question": "q3", "gold_citations": [["b.pdf"]], "negatives": []}),
    ("citations an int", {"question": "q4", "gold_citations": 5}, {"question": "q4", "gold_citations": 5, "negatives": []}),
    ("citations true", {"question": "q5", "gold_citations": True},
     {"question": "q5", "gold_citations": True, "negatives": []}),
    ("citations Infinity", {"question": "q6", "gold_citations": _INF},
     {"question": "q6", "gold_citations": 1.0, "negatives": []}),
    ("a NaN citation", {"question": "q7", "gold_citations": [_NAN]},
     {"question": "q7", "gold_citations": [1.0], "negatives": []}),
    ("a list citation holding NaN", {"question": "q8", "gold_citations": [[_NAN]]},
     {"question": "q8", "gold_citations": [[0]], "negatives": []}),
    ("negatives an object holding NaN", {"question": "q9", "gold_citations": [{"doc": "b.pdf"}], "negatives": {"a": _NAN}},
     {"question": "q9", "gold_citations": [{"doc": "b.pdf", "page": None, "region": None}], "negatives": {"a": None}}),
    ("a malformed citation before an Infinity page",
     {"question": "q10", "gold_citations": ["x", {"doc": "b.pdf", "page": _INF}], "negatives": [{"doc": "c.pdf"}]},
     {"question": "q10", "gold_citations": ["x"], "negatives": []}),
    ("an Infinity page before a malformed citation",
     {"question": "q11", "gold_citations": [{"doc": "b.pdf", "page": _INF}, "x"]}, None),
    ("a number question", {"question": 5, "gold_citations": "abc"}, {"question": 5, "gold_citations": "abc", "negatives": []}),
]


def runner_rows(namespace, cases):
    """The vendored evaluation runner (_run_retrieval_eval, cut from evaluation_api.py) over `cases`, with stubs for
    its reads (no chunk is retrieved): its result rows, by question text."""
    import asyncio
    import logging
    import time
    from typing import Any
    job: dict[str, Any] = {"status": "running"}
    ns: dict[str, Any] = dict(namespace, _EVAL_JOBS={"k": job}, get_gold_set=lambda kb_id: cases,
              LLMBundle=lambda tenant, cfg: None, _resolve_kb_embedding_model_config=lambda kb: None,
              detect_symbol_domains=lambda kb_ids: None, EVAL_CONCURRENCY=1, asyncio=asyncio, logging=logging,
              time=time)

    async def _retrieve(*args, **kwargs):
        return []
    ns["_retrieve"] = _retrieve
    cut(EVALUATION_API, ["_run_retrieval_eval"], ns)
    from types import SimpleNamespace
    run: Any = ns["_run_retrieval_eval"]
    asyncio.run(run("k", SimpleNamespace(id="kb", tenant_id="t")))
    assert job["status"] == "done", job
    return {row["question"]: row for row in job["result"]["cases"]}


def map_dirs():
    """The fixture layout of W12/W13: a bundled dir and an operator dir (later wins in the fork's name resolution,
    overlays in the lexicon), with a same-stem map in both and an unparsable operator map."""
    return [MAP_FIXTURES / "bundled", MAP_FIXTURES / "operator"]


# A configured location that does not exist: the R-10 failed listing of the goldens (lexicon `listing_errors` and
# the map-name listing's FileNotFoundError).
ABSENT_DIR = MAP_FIXTURES / "absent"


class MapPatch:
    """Points the lexicon loader and the map-name resolution at the fixtures (in one process): the lexicon's
    default dir is the bundled fixture dir and RAGFLOW_SYMBOL_MAP_PATHS the operator one (or `operator` when given);
    `_symbol_map_dirs` of the given namespaces answers both dirs (its own /config/symbol_maps would read the
    operator's real maps)."""

    def __init__(self, lexicon_module, *namespaces, operator=None):
        self.lexicon = lexicon_module
        self.namespaces = namespaces
        self.operator = operator

    def __enter__(self):
        bundled, operator = map_dirs()
        operator = self.operator or operator
        self.saved = (self.lexicon._default_symbol_map_dir, os.environ.get("RAGFLOW_SYMBOL_MAP_PATHS"),
                      [ns["_symbol_map_dirs"] for ns in self.namespaces])
        self.lexicon._default_symbol_map_dir = lambda: bundled
        os.environ["RAGFLOW_SYMBOL_MAP_PATHS"] = str(operator)
        for ns in self.namespaces:
            ns["_symbol_map_dirs"] = lambda: [bundled, operator]
        self.lexicon.get_symbol_lexicon.cache_clear()
        return self

    def __exit__(self, *exc):
        default, env, dirs = self.saved
        self.lexicon._default_symbol_map_dir = default
        if env is None:
            os.environ.pop("RAGFLOW_SYMBOL_MAP_PATHS", None)
        else:
            os.environ["RAGFLOW_SYMBOL_MAP_PATHS"] = env
        for ns, saved in zip(self.namespaces, dirs):
            ns["_symbol_map_dirs"] = saved
        self.lexicon.get_symbol_lexicon.cache_clear()


PLAN_NAMES = ("alpha", "shared", "broken", "missing")
# The coverage_api.py functions fork_eval_copy.py copies (and the goldens cut from the vendored source).
COPIED_MAP_FUNCTIONS = ["_configured_symbol_map_dirs", "_symbol_map_dirs", "_available_symbol_maps"]


def compute_reference():
    """The pure frames' answers by the vendored functions (lab runtime, vendor on sys.path)."""
    from rag.utils import corpus_coverage, symbol_lexicon
    from common.file_utils import get_project_base_directory
    namespace = {"os": os, "Path": Path, "get_project_base_directory": get_project_base_directory,
                 "list_symbol_map_files": symbol_lexicon.list_symbol_map_files}
    cut(EVALUATION_API, ["_gold_citations", "_normalized_title", "_doc_identity_match", "_chunk_docs",
                         "_score_retrieval"], namespace)
    cut(COVERAGE_API, COPIED_MAP_FUNCTIONS, namespace)
    out = {"ground": [], "score": [], "overflow": [], "plan": [], "symbol_maps": None, "runner": [],
           "symbol_maps_failed": None, "plan_failed": None}
    for name, chunks, terms in GROUND_CASES:
        rank, term, branch = corpus_coverage.ground_rank(chunks, terms)
        out["ground"].append({"name": name, "chunks": chunks, "terms": terms,
                              "answer": {"rank": rank, "term": term, "branch": branch}})
    for name, case, chunks, raw in SCORE_CASES:
        answer = namespace["_score_retrieval"](raw if raw is not None else case, namespace["_chunk_docs"](chunks))
        out["score"].append({"name": name, "case": case, "chunks": chunks, "answer": answer})
    for page in OVERFLOW_PAGES:
        raw = {"question": "q", "gold_citations": [{"doc": BOOK, "page": page, "region": None}], "negatives": []}
        try:
            namespace["_score_retrieval"](raw, [])
            error = None
        except OverflowError as exc:
            error = str(exc)
        out["overflow"].append({"page": repr(page), "error": error})
    rows = runner_rows(namespace, [raw for _, raw, _ in RUNNER_CASES])
    for name, raw, sent in RUNNER_CASES:
        row = rows[str(raw["question"]).strip()]
        out["runner"].append({"name": name, "raw_json": json.dumps(raw, sort_keys=True), "sent": sent, "row": row})
    with MapPatch(symbol_lexicon, namespace):
        available = namespace["_available_symbol_maps"]()
        for name in PLAN_NAMES:
            path = available.get(name)
            if path is None:
                answer = {"unknown": True}
            else:
                try:
                    gaps = corpus_coverage.load_symbol_map_vocabulary_gaps(path)
                    answer = {"probes": corpus_coverage.load_symbol_map_probes(path),
                              "vocabulary_gaps": {s: list(o) for s, o in sorted(gaps.items())}}
                except Exception as exc:  # the unparsable map: the fork's job ends error with str(exc)
                    answer = {"exception": type(exc).__name__}
            out["plan"].append({"symbol_map": name, "answer": answer, "file": str(path) if path else None})
        out["symbol_maps"] = reference_symbol_maps(symbol_lexicon, namespace)
    # R-10: a configured location that cannot be listed (both pairs set: the lexicon's listing_errors and the
    # map-name listing's exception), and the coverage_plan answer of that listing.
    with MapPatch(symbol_lexicon, namespace, operator=ABSENT_DIR):
        out["symbol_maps_failed"] = reference_symbol_maps(symbol_lexicon, namespace)
        out["plan_failed"] = {"symbol_map": "alpha", "answer": {"read_error": out["symbol_maps_failed"]["available_error"]}}
    return out


def reference_symbol_maps(symbol_lexicon, namespace):
    """The `symbol_maps` answer by the vendored functions: the loader's files, the lexicon's domains and listing
    errors, and `_available_symbol_maps` (empty with the exception's repr when it raised)."""
    import hashlib
    try:
        available, error = sorted(namespace["_available_symbol_maps"]()), None
    except Exception as exc:
        available, error = [], repr(exc)
    lexicon = symbol_lexicon.get_symbol_lexicon()
    return {"maps": [{"name": str(p), "sha256": hashlib.sha256(Path(p).read_bytes()).hexdigest()}
                     for p in symbol_lexicon._iter_symbol_map_paths()[0]],
            "available": available, "available_error": error,
            "known_domains": sorted(lexicon.known_domains), "listing_errors": list(lexicon.listing_errors)}


def dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def ProbeProcess(gateway, *flags):
    """test_canonical_query.WorkerProcess running the probe launcher (flags: "reference", the query flags)."""
    import subprocess
    import sys
    from test_canonical_query import WorkerProcess

    class Probe(WorkerProcess):
        def __init__(self, gateway, *flags):  # noqa: the parent starts the query launcher
            self.gateway = gateway
            self.process = subprocess.Popen([sys.executable, "-B", "-c", launcher(), *flags], stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(SIDECAR),
                                            env={"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0"})
            assert self.process.stdout is not None
            self.out = self.process.stdout.fileno()

        def recv_after(self, frame, timeout=600):
            self.send(frame)
            return self.recv(timeout=timeout)

    return Probe(gateway, *flags)
