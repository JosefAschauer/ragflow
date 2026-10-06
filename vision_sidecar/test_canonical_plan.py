"""Plan-mode units. Boundary tests run anywhere; fork tests need the lab runtime
(the pinned vision image with /lab-python and /lab-assets), where the vendored
queue_tasks imports. No network in either."""
import base64
import copy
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

LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()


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
            kb_parser_config=None) -> dict[str, Any]:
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
                chunking_config=chunking, composite_models={})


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
        out = json.loads(cp.serialize_plan_result(req, {"ranges": [], "refused": ["vision"], "queue_suffix": "common"}))
        self.assertEqual(out, dict(schema=cp.SCHEMA, request_id="plan-1", scope=req["scope"], profile=cp.PROFILE,
                                   ranges=[], refused=["vision"], queue_suffix="common"))
        for outcome in ({"ranges": [], "refused": [], "queue_suffix": "vision"},
                        {"ranges": [], "refused": ["toc", "toc"], "queue_suffix": "common"}):
            with self.assertRaisesRegex(c.BoundaryError, "plan_result"):
                cp.serialize_plan_result(req, outcome)

    def test_side_effect_adapters_deny(self):
        storage = cp.SourceStorage("unit.pdf", b"x")
        self.assertEqual(storage.get(cp.SOURCE_BUCKET, "unit.pdf"), b"x")
        for call in (lambda: storage.get("kb", "unit.pdf"), lambda: storage.put("kb", "k", b"x"),
                     lambda: cp.DeniedDocStore().delete({"id": ["a"]}, "ragflow_tenant", "kb"),
                     lambda: cp.DeniedDocStore().insert([], "ragflow_tenant", "kb")):
            with self.assertRaises(c.SideEffectDenied):
                call()


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class ForkPlanTests(unittest.TestCase):
    fork: dict

    @classmethod
    def setUpClass(cls):
        import canonical_bootstrap as bootstrap
        cwd = os.getcwd()
        bootstrap.write_inert_config()
        cls.fork = bootstrap.load_plan_modules()
        os.chdir(cwd)

    def plan(self, req):
        parsed, binary = cp.read_plan_request(encode(req))
        return cp.plan(parsed, binary)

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

    def test_toc_forces_one_range_and_is_refused(self):
        outcome = self.plan(request(pdf_bytes(30), parser_config={"layout_recognize": "DeepDOC", "toc_extraction": True}))
        self.assertEqual(self.pages(outcome), [(0, 30)])
        self.assertEqual(outcome["refused"], ["toc"])

    def test_zero_pages_is_a_valid_empty_plan(self):
        for binary in (pdf_bytes(0), b"%PDF-not-a-real-pdf"):
            with self.subTest(size=len(binary)):
                outcome = self.plan(request(binary))
                self.assertEqual(outcome["ranges"], [])
                self.assertEqual(outcome["queue_suffix"], "common")

    def test_digest_equals_direct_fork_call(self):
        req = request(pdf_bytes(30), parser_config={"layout_recognize": "DeepDOC", "raptor": {"use_raptor": True}})
        planned = self.plan(req)
        ts = self.fork["task_service"]
        inserted = MagicMock()
        documents = MagicMock()
        documents.get_chunking_config.side_effect = lambda doc_id: copy.deepcopy(req["chunking_config"])
        tasks = MagicMock()
        tasks.get_tasks.return_value = None
        storage = MagicMock()
        storage.get.return_value = base64.b64decode(req["source"]["bytes_b64"])
        with patch.object(ts, "bulk_insert_into_db", inserted), patch.object(ts, "DocumentService", documents), \
                patch.object(ts, "TaskService", tasks), patch.object(ts, "REDIS_CONN", MagicMock()), \
                patch.object(ts.settings, "STORAGE_IMPL", storage):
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

    def test_refusal_predicates(self):
        pc = {"layout_recognize": "DeepDOC"}
        cases = {
            "vision": dict(kb_parser_config={"enable_vision_rag": True}),
            "raptor": dict(parser_config=pc | {"raptor": {"do_raptor": True}}),
            "structure_compile": dict(parser_config=pc | {"compilation_template_group_id": "group-1"}),
            "artifact_enrichment": dict(kb_parser_config={"artifact_enrichment_enabled": True}),
            "visual_graph": dict(kb_parser_config={"visual_graph_enabled": True}),
            "llm_extras": dict(parser_config=pc | {"auto_keywords": 3}),
            "parent_chunks": dict(parser_config=pc | {"children_delimiter": "\\n"}),
            "parser:naive/MinerU": dict(parser_config={"layout_recognize": "MinerU"}),
            "parser:picture/DeepDOC": dict(parser_id="picture"),
        }
        for stage, overrides in cases.items():
            with self.subTest(stage=stage):
                self.assertEqual(self.plan(request(pdf_bytes(3), **overrides))["refused"], [stage])
        # A tenant VISION default makes a DeepDOC parse describe figures; Docling never does.
        described = request(pdf_bytes(3))
        described["chunking_config"]["img2txt_id"] = "vlm@Factory"
        self.assertEqual(self.plan(described)["refused"], ["figure_description"])
        docling = request(pdf_bytes(3), parser_config={"layout_recognize": "Docling"})
        docling["chunking_config"]["img2txt_id"] = "vlm@Factory"
        self.assertEqual(self.plan(docling)["refused"], [])
        # Fork precedence: a document opt-out wins over the dataset toggle.
        optout = request(pdf_bytes(3), parser_config=pc | {"enable_vision_rag": False},
                         kb_parser_config={"enable_vision_rag": True})
        self.assertEqual(self.plan(optout)["refused"], [])
        # use_raptor is not the fork's inline RAPTOR gate.
        self.assertEqual(self.plan(request(pdf_bytes(3), parser_config=pc | {"raptor": {"use_raptor": True}}))["refused"], [])
        # Dataset Element grouping clears the child delimiter for PDFs.
        grouped = request(pdf_bytes(3), parser_config=pc | {"children_delimiter": "\\n"},
                          kb_parser_config={"chunk_token_num": 0, "children_delimiter": ""})
        self.assertEqual(self.plan(grouped)["refused"], [])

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
        self.assertEqual((result["refused"], result["queue_suffix"]), (["toc"], "common"))
        foreign = copy.deepcopy(req)
        foreign["chunking_config"]["tenant_id"] = "foreign"
        done = subprocess.run([sys.executable, "-B", str(Path(cp.__file__).resolve().parent / "canonical.py")],
                              input=encode(foreign), capture_output=True, timeout=200, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual((done.returncode, done.stdout, done.stderr), (1, b"", b"canonical: chunking_scope\n"))


if __name__ == "__main__":
    unittest.main()
