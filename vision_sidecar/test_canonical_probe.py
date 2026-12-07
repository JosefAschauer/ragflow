"""Probe mode (WP9 U3, PROBE.md; wp9_design.md §3.2, pins W2-W6b, W9-W13, W15).

Anywhere: the `legs` reader, query mode's refusals (unchanged code), the copy's drift pins, the bootstrap's probe mode
and the pure frames' shape refusals. Lab runtime: the pure frames against testdata/probe_compute_goldens.json (the
vendored functions), a real isolate("probe"), and the probe worker as a child process over the fake read gateway
against testdata/probe_retrieve_goldens.json (the fork's own job retrievals in the same world); both generators
(harness/gen_probe_goldens.py) still print the committed files."""
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import canonical as c
import canonical_bootstrap as bootstrap
import canonical_probe as cp
import canonical_query as cq
from harness import probe_harness as ph
from harness import q1_fake_gateway as fg

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "vendor"
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
COMPUTE = HERE / "testdata" / "probe_compute_goldens.json"
RETRIEVE = HERE / "testdata" / "probe_retrieve_goldens.json"
GENERATOR = HERE / "harness" / "gen_probe_goldens.py"
ALLOW = {("127.0.0.1", 9384)}
NONE_LEGS = {"symbol_domains": None, "retrieval_by_children": False}


def frame(legs=NONE_LEGS, **params):
    out = ph.retrieve_frame(9384, "req-1", [fg.KB1], legs, fg.QUESTION)
    out["params"].update(params)
    if legs is None:
        del out["legs"]
    return out


class LegsTests(unittest.TestCase):
    def test_valid_legs(self):
        for legs in (NONE_LEGS, {"symbol_domains": None, "retrieval_by_children": True},
                     {"symbol_domains": ["music", "tcm"], "retrieval_by_children": False},
                     {"symbol_domains": ["tcm"], "retrieval_by_children": True}):
            with self.subTest(legs=legs):
                request, read = cp.read_probe_request(frame(dict(legs)), ALLOW)
                self.assertEqual(read, legs)
                self.assertNotIn("legs", request)
                self.assertEqual(request["params"], frame()["params"])

    def test_w3_retrieve_without_legs(self):
        with self.assertRaisesRegex(c.BoundaryError, "^legs$"):
            cp.read_probe_request(frame(None), ALLOW)

    def test_w6_symbol_domains_refusals(self):
        for domains in ([], ["tcm", "music"], ["tcm", "tcm"], ["tcm", 1], [None], "tcm", {"tcm": 1}, 0, False):
            with self.subTest(domains=domains), self.assertRaisesRegex(c.BoundaryError, "^legs$"):
                cp.read_probe_request(frame({"symbol_domains": domains, "retrieval_by_children": False}), ALLOW)

    def test_w6b_retrieval_by_children_is_a_json_bool_and_legs_exact(self):
        for value in (0, 1, "false", "true", None, 0.0):
            with self.subTest(value=value), self.assertRaisesRegex(c.BoundaryError, "^legs$"):
                cp.read_probe_request(frame({"symbol_domains": None, "retrieval_by_children": value}), ALLOW)
        for legs in ({"symbol_domains": None, "retrieval_by_children": False, "extra": 1},
                     {"symbol_domains": None}, {"retrieval_by_children": False}, [], None, "legs"):
            with self.subTest(legs=legs), self.assertRaisesRegex(c.BoundaryError, "^legs$"):
                cp.read_probe_request(dict(frame(), legs=legs), ALLOW)

    def test_legs_are_read_before_the_query_frame(self):
        bad = frame({"symbol_domains": [], "retrieval_by_children": False}, question=" padded ")
        with self.assertRaisesRegex(c.BoundaryError, "^legs$"):
            cp.read_probe_request(bad, ALLOW)
        with self.assertRaisesRegex(c.BoundaryError, "^question$"):
            cp.read_probe_request(frame(question=" padded "), ALLOW)
        with self.assertRaisesRegex(c.BoundaryError, "^envelope_fields$"):
            cp.read_probe_request(dict(frame(), extra=1), ALLOW)


class QueryModeUnchangedTests(unittest.TestCase):
    def test_w2_query_mode_refuses_a_frame_with_legs(self):
        with self.assertRaisesRegex(c.BoundaryError, "^envelope_fields$"):
            cq.read_request(frame(), ALLOW)
        cq.read_request(frame(None), ALLOW)

    def test_w9_query_mode_refuses_the_pure_frames(self):
        for kind in cp.PURE_FRAMES:
            with self.subTest(kind=kind), self.assertRaisesRegex(c.BoundaryError, "^frame_type$"):
                cq.Worker.handle(cq.Worker.__new__(cq.Worker), {"type": kind, "request_id": "r-1"}, None)

    def test_probe_mode_serves_no_embedding_check(self):
        with self.assertRaisesRegex(c.BoundaryError, "^frame_type$"):
            cp.ProbeWorker.handle(cp.ProbeWorker.__new__(cp.ProbeWorker), {"type": "embedding_check", "request_id": "r-1"}, None)


