"""Admit mode (fork-admit.v1, ADMIT.md; plan-before-purge plan v2 §4.6, v2.1 A5, v2.2 #8). The frame reader, the
shared record checks and the per-document answers run anywhere; the worker tests need the lab runtime (the pinned
image with /lab-python and /lab-assets): they start `canonical_admit.py` as a child and compare its verdicts with
plan mode's `plan()` on the same records."""
import copy
import json
import subprocess
import sys
import unittest

import canonical as c
import canonical_admit as ca
import canonical_bootstrap as cb
import canonical_plan as cp
from test_canonical_plan import EXTRAS_CASES, FIGURE_CASES, LAB_RUNTIME, VISION_KB, load_fork_plan_modules, pdf_bytes, request
from test_canonical_validate import HERE, WorkerProcess

LAUNCH = "import sys; sys.path.insert(0, '/sidecar'); import canonical_admit as ca; %s; raise SystemExit(ca.main())"


def entry(req, doc_id=None):
    """The admit document entry for a plan request (same records, no source), under its own document id."""
    req = copy.deepcopy(req)
    if doc_id is not None:
        req["doc"]["id"] = req["chunking_config"]["id"] = req["scope"]["doc_id"] = doc_id
    return {"scope": {key: req["scope"][key] for key in ("tenant_id", "kb_id", "doc_id")}, "doc": req["doc"],
            "kb_parser_config": req["kb_parser_config"], "chunking_config": req["chunking_config"]}


def frame(*entries, request_id="a-1"):
    return {"type": "admit", "request_id": request_id, "profile": cp.PROFILE, "documents": list(entries)}


def renamed(req, name):
    req = copy.deepcopy(req)
    req["doc"]["name"] = req["source"]["name"] = name
    return req


# Names the shared source-name rule refuses (canonical.check_source_name), and names it admits.
BAD_NAMES = {"dotdot segment": "a/../b.pdf", "dot segment": "./b.pdf", "leading slash": "/b.pdf",
             "trailing slash": "a/", "double slash": "a//b.pdf", "backslash": "a\\b.pdf", "nul": "a\x00b.pdf", "control": "x\x01.pdf",
             "unit separator": "x\x1f.pdf", "newline": "a\nb.pdf", "dot": ".", "dotdot": "..", "empty": "",
             "256 bytes": "a" * 252 + ".pdf", "256 bytes multibyte": "é" * 128, "not a string": 7}
GOOD_NAMES = ("a" * 251 + ".pdf", "Anna’s Archive.pdf", "..pdf", "a b.pdf", "a/b.pdf", "x/y/a..b.pdf")

# Record mutations both readers refuse with the same code (read_plan_request's list in test_canonical_plan).
RECORD_MUTATIONS = {
    "envelope_fields": lambda r: r["doc"].update(pipeline_id="flow"),
    "envelope_fields ": lambda r: r["chunking_config"].pop("llm_id"),
    "doc_scope": lambda r: r["doc"].update(id="foreign"),
    "doc_scope ": lambda r: r["doc"].update(kb_id="foreign"),
    "doc_type": lambda r: r["doc"].update(type="PDF"),
    "doc_parser": lambda r: r["doc"].update(parser_id="../x"),
    "doc_config": lambda r: r["doc"].update(parser_config=[]),
    "doc_location": lambda r: r["doc"].update(location="x" * 1025),
    "kb_config": lambda r: r.update(kb_parser_config=None),
    "chunking_scope": lambda r: r["chunking_config"].update(tenant_id="foreign"),
    "chunking_scope ": lambda r: r["chunking_config"].update(kb_id="foreign"),
    "chunking_scope  ": lambda r: r["chunking_config"].update(id="foreign"),
    "chunking_document": lambda r: r["chunking_config"].update(parser_id="paper"),
    "chunking_document ": lambda r: r["chunking_config"]["parser_config"].update(toc_extraction=True),
    "chunking_config": lambda r: r["chunking_config"].update(language=1),
}


def plan_code(req):
    try:
        cp.read_plan_request(json.dumps(req).encode())
    except c.BoundaryError as error:
        return str(error)
    return None


