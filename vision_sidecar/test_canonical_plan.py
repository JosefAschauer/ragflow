"""Plan-mode units. Boundary tests run anywhere; fork tests need the lab runtime
(the pinned vision image with /lab-python and /lab-assets), where the vendored
queue_tasks imports. No network in either."""
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any
import unittest
from unittest.mock import MagicMock, patch

import canonical as c
import canonical_plan as cp
from test_canonical import epub_bytes

LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
HERE = Path(__file__).resolve().parent
# The cross-boundary golden of the plan's enrichment verdict (design r2 Q5, P1): read here and by
# internal/visioncanonical/plan_test.go.
ENRICHMENT_GOLDEN = HERE / "testdata" / "plan_enrichment_golden.json"
# The figure_description verdict per document row (T1 design 9.1, V8): written by harness/gen_figure_verdict.py,
# read here, by test_canonical_admit and by internal/visioncanonical/plan_test.go and admit_test.go.
FIGURE_CASES = HERE / "testdata" / "figure_verdict_cases.json"
# The llm_extras and chat_llm_id verdict per document shape (T2 design 9.1, V10): written by
# harness/gen_extras_verdict.py, read here, by test_canonical_admit and by internal/visioncanonical.
EXTRAS_CASES = HERE / "testdata" / "extras_verdict_cases.json"
ENRICHMENT_OFF = {"enabled": False, "expected_version": "7", "vlm_model": "", "vision_for_doc": False}
# The request's vision generation (P-RC267 U4): N != 0, so a dropped or defaulted value cannot pass as 0.
VISION_GENERATION = 17
TCM_VLM_MODEL = "62812a38b00c11f1b27127838a5dd4f4"


def enrichment_golden():
    return json.loads(ENRICHMENT_GOLDEN.read_bytes())


def golden_request(case, **overrides):
    """The plan request of a golden case: a 3-page PDF or the unit EPUB, with the case's raw configs."""
    document = case["document"]
    binary = epub_bytes() if document["name"].endswith(".epub") else pdf_bytes(3)
    return request(binary, name=document["name"], doc_type=document["type"], parser_config=case["doc_parser_config"],
                   kb_parser_config=case["kb_parser_config"], **overrides)


def pdf_bytes(pages):
    if pages == 0:
        from pypdf import PdfWriter
        out = io.BytesIO()
        PdfWriter().write(out)
        return out.getvalue()
    from reportlab.pdfgen import canvas
    out = io.BytesIO()
    pdf = canvas.Canvas(out, pagesize=(200, 200), invariant=1)
    for i in range(pages):
        pdf.drawString(20, 100, f"page {i + 1}")
        pdf.showPage()
    pdf.save()
    return out.getvalue()


def request(binary=b"%PDF-unit-boundary-only", name="unit.pdf", doc_type="pdf", parser_id="naive", parser_config=None,
            kb_parser_config=None, vision_generation=VISION_GENERATION) -> dict[str, Any]:
    parser_config = {"layout_recognize": "DeepDOC", "chunk_token_num": 512} if parser_config is None else parser_config
    doc = dict(id="doc", kb_id="kb", name=name, type=doc_type, parser_id=parser_id,
               parser_config=copy.deepcopy(parser_config), size=len(binary), location=name)
    chunking = dict(id="doc", kb_id="kb", parser_id=parser_id, parser_config=copy.deepcopy(parser_config),
                    size=len(binary), content_hash=None, language="English", embd_id="jina@HuggingFace",
                    tenant_id="tenant", img2txt_id="", asr_id="", llm_id="chat@Factory")
    return dict(schema=cp.SCHEMA, request_id="plan-1", profile=cp.PROFILE,
                scope=dict(tenant_id="tenant", kb_id="kb", doc_id="doc", generation="1"),
                source=dict(name=name, sha256=c.sha256(binary), bytes_b64=base64.b64encode(binary).decode()),
                doc=doc, kb_parser_config={} if kb_parser_config is None else kb_parser_config,
                chunking_config=chunking, composite_models={}, vision_generation=vision_generation)


VISION_KB = {"enable_vision_rag": True, "vision_retrieval_id": "jina@default@HuggingFace"}


def load_fork_plan_modules(cls):
    """Plan mode's fork modules for a lab-runtime test class. The process environment the load sets (the inert
    config, the /lab-assets project base) is restored when the class ends, so a later class that activates the
    vendor tree itself does not find a foreign project base."""
    import canonical_bootstrap as bootstrap
    environ = patch.dict(os.environ)
    environ.start()
    cls.addClassCleanup(environ.stop)
    cwd = os.getcwd()
    bootstrap.write_inert_config()
    modules = bootstrap.load_plan_modules()
    # The modules load once per process: a later load returns them without activating again, so the project base
    # the first load set is set here too.
    os.environ["RAG_PROJECT_BASE"] = "/lab-assets"
    os.chdir(cwd)
    return modules


def encode(value):
    return json.dumps(value).encode()