class RetrieveLegsPlumbingTests(unittest.TestCase):
    """The legs reach Dealer.retrieval as the fork's job retrievals pass them (a stub retriever records the call).
    Dealer's alias leg (`symbol_domains`) is not observable through the fake gateway: in the Qdrant dense branch its
    match-text terms reach only the hit highlights (qdrant_conn.py _point_to_hit), and the jobs send highlight false;
    this pins the argument itself (W5)."""

    def run_legs(self, legs, question="cold herb decoction"):
        import asyncio
        calls = []

        class Retriever:
            async def retrieval(self, question, *args, **kwargs):
                calls.append(("retrieval", question, kwargs))
                return {"chunks": [{"chunk_id": "c1", "vector": [1.0]}], "total": 1}

            def retrieval_by_children(self, chunks, tenant_ids):
                calls.append(("children", len(chunks)))
                return chunks

        worker = cp.ProbeWorker.__new__(cp.ProbeWorker)
        worker.keys = {"model": "", "rerank": ""}
        worker.modules = {"settings": SimpleNamespace(retriever=Retriever()),
                          "llm_service": SimpleNamespace(LLMBundle=lambda tenant, cfg: ("bundle", tenant))}
        worker.probe = {"vision_pipeline": SimpleNamespace(
            _expand_query_with_symbols=lambda q, domains: "%s +%s" % (q, ",".join(sorted(domains))))}
        request, legs = cp.read_probe_request(frame(legs, question=question), ALLOW)
        cq._BOUND["current"] = cq.Binding(request)
        try:
            ranks = asyncio.run(worker.retrieve_legs(request, legs))
        finally:
            cq._BOUND["current"] = None
        return calls, ranks

    def test_w4_null_domains_no_children(self):
        calls, ranks = self.run_legs(NONE_LEGS)
        self.assertEqual(calls[0][1], "cold herb decoction")
        self.assertIsNone(calls[0][2]["symbol_domains"])
        self.assertEqual([c[0] for c in calls], ["retrieval"])
        self.assertNotIn("vector", ranks["chunks"][0])

    def test_w5_domains_expand_and_reach_the_alias_leg(self):
        calls, _ = self.run_legs({"symbol_domains": ["music", "tcm"], "retrieval_by_children": False})
        self.assertEqual(calls[0][1], "cold herb decoction +music,tcm")
        self.assertEqual(calls[0][2]["symbol_domains"], {"music", "tcm"})
        self.assertEqual([c[0] for c in calls], ["retrieval"])

    def test_children_when_asked(self):
        calls, _ = self.run_legs({"symbol_domains": None, "retrieval_by_children": True})
        self.assertEqual([c[0] for c in calls], ["retrieval", "children"])

    def test_query_mode_keeps_its_defaults(self):
        import inspect
        params = inspect.signature(cq.Worker.retrieve).parameters
        self.assertEqual((params["symbol_domains"].default, params["by_children"].default), (None, True))


class SharedFrameTests(unittest.TestCase):
    """testdata/probe_frames.json is Go's RetrieveLegs frames for the jobs' payload (route TestRetrieveLegsJobFrame);
    the probe worker's reader admits each, query mode refuses each (wp9_design.md §3.2 (b))."""

    def test_the_probe_reader_admits_gos_frames(self):
        frames = json.loads((HERE / "testdata" / "probe_frames.json").read_text(encoding="utf-8"))["frames"]
        self.assertEqual([f["legs"] for f in frames], [NONE_LEGS, {"symbol_domains": ["tcm"], "retrieval_by_children": False}])
        for value in frames:
            with self.subTest(legs=value["legs"]):
                request, legs = cp.read_probe_request(value, {("model-stub.invalid", 80)})
                self.assertEqual(legs, value["legs"])
                self.assertEqual(request["params"], dict(ph.JOB_PARAMS, question=fg.QUESTION, doc_ids=None))
                self.assertIs(type(request["params"]["similarity_threshold"]), float)
                with self.assertRaisesRegex(c.BoundaryError, "^envelope_fields$"):
                    cq.read_request(value, {("model-stub.invalid", 80)})


class PureFrameShapeTests(unittest.TestCase):
    """The pure frames' own refusals, before any fork function runs."""

    def test_refusals(self):
        never = SimpleNamespace(ground_rank=None, load_symbol_map_probes=None, _score_retrieval=None,
                                _available_symbol_maps=None)
        base = {"type": "x", "request_id": "r"}
        cases = [
            (lambda f: cp.ground(f, never), dict(base, chunks=[], terms=[], extra=1), "envelope_fields"),
            (lambda f: cp.ground(f, never), dict(base, chunks={}, terms=[]), "ground_chunks"),
            (lambda f: cp.ground(f, never), dict(base, chunks=["x"], terms=[]), "ground_chunks"),
            (lambda f: cp.ground(f, never), dict(base, chunks=[], terms=["a", 1]), "ground_terms"),
            (lambda f: cp.score(f, never), dict(base, case={}, chunks=[]), "score_case"),
            (lambda f: cp.score(f, never), dict(base, case={"question": "q", "gold_citations": [{"doc": "d"}],
                                                             "negatives": []}, chunks=[]), "score_case"),
            (lambda f: cp.score(f, never), dict(base, case={"question": "q", "gold_citations": [],
                                                             "negatives": None}, chunks=[]), "score_case"),
            (lambda f: cp.score(f, never), dict(base, case={"question": "q", "gold_citations": [], "negatives": []},
                                                chunks=[1]), "score_chunks"),
            (lambda f: cp.score(f, never), dict(base, case={"question": "q", "gold_citations": [0, "x"],
                                                             "negatives": []}, chunks=[]), "score_case"),
            (lambda f: cp.score(f, never), dict(base, case={"question": "q", "gold_citations": 0,
                                                             "negatives": []}, chunks=[]), "score_case"),
            (lambda f: cp.coverage_plan(f, {}, never), dict(base, symbol_map=1), "symbol_map"),
            (lambda f: cp.coverage_plan(f, {}, never), dict(base), "envelope_fields"),
        ]
        for call, value, code in cases:
            with self.subTest(value=value), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                call(value)
        self.assertEqual(cp.coverage_plan(dict(base, symbol_map="nope"), SimpleNamespace(_available_symbol_maps=dict),
                                          never), {"unknown": True})