class FrameTests(unittest.TestCase):
    def test_admit_is_a_long_lived_mode(self):
        self.assertIn("admit", cb.LONG_LIVED_MODES)
        self.assertNotIn("admit", cb.BUDGETS)

    def test_valid_frame(self):
        documents = [entry(request(), "d1"), entry(request(), "d2")]
        self.assertEqual(ca.read_admit(frame(*documents)), documents)
        self.assertEqual(len(ca.read_admit(frame(*[entry(request(), "d%d" % i) for i in range(ca.MAX_ADMIT_DOCUMENTS)]))),
                         ca.MAX_ADMIT_DOCUMENTS)

    def test_protocol_errors_are_frame_level(self):
        """Only a Go caller defect produces these: the worker answers fatal and exits (A5.1)."""
        one = entry(request(), "d1")
        cases = {
            "frame_type": dict(frame(one), type="retrieve"),
            "envelope_fields": dict(frame(one), source={"name": "x.pdf"}),
            "envelope_fields ": {k: v for k, v in frame(one).items() if k != "profile"},
            "identifier": dict(frame(one), request_id="a b"),
            "schema_profile": dict(frame(one), profile="fork-python-v2"),
            "documents": dict(frame(one), documents=[]),
            "documents ": dict(frame(one), documents={"0": one}),
            "documents  ": frame(*[entry(request(), "d%d" % i) for i in range(ca.MAX_ADMIT_DOCUMENTS + 1)]),
            "envelope_fields  ": frame(dict(one, source={"name": "unit.pdf"})),
            "envelope_fields   ": frame({k: v for k, v in one.items() if k != "chunking_config"}),
            "envelope_fields    ": frame("not an object"),
            "envelope_fields     ": frame(dict(one, scope=dict(one["scope"], generation="1"))),
            "identifier ": frame(dict(one, scope=dict(one["scope"], doc_id=""))),
            "mixed_dataset": frame(one, entry(dict(request(), scope=dict(request()["scope"], kb_id="other")), "d2")),
            "mixed_dataset ": frame(one, entry(dict(request(), scope=dict(request()["scope"], tenant_id="other")), "d2")),
            "duplicate_document": frame(one, entry(request(), "d1")),
        }
        for code, value in cases.items():
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, "^" + code.strip() + "$"):
                ca.read_admit(value)

    def test_record_checks_are_plan_modes_own(self):
        """#8: admit mode and read_plan_request refuse the same record shapes with the same code; admit answers it
        for that document (A5.1)."""
        for code, mutate in RECORD_MUTATIONS.items():
            req = request()
            mutate(req)
            with self.subTest(code=code):
                self.assertEqual(plan_code(req), code.strip())
                self.assertEqual(ca.judge(entry(req), None), ca.not_judged("doc", code.strip()))

    def test_names_follow_the_shared_source_name_rule(self):
        for label, name in BAD_NAMES.items():
            req = renamed(request(), name)
            with self.subTest(name=label):
                self.assertEqual(plan_code(req), "source_name")
                self.assertEqual(ca.judge(entry(req), None), ca.not_judged("doc", "source_name"))
        for name in GOOD_NAMES:
            with self.subTest(name=name):
                self.assertIsNone(plan_code(renamed(request(), name)))
                ca.check_document(entry(renamed(request(), name)))

    def test_a_fork_exception_is_answered_for_its_document(self):
        """v2.2 #8: an exception of admission() is invalid "admission_error" (no text); a SideEffectDenied is not
        caught (the worker ends)."""
        self.assertEqual(ca.judge(entry(request()), {}), ca.not_judged("doc", "admission_error"))

        class Store(dict):
            def __getitem__(self, key):
                raise c.SideEffectDenied("side_effect_denied")
        with self.assertRaisesRegex(c.SideEffectDenied, "side_effect_denied"):
            ca.judge(entry(request()), Store())

    def test_verdict_self_check(self):
        settings = dict(vision_quantization="none", vision_sparse_mode="off", vision_sparse_model_id="",
                        vision_retrieval_id="m@i@p")
        good = {"doc_id": "d", "invalid": None, "refused": ["raptor"], "vision": True, "vision_settings": settings,
                "toc": False, "figure_description": True, "llm_extras": True, "chat_llm_id": "m@i@p"}
        ca.check_verdict(good)
        ca.check_verdict(ca.not_judged("d", "source_name"))
        # V6: a document outside the boundary was not judged, so it describes no figure.
        self.assertIs(ca.not_judged("d", "source_name")["figure_description"], False)
        # T2 V8: nor does it ask for the extras or name a chat model.
        self.assertEqual((ca.not_judged("d", "source_name")["llm_extras"], ca.not_judged("d", "source_name")["chat_llm_id"]),
                         (False, ""))
        ca.check_verdict(dict(good, chat_llm_id="x" * 512))
        for name, verdict in {
                "duplicate refusal": dict(good, refused=["raptor", "raptor"]),
                "flag without settings": dict(good, vision_settings=None),
                "settings without flag": dict(good, vision=False),
                "fifth key": dict(good, vision_settings=dict(settings, extra="x")),
                "non-string value": dict(good, vision_settings=dict(settings, vision_quantization=None)),
                "toc not a bool": dict(good, toc=1),
                "extra key": dict(good, source="x"),
                "invalid beside a refusal": dict(ca.not_judged("d", "doc_type"), refused=["raptor"]),
                "invalid beside toc": dict(ca.not_judged("d", "doc_type"), toc=True),
                # V6/V7 (the sidecar's half): the figure flag is a bool and no invalid document carries it.
                "invalid beside figure_description": dict(ca.not_judged("d", "doc_type"), figure_description=True),
                "figure_description not a bool": dict(good, figure_description=1),
                "figure_description null": dict(good, figure_description=None),
                "figure_description missing": {k: v for k, v in good.items() if k != "figure_description"},
                # T2 V8, V9 (the sidecar's half): both extras keys are typed and empty beside invalid.
                "invalid beside llm_extras": dict(ca.not_judged("d", "doc_type"), llm_extras=True),
                "invalid beside chat_llm_id": dict(ca.not_judged("d", "doc_type"), chat_llm_id="m"),
                "llm_extras not a bool": dict(good, llm_extras=1),
                "chat_llm_id not a string": dict(good, chat_llm_id=None),
                "chat_llm_id 513": dict(good, chat_llm_id="x" * 513),
                "llm_extras missing": {k: v for k, v in good.items() if k != "llm_extras"}}.items():
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "admit_result"):
                ca.check_verdict(verdict)