class PlanBoundaryTests(unittest.TestCase):
    def test_valid_request(self):
        parsed, binary = cp.read_plan_request(encode(request()))
        self.assertEqual(parsed, request())
        self.assertEqual(binary, b"%PDF-unit-boundary-only")

    def test_null_composite_models_is_empty(self):
        req = request()
        req["composite_models"] = None
        self.assertEqual(cp.read_plan_request(encode(req))[0]["composite_models"], {})

    def test_rejections(self):
        mutations = {
            "envelope_fields": lambda r: r.update(extra=True),
            "envelope_fields ": lambda r: r["doc"].update(pipeline_id="flow"),
            "envelope_fields  ": lambda r: r["chunking_config"].pop("llm_id"),
            "schema_profile": lambda r: r.update(schema="fork-index.v1"),
            "doc_scope": lambda r: r["doc"].update(id="foreign"),
            "doc_scope ": lambda r: r["doc"].update(kb_id="foreign"),
            "chunking_scope": lambda r: r["chunking_config"].update(tenant_id="foreign"),
            "chunking_scope ": lambda r: r["chunking_config"].update(kb_id="foreign"),
            "chunking_scope  ": lambda r: r["chunking_config"].update(id="foreign"),
            "chunking_document": lambda r: r["chunking_config"].update(parser_id="paper"),
            "chunking_document ": lambda r: r["chunking_config"]["parser_config"].update(toc_extraction=True),
            "chunking_config": lambda r: r["chunking_config"].update(language=1),
            "doc_source": lambda r: r["doc"].update(size=1),
            "doc_source ": lambda r: r["doc"].update(name="other.pdf"),
            "doc_type": lambda r: r["doc"].update(type="PDF"),
            "doc_parser": lambda r: r["doc"].update(parser_id="../x"),
            "doc_config": lambda r: r["doc"].update(parser_config=[]),
            "kb_config": lambda r: r.update(kb_parser_config=None),
            "composite_models": lambda r: r.update(composite_models={"short": "x@mineru"}),
            "source_digest": lambda r: r["source"].update(sha256="0" * 64),
            "source_name": lambda r: r["source"].update(name="../unit.pdf"),
            # P-RC267 U4 (Q8): absent is refused by name before the closed-set check; bad values by name too.
            "vision_generation": lambda r: r.pop("vision_generation"),
            "vision_generation ": lambda r: r.update(vision_generation=True),
            "vision_generation  ": lambda r: r.update(vision_generation=-1),
            "vision_generation   ": lambda r: r.update(vision_generation=2 ** 31),
            "vision_generation    ": lambda r: r.update(vision_generation="17"),
            "vision_generation     ": lambda r: r.update(vision_generation=17.0),
            "vision_generation      ": lambda r: r.update(vision_generation=None),
            # The key present and valid, another key wrong: the closed-set check (O4).
            "envelope_fields   ": lambda r: r.pop("composite_models"),
            # A bad value with a wrong key set: the set is checked before the value (D-U4-6, sol r1 F1).
            "envelope_fields    ": lambda r: r.update(vision_generation=-1, extra=1),
        }
        for code, mutate in mutations.items():
            req = request()
            mutate(req)
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, "^" + code.strip() + "$"):
                cp.read_plan_request(encode(req))

    def test_duplicate_keys_and_nonfinite(self):
        for blob in (b'{"schema":1,"schema":2}', b'{"doc":{"a":1,"a":2}}', b'{"n":NaN}'):
            with self.subTest(blob=blob), self.assertRaises(c.BoundaryError):
                cp.read_plan_request(blob)

    def test_result_shape(self):
        req = request()
        base = {"ranges": [], "refused": ["raptor"], "queue_suffix": "common", "vision": False, "vision_settings": None,
                "toc": True, "enrichment": dict(ENRICHMENT_OFF), "figure_description": True, "llm_extras": True,
                "chat_llm_id": "m@i@p"}
        out = json.loads(cp.serialize_plan_result(req, base))
        self.assertEqual(out, dict(schema=cp.SCHEMA, request_id="plan-1", scope=req["scope"], profile=cp.PROFILE,
                                   ranges=[], refused=["raptor"], queue_suffix="common", vision=False, vision_settings=None,
                                   toc=True, enrichment=ENRICHMENT_OFF, figure_description=True, llm_extras=True,
                                   chat_llm_id="m@i@p"))
        settings = dict(vision_quantization="none", vision_sparse_mode="off", vision_sparse_model_id="",
                        vision_retrieval_id="m@i@p")
        admitted = json.loads(cp.serialize_plan_result(req, dict(base, refused=[], vision=True, vision_settings=settings)))
        self.assertEqual((admitted["vision"], admitted["vision_settings"]), (True, settings))
        for name, outcome in {
                "queue suffix": dict(base, queue_suffix="vision"),
                "duplicate refusal": dict(base, refused=["raptor", "raptor"]),
                "flag without settings": dict(base, vision=True),
                "settings without flag": dict(base, vision_settings=settings),
                "flag not a bool": dict(base, vision=1, vision_settings=settings),
                "toc not a bool": dict(base, toc=1),
                "toc missing": {k: v for k, v in base.items() if k != "toc"},
                # V7 (the sidecar's half): the figure flag is a bool, never absent or null.
                "figure_description not a bool": dict(base, figure_description=1),
                "figure_description null": dict(base, figure_description=None),
                "figure_description missing": {k: v for k, v in base.items() if k != "figure_description"},
                "missing key": dict(base, vision=True, vision_settings={k: v for k, v in settings.items() if k != "vision_quantization"}),
                "extra key": dict(base, vision=True, vision_settings=dict(settings, extra="x")),
                "non-string value": dict(base, vision=True, vision_settings=dict(settings, vision_sparse_model_id=None))}.items():
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "plan_result"):
                cp.serialize_plan_result(req, outcome)

    def test_result_enrichment_shape(self):
        """The enrichment verdict is emitted with every result in exactly its four fields; the version fits the
        32-char column and the VLM model is a tenant_model id or empty (visioncanonical.PlanEnrichment)."""
        req = request()
        base = {"ranges": [], "refused": [], "queue_suffix": "common", "vision": False, "vision_settings": None,
                "toc": False, "figure_description": False, "llm_extras": False, "chat_llm_id": ""}
        tcm = {"enabled": True, "expected_version": "7.vlm1.928686bbc4", "vlm_model": TCM_VLM_MODEL, "vision_for_doc": True}
        ref = "vlm-model@inst@Provider"
        for name, verdict in {"off": ENRICHMENT_OFF, "tcm": tcm, "heading prefix": dict(ENRICHMENT_OFF, expected_version="7.hp1"),
                              "32-char version": dict(tcm, expected_version="v" * 32),
                              "lane off, vision for the document": dict(ENRICHMENT_OFF, vision_for_doc=True),
                              "model ref, enrichment off": dict(ENRICHMENT_OFF, vlm_model=ref),
                              "plain model name, enrichment off": dict(ENRICHMENT_OFF, vlm_model="qwen2.5-vl-3b-instruct-AWQ"),
                              "255-char model, enrichment off": dict(ENRICHMENT_OFF, vlm_model="m" * 255)}.items():
            with self.subTest(name):
                out = json.loads(cp.serialize_plan_result(req, dict(base, enrichment=dict(verdict))))
                self.assertEqual(out["enrichment"], verdict)
        # With enrichment on, a model that is not a tenant_model id passes only beside the named refusal.
        named = dict(base, refused=[cp.REFUSAL_VLM_MODEL], enrichment=dict(tcm, vlm_model=ref))
        self.assertEqual(json.loads(cp.serialize_plan_result(req, named))["refused"], [cp.REFUSAL_VLM_MODEL])
        for name, outcome in {"model ref, enrichment on, no refusal": dict(base, enrichment=dict(tcm, vlm_model=ref)),
                              "model ref, enrichment on, other refusal": dict(base, refused=["artifact_heading_prefix"], enrichment=dict(tcm, vlm_model=ref)),
                              "model 31 hex, enrichment on": dict(base, enrichment=dict(tcm, vlm_model=TCM_VLM_MODEL[:31])),
                              "model uppercase, enrichment on": dict(base, enrichment=dict(tcm, vlm_model=TCM_VLM_MODEL.upper()))}.items():
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "plan_result"):
                cp.serialize_plan_result(req, outcome)
        for name, verdict in {
                "missing": None, "not a dict": [], "empty": {},
                "extra key": dict(ENRICHMENT_OFF, lane="off"),
                "missing key": {k: v for k, v in ENRICHMENT_OFF.items() if k != "vlm_model"},
                "enabled not a bool": dict(ENRICHMENT_OFF, enabled=0),
                "enabled none": dict(ENRICHMENT_OFF, enabled=None),
                "vision_for_doc not a bool": dict(ENRICHMENT_OFF, vision_for_doc=1),
                "version empty": dict(ENRICHMENT_OFF, expected_version=""),
                "version none": dict(ENRICHMENT_OFF, expected_version=None),
                "version number": dict(ENRICHMENT_OFF, expected_version=7),
                "version 33 chars": dict(ENRICHMENT_OFF, expected_version="v" * 33),
                "version with a dash": dict(ENRICHMENT_OFF, expected_version="7-hp1"),
                "version with a newline": dict(ENRICHMENT_OFF, expected_version="7\n"),
                "model with a newline, enrichment off": dict(ENRICHMENT_OFF, vlm_model=ref + "\n"),
                "model with a control character": dict(ENRICHMENT_OFF, vlm_model="vlm\x00model"),
                "model with a leading space": dict(ENRICHMENT_OFF, vlm_model=" " + ref),
                "model 256 chars": dict(ENRICHMENT_OFF, vlm_model="m" * 256),
                "model none": dict(tcm, vlm_model=None)}.items():
            outcome = dict(base, enrichment=verdict) if verdict is not None else dict(base)
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "plan_result"):
                cp.serialize_plan_result(req, outcome)

    def test_enrichment_golden_sources_are_the_vendored_files(self):
        """The golden was generated from the vendored vision_rag.py and constants.py it names: a re-vendor that
        changes either fails here until the golden is regenerated and the Go contract re-checked."""
        golden = enrichment_golden()
        self.assertEqual(golden["header"]["case_fields"],
                         ["name", "document", "doc_parser_config", "kb_parser_config", "enrichment", "refused", "vision",
                          "figure_description"])
        for name, digest in golden["header"]["sources"].items():
            with self.subTest(name):
                self.assertEqual(hashlib.sha256((HERE / "vendor" / name).read_bytes()).hexdigest(), digest)
        for case in golden["cases"]:
            with self.subTest(case["name"]):
                self.assertEqual(list(case), golden["header"]["case_fields"])
                self.assertTrue(cp._enrichment_shape(case["enrichment"], case["refused"]), case["enrichment"])
        self.assertGreaterEqual(len(golden["cases"]), 14)
        labels = {stage for case in golden["cases"] for stage in case["refused"]}
        self.assertEqual(labels, {"artifact_heading_prefix", cp.REFUSAL_VLM_MODEL})

    def test_side_effect_adapters_deny(self):
        storage = cp.SourceStorage("unit.pdf", b"x")
        self.assertEqual(storage.get(cp.SOURCE_BUCKET, "unit.pdf"), b"x")
        for call in (lambda: storage.get("kb", "unit.pdf"), lambda: storage.put("kb", "k", b"x"),
                     lambda: cp.DeniedDocStore().delete({"id": ["a"]}, "ragflow_tenant", "kb"),
                     lambda: cp.DeniedDocStore().insert([], "ragflow_tenant", "kb")):
            with self.assertRaises(c.SideEffectDenied):
                call()


class VisionGenerationWireGoldenTests(unittest.TestCase):
    """P-RC267 U4 (Q15): the cross-boundary golden of the four wire shapes that carry a dataset's vision generation,
    written by Go (internal/ingestion/forkrun TestVisionGenerationWireGolden, at N = 17). Each shape goes through the
    real reader inside a request the reader admits; the reader must read N."""

    @classmethod
    def setUpClass(cls):
        cls.wire = json.loads((HERE / "testdata" / "go_vision_generation_wire.json").read_text(encoding="utf-8"))

    def test_the_golden_is_at_a_generation_other_than_zero(self):
        values = {self.wire["plan_request"]["vision_generation"], self.wire["vg_scope"]["vision_generation"],
                  self.wire["task"]["vision_generation"], self.wire["frame_kb"]["vision_generation"]}
        self.assertEqual(len(values), 1)
        self.assertNotIn(0, values)

    def test_plan_request(self):
        # Go's plan request, as recorded (its source the document's own bytes), is admitted whole by the reader,
        # which reads its vision_generation (sol r1 F2).
        golden = self.wire["plan_request"]
        self.assertEqual(cp.read_plan_request(json.dumps(golden).encode())[0]["vision_generation"], 17)

    def test_vg_scope(self):
        import canonical_vg as cv
        from test_canonical_vg import vg_request
        scope = self.wire["vg_scope"]
        task = dict(vg_request()["task"], tenant_id=scope["tenant_id"], kb_id=scope["kb_id"])
        req = vg_request(scope=scope, task=task, collection="ragflow_" + scope["tenant_id"])
        self.assertEqual(cv.read_vg_request(json.dumps(req).encode())["scope"], scope)

    def test_task_in_index_and_enrich_requests(self):
        import canonical_enrich as ce
        import canonical_index as ci
        from test_canonical_enrich import enrich_request
        from test_canonical_index import request as index_request
        task = self.wire["task"]
        scope = {key: task[key] for key in ("tenant_id", "kb_id", "doc_id", "generation")}
        index = index_request()
        index.update(scope=scope, task=task, collection="ragflow_" + task["tenant_id"],
                     chunks=[dict(id="89ec5e71634ee480", doc_id=task["doc_id"], kb_id=task["kb_id"], content_with_weight="text")])
        self.assertEqual(ci.read_index_request(json.dumps(index).encode())[0]["task"]["vision_generation"],
                         task["vision_generation"])
        enrich = enrich_request(vlm=False, chunks=[])
        enrich.update(scope=scope, task=task, collection="ragflow_" + task["tenant_id"], parse_generation=task["generation"])
        self.assertEqual(ce.read_enrich_request(json.dumps(enrich).encode())["task"]["vision_generation"],
                         task["vision_generation"])

    def test_frame_row(self):
        # The frame check query, probe and answer share (canonical_query.read_kbs), then the row the core reads.
        import canonical_query as cq
        row = self.wire["frame_kb"]
        cq.read_kbs([row], [row["tenant_id"]])
        self.assertEqual(cq.KbRow(row).vision_generation, row["vision_generation"])