class ListingFailureFrameTests(unittest.TestCase):
    """R-10: the map names are listed per frame; a listing that raises is answered, never read as "no map"."""

    @staticmethod
    def copy(*answers):
        calls = list(answers)

        def listing():
            answer = calls.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer
        return SimpleNamespace(_available_symbol_maps=listing)

    LEXICON = {"maps": [], "known_domains": ["tcm"], "listing_errors": []}
    DENIED = PermissionError(13, "Permission denied", "/config/symbol_maps")

    def test_symbol_maps_answers_the_listing_error_and_recovers(self):
        copy = self.copy(self.DENIED, {"tcm": Path("/m/tcm.json")})
        self.assertEqual(cp.symbol_maps(self.LEXICON, copy), dict(
            self.LEXICON, available=[], available_error="PermissionError(13, 'Permission denied')"))
        self.assertEqual(cp.symbol_maps(self.LEXICON, copy), dict(self.LEXICON, available=["tcm"], available_error=None))

    def test_coverage_plan_answers_read_error_under_a_failing_listing(self):
        corpus = SimpleNamespace(load_symbol_map_probes=lambda path: [{"concept": "c", "queries": [], "terms": []}],
                                 load_symbol_map_vocabulary_gaps=lambda path: {})
        copy = self.copy(self.DENIED, {"tcm": Path("/m/tcm.json")})
        frame = {"type": "coverage_plan", "request_id": "r", "symbol_map": "tcm"}
        self.assertEqual(cp.coverage_plan(frame, copy, corpus), {"read_error": "PermissionError(13, 'Permission denied')"})
        self.assertEqual(cp.coverage_plan(frame, copy, corpus),
                         {"probes": [{"concept": "c", "queries": [], "terms": []}], "vocabulary_gaps": {}})

    def test_a_map_that_does_not_parse_is_not_a_listing_error(self):
        def broken(path):
            raise ValueError("Expecting value")
        corpus = SimpleNamespace(load_symbol_map_probes=broken, load_symbol_map_vocabulary_gaps=broken)
        frame = {"type": "coverage_plan", "request_id": "r", "symbol_map": "tcm"}
        with self.assertRaisesRegex(ValueError, "^Expecting value$"):
            cp.coverage_plan(frame, self.copy({"tcm": Path("/m/tcm.json")}), corpus)


def vendored(rel, name):
    source = (VENDOR / rel).read_text(encoding="utf-8")
    nodes = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(nodes) == 1
    return source, nodes[0]