# The predicate corpus of test_canonical_plan (refusals, vision admitted and refused, TOC, figure description), as
# (name, request) pairs; each runs through plan() and through the worker.
def corpus():
    pc = {"layout_recognize": "DeepDOC"}
    cases = {
        "admitted": {},
        "compile group admitted": dict(parser_config=pc | {"compilation_template_group_id": "group-1"}),
        "vision:model_ref": dict(kb_parser_config={"enable_vision_rag": True}),
        "raptor": dict(parser_config=pc | {"raptor": {"do_raptor": True}}),
        "artifact enrichment admitted": dict(kb_parser_config={"artifact_enrichment_enabled": True}),
        "artifact_heading_prefix beside enrichment": dict(kb_parser_config={"artifact_enrichment_enabled": True,
                                                                         "artifact_heading_prefix_enabled": True}),
        "heading prefix alone plans": dict(kb_parser_config={"artifact_heading_prefix_enabled": True}),
        "vlm model ref beside enrichment": dict(kb_parser_config={"artifact_enrichment_enabled": True,
                                                                  "artifact_enrichment_vlm_model": "vlm-model@inst@Provider"}),
        "visual_graph admitted": dict(kb_parser_config={"visual_graph_enabled": True}),
        "tag_kb": dict(kb_parser_config={"tag_kb_ids": ["tags"]}),
        "extras admitted": dict(parser_config=pc | {"auto_keywords": 3, "llm_id": "doc-model@default@P"}),
        "parent_chunks": dict(parser_config=pc | {"children_delimiter": "\\n"}),
        "parser:naive/MinerU": dict(parser_config={"layout_recognize": "MinerU"}),
        "parser:picture/DeepDOC": dict(parser_id="picture"),
        "vision admitted": dict(kb_parser_config=VISION_KB),
        "vision splade int8": dict(kb_parser_config=VISION_KB | {"vision_quantization": "int8",
                                                                 "vision_sparse_mode": "sentence_transformers",
                                                                 "vision_sparse_model_id": cp.SPLADE_MODEL}),
        "vision beside visual_graph": dict(kb_parser_config=VISION_KB | {"visual_graph_enabled": True}),
        "vision beside raptor": dict(parser_config=pc | {"raptor": {"do_raptor": True}}, kb_parser_config=VISION_KB),
        "vision refusals": dict(kb_parser_config=VISION_KB | {"vision_retrieval_id": "x", "vision_sparse_mode": "bm25",
                                                              "vision_adaptive_scope": True}),
        "vision opt-out": dict(parser_config=pc | {"enable_vision_rag": False}, kb_parser_config=VISION_KB),
        "toc": dict(parser_config=pc | {"toc_extraction": True}),
        "toc beside vision": dict(parser_config=pc | {"toc_extraction": True}, kb_parser_config=VISION_KB),
        "general keeps no toc": dict(parser_id="general", parser_config=pc | {"toc_extraction": True}),
        "non-pdf vision": dict(name="unit.docx", doc_type="doc", binary=b"PK\x03\x04docx", kb_parser_config=VISION_KB),
        "docling": dict(parser_config={"layout_recognize": "Docling"}),
    }
    out = []
    for name, overrides in cases.items():
        overrides = dict(overrides)
        out.append((name, request(overrides.pop("binary", None) or pdf_bytes(3), **overrides)))
    described = request(pdf_bytes(3), kb_parser_config=VISION_KB)
    described["chunking_config"]["img2txt_id"] = "vlm@Factory"
    out.append(("figure_description beside vision", described))
    docling = request(pdf_bytes(3), parser_config={"layout_recognize": "Docling"})
    docling["chunking_config"]["img2txt_id"] = "vlm@Factory"
    out.append(("docling describes no figure", docling))
    return out