class PlanRecordTests(unittest.TestCase):
    """The recorder's verdict on what queue_tasks did, with a stand-in fork module (no runtime)."""

    FAIL = {"run": "4", "progress": -1, "progress_msg": "12:34:56 " + cp.NOTHING_TO_PARSE}

    def recorder(self):
        ts = MagicMock()
        ts.TaskStatus.FAIL.value = "4"
        ts._doc_chunking_pending_key = lambda doc_id: "pending:" + doc_id
        ts._doc_chunking_aborted_key = lambda doc_id: "aborted:" + doc_id
        return cp.PlanRecorder(request(), b"%PDF-unit-boundary-only", {"task_service": ts})

    def zero(self, **changes):
        r = self.recorder()
        r.reset_chunk_counts("doc", 0, 0)
        r.update_by_id("doc", dict(self.FAIL))
        for key, value in changes.items():
            setattr(r, key, value)
        return r

    def queued(self, **changes):
        r = self.recorder()
        r.reset_chunk_counts("doc", 0, 0)
        row = {"id": "t1", "doc_id": "doc", "from_page": 0, "to_page": 12, "digest": "0123456789abcdef",
               "vision_generation": VISION_GENERATION}
        r.bulk_insert(r.fork["task_service"].Task, [row])
        r.begin2parse("doc")
        r.redis_delete(r.aborted_key)
        r.redis_set(r.pending_key, "1")
        r.queue_product("q", {"id": "t1"})
        for key, value in changes.items():
            setattr(r, key, value)
        return r

    def test_queued_plan_is_recorded(self):
        self.assertEqual([(0, 12)], [(x["from_page"], x["to_page"]) for x in self.queued().ranges()])

    def test_zero_range_plan_is_a_valid_empty_plan(self):
        self.assertEqual([], self.zero().ranges())

    def test_a_row_stamped_apart_from_the_request_fails_closed(self):
        # P-RC267 U4 (Q8): the fork stamps every row from get_vision_state; another stamp means it was bypassed.
        for name, stamp in {"another generation": VISION_GENERATION + 1, "zero": 0, "a bool": True,
                            "absent": None}.items():
            r = self.queued()
            if stamp is None:
                del r.inserts[0][0]["vision_generation"]
            else:
                r.inserts[0][0]["vision_generation"] = stamp
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "^plan_record$"):
                r.ranges()

    def test_get_vision_state_answers_the_request_for_its_dataset_only(self):
        r = cp.PlanRecorder(request(kb_parser_config={"a": [1]}), b"%PDF-unit-boundary-only", {"task_service": MagicMock()})
        config, generation = r.get_vision_state("kb")
        self.assertEqual((config, generation), ({"a": [1]}, VISION_GENERATION))
        config["a"].append(2)
        self.assertEqual(r.request["kb_parser_config"], {"a": [1]})
        with self.assertRaisesRegex(c.SideEffectDenied, "^kb_scope$"):
            r.get_vision_state("other")

    def test_reset_chunk_counts_is_scoped_and_recorded(self):
        r = self.recorder()
        with self.assertRaises(c.SideEffectDenied):
            r.reset_chunk_counts("other", 0, 0)
        r.reset_chunk_counts("doc", 3, 4)
        self.assertEqual([(3, 4)], r.count_resets)

    def test_count_reset_must_be_exactly_zero_and_once(self):
        for name, resets in {"missing": [], "non-zero chunks": [(1, 0)], "non-zero tokens": [(0, 1)],
                             "twice": [(0, 0), (0, 0)]}.items():
            for build in (self.zero, self.queued):
                with self.subTest(name, build=build.__name__), self.assertRaisesRegex(c.BoundaryError, "plan_record"):
                    build(count_resets=resets).ranges()

    def test_zero_range_record_fails_closed_on_any_other_shape(self):
        bad = {
            "wrong state": [dict(self.FAIL, run="3")],
            "progress not -1": [dict(self.FAIL, progress=0)],
            "progress boolean-ish": [dict(self.FAIL, progress=-1.0)],
            "other message": [dict(self.FAIL, progress_msg="12:34:56 Nothing to parse")],
            "no timestamp": [dict(self.FAIL, progress_msg=cp.NOTHING_TO_PARSE)],
            "extra field": [dict(self.FAIL, chunk_num=0)],
            "no update": [],
            "two updates": [dict(self.FAIL), dict(self.FAIL)],
            "the pre-170 zeroing alone": [{"chunk_num": 0}],
        }
        for name, updates in bad.items():
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "plan_record"):
                self.zero(doc_updates=updates).ranges()
        for name, changes in {"begun": {"begun": 1}, "seeded": {"redis": [("delete", "aborted:doc")]},
                              "queued": {"messages": [("q", {"id": "t"})]}}.items():
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "plan_record"):
                self.zero(**changes).ranges()

    def test_queued_record_fails_closed_on_any_other_shape(self):
        for name, changes in {"zeroing update (pre-170 shape)": {"doc_updates": [{"chunk_num": 0}]},
                              "fail update beside rows": {"doc_updates": [dict(self.FAIL)]},
                              "not begun": {"begun": 0},
                              "no seed": {"redis": []}}.items():
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "plan_record"):
                self.queued(**changes).ranges()
        # An insert of no rows is not a plan: the fork never inserts an empty task array.
        r = self.recorder()
        r.reset_chunk_counts("doc", 0, 0)
        r.bulk_insert(r.fork["task_service"].Task, [])
        r.begin2parse("doc")
        r.redis_delete(r.aborted_key)
        r.redis_set(r.pending_key, "0")
        with self.assertRaisesRegex(c.BoundaryError, "plan_record"):
            r.ranges()


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class ForkPlanTests(unittest.TestCase):
    fork: dict

    @classmethod
    def setUpClass(cls):
        cls.fork = load_fork_plan_modules(cls)

    def plan(self, req):
        parsed, binary = cp.read_plan_request(encode(req))
        return cp.plan(parsed, binary)

    def test_metadata_toggle_copy_equals_the_forks(self):
        from common.metadata_utils import metadata_extraction_enabled
        values = [None, False, True, 0, 1, "", "yes"]
        configs = [{}] + [{"enable_metadata": v} for v in values]
        kb_configs = [None, {}] + [{"enable_metadata": v} for v in values]
        for document in configs:
            for kb in kb_configs:
                with self.subTest(document=document, kb=kb):
                    self.assertIs(c.metadata_extraction_enabled(document, kb), metadata_extraction_enabled(document, kb))

    def pages(self, outcome):
        return [(r["from_page"], r["to_page"]) for r in outcome["ranges"]]

    def test_fork_twelve_page_split(self):
        outcome = self.plan(request(pdf_bytes(30)))
        self.assertEqual(self.pages(outcome), [(0, 12), (12, 24), (24, 30)])
        self.assertEqual(outcome["refused"], [])
        self.assertEqual(outcome["queue_suffix"], "common")
        for r in outcome["ranges"]:
            self.assertRegex(r["digest"], "^[0-9a-f]{16}$")
        self.assertEqual(len({r["digest"] for r in outcome["ranges"]}), 3)

    def test_task_page_size_override(self):
        outcome = self.plan(request(pdf_bytes(30), parser_config={"layout_recognize": "DeepDOC", "task_page_size": 7}))
        self.assertEqual(self.pages(outcome), [(0, 7), (7, 14), (14, 21), (21, 28), (28, 30)])

    def direct_ranges(self, req):
        """What the vendored queue_tasks queues for the request, called directly with the
        stores it reads replaced by stand-ins (no recorder, no plan code)."""
        ts = self.fork["task_service"]
        inserted = MagicMock()
        documents = MagicMock()
        documents.get_chunking_config.side_effect = lambda doc_id: copy.deepcopy(req["chunking_config"])
        tasks = MagicMock()
        tasks.get_tasks.return_value = None
        datasets = MagicMock()
        datasets.get_vision_state.side_effect = lambda kb_id: (copy.deepcopy(req["kb_parser_config"]), req["vision_generation"])
        storage = MagicMock()
        storage.get.return_value = base64.b64decode(req["source"]["bytes_b64"])
        with patch.object(ts, "bulk_insert_into_db", inserted), patch.object(ts, "DocumentService", documents), \
                patch.object(ts, "TaskService", tasks), patch.object(ts, "KnowledgebaseService", datasets), \
                patch.object(ts, "REDIS_CONN", MagicMock()), patch.object(ts.settings, "STORAGE_IMPL", storage):
            ts.queue_tasks(copy.deepcopy(req["doc"]), "bucket", "name", 0)
        return [(t["from_page"], t["to_page"], t["digest"]) for t in inserted.call_args.args[1]]

    def test_toc_follows_the_forks_naive_predicate_on_the_parser_id_it_is_sent(self):
        # task_handler.py:1003 keys on "naive"; the fork maps "general" to the same chunker but never builds a TOC for it,
        # so Go sends the fork's own id ("naive") for a document stored under the builtin alias ("general").
        config = {"layout_recognize": "DeepDOC", "toc_extraction": True}
        for parser_id, expected in (("naive", True), ("NAIVE", True), ("general", False)):
            with self.subTest(parser_id):
                self.assertIs(self.plan(request(pdf_bytes(3), parser_id=parser_id, parser_config=config))["toc"], expected)

    def test_toc_is_admitted_and_ranges_are_what_queue_tasks_queues(self):
        # toc_extraction maximises the task page size, but the fork still queues one task per
        # parser_config.pages entry, and each task builds its own TOC chunk (review finding 1).
        config = {"layout_recognize": "DeepDOC", "toc_extraction": True}
        cases = {
            "no pages": (pdf_bytes(30), dict(config), [(0, 30)]),
            "one entry": (pdf_bytes(30), dict(config, pages=[[3, 20]]), [(2, 19)]),
            "several entries": (pdf_bytes(30), dict(config, pages=[[1, 10], [20, 30]]), [(0, 9), (19, 29)]),
            "overlapping entries": (pdf_bytes(30), dict(config, pages=[[1, 10], [5, 25]]), [(0, 9), (4, 24)]),
            "pages past the end": (pdf_bytes(7), dict(config, pages=[[1, 1000000]]), [(0, 7)]),
        }
        for name, (binary, parser_config, expected) in cases.items():
            with self.subTest(name):
                req = request(binary, parser_config=parser_config)
                outcome = self.plan(req)
                self.assertEqual(outcome["refused"], [])
                self.assertIs(outcome["toc"], True)
                self.assertEqual(self.pages(outcome), expected)
                self.assertEqual([(r["from_page"], r["to_page"], r["digest"]) for r in outcome["ranges"]], self.direct_ranges(req))
        # Without toc_extraction the same document splits at the fork's page size.
        plain = self.plan(request(pdf_bytes(30)))
        self.assertEqual(self.pages(plain), [(0, 12), (12, 24), (24, 30)])
        self.assertIs(plain["toc"], False)

    def test_toc_flag_is_the_forks_predicate(self):
        # task_handler.py:1003: parser_id.lower() == "naive" and parser_config.get("toc_extraction", False).
        cases = [("naive", {"toc_extraction": True}, True), ("NAIVE", {"toc_extraction": True}, True),
                 ("Naive", {"toc_extraction": 1}, True), ("naive", {"toc_extraction": False}, False),
                 ("naive", {}, False), ("naive", {"toc_extraction": 0}, False), ("naive", {"toc_extraction": None}, False),
                 ("general", {"toc_extraction": True}, False), ("naivex", {"toc_extraction": True}, False),
                 (7, {"toc_extraction": True}, False)]
        for parser_id, config, expected in cases:
            with self.subTest(parser_id=parser_id, config=config):
                self.assertIs(cp.toc_requested({"parser_id": parser_id, "parser_config": config}), expected)
        # The plan carries it, and an admitted document without TOC carries False.
        self.assertIs(self.plan(request(pdf_bytes(3), parser_config={"layout_recognize": "DeepDOC"}))["toc"], False)
        outcome = self.plan(request(pdf_bytes(3), parser_id="general",
                                    parser_config={"layout_recognize": "DeepDOC", "toc_extraction": True}))
        # `general` with toc_extraction gets the fork's page size and no TOC chunk (the fork builds one
        # only for parser_id.lower() == "naive"); the plan admits it with the flag off.
        self.assertEqual((outcome["toc"], outcome["refused"]), (False, []))
        self.assertEqual(self.pages(outcome), [(0, 3)])
        self.assertEqual([(r["from_page"], r["to_page"], r["digest"]) for r in outcome["ranges"]], self.direct_ranges(
            request(pdf_bytes(3), parser_id="general", parser_config={"layout_recognize": "DeepDOC", "toc_extraction": True})))

    def queue(self, req, state=None):
        """The vendored queue_tasks over the plan's recorder (as cp.plan runs it); `state` replaces the recorder's
        get_vision_state answer."""
        parsed, binary = cp.read_plan_request(encode(req))
        recorder = cp.PlanRecorder(parsed, binary, self.fork)
        if state is not None:
            recorder.get_vision_state = state
        recorder.install()
        self.fork["task_service"].queue_tasks(copy.deepcopy(parsed["doc"]), cp.SOURCE_BUCKET, parsed["source"]["name"], cp.PRIORITY)
        return recorder

    def test_queue_tasks_stamps_every_row_with_the_requests_generation(self):
        # P-RC267 U4 (Q8): the fork's own stamp (task_service.py:855-856), from get_vision_state; N != 0.
        recorder = self.queue(request(pdf_bytes(30)))
        self.assertEqual([row["vision_generation"] for row in recorder.inserts[0]], [VISION_GENERATION] * 3)
        self.assertEqual([(r["from_page"], r["to_page"]) for r in recorder.ranges()], [(0, 12), (12, 24), (24, 30)])
        self.assertEqual([row["vision_generation"] for row in self.queue(request(pdf_bytes(3), vision_generation=0)).inserts[0]], [0])

    def test_a_row_stamped_by_a_bypassed_adapter_fails_the_plan(self):
        # Q8: the adapter answers N+1 (as a bypass would), the rows carry it, the record refuses them.
        recorder = self.queue(request(pdf_bytes(3)), lambda kb_id: ({}, VISION_GENERATION + 1))
        self.assertEqual([row["vision_generation"] for row in recorder.inserts[0]], [VISION_GENERATION + 1])
        with self.assertRaisesRegex(c.BoundaryError, "^plan_record$"):
            recorder.ranges()

    def test_the_digest_does_not_carry_the_generation(self):
        # The stamp is set after the digest (task_service.py:799-800, :855-856): the ranges do not move with N.
        self.assertEqual(self.direct_ranges(request(pdf_bytes(30))), self.direct_ranges(request(pdf_bytes(30), vision_generation=0)))

    def test_zero_pages_is_a_valid_empty_plan(self):
        for binary in (pdf_bytes(0), b"%PDF-not-a-real-pdf"):
            with self.subTest(size=len(binary)):
                outcome = self.plan(request(binary))
                self.assertEqual(outcome["ranges"], [])
                self.assertEqual(outcome["queue_suffix"], "common")

    def test_zero_range_document_is_failed_by_the_fork_with_its_message(self):
        # What the re-vendored queue_tasks does, observed on the recorder: counts reset to zero,
        # the document failed with the fork's message, and nothing queued, begun or seeded.
        req = request(pdf_bytes(0))
        parsed, binary = cp.read_plan_request(encode(req))
        recorder = cp.PlanRecorder(parsed, binary, self.fork)
        recorder.install()
        self.fork["task_service"].queue_tasks(copy.deepcopy(parsed["doc"]), cp.SOURCE_BUCKET, parsed["source"]["name"], cp.PRIORITY)
        self.assertEqual([(0, 0)], recorder.count_resets)
        self.assertEqual([], recorder.inserts)
        self.assertEqual((0, [], []), (recorder.begun, recorder.redis, recorder.messages))
        self.assertEqual(["progress", "progress_msg", "run"], sorted(recorder.doc_updates[0]))
        self.assertEqual(("4", -1), (recorder.doc_updates[0]["run"], recorder.doc_updates[0]["progress"]))
        self.assertTrue(recorder.doc_updates[0]["progress_msg"].endswith(" " + cp.NOTHING_TO_PARSE))
        self.assertEqual([], recorder.ranges())

    def test_paged_document_zeroes_counts_through_reset_chunk_counts(self):
        req = request(pdf_bytes(3))
        parsed, binary = cp.read_plan_request(encode(req))
        recorder = cp.PlanRecorder(parsed, binary, self.fork)
        recorder.install()
        self.fork["task_service"].queue_tasks(copy.deepcopy(parsed["doc"]), cp.SOURCE_BUCKET, parsed["source"]["name"], cp.PRIORITY)
        self.assertEqual(([(0, 0)], []), (recorder.count_resets, recorder.doc_updates))
        self.assertEqual([(0, 3)], [(r["from_page"], r["to_page"]) for r in recorder.ranges()])

    def test_digest_equals_direct_fork_call(self):
        req = request(pdf_bytes(30), parser_config={"layout_recognize": "DeepDOC", "raptor": {"use_raptor": True}})
        planned = self.plan(req)
        ts = self.fork["task_service"]
        inserted = MagicMock()
        documents = MagicMock()
        documents.get_chunking_config.side_effect = lambda doc_id: copy.deepcopy(req["chunking_config"])
        tasks = MagicMock()
        tasks.get_tasks.return_value = None
        datasets = MagicMock()
        datasets.get_vision_state.side_effect = lambda kb_id: (copy.deepcopy(req["kb_parser_config"]), req["vision_generation"])
        storage = MagicMock()
        storage.get.return_value = base64.b64decode(req["source"]["bytes_b64"])
        with patch.object(ts, "bulk_insert_into_db", inserted), patch.object(ts, "DocumentService", documents), \
                patch.object(ts, "TaskService", tasks), patch.object(ts, "KnowledgebaseService", datasets), \
                patch.object(ts, "REDIS_CONN", MagicMock()), patch.object(ts.settings, "STORAGE_IMPL", storage):
            ts.queue_tasks(copy.deepcopy(req["doc"]), "bucket", "name", 0)
        direct = [(t["from_page"], t["to_page"], t["digest"]) for t in inserted.call_args.args[1]]
        self.assertEqual([(r["from_page"], r["to_page"], r["digest"]) for r in planned["ranges"]], direct)
        # The fork drops raptor/graphrag from the hashed parser_config; every other field counts.
        without_raptor = request(pdf_bytes(30), parser_config={"layout_recognize": "DeepDOC"})
        self.assertEqual([r["digest"] for r in self.plan(without_raptor)["ranges"]], [d for _, _, d in direct])
        other_language = request(pdf_bytes(30))
        other_language["chunking_config"]["language"] = "German"
        self.assertNotEqual(self.plan(other_language)["ranges"][0]["digest"], direct[0][2])
        nulled = request(pdf_bytes(30))
        nulled["chunking_config"]["img2txt_id"] = None
        self.assertNotEqual(self.plan(nulled)["ranges"][0]["digest"], direct[0][2])

    def test_composite_layout_ids(self):
        mineru = "a" * 32
        config = {"layout_recognize": mineru}
        req = request(pdf_bytes(30), parser_config=config)
        req["composite_models"] = {mineru: "vlm@MinerU"}
        outcome = self.plan(req)
        self.assertEqual(self.pages(outcome), [(0, 30)])
        self.assertEqual(outcome["refused"], ["parser:naive/" + mineru])
        # A missing id raises LookupError, which the fork treats as "not MinerU".
        self.assertEqual(self.pages(self.plan(request(pdf_bytes(30), parser_config=config))), [(0, 12), (12, 24), (24, 30)])

    COMPILE_GROUPS = {"list": {"compilation_template_group_id": ["group-1"]},
                      "scalar": {"compilation_template_group_id": "group-1"},
                      "ext": {"ext": {"compilation_template_group_id": ["group-1"]}}}

    def assert_same_plan_but_digests(self, bound, unbound):
        """The whole plan result is equal except the range digests: the fork's task digest hashes the chunking
        config (parser_config included), so a bound document's digests differ from the unbound one's."""
        def stripped(outcome):
            return dict(outcome, ranges=[{k: v for k, v in r.items() if k != "digest"} for r in outcome["ranges"]])
        self.assertEqual(stripped(bound), stripped(unbound))
        self.assertEqual(len(bound["ranges"]), len(unbound["ranges"]))
        for got, want in zip(bound["ranges"], unbound["ranges"]):
            self.assertRegex(got["digest"], "^[0-9a-f]{16}$")
            self.assertNotEqual(got["digest"], want["digest"])

    def test_rc650_x3_compile_group_admitted(self):
        # RC-650 X3: a configured template group is admitted and changes nothing in the plan result; Go compiles
        # the document after its run.
        pc = {"layout_recognize": "DeepDOC"}
        unbound = self.plan(request(pdf_bytes(3), parser_config=pc))
        self.assertEqual(unbound["refused"], [])
        for shape, key in self.COMPILE_GROUPS.items():
            with self.subTest(shape=shape):
                bound = self.plan(request(pdf_bytes(3), parser_config=pc | key))
                self.assertEqual(bound["refused"], [])
                self.assert_same_plan_but_digests(bound, unbound)

    def test_rc650_x3_compile_group_beside_vision(self):
        # The same equality on the vision request and on the EPUB request.
        vision_unbound = self.vision()
        epub_unbound = self.epub(vision=False)
        self.assertEqual((vision_unbound["refused"], vision_unbound["vision"]), ([], True))
        self.assertEqual(epub_unbound["refused"], [])
        for shape, key in self.COMPILE_GROUPS.items():
            with self.subTest(shape=shape, request="vision"):
                bound = self.vision(parser_config=key)
                self.assertEqual(bound["refused"], [])
                self.assert_same_plan_but_digests(bound, vision_unbound)
            with self.subTest(shape=shape, request="epub"):
                bound = self.epub(vision=False, parser_config=key)
                self.assertEqual(bound["refused"], [])
                self.assert_same_plan_but_digests(bound, epub_unbound)

    def test_refusal_predicates(self):
        pc = {"layout_recognize": "DeepDOC"}
        cases = {
            "vision:model_ref": dict(kb_parser_config={"enable_vision_rag": True}),
            "raptor": dict(parser_config=pc | {"raptor": {"do_raptor": True}}),
            "tag_kb": dict(kb_parser_config={"tag_kb_ids": ["tags"]}),
            "parent_chunks": dict(parser_config=pc | {"children_delimiter": "\\n"}),
            "parser:naive/MinerU": dict(parser_config={"layout_recognize": "MinerU"}),
            "parser:picture/DeepDOC": dict(parser_id="picture"),
        }
        for stage, overrides in cases.items():
            with self.subTest(stage=stage):
                self.assertEqual(self.plan(request(pdf_bytes(3), **overrides))["refused"], [stage])
        # P20: the settle-time visual-graph build runs in Go (vg mode), so the dataset flag is no refusal.
        self.assertEqual(self.plan(request(pdf_bytes(3), kb_parser_config={"visual_graph_enabled": True}))["refused"], [])
        # Artifact enrichment is no refusal (S5): Go runs the settle-time follow-up; the verdict carries it.
        enriched = self.plan(request(pdf_bytes(3), kb_parser_config={"artifact_enrichment_enabled": True}))
        self.assertEqual((enriched["refused"], enriched["enrichment"]["enabled"]), ([], True))
        # A tenant VISION default makes a DeepDOC parse describe figures (admitted since T1, carried as the
        # figure_description flag); Docling never does. test_figure_description_verdict pins the cells.
        described = request(pdf_bytes(3))
        described["chunking_config"]["img2txt_id"] = "vlm@Factory"
        self.assertEqual((self.plan(described)["refused"], self.plan(described)["figure_description"]), ([], True))
        docling = request(pdf_bytes(3), parser_config={"layout_recognize": "Docling"})
        docling["chunking_config"]["img2txt_id"] = "vlm@Factory"
        self.assertEqual((self.plan(docling)["refused"], self.plan(docling)["figure_description"]), ([], False))
        # Vision with a canonical ref and the default sparse mode is admitted.
        admitted = self.plan(request(pdf_bytes(3), kb_parser_config=VISION_KB))
        self.assertEqual((admitted["refused"], admitted["vision"]), ([], True))
        # Fork precedence: a document opt-out wins over the dataset toggle.
        optout = request(pdf_bytes(3), parser_config=pc | {"enable_vision_rag": False},
                         kb_parser_config={"enable_vision_rag": True})
        self.assertEqual(self.plan(optout)["refused"], [])
        # P-PARSERS T2: keywords, questions and metadata extraction are admitted (the verdict carries llm_extras and
        # chat_llm_id; test_extras_verdict pins the cells); only tag sets are refused, read from the dataset's config.
        schema = {"metadata": {"type": "object", "properties": {}, "additionalProperties": False}}
        for extras in ({"auto_keywords": 3}, {"auto_questions": 2}, schema | {"enable_metadata": True},
                       {"enable_metadata": True, "built_in_metadata": [{"key": "author"}]}):
            outcome = self.plan(request(pdf_bytes(3), parser_config=pc | extras))
            self.assertEqual((outcome["refused"], outcome["llm_extras"]), ([], True))
        # Keywords, questions and metadata are read from the task's own config; tags from the dataset's.
        for kb_only in ({"auto_keywords": 3}, {"auto_questions": 2}, schema | {"enable_metadata": True}):
            outcome = self.plan(request(pdf_bytes(3), parser_config=pc, kb_parser_config=kb_only))
            self.assertEqual((outcome["refused"], outcome["llm_extras"]), ([], False))
        self.assertEqual(self.plan(request(pdf_bytes(3), parser_config=pc | {"tag_kb_ids": ["tags"]}))["refused"], [])
        # use_raptor is not the fork's inline RAPTOR gate.
        self.assertEqual(self.plan(request(pdf_bytes(3), parser_config=pc | {"raptor": {"use_raptor": True}}))["refused"], [])
        # Dataset Element grouping clears the child delimiter for PDFs.
        grouped = request(pdf_bytes(3), parser_config=pc | {"children_delimiter": "\\n"},
                          kb_parser_config={"chunk_token_num": 0, "children_delimiter": ""})
        self.assertEqual(self.plan(grouped)["refused"], [])

    def vision(self, parser_config=None, kb_parser_config=None, binary=None, **kwargs):
        kb = dict(VISION_KB, **(kb_parser_config or {}))
        pc = {"layout_recognize": "DeepDOC"} | (parser_config or {})
        return self.plan(request(binary or pdf_bytes(3), parser_config=pc, kb_parser_config=kb, **kwargs))

    def test_vision_admitted_scope(self):
        base = dict(vision_quantization="none", vision_sparse_mode="off", vision_sparse_model_id="",
                    vision_retrieval_id="jina@default@HuggingFace")
        splade = {"vision_sparse_mode": "sentence_transformers", "vision_sparse_model_id": cp.SPLADE_MODEL}
        cases = {
            "defaults": ({}, base),
            "int8": ({"vision_quantization": "int8"}, dict(base, vision_quantization="int8")),
            "binary": ({"vision_quantization": "binary"}, dict(base, vision_quantization="binary")),
            "quantization spelling": ({"vision_quantization": " INT8 "}, dict(base, vision_quantization="int8")),
            "unknown quantization is the fork's none": ({"vision_quantization": "pq"}, base),
            "splade": (splade, dict(base, **splade)),
            "sparse off keeps no model id": ({"vision_sparse_mode": "off", "vision_sparse_model_id": "other/model"}, base),
            "token pool and global stay free": ({"vision_token_pool": "mean_2", "vision_search_stages": 3}, base),
        }
        for name, (kb, expected) in cases.items():
            with self.subTest(name):
                outcome = self.vision(kb_parser_config=kb)
                self.assertEqual(outcome["refused"], [])
                self.assertIs(outcome["vision"], True)
                self.assertEqual(outcome["vision_settings"], expected)
        # The Docling layout is in scope too.
        self.assertEqual(self.vision(parser_config={"layout_recognize": "Docling"})["refused"], [])
        # A document that opts out, or a dataset without the toggle, has no vision.
        for name, outcome in {"opt-out": self.vision(parser_config={"enable_vision_rag": False}),
                              "toggle off": self.vision(kb_parser_config={"enable_vision_rag": False}),
                              "unset": self.plan(request(pdf_bytes(3)))}.items():
            with self.subTest(name):
                self.assertEqual((outcome["refused"], outcome["vision"], outcome["vision_settings"]), ([], False, None))
        # The dataset's value of a vision key beats the document's own copy.
        outcome = self.vision(parser_config={"vision_quantization": "binary"}, kb_parser_config={"vision_quantization": "int8"})
        self.assertEqual(outcome["vision_settings"]["vision_quantization"], "int8")

    def test_vision_refusals_name_the_reason(self):
        splade = cp.SPLADE_MODEL
        cases = {
            "vision:model_ref": dict(kb_parser_config={"vision_retrieval_id": ""}),
            "vision:legacy_model": [dict(kb_parser_config={"vision_retrieval_id": "bare-name"}),
                                    dict(kb_parser_config={"vision_retrieval_id": "name@Factory"}),
                                    dict(kb_parser_config={"vision_retrieval_id": "", "tenant_vision_retrieval_id": "17"})],
            "vision:sparse_mode": [dict(kb_parser_config={"vision_sparse_mode": mode})
                                   for mode in ("bm25", "fastembed", "minicoil", "none", "token")],
            "vision:sparse_model": [dict(kb_parser_config={"vision_sparse_mode": "sentence_transformers"}),
                                    dict(kb_parser_config={"vision_sparse_mode": "sentence_transformers",
                                                           "vision_sparse_model_id": "other/splade"})],
        }
        for reason, variants in cases.items():
            for variant in variants if isinstance(variants, list) else [variants]:
                with self.subTest(reason=reason, variant=variant):
                    outcome = self.vision(**variant)
                    self.assertEqual(outcome["refused"], [reason])
                    self.assertEqual((outcome["vision"], outcome["vision_settings"]), (False, None))
        self.assertEqual(self.vision(kb_parser_config={"vision_sparse_mode": "sentence_transformers",
                                                       "vision_sparse_model_id": splade})["refused"], [])
        # Every reason fires together with the others it meets.
        both = self.vision(kb_parser_config={"vision_retrieval_id": "x", "vision_sparse_mode": "bm25", "vision_adaptive_scope": True})
        self.assertEqual(both["refused"], ["vision:legacy_model", "vision:sparse_mode"])

    def test_vision_admits_adaptive_scope_on_pdf(self):
        plain = self.vision()
        adaptive = self.vision(kb_parser_config={"vision_adaptive_scope": True})
        self.assertEqual(adaptive["refused"], [])
        self.assertEqual((adaptive["vision"], adaptive["vision_settings"]), (plain["vision"], plain["vision_settings"]))
        self.assertTrue(adaptive["vision"])

    def test_other_types_follow_the_forks_vision_gate(self):
        # P8: a docx stays refused by the parser pair alone; its vision verdict is the fork's gate (vision for a
        # non-PDF only under vision_adaptive_scope), and a vision refusal joins the parser token when the step runs.
        docx: dict[str, Any] = dict(binary=b"PK\x03\x04docx", name="unit.docx", doc_type="doc")
        flag = {"vision_adaptive_scope": True}
        for name, outcome, expected in (
                ("vision off", self.plan(request(b"PK\x03\x04docx", name="unit.docx", doc_type="doc")),
                 (["parser:naive/DeepDOC"], False)),
                ("flag off", self.vision(**docx), (["parser:naive/DeepDOC"], False)),
                ("flag on", self.vision(kb_parser_config=flag, **docx), (["parser:naive/DeepDOC"], True)),
                ("flag on, legacy ref", self.vision(kb_parser_config=flag | {"vision_retrieval_id": "x"}, **docx),
                 (["parser:naive/DeepDOC", "vision:legacy_model"], False)),
                ("flag on, bm25", self.vision(kb_parser_config=flag | {"vision_sparse_mode": "bm25"}, **docx),
                 (["parser:naive/DeepDOC", "vision:sparse_mode"], False)),
                ("markdown, flag on", self.vision(kb_parser_config=flag, binary=b"# t", name="unit.md", doc_type="doc"),
                 (["parser:naive/DeepDOC"], True)),
                ("text, vision off", self.plan(request(b"t", name="unit.txt", doc_type="doc")),
                 (["parser:naive/DeepDOC"], False))):
            with self.subTest(name):
                self.assertEqual((outcome["refused"], outcome["vision"]), expected)
        # A picture file runs the fork's vision step without the flag (type visual); the parser pair still refuses it.
        visual = self.vision(binary=b"\x89PNGfake", name="unit.png", doc_type="visual")
        self.assertEqual((visual["refused"], visual["vision"]), (["parser:naive/DeepDOC"], True))

    def epub(self, parser_config=None, kb_parser_config=None, vision=True, **kwargs):
        options: dict[str, Any] = dict(binary=epub_bytes(), name="unit.epub", doc_type="doc") | kwargs
        if vision:
            return self.vision(parser_config=parser_config, kb_parser_config=kb_parser_config, **options)
        pc = {"layout_recognize": "DeepDOC"} | (parser_config or {})
        return self.plan(request(parser_config=pc, kb_parser_config=kb_parser_config, **options))

    def test_epub_is_admitted_text_only_without_the_flag(self):
        # P1: one range, the fork's sentinel task; no vision.
        off = self.epub(vision=False)
        self.assertEqual((off["refused"], off["vision"], off["vision_settings"]), ([], False, None))
        self.assertEqual(self.pages(off), [(0, 100000000)])
        # P2: a vision dataset without vision_adaptive_scope runs an EPUB text-only, as the fork does.
        text_only = self.epub()
        self.assertEqual((text_only["refused"], text_only["vision"], text_only["vision_settings"]), ([], False, None))
        self.assertEqual(self.pages(text_only), [(0, 100000000)])
        # The document opt-out wins over the dataset toggle and the flag.
        optout = self.epub(parser_config={"enable_vision_rag": False}, kb_parser_config={"vision_adaptive_scope": True})
        self.assertEqual((optout["refused"], optout["vision"]), ([], False))
        # Either naive id and any name case is the EPUB branch (naive.py:1432, re.IGNORECASE).
        self.assertEqual(self.epub(vision=False, parser_id="general", name="UNIT.EPUB")["refused"], [])

    def test_epub_runs_region_vision_under_the_flag(self):
        # P3: the same four settings a PDF records.
        flag = {"vision_adaptive_scope": True}
        outcome = self.epub(kb_parser_config=flag)
        self.assertEqual((outcome["refused"], outcome["vision"]), ([], True))
        self.assertEqual(outcome["vision_settings"], self.vision()["vision_settings"])
        self.assertEqual(self.pages(outcome), [(0, 100000000)])
        # P4: the run-time refusals apply unchanged.
        for kb, reason in (({"vision_retrieval_id": "x"}, "vision:legacy_model"),
                           ({"vision_sparse_mode": "bm25"}, "vision:sparse_mode")):
            with self.subTest(reason=reason):
                refused = self.epub(kb_parser_config=flag | kb)
                self.assertEqual((refused["refused"], refused["vision"]), ([reason], False))

    def test_epub_layout_and_figure_description(self):
        # P5: the EPUB branch never reads layout_recognize.
        for layout in ("MinerU", "model@mineru", "Docling"):
            with self.subTest(layout=layout):
                self.assertEqual(self.epub(vision=False, parser_config={"layout_recognize": layout})["refused"], [])
        # P6: nor calls VisionFigureParser, so a tenant img2txt_id with DeepDOC describes no figure (V2; the PDF
        # cells are test_figure_description_verdict's).
        described = request(epub_bytes(), name="unit.epub", doc_type="doc")
        described["chunking_config"]["img2txt_id"] = "vlm@Factory"
        outcome = self.plan(described)
        self.assertEqual((outcome["refused"], outcome["figure_description"]), ([], False))

    def test_epub_other_stages_still_refuse(self):
        # P9
        pc = {"layout_recognize": "DeepDOC"}
        cases = {
            "parent_chunks": dict(parser_config=pc | {"children_delimiter": "\\n"}),
            "raptor": dict(parser_config=pc | {"raptor": {"do_raptor": True}}),
            "tag_kb": dict(kb_parser_config={"tag_kb_ids": ["tags"]}),
        }
        for stage, overrides in cases.items():
            with self.subTest(stage=stage):
                self.assertEqual(self.epub(vision=False, **overrides)["refused"], [stage])
        self.assertEqual(self.epub(vision=False, kb_parser_config={"visual_graph_enabled": True})["refused"], [])
        enriched = self.epub(vision=False, kb_parser_config={"artifact_enrichment_enabled": True})
        self.assertEqual((enriched["refused"], enriched["enrichment"]["enabled"]), ([], True))

    def test_epub_needs_the_one_predicate(self):
        # An .epub name whose type is not doc, or another parser, is not the EPUB pair.
        for kwargs, token in ((dict(doc_type="pdf"), "parser:naive/DeepDOC"), (dict(doc_type="visual"), "parser:naive/DeepDOC"),
                              (dict(parser_id="book"), "parser:book/DeepDOC")):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.epub(vision=False, **kwargs)["refused"], [token])

    def test_other_stages_still_refuse_beside_vision(self):
        # The vision stage never absorbs or hides another stage.
        cases = {
            "tag_kb": dict(kb_parser_config={"tag_kb_ids": ["tags"]}),
            "parent_chunks": dict(parser_config={"children_delimiter": "\\n"}),
            "raptor": dict(parser_config={"raptor": {"do_raptor": True}}),
        }
        for stage, overrides in cases.items():
            with self.subTest(stage=stage):
                outcome = self.vision(**overrides)
                self.assertEqual(outcome["refused"], [stage])
                self.assertIs(outcome["vision"], True)
        beside_vg = self.vision(kb_parser_config={"visual_graph_enabled": True})
        self.assertEqual((beside_vg["refused"], beside_vg["vision"]), ([], True))
        # Artifact enrichment beside vision is no refusal; the verdict is read from the RAW configs, so a
        # document-level opt-out beats the dataset.
        enriched = self.vision(kb_parser_config={"artifact_enrichment_enabled": True})
        self.assertEqual((enriched["refused"], enriched["vision"], enriched["enrichment"]["enabled"]), ([], True, True))
        optout = self.vision(parser_config={"artifact_enrichment_enabled": False},
                             kb_parser_config={"artifact_enrichment_enabled": True})
        self.assertEqual((optout["refused"], optout["enrichment"]["enabled"]), ([], False))
        # TOC is admitted beside vision: both flags are set and nothing is refused.
        beside = self.vision(parser_config={"toc_extraction": True})
        self.assertEqual((beside["refused"], beside["vision"], beside["toc"]), ([], True, True))
        # Figure description beside vision: both flags, nothing refused.
        described = request(pdf_bytes(3), kb_parser_config=VISION_KB)
        described["chunking_config"]["img2txt_id"] = "vlm@Factory"
        outcome = self.plan(described)
        self.assertEqual((outcome["refused"], outcome["vision"], outcome["figure_description"]), ([], True, True))

    def test_figure_description_verdict(self):
        """V1-V5 and V8 (T1 design 9.1): figure_verdict_cases.json, one case per document row, recomputed. plan()
        emits exactly the stored result (the flag beside an empty refusal list), and the flag is the case's."""
        cases = json.loads(FIGURE_CASES.read_bytes())
        self.assertEqual({case["name"].split(" ", 1)[0] for case in cases}, {"V1", "V2", "V3", "V4", "V4b", "V5"})
        for case in cases:
            with self.subTest(case["name"]):
                parsed, binary = cp.read_plan_request(encode(case["plan_request"]))
                result = json.loads(cp.serialize_plan_result(parsed, cp.plan(parsed, binary)))
                self.assertEqual(result, case["plan_result"])
                self.assertIs(result["figure_description"], case["figure_description"])
                self.assertEqual(result["refused"], [])
                doc = parsed["doc"]
                self.assertIs(c.describes_figures(doc["parser_id"], doc["type"], doc["name"], doc["parser_config"],
                                                  parsed["chunking_config"]["img2txt_id"]), case["figure_description"])

    def test_extras_verdict(self):
        """V1-V7, V10 (T2 design 9.1): extras_verdict_cases.json, one case per document shape, recomputed. plan()
        emits exactly the stored result: llm_extras, chat_llm_id and the refusals are the case's."""
        cases = json.loads(EXTRAS_CASES.read_bytes())
        self.assertEqual({case["name"].split(" ", 1)[0] for case in cases},
                         {"V1", "V2", "V3", "V3b", "V3c", "V4", "V5", "V6", "V6b", "V6c", "V6d", "V7"})
        for case in cases:
            with self.subTest(case["name"]):
                parsed, binary = cp.read_plan_request(encode(case["plan_request"]))
                result = json.loads(cp.serialize_plan_result(parsed, cp.plan(parsed, binary)))
                self.assertEqual(result, case["plan_result"])
                self.assertEqual((result["llm_extras"], result["chat_llm_id"], result["refused"]),
                                 (case["llm_extras"], case["chat_llm_id"], case["refused"]))

    def test_extras_verdict_keys_are_checked(self):
        """V6c, V9 (the sidecar's half): serialize_plan_result refuses a missing, mistyped or over-long key."""
        parsed, binary = cp.read_plan_request(encode(request(pdf_bytes(3))))
        outcome = cp.plan(parsed, binary)
        cp.serialize_plan_result(parsed, outcome)
        for name, bad in {"llm_extras missing": dict(outcome, llm_extras=None), "llm_extras not a bool": dict(outcome, llm_extras=1),
                          "chat_llm_id missing": dict(outcome, chat_llm_id=None), "chat_llm_id not a string": dict(outcome, chat_llm_id=7),
                          "chat_llm_id 513": dict(outcome, chat_llm_id="x" * 513)}.items():
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "plan_result"):
                cp.serialize_plan_result(parsed, bad)
        self.assertIn(b'"chat_llm_id":"' + b"x" * 512 + b'"', cp.serialize_plan_result(parsed, dict(outcome, chat_llm_id="x" * 512)))

    def test_plan_ranges_stay_inside_the_pages(self):
        # The gateway takes the range as the fork's task carries it; queue_tasks clamps to the page count.
        for binary, pages in ((pdf_bytes(30), 30), (pdf_bytes(7), 7)):
            outcome = self.vision(parser_config={"task_page_size": 5, "pages": [[1, 1000000]]}, binary=binary)
            self.assertEqual(max(r["to_page"] for r in outcome["ranges"]), pages)
            self.assertTrue(all(0 <= r["from_page"] < r["to_page"] <= pages for r in outcome["ranges"]))

    def test_effective_config_equals_the_forks(self):
        import importlib
        executor = importlib.import_module("rag.svr.task_executor")
        vision_rag = self.fork["vision_rag"]
        docs = [{}, {"enable_vision_rag": False}, {"enable_vision_rag": True, "vision_quantization": "binary"},
                {"vision_retrieval_id": "doc@i@p", "vision_sparse_mode": "bm25"}, {"enable_vision_rag": 1, "x": 1},
                {"vision_search_stages": 3, "vision_use_toolkit": False, "vision_autocrop_threshold": 0.5},
                {"enable_vision_rag": False, "vision_search_stages": 3, "vision_use_toolkit": True}]
        kbs = [{}, {"enable_vision_rag": True}, {"enable_vision_rag": False}, {"enable_vision_rag": None, "vision_quantization": "int8"},
               {"enable_vision_rag": True, "vision_retrieval_id": "kb@i@p", "vision_sparse_mode": "off", "unrelated": 1},
               {"enable_vision_rag": True, "vision_search_stages": None, "vision_use_toolkit": None,
                "vision_autocrop_threshold": None},
               {"enable_vision_rag": True, "vision_search_stages": 2, "vision_use_toolkit": True}]
        for doc in docs:
            for kb in kbs:
                with self.subTest(doc=doc, kb=kb):
                    task = {"parser_config": copy.deepcopy(doc), "kb_parser_config": copy.deepcopy(kb), "type": "pdf"}
                    expected = executor._effective_vision_parser_config(task)
                    self.assertEqual(cp.effective_vision_config(doc, kb, vision_rag.VISION_PARSER_CONFIG_KEYS,
                                                                vision_rag.VISION_DATASET_DEFAULTED_KEYS), expected)
                    self.assertEqual(doc, task["parser_config"])

    def test_effective_config_mirrors_the_datasets_defaulted_keys(self):
        # RC-269 (fork b92b6e154, invariant 278): stages and toolkit mirror a non-empty dataset config exactly; the
        # expected values are written out, so a change of both the copy and the vendored executor still fails.
        vision_rag = self.fork["vision_rag"]
        self.assertEqual(vision_rag.VISION_DATASET_DEFAULTED_KEYS,
                         {"vision_search_stages", "vision_use_toolkit", "vision_quantization"})
        # RC-357 D5 (P-RC267 U8 e4): the quantization mirrors a non-empty dataset config too, so the document's own
        # value never decides it; an empty or missing dataset config keeps the document's value. e4 takes prod pin
        # 17's six shapes; its absent and None dataset configs coincide here (one argument, kb_config None).
        int8_doc = {"vision_quantization": "int8"}
        for kb, expected in (({"enable_vision_rag": True}, {}),
                             ({"enable_vision_rag": True, "vision_quantization": None}, {"vision_quantization": None}),
                             ({"enable_vision_rag": True, "vision_quantization": "none"}, {"vision_quantization": "none"}),
                             ({}, {"vision_quantization": "int8"}),
                             (None, {"vision_quantization": "int8"})):
            with self.subTest(quantization_kb=kb):
                effective = cp.effective_vision_config(int8_doc, kb, vision_rag.VISION_PARSER_CONFIG_KEYS,
                                                       vision_rag.VISION_DATASET_DEFAULTED_KEYS)
                self.assertEqual({k: v for k, v in effective.items() if k == "vision_quantization"}, expected)
        full = {"vision_search_stages": 3, "vision_use_toolkit": False, "vision_autocrop_threshold": 0.5}
        cells = [
            # (doc, kb, expected stages/toolkit entries, expected threshold entry)
            (full, {"enable_vision_rag": True}, {}, {"vision_autocrop_threshold": 0.5}),
            ({}, {"enable_vision_rag": True}, {}, {}),
            (full, {"enable_vision_rag": True, "vision_search_stages": None, "vision_use_toolkit": None},
             {"vision_search_stages": None, "vision_use_toolkit": None}, {"vision_autocrop_threshold": 0.5}),
            ({}, {"enable_vision_rag": True, "vision_search_stages": None, "vision_use_toolkit": None},
             {"vision_search_stages": None, "vision_use_toolkit": None}, {}),
            (full, {"enable_vision_rag": True, "vision_search_stages": 2, "vision_use_toolkit": True},
             {"vision_search_stages": 2, "vision_use_toolkit": True}, {"vision_autocrop_threshold": 0.5}),
            (full, {}, {"vision_search_stages": 3, "vision_use_toolkit": False}, {"vision_autocrop_threshold": 0.5}),
            (full, {"enable_vision_rag": True, "vision_autocrop_threshold": None}, {}, {"vision_autocrop_threshold": 0.5}),
        ]
        keys = ("vision_search_stages", "vision_use_toolkit", "vision_autocrop_threshold")
        for doc, kb, defaulted, other in cells:
            with self.subTest(doc=doc, kb=kb):
                effective = cp.effective_vision_config(doc, kb, vision_rag.VISION_PARSER_CONFIG_KEYS,
                                                       vision_rag.VISION_DATASET_DEFAULTED_KEYS)
                self.assertEqual({k: effective[k] for k in keys if k in effective}, {**defaulted, **other})
        # A document opt-out still mirrors the defaulted keys (the opt-out decides only enable_vision_rag).
        optout = cp.effective_vision_config(
            {"enable_vision_rag": False, "vision_search_stages": 3, "vision_use_toolkit": True},
            {"enable_vision_rag": True, "vision_use_toolkit": None},
            vision_rag.VISION_PARSER_CONFIG_KEYS, vision_rag.VISION_DATASET_DEFAULTED_KEYS)
        self.assertEqual({k: optout[k] for k in ("enable_vision_rag", *keys) if k in optout},
                         {"enable_vision_rag": False, "vision_use_toolkit": None})
        # A stored None reads as the toolkit off, an unset key as on: the two cells differ downstream.
        none = cp.effective_vision_config({}, {"enable_vision_rag": True, "vision_use_toolkit": None},
                                          vision_rag.VISION_PARSER_CONFIG_KEYS, vision_rag.VISION_DATASET_DEFAULTED_KEYS)
        unset = cp.effective_vision_config({}, {"enable_vision_rag": True},
                                           vision_rag.VISION_PARSER_CONFIG_KEYS, vision_rag.VISION_DATASET_DEFAULTED_KEYS)
        self.assertNotEqual(vision_rag.vision_use_toolkit(none), vision_rag.vision_use_toolkit(unset))

    def test_effective_config_takes_the_datasets_ingest_keys(self):
        # RC-247 P-K3 (invariant 262): the six vision ingestion keys follow the dataset over the document's snapshot,
        # and a dataset autocrop threshold of 0 stays 0 (the overlay skips only None).
        import importlib
        executor = importlib.import_module("rag.svr.task_executor")
        vision_rag = self.fork["vision_rag"]
        doc = {"vision_use_toolkit": True, "vision_pool_strategy": "auto", "vision_pool_max_rows": 32,
               "vision_autocrop": True, "vision_autocrop_threshold": 0.95, "vision_search_stages": 2}
        kb = {"enable_vision_rag": True, "vision_use_toolkit": False, "vision_pool_strategy": "gaussian",
              "vision_pool_max_rows": 16, "vision_autocrop": False, "vision_autocrop_threshold": 0,
              "vision_search_stages": 3}
        effective = cp.effective_vision_config(doc, kb, vision_rag.VISION_PARSER_CONFIG_KEYS,
                                               vision_rag.VISION_DATASET_DEFAULTED_KEYS)
        self.assertEqual(effective, kb)
        self.assertEqual(effective, executor._effective_vision_parser_config(
            {"parser_config": copy.deepcopy(doc), "kb_parser_config": copy.deepcopy(kb), "type": "pdf"}))
        self.assertEqual(vision_rag.vision_autocrop_threshold(effective), 0.0)
        self.assertEqual(vision_rag.vision_search_stages(effective), 3)

    def test_plan_flag_equals_index_mode_decision(self):
        import importlib
        executor = importlib.import_module("rag.svr.task_executor")
        vision_rag = self.fork["vision_rag"]
        for doc, kb in [({}, {}), ({}, VISION_KB), ({"enable_vision_rag": False}, VISION_KB), ({"enable_vision_rag": True}, {}),
                        ({"enable_vision_rag": True, "vision_retrieval_id": "m@i@p"}, {"enable_vision_rag": None})]:
            with self.subTest(doc=doc, kb=kb):
                pc = {"layout_recognize": "DeepDOC"} | doc
                outcome = self.plan(request(pdf_bytes(3), parser_config=pc, kb_parser_config=kb))
                task = {"parser_config": pc, "kb_parser_config": kb, "type": "pdf"}
                required = bool(vision_rag.is_vision_enabled(executor._effective_vision_parser_config(task))) and \
                    bool(executor._supports_vision_sidecar_indexing(task))
                enabled = required
                refused_vision = any(r.startswith("vision:") for r in outcome["refused"])
                self.assertEqual(outcome["vision"], enabled and not refused_vision)
                self.assertEqual(enabled, outcome["vision"] or refused_vision)

    def test_vision_gate_equals_the_executors(self):
        # P10: over type x flag x enabled, the plan's vision bit is is_vision_enabled(effective) and the vendored
        # executor's own _supports_vision_sidecar_indexing (valid ref, so no vision refusal hides the bit).
        import importlib
        executor = importlib.import_module("rag.svr.task_executor")
        vision_rag = self.fork["vision_rag"]
        sources = {"pdf": (pdf_bytes(3), "unit.pdf"), "visual": (b"\x89PNGfake", "unit.png"), "doc": (epub_bytes(), "unit.epub")}
        for doc_type, (binary, name) in sources.items():
            for flag in (True, False):
                for enabled in (True, False):
                    with self.subTest(type=doc_type, flag=flag, enabled=enabled):
                        kb = dict(VISION_KB, enable_vision_rag=enabled, vision_adaptive_scope=flag)
                        pc = {"layout_recognize": "DeepDOC"}
                        outcome = self.plan(request(binary, name=name, doc_type=doc_type, parser_config=pc, kb_parser_config=kb))
                        task = {"parser_config": pc, "kb_parser_config": kb, "type": doc_type}
                        required = bool(vision_rag.is_vision_enabled(executor._effective_vision_parser_config(task))) and \
                            bool(executor._supports_vision_sidecar_indexing(task))
                        self.assertEqual(outcome["vision"], required)
                        self.assertFalse(any(r.startswith("vision:") for r in outcome["refused"]))
                        self.assertEqual(required, enabled and (doc_type != "doc" or flag))

    def test_non_pdf_and_resume(self):
        doc = self.plan(request(b"PK\x03\x04docx", name="unit.docx", doc_type="doc"))
        self.assertEqual(self.pages(doc), [(0, 100000000)])
        self.assertEqual(doc["refused"], ["parser:naive/DeepDOC"])
        resume = self.plan(request(pdf_bytes(30), parser_id="resume"))
        self.assertEqual(self.pages(resume), [(0, 30)])
        self.assertEqual(resume["queue_suffix"], "resume")
        self.assertEqual(resume["refused"], ["parser:resume/DeepDOC"])
        empty_resume = self.plan(request(pdf_bytes(0), parser_id="resume"))
        self.assertEqual((empty_resume["ranges"], empty_resume["queue_suffix"]), ([], "resume"))

    def test_reuse_branch_side_effects_stay_denied(self):
        req = request(pdf_bytes(3))
        parsed, binary = cp.read_plan_request(encode(req))
        recorder = cp.PlanRecorder(parsed, binary, self.fork)
        recorder.install()
        ts = self.fork["task_service"]
        prior = [{"id": "old", "from_page": 0, "to_page": 3, "digest": "x", "progress": 1.0, "chunk_ids": "a b"}]
        with patch.object(ts.TaskService, "get_tasks", lambda doc_id: copy.deepcopy(prior), create=True), \
                self.assertRaises(c.SideEffectDenied):
            ts.queue_tasks(copy.deepcopy(parsed["doc"]), cp.SOURCE_BUCKET, "unit.pdf", 0)
        self.assertEqual(recorder.inserts, [])
        with self.assertRaisesRegex(c.SideEffectDenied, "chunk_delete_denied"):
            ts.settings.docStoreConn.delete({"id": ["a"]}, "ragflow_tenant", "kb")
        foreign = copy.deepcopy(parsed["doc"])
        foreign["id"] = "foreign"
        with self.assertRaises(c.SideEffectDenied):
            ts.queue_tasks(foreign, cp.SOURCE_BUCKET, "unit.pdf", 0)

    def test_cli_isolated_round_trip(self):
        req = request(pdf_bytes(30), parser_config={"layout_recognize": "DeepDOC", "toc_extraction": True})
        done = subprocess.run([sys.executable, "-B", str(Path(cp.__file__).resolve().parent / "canonical.py")],
                              input=encode(req), capture_output=True, timeout=200, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        self.assertEqual(done.stderr, b"")
        result = json.loads(done.stdout)
        self.assertEqual([(r["from_page"], r["to_page"]) for r in result["ranges"]], [(0, 30)])
        self.assertEqual((result["refused"], result["queue_suffix"], result["toc"]), ([], "common", True))
        foreign = copy.deepcopy(req)
        foreign["chunking_config"]["tenant_id"] = "foreign"
        done = subprocess.run([sys.executable, "-B", str(Path(cp.__file__).resolve().parent / "canonical.py")],
                              input=encode(foreign), capture_output=True, timeout=200, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual((done.returncode, done.stdout, done.stderr), (1, b"", b"canonical: chunking_scope\n"))

    def test_enrichment_verdict_equals_the_forks_functions(self):
        """P1/P2 (design r2 Q5): the plan's enrichment verdict is what the fork's own functions return on the RAW
        document and dataset configs, for every golden case, and plan() emits exactly the golden."""
        vision_rag = self.fork["vision_rag"]
        golden = enrichment_golden()
        for case in golden["cases"]:
            with self.subTest(case["name"]):
                pc, kb = case["doc_parser_config"], case["kb_parser_config"]
                direct = {"enabled": vision_rag.is_artifact_enrichment_enabled_for_doc(pc, kb),
                          "expected_version": vision_rag.expected_artifact_enrichment_version(pc, kb),
                          "vlm_model": vision_rag.artifact_enrichment_vlm_model_for_doc(pc, kb),
                          "vision_for_doc": vision_rag.is_vision_enabled_for_doc(pc, kb)}
                self.assertEqual(direct, case["enrichment"])
                outcome = self.plan(golden_request(case))
                self.assertEqual(outcome["enrichment"], case["enrichment"])
                self.assertIs(outcome["vision"], case["vision"])
                self.assertEqual(outcome["refused"], case["refused"])
                self.assertIs(outcome["figure_description"], case["figure_description"])
                # The serializer passes every verdict the fork produces.
                self.assertEqual(json.loads(cp.serialize_plan_result(golden_request(case), outcome))["enrichment"],
                                 case["enrichment"])
        # The TCM shape is the first case: lane on, the dataset's model hashed to ten hex characters.
        tcm = golden["cases"][0]
        self.assertEqual(tcm["kb_parser_config"]["artifact_enrichment_vlm_model"], TCM_VLM_MODEL)
        self.assertEqual(tcm["enrichment"], {"enabled": True, "expected_version": "7.vlm1.928686bbc4",
                                             "vlm_model": TCM_VLM_MODEL, "vision_for_doc": True})
        # P2: the document's opt-out wins over the dataset toggle, with no VLM suffix while disabled.
        optout = self.plan(request(pdf_bytes(3), parser_config={"layout_recognize": "DeepDOC", "artifact_enrichment_enabled": False},
                                   kb_parser_config=tcm["kb_parser_config"]))
        self.assertEqual(optout["enrichment"], {"enabled": False, "expected_version": "7", "vlm_model": TCM_VLM_MODEL,
                                                "vision_for_doc": True})
        self.assertEqual(optout["refused"], [])

    def test_heading_prefix_is_refused_by_name(self):
        """P3 (design r2 Q10, review r1 F2): the flag on refuses artifact_heading_prefix, only while enrichment is
        enabled for the document (the fork's re-embed runs
        inside the enrichment task alone); the document opt-outs win; the fork's version carries .hp1 whenever the
        flag is on."""
        pc = {"layout_recognize": "DeepDOC"}
        both = self.plan(request(pdf_bytes(3), kb_parser_config={"artifact_enrichment_enabled": True,
                                                                  "artifact_heading_prefix_enabled": True}))
        self.assertEqual(both["refused"], ["artifact_heading_prefix"])
        self.assertEqual(both["enrichment"]["expected_version"], "7.hp1")
        document = self.plan(request(pdf_bytes(3), parser_config=pc | {"artifact_enrichment_enabled": True,
                                                                        "artifact_heading_prefix_enabled": True}))
        self.assertEqual(document["refused"], ["artifact_heading_prefix"])
        # Enrichment off (dataset unset, dataset off, document opt-out): the flag alone refuses nothing.
        for name, overrides in {
                "dataset unset": dict(kb_parser_config={"artifact_heading_prefix_enabled": True}),
                "dataset off": dict(kb_parser_config={"artifact_enrichment_enabled": False, "artifact_heading_prefix_enabled": True}),
                "document opt-out": dict(parser_config=pc | {"artifact_enrichment_enabled": False},
                                         kb_parser_config={"artifact_enrichment_enabled": True, "artifact_heading_prefix_enabled": True}),
                "document flag alone": dict(parser_config=pc | {"artifact_heading_prefix_enabled": True})}.items():
            with self.subTest(name):
                outcome = self.plan(request(pdf_bytes(3), **overrides))
                self.assertEqual((outcome["refused"], outcome["enrichment"]["enabled"], outcome["enrichment"]["expected_version"]),
                                 ([], False, "7.hp1"))
        optout = self.plan(request(pdf_bytes(3), parser_config=pc | {"artifact_heading_prefix_enabled": False},
                                   kb_parser_config={"artifact_enrichment_enabled": True, "artifact_heading_prefix_enabled": True}))
        self.assertEqual((optout["refused"], optout["enrichment"]["expected_version"]), ([], "7"))
        self.assertEqual(self.plan(request(pdf_bytes(3), kb_parser_config={"artifact_heading_prefix_enabled": False}))["refused"], [])

    def test_vlm_model_shape_is_refused_by_name_only_while_the_lane_would_run(self):
        """Review r1 F1: a dataset model that is not a tenant_model id (the fork stores any string) is the named
        refusal when enrichment is on for the document; with enrichment off the document
        plans and the verdict carries the fork's string."""
        ref = "vlm-model@inst@Provider"
        on = self.plan(request(pdf_bytes(3), kb_parser_config={"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": ref}))
        self.assertEqual(on["refused"], [cp.REFUSAL_VLM_MODEL])
        self.assertEqual((on["enrichment"]["enabled"], on["enrichment"]["vlm_model"]), (True, ref))
        self.assertRegex(on["enrichment"]["expected_version"], r"^7\.vlm1\.[0-9a-f]{10}$")
        for name, overrides in {
                "document opt-out": dict(parser_config={"layout_recognize": "DeepDOC", "artifact_enrichment_enabled": False},
                                         kb_parser_config={"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": ref}),
                "dataset off": dict(kb_parser_config={"artifact_enrichment_enabled": False, "artifact_enrichment_vlm_model": ref}),
                "dataset unset": dict(kb_parser_config={"artifact_enrichment_vlm_model": ref})}.items():
            with self.subTest(name):
                off = self.plan(request(pdf_bytes(3), **overrides))
                self.assertEqual((off["refused"], off["enrichment"]["enabled"], off["enrichment"]["expected_version"],
                                  off["enrichment"]["vlm_model"]), ([], False, "7", ref))
        # The hex id and an empty pick never refuse; the hex id is hashed into the version.
        hexed = self.plan(request(pdf_bytes(3), kb_parser_config={"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": TCM_VLM_MODEL}))
        self.assertEqual((hexed["refused"], hexed["enrichment"]["expected_version"]), ([], "7.vlm1.928686bbc4"))
        empty = self.plan(request(pdf_bytes(3), kb_parser_config={"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": ""}))
        self.assertEqual((empty["refused"], empty["enrichment"]["vlm_model"]), ([], ""))


if __name__ == "__main__":
    unittest.main()