class CopyDriftTests(unittest.TestCase):
    """fork_eval_copy.py lives outside the vendor tree, so the manifest cannot hold it: these digests are its record
    (sha256 of ast.get_source_segment of each vendored function; evaluation_api at fork 22bb64331, coverage_api at
    fork 317a1ee02, the three map functions as R-10's fc9848db9 left them)."""

    REVIEWED = {
        (ph.EVALUATION_API, "_gold_citations"): "4e1b54720be77f440707b73b0375760b618bfe4a86c2e4338f00874c8f13d822",
        (ph.EVALUATION_API, "_normalized_title"): "84862a867a62a3d7e2e2b45fd597f5212b7a43f8c5b1dc3fac7f088ea19041e3",
        (ph.EVALUATION_API, "_doc_identity_match"): "d15f022d753bf7023c3fd86295cc48aac4779a5266cca102e14ec42e303ceacf",
        (ph.EVALUATION_API, "_chunk_docs"): "11853e80eecad62a10ebf1440ab75f51fb682b20fa5354f52610d89e1a521d8c",
        (ph.EVALUATION_API, "_score_retrieval"): "7e5c15975e1c859122839aabd4df31046d21b265f8a86ad32d0687058cbfe734",
        (ph.COVERAGE_API, "_configured_symbol_map_dirs"):
            "9e7852bb60cd0233d94d74c1787317dd5bf107016c590edb27cb06c36b299dfe",
        (ph.COVERAGE_API, "_symbol_map_dirs"): "f523965281348909c39e4bd8f5578a5baf017743e33896248b599facee87c766",
        (ph.COVERAGE_API, "_available_symbol_maps"): "207505871c59f461e099c6fd9de4c847d6a874f9c77fc6a2ea448c43112de9fa",
    }

    def test_the_vendored_functions_are_the_reviewed_ones(self):
        for (rel, name), digest in self.REVIEWED.items():
            source, node = vendored(rel, name)
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            self.assertEqual(hashlib.sha256(segment.encode()).hexdigest(), digest, name)

    # The jobs' fork constants (the Go probe block's defaults 10/0/3/10 equal them) and the evaluation runner's
    # per-case body (the error row {question: str(question or "").strip(), error: str(exc)} Go's Score reproduces).
    CONSTANTS = {
        (ph.COVERAGE_API, "COVERAGE_TOP_K"): "15fc1a8f267209cdf6143a768b3571a6b437a172824bbec7dd449b5f019738ac",
        (ph.COVERAGE_API, "COVERAGE_MAX_QUERIES"): "eee724caaf426d964779927eb7c07b381eedec1272a9070fd164d693906c2af5",
        (ph.COVERAGE_API, "COVERAGE_COVERED_RANK"): "d0bbf4daf883b06ad8464a9425aa57f79625ddb2daf2a76c6585369038a6a77b",
        (ph.EVALUATION_API, "EVAL_TOP_K"): "55cdcdd74f52dff0a7e11a9577e91b021368f2dc45cde2aa899d015b4d68d376",
    }
    RUNNER_ONE = "5d5aed25b682e10c84e52bdc3aa91a541032870e460ebda565e390e037c393e6"

    def test_the_vendored_constants_are_the_reviewed_ones(self):
        for (rel, name), digest in self.CONSTANTS.items():
            source = (VENDOR / rel).read_text(encoding="utf-8")
            nodes = [n for n in ast.parse(source).body if isinstance(n, ast.Assign) and len(n.targets) == 1
                     and getattr(n.targets[0], "id", None) == name]
            self.assertEqual(len(nodes), 1, name)
            segment = ast.get_source_segment(source, nodes[0])
            assert segment is not None
            self.assertEqual(hashlib.sha256(segment.encode()).hexdigest(), digest, name)

    def test_the_vendored_runner_case_body_is_the_reviewed_one(self):
        source = (VENDOR / ph.EVALUATION_API).read_text(encoding="utf-8")
        runner = [n for n in ast.parse(source).body
                  if isinstance(n, ast.AsyncFunctionDef) and n.name == "_run_retrieval_eval"]
        self.assertEqual(len(runner), 1)
        ones = [n for n in ast.walk(runner[0]) if isinstance(n, ast.AsyncFunctionDef) and n.name == "one"]
        self.assertEqual(len(ones), 1)
        segment = ast.get_source_segment(source, ones[0])
        assert segment is not None
        self.assertEqual(hashlib.sha256(segment.encode()).hexdigest(), self.RUNNER_ONE)

    def test_the_copy_is_the_vendored_statements(self):
        copy = ast.parse((HERE / "fork_eval_copy.py").read_text(encoding="utf-8"))
        copied = {n.name: n for n in copy.body if isinstance(n, ast.FunctionDef)}
        self.assertEqual(sorted(copied), sorted(name for _, name in self.REVIEWED))
        for rel, name in self.REVIEWED:
            self.assertEqual(ast.dump(copied[name]), ast.dump(vendored(rel, name)[1]), name)
        imports = [ast.unparse(n) for n in copy.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual(imports, ["from __future__ import annotations", "import os", "from pathlib import Path",
                                   "from common.file_utils import get_project_base_directory",
                                   "from rag.utils.symbol_lexicon import list_symbol_map_files"])


class BootstrapTests(unittest.TestCase):
    def test_probe_mode_is_long_lived_and_reads_the_maps(self):
        self.assertIn(bootstrap.PROBE_MODE, bootstrap.LONG_LIVED_MODES)
        self.assertNotIn(bootstrap.PROBE_MODE, bootstrap.BUDGETS)
        self.assertEqual(bootstrap.SYMBOL_MAP_MODES, (bootstrap.ANSWER_MODE, bootstrap.PROBE_MODE))

    def test_the_database_endpoint_is_refused_in_probe_mode(self):
        with patch.object(bootstrap, "_MODE", bootstrap.PROBE_MODE), \
                self.assertRaisesRegex(c.BoundaryError, "^database_endpoint$"):
            bootstrap.allow_database("127.0.0.1", 3306)


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class ComputeGoldenTests(unittest.TestCase):
    """W10-W13, W15: the probe worker's pure-frame functions answer each case as the vendored functions."""

    @classmethod
    def setUpClass(cls):
        from canonical_bootstrap import write_inert_config
        from lab_imports import activate
        write_inert_config()
        activate(resource_base="/lab-assets")
        cls.golden = json.loads(COMPUTE.read_text(encoding="utf-8"))
        cls.probe = cp.load_probe_modules()

    def test_w10_ground(self):
        self.assertGreaterEqual(len(self.golden["ground"]), 15)
        for cell in self.golden["ground"]:
            with self.subTest(cell=cell["name"]):
                answer = cp.ground({"type": "ground", "request_id": "r", "chunks": cell["chunks"],
                                    "terms": cell["terms"]}, self.probe["corpus_coverage"])
                self.assertEqual(answer, cell["answer"])

    def test_w11_w15_score(self):
        self.assertGreaterEqual(len(self.golden["score"]), 23)
        for cell in self.golden["score"]:
            with self.subTest(cell=cell["name"]):
                answer = cp.score({"type": "score", "request_id": "r", "case": cell["case"], "chunks": cell["chunks"]},
                                  self.probe["copy"])
                self.assertEqual(json.loads(json.dumps(answer)), cell["answer"])

    def test_malformed_cases_raise_the_runners_error(self):
        # Review r1 #1: the case Go sends for a malformed stored case makes the worker's scorer raise exactly the
        # exception the fork's runner recorded for the raw case (the cell's row, from the vendored runner).
        cells = [cell for cell in self.golden["runner"] if cell["sent"] is not None]
        self.assertGreaterEqual(len(cells), 11)
        for cell in cells:
            with self.subTest(cell=cell["name"]):
                with self.assertRaises(Exception) as caught:
                    cp.score({"type": "score", "request_id": "r", "case": cell["sent"], "chunks": []}, self.probe["copy"])
                self.assertNotIsInstance(caught.exception, c.BoundaryError)
                self.assertEqual(str(caught.exception), cell["row"]["error"])

    def test_w15b_infinite_page_raises_in_the_scorer(self):
        # Go records this row without a frame; the text is the fork's str(exc).
        self.assertEqual([cell["error"] for cell in self.golden["overflow"]],
                         ["cannot convert float infinity to integer"] * 2)
        for page in ph.OVERFLOW_PAGES:
            raw = {"question": "q", "gold_citations": [{"doc": ph.BOOK, "page": page, "region": None}], "negatives": []}
            with self.assertRaisesRegex(OverflowError, "^cannot convert float infinity to integer$"):
                self.probe["copy"]._score_retrieval(raw, [])

    def test_w12_w13_coverage_plan_and_symbol_maps(self):
        copy = self.probe["copy"]
        with ph.MapPatch(self.probe["symbol_lexicon"], copy.__dict__):
            for cell in self.golden["plan"]:
                with self.subTest(symbol_map=cell["symbol_map"]):
                    request = {"type": "coverage_plan", "request_id": "r", "symbol_map": cell["symbol_map"]}
                    if "exception" in cell["answer"]:
                        with self.assertRaises(Exception) as caught:
                            cp.coverage_plan(request, copy, self.probe["corpus_coverage"])
                        self.assertEqual(type(caught.exception).__name__, cell["answer"]["exception"])
                    else:
                        self.assertEqual(json.loads(json.dumps(
                            cp.coverage_plan(request, copy, self.probe["corpus_coverage"]))), cell["answer"])
            maps = cp.symbol_maps(cp.read_lexicon(self.probe["symbol_lexicon"]), copy)
        self.assertEqual(maps, self.golden["symbol_maps"])
        self.assertEqual((maps["available_error"], maps["listing_errors"]), (None, []))
        # W12: the later dir's file serves the name (no bundled concept), while the lexicon overlays both files.
        shared = next(cell for cell in self.golden["plan"] if cell["symbol_map"] == "shared")
        self.assertTrue(shared["file"].endswith("operator/shared.json"))
        self.assertNotIn("bundled_only", [p["concept"] for p in shared["answer"]["probes"]])
        self.assertEqual(shared["answer"]["vocabulary_gaps"], {"shen": ["kidney", "spirit"]})
        # W13: the unparsable file is a name, not a domain.
        self.assertIn("broken", maps["available"])
        self.assertNotIn("broken", maps["known_domains"])

    def test_w13b_a_failed_listing_is_answered_as_the_vendored_functions(self):
        # R-10: a configured location that does not exist; both pairs set, and coverage_plan answers read_error.
        copy = self.probe["copy"]
        with ph.MapPatch(self.probe["symbol_lexicon"], copy.__dict__, operator=ph.ABSENT_DIR):
            maps = cp.symbol_maps(cp.read_lexicon(self.probe["symbol_lexicon"]), copy)
            plan = cp.coverage_plan({"type": "coverage_plan", "request_id": "r", "symbol_map": "alpha"}, copy,
                                    self.probe["corpus_coverage"])
        self.assertEqual(maps, self.golden["symbol_maps_failed"])
        self.assertEqual(maps["available_error"], "FileNotFoundError(2, 'No such file or directory')")
        self.assertEqual(len(maps["listing_errors"]), 1)
        self.assertIn(str(ph.ABSENT_DIR), maps["listing_errors"][0])
        self.assertEqual(maps["available"], [])
        self.assertEqual(plan, self.golden["plan_failed"]["answer"])
        self.assertEqual(plan, {"read_error": maps["available_error"]})

    def test_symbol_map_dirs_is_the_forks_in_this_environment(self):
        from common.file_utils import get_project_base_directory
        namespace = {"os": os, "Path": Path, "get_project_base_directory": get_project_base_directory,
                     "list_symbol_map_files": self.probe["symbol_lexicon"].list_symbol_map_files}
        ph.cut(ph.COVERAGE_API, ph.COPIED_MAP_FUNCTIONS, namespace)
        for env in (None, "/config/symbol_maps", "/config/symbol_maps:/lab-assets/rag/res/symbol_maps"):
            with self.subTest(env=env), patch.dict(os.environ, {} if env is None else {"RAGFLOW_SYMBOL_MAP_PATHS": env}):
                if env is None:
                    os.environ.pop("RAGFLOW_SYMBOL_MAP_PATHS", None)
                self.assertEqual(self.probe["copy"]._configured_symbol_map_dirs(),
                                 namespace["_configured_symbol_map_dirs"]())
                self.assertEqual(self.probe["copy"]._symbol_map_dirs(), namespace["_symbol_map_dirs"]())
                self.assertEqual(self.probe["copy"]._available_symbol_maps(), namespace["_available_symbol_maps"]())

    def test_the_generator_prints_the_committed_golden(self):
        done = subprocess.run([sys.executable, "-B", str(GENERATOR), "compute"], capture_output=True, timeout=300,
                              cwd=str(HERE))
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-2000:])
        self.assertEqual(json.loads(done.stdout), self.golden)