def judged(outcome):
    return {key: outcome[key] for key in ("refused", "vision", "vision_settings", "toc", "figure_description", "llm_extras",
                                          "chat_llm_id")}


@unittest.skipUnless(LAB_RUNTIME, "admit mode imports the vendored fork only in the lab runtime")
class AdmitModeTests(unittest.TestCase):
    """One long-lived worker for the class; plan() runs in this process on the same records."""
    worker: WorkerProcess
    ready: dict
    fork: dict

    @classmethod
    def setUpClass(cls):
        cls.fork = load_fork_plan_modules(cls)
        cls.worker = WorkerProcess(LAUNCH % "pass")
        cls.worker.send({"type": "start"})
        cls.ready = cls.worker.recv(timeout=300)

    @classmethod
    def tearDownClass(cls):
        cls.worker.close()

    def ask(self, value):
        self.worker.send(value)
        return self.worker.recv()

    def test_ready_frame(self):
        ready = self.ready
        self.assertEqual((ready["type"], ready["protocol"]), ("ready", "fork-admit.v1"))
        manifest = json.loads((HERE / "manifest.json").read_bytes())
        self.assertEqual(ready["provenance"]["fork_commit"], manifest["source_head"])
        self.assertRegex(ready["provenance"]["manifest_sha256"], "^[0-9a-f]{64}$")
        self.assertGreater(ready["import_seconds"], 0)
        self.assertGreater(ready["rss_bytes"], 0)
        self.assertGreaterEqual(ready["max_rss_bytes"], ready["rss_bytes"])
        self.assertIsInstance(ready["executed"], list)

    def test_verdicts_equal_plan_modes(self):
        """§4.6: refused, vision, vision_settings and toc equal plan()'s for the same records, in request order, in
        one frame."""
        cases = corpus()
        expected = []
        for _, req in cases:
            parsed, binary = cp.read_plan_request(json.dumps(req).encode())
            expected.append(judged(cp.plan(parsed, binary)))
        answer = self.ask(frame(*[entry(req, "doc-%d" % i) for i, (_, req) in enumerate(cases)], request_id="a-corpus"))
        self.assertEqual((answer["type"], answer["request_id"], set(answer)),
                         ("result", "a-corpus", {"type", "request_id", "verdicts"}))
        self.assertEqual([v["doc_id"] for v in answer["verdicts"]], ["doc-%d" % i for i in range(len(cases))])
        for (name, _), want, got in zip(cases, expected, answer["verdicts"]):
            with self.subTest(name):
                self.assertIsNone(got["invalid"])
                self.assertEqual(judged(got), want)
        by_name = {name: got for (name, _), got in zip(cases, answer["verdicts"])}
        # The labdata §7.1 case: refused beside the vision settings (v2.1 A2).
        self.assertEqual((by_name["vision beside raptor"]["refused"], by_name["vision beside raptor"]["vision"]),
                         (["raptor"], True))
        # P20: the visual-graph flag is no refusal, beside vision or alone.
        self.assertEqual((by_name["vision beside visual_graph"]["refused"], by_name["vision beside visual_graph"]["vision"]),
                         ([], True))
        self.assertEqual(by_name["visual_graph admitted"]["refused"], [])
        self.assertIs(by_name["toc"]["toc"], True)
        self.assertIs(by_name["vision admitted"]["vision"], True)

    def test_rc650_x3_compile_group_admitted(self):
        """RC-650 X3: the worker's verdict for a document bound to a compile template group equals the unbound one."""
        pc = {"layout_recognize": "DeepDOC"}
        unbound = self.ask(frame(entry(request(pdf_bytes(3), parser_config=pc), "doc-u"), request_id="a-x3-u"))
        self.assertIsNone(unbound["verdicts"][0]["invalid"])
        self.assertEqual(unbound["verdicts"][0]["refused"], [])
        groups = {"list": {"compilation_template_group_id": ["group-1"]},
                  "scalar": {"compilation_template_group_id": "group-1"},
                  "ext": {"ext": {"compilation_template_group_id": ["group-1"]}}}
        for shape, key in groups.items():
            with self.subTest(shape=shape):
                bound = self.ask(frame(entry(request(pdf_bytes(3), parser_config=pc | key), "doc-u"), request_id="a-x3-u"))
                self.assertIsNone(bound["verdicts"][0]["invalid"])
                self.assertEqual(bound["verdicts"][0]["refused"], [])
                self.assertNotIn("structure_compile", bound["verdicts"][0]["refused"])
                self.assertEqual(bound, unbound)

    def test_figure_verdict_cases(self):
        """V1-V5 and V8 (T1 design 9.1): every case of figure_verdict_cases.json judged in this process and by the
        worker equals the stored verdict (the flag beside no refusal); the worker's frame passes check_verdict."""
        cases = json.loads(FIGURE_CASES.read_bytes())
        for case in cases:
            with self.subTest(case["name"]):
                verdict = ca.judge(copy.deepcopy(case["admit_entry"]), self.fork)
                self.assertEqual(verdict, case["admit_verdict"])
                self.assertIs(verdict["figure_description"], case["figure_description"])
                self.assertEqual(verdict["refused"], [])
                answer = self.ask(frame(case["admit_entry"], request_id="a-figure"))
                self.assertEqual(answer["verdicts"], [case["admit_verdict"]])

    def test_extras_verdict_cases(self):
        """V1-V7, V10 (T2 design 9.1): every case of extras_verdict_cases.json judged in this process and by the
        worker equals the stored verdict; the worker's frame passes check_verdict."""
        cases = json.loads(EXTRAS_CASES.read_bytes())
        for case in cases:
            with self.subTest(case["name"]):
                verdict = ca.judge(copy.deepcopy(case["admit_entry"]), self.fork)
                self.assertEqual(verdict, case["admit_verdict"])
                self.assertEqual((verdict["llm_extras"], verdict["chat_llm_id"], verdict["refused"]),
                                 (case["llm_extras"], case["chat_llm_id"], case["refused"]))
                answer = self.ask(frame(case["admit_entry"], request_id="a-extras"))
                self.assertEqual(answer["verdicts"], [case["admit_verdict"]])

    def test_an_unusable_id_without_extras_is_judged_in_its_frame(self):
        """V6d: a 513-character document llm_id without extras is judged (invalid null, nothing refused, the key "")
        and its neighbours in the frame keep their verdicts; check_verdict runs outside judge, so a long id that
        reached it would end the frame."""
        pc = {"layout_recognize": "DeepDOC", "chunk_token_num": 512}
        long = request(pdf_bytes(3), parser_config=pc | {"llm_id": "x" * 513})
        alone = [ca.judge(entry(request(pdf_bytes(3)), "d%d" % i), self.fork) for i in (1, 3)]
        answer = self.ask(frame(entry(request(pdf_bytes(3)), "d1"), entry(long, "d2"), entry(request(pdf_bytes(3)), "d3"),
                                request_id="a-long-id"))
        verdicts = answer["verdicts"]
        self.assertEqual(len(verdicts), 3)
        self.assertEqual((verdicts[0], verdicts[2]), tuple(alone))
        second = verdicts[1]
        self.assertEqual((second["invalid"], second["refused"], second["llm_extras"], second["chat_llm_id"], second["vision"],
                          second["toc"]), (None, [], False, "", False, False))

    def test_invalid_documents_are_answered_and_the_worker_stays(self):
        """A5.4: user-renamed documents get `invalid` in the not-judged shape; the others are judged; the same
        worker answers the next frame."""
        answer = self.ask(frame(entry(renamed(request(), "a\\b.pdf"), "d1"), entry(renamed(request(), "x\x01.pdf"), "d2"),
                                entry(request(), "d3"), request_id="a-names"))
        self.assertEqual(answer["verdicts"], [ca.not_judged("d1", "source_name"), ca.not_judged("d2", "source_name"),
                                              {"doc_id": "d3", "invalid": None, "refused": [], "vision": False,
                                               "vision_settings": None, "toc": False, "figure_description": False,
                                               "llm_extras": False, "chat_llm_id": "chat@Factory"}])
        again = self.ask(frame(entry(request(), "d4"), request_id="a-again"))
        self.assertEqual((again["request_id"], again["verdicts"][0]["invalid"]), ("a-again", None))