# A map the lexicon and the coverage loaders both read (the fixture alpha.json's schema).
MAP_PAYLOAD = {"schema_version": 2, "concepts": {"governing_vessel": {"forms": ["du mai"]}}}


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class ListingCellTests(unittest.TestCase):
    """R-10 cells: the worker's `symbol_maps` answer (lexicon read at start, names per frame) over the real
    vendored loader and the copy, each cell with its (available_error, listing_errors) pair: null/[] or set. An
    unreadable directory is os.scandir raising PermissionError, as the fork's test does (the suite runs as uid 0)."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        from canonical_bootstrap import write_inert_config
        from lab_imports import activate
        write_inert_config()
        activate(resource_base="/lab-assets")
        cls.probe = cp.load_probe_modules()
        cls.lexicon = cls.probe["symbol_lexicon"]
        cls.copy = cls.probe["copy"]
        cls.tmp = Path(tempfile.mkdtemp(prefix="r10-"))
        (cls.tmp / "maps").mkdir()
        (cls.tmp / "maps" / "zeta.json").write_text(json.dumps(MAP_PAYLOAD), encoding="utf-8")
        (cls.tmp / "file").write_text("not a directory", encoding="utf-8")
        (cls.tmp / "loop").symlink_to(cls.tmp / "loop")
        cls.default = cls.lexicon._default_symbol_map_dir()

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.tmp)

    def answer(self, configured=None, denied=()):
        real = os.scandir
        refused = {Path(d) for d in denied}

        def scandir(path="."):
            if Path(path) in refused:
                raise PermissionError(13, "Permission denied", str(path))
            return real(path)
        env = {"RAGFLOW_SYMBOL_MAP_PATHS": str(configured)} if configured is not None else {}
        with patch.dict(os.environ, env), patch.object(os, "scandir", scandir):
            if configured is None:
                os.environ.pop("RAGFLOW_SYMBOL_MAP_PATHS", None)
            self.lexicon.get_symbol_lexicon.cache_clear()
            try:
                return cp.symbol_maps(cp.read_lexicon(self.lexicon), self.copy)
            finally:
                self.lexicon.get_symbol_lexicon.cache_clear()

    def pair(self, answer):
        return answer["available_error"], len(answer["listing_errors"])

    def test_all_ok(self):
        answer = self.answer(self.tmp / "maps")
        self.assertEqual(self.pair(answer), (None, 0))
        self.assertIn("zeta", answer["available"])
        self.assertIn("zeta", answer["known_domains"])

    def test_unreadable_default_dir(self):
        answer = self.answer(denied=[self.default])
        self.assertEqual(self.pair(answer), ("PermissionError(13, 'Permission denied')", 1))
        self.assertIn(str(self.default), answer["listing_errors"][0])
        self.assertEqual(answer["available"], [])

    def test_configured_path_missing(self):
        answer = self.answer(self.tmp / "absent")
        self.assertEqual(self.pair(answer), ("FileNotFoundError(2, 'No such file or directory')", 1))
        self.assertIn(str(self.tmp / "absent"), answer["listing_errors"][0])

    def test_configured_symlink_loop(self):
        answer = self.answer(self.tmp / "loop")
        self.assertEqual(self.pair(answer), ("OSError(40, 'Too many levels of symbolic links')", 1))
        self.assertIn(str(self.tmp / "loop"), answer["listing_errors"][0])

    def test_configured_path_with_a_file_component(self):
        answer = self.answer(self.tmp / "file" / "maps")
        self.assertEqual(self.pair(answer), ("NotADirectoryError(20, 'Not a directory')", 1))
        self.assertIn(str(self.tmp / "file"), answer["listing_errors"][0])

    def test_configured_map_file(self):
        answer = self.answer(self.tmp / "maps" / "zeta.json")
        self.assertEqual(self.pair(answer), (None, 0))
        self.assertIn("zeta", answer["known_domains"])  # the lexicon loads a map file named directly
        self.assertNotIn("zeta", answer["available"])  # the route lists directories only

    def test_unreadable_config_symbol_maps(self):
        # Listed by the map-name listing only (the lexicon reads it when RAGFLOW_SYMBOL_MAP_PATHS names it).
        answer = self.answer(denied=["/config/symbol_maps"])
        self.assertEqual(self.pair(answer), ("PermissionError(13, 'Permission denied')", 0))

    def worker(self):
        class Fallback:
            def reset(self):
                pass

            def take(self):
                return []
        with patch.object(cq.Worker, "__init__", lambda self, start: setattr(self, "rerank_fallback", Fallback())):
            return cp.ProbeWorker({})

    def ask(self, worker, frame):
        blob = worker.handle(dict(frame, request_id="r-1"), None)
        self.assertEqual(int.from_bytes(blob[:4], "big"), len(blob) - 4)  # encode_frame's length prefix
        answer = json.loads(blob[4:])
        self.assertEqual((answer["type"], answer["request_id"]), ("result", "r-1"))
        return answer

    def test_a_worker_started_on_a_failing_directory_starts_and_answers(self):
        real = os.scandir

        def scandir(path="."):
            raise PermissionError(13, "Permission denied", str(path))
        denied = patch.object(os, "scandir", scandir)
        with patch.dict(os.environ, {"RAGFLOW_SYMBOL_MAP_PATHS": str(self.tmp / "maps")}):
            self.lexicon.get_symbol_lexicon.cache_clear()
            try:
                with denied:
                    worker = self.worker()
                    failed = self.ask(worker, {"type": "symbol_maps"})
                    plan = self.ask(worker, {"type": "coverage_plan", "symbol_map": "zeta"})
                self.assertIs(os.scandir, real)
                # The directory recovers: the next frames list it (the lexicon stays as loaded at start).
                recovered = self.ask(worker, {"type": "symbol_maps"})
                plan_after = self.ask(worker, {"type": "coverage_plan", "symbol_map": "zeta"})
            finally:
                self.lexicon.get_symbol_lexicon.cache_clear()
        self.assertTrue(failed["ok"], failed)
        self.assertEqual((failed["maps"]["available_error"], failed["maps"]["available"]),
                         ("PermissionError(13, 'Permission denied')", []))
        self.assertEqual(len(failed["maps"]["listing_errors"]), 2)
        self.assertEqual(plan["plan"], {"read_error": "PermissionError(13, 'Permission denied')"})
        self.assertTrue(recovered["ok"], recovered)
        self.assertIsNone(recovered["maps"]["available_error"])
        self.assertIn("zeta", recovered["maps"]["available"])
        self.assertEqual(recovered["maps"]["listing_errors"], failed["maps"]["listing_errors"])
        self.assertEqual(sorted(plan_after["plan"]), ["probes", "vocabulary_gaps"])


@unittest.skipUnless(LAB_RUNTIME, "needs the lab runtime (isolate() checks the interpreter and mounts)")
class IsolationTests(unittest.TestCase):
    def test_probe_mode_with_the_maps_mounted(self):
        from test_canonical_answer import ISOLATION_PROBE, maps_mounted
        self.assertTrue(maps_mounted(), "the lab-runtime suite mounts the operator maps at /config/symbol_maps:ro")
        files = sorted(str(p) for p in Path("/config/symbol_maps").glob("*.json"))
        done = subprocess.run([sys.executable, "-B", "-c", ISOLATION_PROBE, "probe", "mounted"], capture_output=True,
                              timeout=120, cwd=str(HERE), env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-2000:])
        result = json.loads(done.stdout)
        self.assertEqual(result["env"], "/config/symbol_maps")
        self.assertEqual(result["reads"], sorted(files + ["/run/secrets/rerank-model-api-key"]))
        self.assertEqual(result["maps"], {p: "ok" for p in files})
        self.assertEqual((result["password"], result["rerank"]), ("file_read_denied", "admitted_missing"))
        self.assertTrue(result["long_lived"])


@unittest.skipUnless(LAB_RUNTIME, "the probe worker imports the vendored fork only in the lab runtime")
class ProbeWorkerTests(unittest.TestCase):
    """One probe worker for the class, over the fake read gateway with the golden generator's model stubs."""

    @classmethod
    def setUpClass(cls):
        from test_canonical_query import start_frame
        cls.golden = json.loads(RETRIEVE.read_text(encoding="utf-8"))
        cls.compute = json.loads(COMPUTE.read_text(encoding="utf-8"))
        cls.gateway = fg.FakeGateway()
        cls.worker = ph.ProbeProcess(cls.gateway)
        cls.ready = cls.worker.recv_after(start_frame(cls.gateway.port))
        cls.counter = 0

    @classmethod
    def tearDownClass(cls):
        code, stderr = cls.worker.close()
        cls.gateway.close()
        if code != 0:
            raise AssertionError("worker exit %s: %s" % (code, stderr[-2000:]))

    def ask(self, value, **cfg):
        answer = self.worker.ask(value, token=ph.TOKEN, **cfg)
        self.assertEqual((answer["type"], answer["request_id"]), ("result", value["request_id"]))
        self.assertEqual(answer["rerank_fallback"], [])
        return answer

    def rid(self):
        type(self).counter += 1
        return "probe-%d" % type(self).counter

    def test_a_ready_frame_announces_the_probe_protocol(self):
        self.assertEqual((self.ready["type"], self.ready["protocol"]), ("ready", "fork-probe.v1"))
        sys.stderr.write("\n[probe worker ready] import_seconds=%s rss_mib=%d max_rss_mib=%d\n" % (
            self.ready["import_seconds"], self.ready["rss_bytes"] >> 20, self.ready["max_rss_bytes"] >> 20))

    def test_b_w4_w5_retrievals_equal_the_forks_job_retrievals(self):
        # In the generator's order on a fresh worker (the Dealer's existence cache spans requests, as in the fork).
        cases = {case["name"]: case for case in self.golden["cases"]}
        self.assertEqual(len(cases), 9)
        for name, rid, kbs, legs, question in ph.retrieve_cases():
            with self.subTest(case=name):
                value = ph.retrieve_frame(self.gateway.port, rid, kbs, legs, question, vision=ph.is_vision(name))
                answer = self.ask(value, **ph.case_world(name))
                self.assertTrue(answer["ok"], answer)
                self.assertEqual(answer["ranks"]["chunks"], cases[name]["chunks"])
                self.assertEqual(ph.store_reads(self.gateway.recorded()), cases[name]["store_reads"])
        # The cells bite: the domains change the store reads; the children world has children to replace.
        for label in ("text", "vision"):
            self.assertNotEqual(cases["evaluation without domains, %s" % label]["store_reads"],
                                cases["W5 evaluation with domains {tcm}, %s" % label]["store_reads"])
        self.assertIn("ch1", [ch["chunk_id"] for ch in cases["W4 coverage, text, children"]["chunks"]])

    def test_c_symbol_maps_are_the_mounted_maps(self):
        answer = self.ask({"type": "symbol_maps", "request_id": self.rid()})
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(answer["maps"], self.golden["symbol_maps"])
        self.assertEqual(sorted(answer), ["maps", "ok", "request_id", "rerank_fallback", "type"])

    def test_d_pure_frames_through_the_worker(self):
        cell = next(g for g in self.compute["ground"] if g["name"] == "second chunk, branch from source_branch")
        answer = self.ask({"type": "ground", "request_id": self.rid(), "chunks": cell["chunks"], "terms": cell["terms"]})
        self.assertEqual(answer["ground"], cell["answer"])
        cell = next(g for g in self.compute["score"] if g["name"] == "several citations into one book")
        answer = self.ask({"type": "score", "request_id": self.rid(), "case": cell["case"], "chunks": cell["chunks"]})
        self.assertEqual(answer["score"], cell["answer"])
        answer = self.ask({"type": "coverage_plan", "request_id": self.rid(), "symbol_map": "tcm"})
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(sorted(answer["plan"]), ["probes", "vocabulary_gaps"])
        self.assertTrue(answer["plan"]["probes"])
        self.assertEqual(sorted(answer["plan"]["probes"][0]), ["concept", "queries", "terms"])
        self.assertEqual(self.ask({"type": "coverage_plan", "request_id": self.rid(), "symbol_map": "no-such-map"})["plan"],
                         {"unknown": True})
        bad = self.ask({"type": "ground", "request_id": self.rid(), "chunks": [], "terms": [1]})
        self.assertEqual((bad["ok"], bad["boundary"]), (False, "ground_terms"))
        self.assertEqual(self.gateway.recorded(), [])  # pure frames read no store

    def test_e_w3_w6_refused_in_the_worker(self):
        value = ph.retrieve_frame(self.gateway.port, self.rid(), [fg.KB1], NONE_LEGS, fg.QUESTION)
        del value["legs"]
        answer = self.ask(value)
        self.assertEqual((answer["ok"], answer["boundary"]), (False, "legs"))
        value = ph.retrieve_frame(self.gateway.port, self.rid(), [fg.KB1],
                                  {"symbol_domains": ["tcm", "music"], "retrieval_by_children": False}, fg.QUESTION)
        answer = self.ask(value)
        self.assertEqual((answer["ok"], answer["boundary"]), (False, "legs"))
        self.assertEqual(self.gateway.recorded(), [])

    def test_f_the_generator_prints_the_committed_golden(self):
        done = subprocess.run([sys.executable, "-B", str(GENERATOR), "retrieve"], capture_output=True, timeout=900,
                              cwd=str(HERE))
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-2000:])
        self.assertEqual(json.loads(done.stdout), self.golden)


def u5_probe_frame(port, rid, kbs, generations, cfg):
    """A probe retrieve frame (the jobs' parameters, no legs) whose rows carry the given generations."""
    from test_canonical_query import u5_frame
    frame = u5_frame(port, rid, kbs, generations, cfg, token=ph.TOKEN, **ph.JOB_PARAMS)
    frame["legs"] = dict(NONE_LEGS)
    return frame


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class VisionGenerationProbeTests(unittest.TestCase):
    """P-RC267 U5 P8: the vendored core names each dataset's vision collection from the frame row's generation under
    the probe worker's binding (read_probe_request, then cq.Binding as ProbeWorker.handle binds it); the query and
    answer bindings are U4's Q12."""

    def test_p8_the_probe_binding_names_each_rows_generation(self):
        script = r"""
import json, sys
sys.path.insert(0, "/sidecar")
import canonical_bootstrap as b
b.write_inert_config()
b.load_query_modules()
import canonical_probe as cp
import canonical_query as cq
from api.db.services.knowledgebase_service import KnowledgebaseService
from rag.nlp import search
from harness import q1_fake_gateway as fg
from test_canonical_probe import u5_probe_frame
cq.install_kb_adapters(KnowledgebaseService)
frame = u5_probe_frame(9384, "probe-p8", [fg.KBV, fg.KBV3], {fg.KBV: 0, fg.KBV3: 17}, {"vision": True})
request, legs = cp.read_probe_request(frame, {("127.0.0.1", 9384)})
cq._BOUND["current"] = cq.Binding(request)
try:
    names = search.Dealer._vision_collection_names([fg.TA], [fg.KBV, fg.KBV3])
finally:
    cq._BOUND["current"] = None
print(json.dumps(names))
"""
        done = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, timeout=600, cwd=str(HERE),
                              env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-3000:])
        names = json.loads(done.stdout.decode().strip().splitlines()[-1])
        self.assertEqual(names, ["ragflow_%s_%s_vision" % (fg.TA, fg.KBV), "ragflow_%s_%s_g17_vision" % (fg.TA, fg.KBV3),
                                 "ragflow_%s_vision" % fg.TA])


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class VisionGenerationProbeWorkerTests(unittest.TestCase):
    """P-RC267 U5 P8w (probe), P11, P12: the probe worker over the fake gateway (test_canonical_query's worlds)."""

    @classmethod
    def setUpClass(cls):
        from test_canonical_query import start_frame
        cls.gateway = fg.FakeGateway()
        cls.worker = ph.ProbeProcess(cls.gateway)
        cls.ready = cls.worker.recv_after(start_frame(cls.gateway.port))
        cls.counter = 0

    @classmethod
    def tearDownClass(cls):
        code, stderr = cls.worker.close()
        cls.gateway.close()
        if code != 0:
            raise AssertionError("worker exit %s: %s" % (code, stderr[-2000:]))

    def ask(self, kbs, generations, cfg, build):
        from test_canonical_query import ask_in_world
        type(self).counter += 1
        frame = u5_probe_frame(self.gateway.port, "probe-u5-%d" % self.counter, kbs, generations, cfg)
        answer, built = ask_in_world(self.worker, self.gateway, frame, cfg, build)
        self.assertEqual((answer["type"], answer["request_id"]), ("result", frame["request_id"]))
        self.assertNotIn("error", answer)
        return answer, built

    def test_p8w_each_dataset_is_searched_at_its_rows_generation(self):
        from test_canonical_query import GEN_M, GEN_N, assert_mixed_generations, mixed_world
        answer, seeded = self.ask([fg.KBV, fg.KBV3], {fg.KBV: GEN_N, fg.KBV3: GEN_M}, {"vision": True}, mixed_world)
        assert_mixed_generations(self, answer["ok"], answer["ranks"]["chunks"], self.gateway.recorded(), seeded)

    def test_p11_bump_window_absent_collection(self):
        from test_canonical_query import GEN_M, U5_VG, assert_bump_window, bump_world
        answer, _ = self.ask([fg.KBV], {fg.KBV: GEN_M}, U5_VG, lambda gateway: bump_world(gateway, empty=False))
        assert_bump_window(self, answer["ok"], answer["ranks"]["chunks"], self.gateway.recorded(), empty=False)

    def test_p12_bump_window_empty_collection(self):
        from test_canonical_query import GEN_M, U5_VG, assert_bump_window, bump_world
        answer, _ = self.ask([fg.KBV], {fg.KBV: GEN_M}, U5_VG, lambda gateway: bump_world(gateway, empty=True))
        assert_bump_window(self, answer["ok"], answer["ranks"]["chunks"], self.gateway.recorded(), empty=True)


if __name__ == "__main__":
    unittest.main()