@unittest.skipUnless(LAB_RUNTIME, "admit mode imports the vendored fork only in the lab runtime")
class AdmitWorkerFailureTests(unittest.TestCase):
    def start(self, patch="pass"):
        worker = WorkerProcess(LAUNCH % patch)
        worker.send({"type": "start"})
        self.assertEqual(worker.recv(timeout=300)["type"], "ready")
        return worker

    def test_protocol_error_ends_the_worker(self):
        worker = self.start()
        worker.send(frame(entry(request(), "d1"), entry(request(), "d1")))
        self.assertEqual(worker.recv(), {"type": "fatal", "code": "duplicate_document"})
        code, stderr = worker.close()
        self.assertEqual(code, 1)
        self.assertRegex(stderr, r"\Acanonical-admit: ready import_seconds=[0-9.]+ rss_mib=[0-9]+ max_rss_mib=[0-9]+\n"
                                 r"canonical-admit: duplicate_document\n\Z")

    def test_fork_exception_is_per_document_and_a_store_read_is_fatal(self):
        """v2.2 #8 and §4.6: a fork exception for one document is `admission_error` and the worker serves on; an
        admission that reaches SQL under isolate("admit") raises SideEffectDenied and ends the worker."""
        patch = ("plain = ca.admission\n"
                 "def admission(request, fork):\n"
                 "    if request['doc']['name'] == 'boom.pdf':\n"
                 "        raise ValueError('secret text')\n"
                 "    if request['doc']['name'] == 'sql.pdf':\n"
                 "        from api.db.services.document_service import DocumentService\n"
                 "        DocumentService.get_by_id(request['doc']['id'])\n"
                 "    return plain(request, fork)\n"
                 "ca.admission = admission")
        worker = WorkerProcess("import sys\nsys.path.insert(0, '/sidecar')\nimport canonical_admit as ca\n%s\nraise SystemExit(ca.main())" % patch)
        worker.send({"type": "start"})
        self.assertEqual(worker.recv(timeout=300)["type"], "ready")
        worker.send(frame(entry(renamed(request(), "boom.pdf"), "d1"), entry(request(), "d2")))
        answer = worker.recv()
        self.assertEqual(answer["verdicts"][0], ca.not_judged("d1", "admission_error"))
        self.assertIsNone(answer["verdicts"][1]["invalid"])
        self.assertNotIn("secret", json.dumps(answer))
        worker.send(frame(entry(renamed(request(), "sql.pdf"), "d3"), request_id="a-2"))
        self.assertEqual(worker.recv(), {"type": "fatal", "code": "side_effect_denied"})
        code, stderr = worker.close()
        self.assertEqual(code, 1)
        self.assertTrue(stderr.endswith("canonical-admit: side_effect_denied\n"), stderr)

    def test_isolation_of_admit_mode(self):
        script = r"""
import os, resource, signal, socket, sys
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_bootstrap as b
cpu = resource.getrlimit(resource.RLIMIT_CPU)
b.arm_input_deadline()
b.isolate("admit")
assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0), signal.getitimer(signal.ITIMER_REAL)
assert resource.getrlimit(resource.RLIMIT_CPU) == cpu, resource.getrlimit(resource.RLIMIT_CPU)
assert resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)
assert open("/proc/self/oom_score_adj").read().strip() == "1000"
try:
    socket.create_connection(("127.0.0.1", 9), timeout=1)
    raise SystemExit("socket admitted")
except c.SideEffectDenied:
    pass
for path in ("/run/secrets/rerank-model-api-key", "/etc/passwd"):
    try:
        open(path).close()
        raise SystemExit("read admitted: " + path)
    except c.SideEffectDenied as error:
        assert str(error) == "file_read_denied", str(error)
"""
        done = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, timeout=120, cwd=str(HERE),
                              env={"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-2000:])


if __name__ == "__main__":
    unittest.main()
