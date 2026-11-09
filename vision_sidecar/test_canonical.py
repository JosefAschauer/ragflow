"""Offline boundary units. Fake build_chunks is used ONLY in these tests."""
import asyncio
import base64
import copy
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from typing import Any
import unittest
from unittest.mock import patch
import zipfile
import zlib

import canonical as c
import canonical_bootstrap as bootstrap

# The approved runtime: the pinned vision image with /lab-python and /lab-assets.
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()


def fixture() -> dict[str, Any]:
    binary = b"%PDF-unit-boundary-only"
    return dict(schema=c.SCHEMA, request_id="unit-1", profile=c.PROFILE,
                scope=dict(tenant_id="tenant", kb_id="kb", doc_id="doc", generation="1"),
                source=dict(name="unit.pdf", sha256=c.sha256(binary), bytes_b64=base64.b64encode(binary).decode()),
                task=dict(id="task", tenant_id="tenant", kb_id="kb", doc_id="doc", name="unit.pdf",
                          size=len(binary), parser_id="naive", parser_config={"layout_recognize": "DeepDOC"},
                          kb_parser_config={}, from_page=0, to_page=100, language="English", location="unit", pagerank=0))


def png_bytes(width=64, height=48, rgb=(200, 30, 30)):
    """A small RGB PNG, stdlib only."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def epub_bytes(images=1, captionless=()):
    """An EPUB the fork's parser reads (container.xml -> OPF manifest and spine -> one XHTML item): text
    paragraphs, the first `images` of them each followed by an in-archive image (alt "figure i", none for the
    indexes in `captionless`)."""
    paragraphs = "".join(
        f"<p>Paragraph {i} explains the meridian chart in plain words, part {i}.</p>"
        + ((f'<img src="images/fig{i}.png"/>' if i in captionless else f'<img src="images/fig{i}.png" alt="figure {i}"/>')
           if i < images else "")
        for i in range(max(images, 2)))
    xhtml = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
             f"<head><title>Unit</title></head><body><h1>Chapter one</h1>{paragraphs}</body></html>")
    manifest = "".join(f'<item id="fig{i}" href="images/fig{i}.png" media-type="image/png"/>' for i in range(images))
    opf = ('<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
           'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">unit'
           '</dc:identifier><dc:title>Unit</dc:title></metadata><manifest>'
           f'<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>{manifest}</manifest>'
           '<spine><itemref idref="ch1"/></spine></package>')
    container = ('<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                 '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                 '</rootfiles></container>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", opf)
        archive.writestr("OEBPS/ch1.xhtml", xhtml)
        for i in range(images):
            archive.writestr(f"OEBPS/images/fig{i}.png", png_bytes(rgb=(40 * i % 256, 90, 160)))
    return out.getvalue()


def epub_fixture(binary=None, name="unit.epub") -> dict[str, Any]:
    """The parse request of an EPUB: upload type doc and the fork's one non-PDF task (0, 100000000)."""
    binary = epub_bytes() if binary is None else binary
    request = fixture()
    request["source"] = dict(name=name, sha256=c.sha256(binary), bytes_b64=base64.b64encode(binary).decode())
    request["task"].update(name=name, size=len(binary), type="doc", from_page=0, to_page=100000000)
    return request


def read(request):
    return c.read_request(io.BytesIO(json.dumps(request).encode()))


class BoundaryTests(unittest.TestCase):
    def test_source_name_admits_folder_segments(self):
        # P19: `/` separates folder segments; `\\`, NUL, control characters, `.`/`..` segments and names over
        # 255 UTF-8 bytes stay refused. Go's visioncanonical.sourceName reads the same cases.
        cases = json.loads((Path(__file__).resolve().parent / "testdata" / "source_name_cases.json").read_text("utf-8"))
        for name in cases["admit"]:
            with self.subTest(name=name[:20]):
                c.check_source_name(name)
        for name in cases["refuse"]:
            with self.subTest(name=name[:20]), self.assertRaisesRegex(c.BoundaryError, "^source_name$"):
                c.check_source_name(name)

    def test_valid_request_keeps_complete_settings(self):
        request = fixture()
        request["task"]["parser_config"].update(enable_vision_rag=True, vision_search_stages=2,
                                               custom_nested={"number": 9007199254740993})
        actual, binary = read(request)
        self.assertEqual(actual, request)
        self.assertTrue(binary.startswith(b"%PDF"))

    def test_invalid_requests(self):
        mutations = [lambda r: r.update(extra=True), lambda r: r.update(schema="future"),
                     lambda r: r.update(profile="wrong"), lambda r: r.update(request_id=""),
                     lambda r: r["scope"].update(extra="bad"),
                     lambda r: r["task"].update(doc_id="foreign"),
                     lambda r: r["task"].update(generation="wrong"),
                     lambda r: r["task"].update(size=True),
                     lambda r: r["task"].update(to_page=0),
                     lambda r: r["task"].update(parser_id="picture"),
                     lambda r: r["task"]["parser_config"].update(layout_recognize="MinerU"),
                     lambda r: r["task"]["parser_config"].update(layout_recognize="model@mineru"),
                     lambda r: r["task"]["parser_config"].update(auto_keywords=1),
                     lambda r: r["task"]["kb_parser_config"].update(tag_kb_ids=["other"]),
                     lambda r: r["source"].update(name="../unit.pdf"),
                     lambda r: r["source"].update(sha256="0" * 64),
                     lambda r: r["source"].update(bytes_b64="!!!")]
        for mutate in mutations:
            request = fixture()
            mutate(request)
            with self.subTest(request=request), self.assertRaises(c.BoundaryError):
                read(request)

    def test_llm_extras_follow_the_forks_gates(self):
        schema = {"metadata": {"type": "object", "properties": {}}}
        admitted = [lambda r: r["task"]["parser_config"].update(schema),
                    lambda r: r["task"]["parser_config"].update(schema, enable_metadata=True) or
                    r["task"]["kb_parser_config"].update(enable_metadata=False),
                    lambda r: r["task"]["kb_parser_config"].update(auto_keywords=3, auto_questions=2,
                                                                   enable_metadata=True, **schema),
                    lambda r: r["task"]["parser_config"].update(tag_kb_ids=["other"])]
        for mutate in admitted:
            request = fixture()
            mutate(request)
            with self.subTest(request=request):
                read(request)
        refused = [lambda r: r["task"]["parser_config"].update(schema, enable_metadata=True),
                   lambda r: r["task"]["parser_config"].update(auto_questions=2)]
        for mutate in refused:
            request = fixture()
            mutate(request)
            with self.subTest(request=request), self.assertRaisesRegex(c.BoundaryError, "unsupported_model_capability"):
                read(request)

    def test_local_layout_parsers_admitted(self):
        for layout in ("DeepDOC", "Docling"):
            request = fixture()
            request["task"]["parser_config"]["layout_recognize"] = layout
            self.assertEqual(read(request)[0]["task"]["parser_config"]["layout_recognize"], layout)

    def test_pdf_pages_and_layout_stay_bounded(self):
        # R5/R6: a PDF keeps the 100,000-page cap and the local layout parsers.
        request = fixture()
        request["task"]["to_page"] = c.MAX_PDF_TASK_PAGE
        read(request)
        for changes, code in (({"to_page": 100001}, "task_pages"), ({"from_page": 0, "to_page": 100000000}, "task_pages"),
                              ({"type": "doc", "to_page": 100000000}, "task_pages")):
            request = fixture()
            request["task"].update(changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                read(request)
        request = fixture()
        request["task"]["parser_config"]["layout_recognize"] = "MinerU"
        with self.assertRaisesRegex(c.BoundaryError, "^unsupported_parser_model$"):
            read(request)

    def test_epub_is_admitted_on_the_forks_one_task(self):
        # R1 (reader half), R3: an EPUB with the fork's sentinel task, any layout, either naive id, any name case.
        for layout in ("DeepDOC", "MinerU", "model@mineru"):
            request = epub_fixture()
            request["task"]["parser_config"]["layout_recognize"] = layout
            self.assertEqual(read(request)[0]["task"]["parser_config"]["layout_recognize"], layout)
        request = epub_fixture(name="UNIT.EPUB")
        request["task"]["parser_id"] = "general"
        read(request)
        # LLM extras stay refused for an EPUB.
        request = epub_fixture()
        request["task"]["parser_config"]["auto_keywords"] = 1
        with self.assertRaisesRegex(c.BoundaryError, "^unsupported_model_capability$"):
            read(request)

    def test_epub_refusals(self):
        # R2: another range is task_pages; a non-EPUB is unsupported_parser; the one EPUB predicate needs naive/general
        # and type doc (an .epub of another type reads as a PDF-path task and is refused there).
        def renamed(name):
            return lambda r: (r["source"].update(name=name), r["task"].update(name=name))
        cases = {
            "task_pages": [lambda r: r["task"].update(to_page=100), lambda r: r["task"].update(from_page=1),
                           lambda r: r["task"].update(to_page=100000001), lambda r: r["task"].update(to_page=100000000.0),
                           lambda r: r["task"].update(type="pdf"), lambda r: r["task"].pop("type"),
                           lambda r: r["task"].update(parser_id="picture")],
            "unsupported_parser": [lambda r: (r["task"].update(to_page=100), renamed("unit.docx")(r)),
                                   lambda r: (r["task"].update(type="pdf", to_page=100)),
                                   lambda r: (r["task"].update(parser_id="book", to_page=100))],
        }
        for code, mutations in cases.items():
            for number, mutate in enumerate(mutations):
                request = epub_fixture()
                mutate(request)
                with self.subTest(code=code, case=number), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                    read(request)
        # The docx keeps the fork's sentinel range and is refused by name, not by pages.
        request = epub_fixture()
        renamed("unit.docx")(request)
        with self.assertRaisesRegex(c.BoundaryError, "^task_pages$"):
            read(request)

    def test_duplicate_nonfinite_and_multiple_json(self):
        for blob in (b'{"schema":1,"schema":2}', b'{"task":{"a":1,"a":2}}',
                     b'{"n":NaN}', b'{"n":Infinity}', b'{"n":1e999}', b'{} {}', b'\xff'):
            with self.subTest(blob=blob), self.assertRaises(c.BoundaryError):
                c.read_request(io.BytesIO(blob))

    def test_input_and_depth_bounds(self):
        with patch.object(c, "MAX_INPUT", 3), self.assertRaises(c.BoundaryError):
            c.read_request(io.BytesIO(b"1234"))
        tree = []
        for _ in range(c.MAX_DEPTH + 2):
            tree = [tree]
        with self.assertRaises(c.BoundaryError):
            c.finite_tree(tree)

    def test_captured_actual_bytes_conflicts_and_scope(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        put = dict(bucket="kb", fnm="chunk", binary=b"actual-encoded-image", tenant_id="tenant")
        self.assertTrue(capture.put(**put))
        self.assertTrue(capture.put(**put))
        row = capture.result()[0]
        self.assertEqual(base64.b64decode(str(row["bytes_b64"])), put["binary"])
        self.assertEqual(row["sha256"], c.sha256(put["binary"]))
        self.assertEqual(row["size"], len(put["binary"]))
        for changes in (dict(binary=b"conflict"), dict(bucket="foreign"), dict(tenant_id="foreign")):
            with self.assertRaises(c.SideEffectDenied):
                capture.put(**(put | changes))
        with patch.object(c, "MAX_OBJECT_BYTES", 1), self.assertRaises(c.SideEffectDenied):
            capture.put(**(put | {"fnm": "new"}))
        with self.assertRaises(c.SideEffectDenied):
            capture.get("other", "source")

    def test_complete_chunks_are_preserved_with_fork_timestamps(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        capture.put(bucket="kb", fnm="chunk", binary=b"image", tenant_id="tenant")
        chunk = dict(id="chunk", doc_id="doc", kb_id="kb", img_id="kb-chunk",
                     content_with_weight="a\n\u0000b", position_int=[[1, 2, 3, 4, 5]],
                     create_time="2026-10-02 01:02:03", create_timestamp_flt=1790902923.5,
                     custom=9007199254740993, source_blocks_json='[{"exact":true}]')
        original = copy.deepcopy(chunk)
        result = json.loads(c.serialize_result(request, [chunk], capture, {"fork_commit": "unit", "manifest_sha256": "unit"}))
        self.assertEqual(result["chunks"], [original])
        self.assertEqual(chunk, original)
        self.assertNotIn("display_img_id", result["chunks"][0])

    def test_invalid_result_and_output_bounds(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        chunk = dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="text")
        for chunks in ([chunk, chunk], [chunk | {"doc_id": "foreign"}],
                       [chunk | {"display_img_id": "kb-missing"}], [chunk | {"n": float("nan")}],
                       [chunk | {"tenant_id": "foreign"}]):
            with self.assertRaises(c.BoundaryError):
                c.serialize_result(request, chunks, capture, {})
        # R7: a result over MAX_OUTPUT fails by name, also for an EPUB's range.
        with patch.object(c, "MAX_OUTPUT", 4), self.assertRaisesRegex(c.BoundaryError, "^output_limit$"):
            c.serialize_result(request, [chunk], capture, {})
        request, binary = read(epub_fixture())
        capture = c.ObjectCapture(request, binary)
        capture.put(bucket="kb", fnm="chunk", binary=b"x" * 64, tenant_id="tenant")
        encoded = len(c.serialize_result(request, [chunk], capture, {})) - 1  # the cap excludes the newline
        with patch.object(c, "MAX_OUTPUT", encoded - 1), self.assertRaisesRegex(c.BoundaryError, "^output_limit$"):
            c.serialize_result(request, [chunk], capture, {})
        with patch.object(c, "MAX_OUTPUT", encoded):
            c.serialize_result(request, [chunk], capture, {})

    def test_required_content_preserves_optional_absence(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        chunk = dict(id="chunk", doc_id="doc", kb_id="kb")
        for invalid in (chunk, chunk | {"content_with_weight": None},
                        chunk | {"content_with_weight": 3}, chunk | {"content_with_weight": []}):
            with self.subTest(chunk=invalid), self.assertRaisesRegex(c.BoundaryError, "chunk_content"):
                c.serialize_result(request, [invalid], capture, {})
        for content in ("", "text"):
            original = chunk | {"content_with_weight": content}
            result = json.loads(c.serialize_result(request, [original], capture, {}))
            self.assertEqual(result["chunks"], [original])
            self.assertEqual(set(result["chunks"][0]), set(original))

    def test_metadata_capture_records_one_scoped_delta(self):
        request, _ = read(fixture())
        metadata = c.MetadataCapture(request)
        outline = [{"title": "Intro", "depth": 0, "page": 1, "ord": 0}]
        # The fork's outline write: lock, read, update_metadata_to, update.
        with metadata.document_metadata_lock("doc") as handle:
            self.assertTrue(handle)
            self.assertEqual(metadata.get_document_metadata("doc"), {})
            self.assertTrue(metadata.update_document_metadata("doc", {"outline": outline}))
        outline.append({"title": "mutated"})
        self.assertEqual(metadata.delta, {"outline": [{"title": "Intro", "depth": 0, "page": 1, "ord": 0}]})
        for call in (lambda: metadata.update_document_metadata("doc", {"outline": []}),
                     lambda: metadata.get_document_metadata("foreign"),
                     lambda: metadata.document_metadata_lock("foreign").__enter__(),
                     lambda: metadata.merge_extracted_metadata("doc", {}, {}),
                     lambda: metadata.delete_document_metadata("doc", "kb")):
            with self.assertRaises(c.SideEffectDenied):
                call()
        with self.assertRaises(c.SideEffectDenied):
            c.MetadataCapture(request).update_document_metadata("doc", "outline")

    def test_progress_accepts_fork_task_context_binding(self):
        # TaskContext binds partial(progress, task_id, from_page, to_page).
        c.progress("task", 0, 100, 0.1, "Start to parse.")
        c.progress("task", 0, 100, prog=None, msg="ok")
        with self.assertRaises(c.SideEffectDenied):
            c.progress("task", 0, 100, -1, "failed")

    def test_result_carries_metadata_delta_and_rejects_delimiter_children(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        chunk = dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="text")
        delta = {"outline": [{"title": "Intro", "depth": 0, "page": 1, "ord": 0}]}
        result = json.loads(c.serialize_result(request, [chunk], capture, {}, delta))
        self.assertEqual(result["document_metadata"], delta)
        self.assertNotIn("document_metadata", json.loads(c.serialize_result(request, [chunk], capture, {})))
        with self.assertRaisesRegex(c.BoundaryError, "document_metadata"):
            c.serialize_result(request, [chunk], capture, {}, ["outline"])
        for key in ("mom", "mom_with_weight"):
            with self.subTest(key=key), self.assertRaisesRegex(c.BoundaryError, "delimiter_child"):
                c.serialize_result(request, [chunk | {key: "parent"}], capture, {})

    def test_fake_build_only_unit_contract(self):
        request, binary = read(fixture())
        async def fake_build(source):
            self.assertEqual(source, binary)
            return [dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="unit")]
        with patch.object(sys, "path", [str(Path(c.__file__).parent / "vendor"), *sys.path]), \
                patch.object(bootstrap, "load_chunk_service", return_value=(fake_build, {})):
            result = json.loads(asyncio.run(c.compute(request, binary)))
        self.assertEqual(result["chunks"][0]["content_with_weight"], "unit")

    def test_original_recording_context_restored_after_build_success_and_failure(self):
        script = """
import asyncio, json, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, str(Path(sys.argv[1]) / 'vendor'))
import canonical, canonical_bootstrap
from rag.svr.task_executor_refactor import recording_context as recording
assert Path(recording.__file__).resolve() == Path(sys.argv[1]) / 'vendor/rag/svr/task_executor_refactor/recording_context.py'
request, binary = canonical.read_request(sys.stdin.buffer)
def assert_unset():
    try:
        recording.get_recording_context()
    except RuntimeError as error:
        assert str(error) == 'no context'
    else:
        raise AssertionError('recording context leaked')
async def check(fail, prior):
    async def fake_build(source):
        context = recording.get_recording_context()
        assert isinstance(context, recording.NullRecordingContext)
        assert context is not prior
        context.record('chunks', ['unit'])
        assert context.get('chunks') is None
        await asyncio.sleep(0)
        assert recording.get_recording_context() is context
        if fail:
            raise RuntimeError('unit build failed')
        return [dict(id='chunk', doc_id='doc', kb_id='kb', content_with_weight='unit')]
    canonical_bootstrap.load_chunk_service = lambda *args: (fake_build, {})
    try:
        result = await canonical.compute(request, binary)
    except RuntimeError as error:
        assert fail and str(error) == 'unit build failed'
    else:
        assert not fail
        assert json.loads(result)['chunks'][0]['content_with_weight'] == 'unit'
    if prior is None:
        assert_unset()
    else:
        assert recording.get_recording_context() is prior
        assert prior.get('sentinel') == ['unchanged']
async def checks():
    assert_unset()
    for fail in (False, True):
        await check(fail, None)
        prior = recording.RecordingContext()
        prior.record('sentinel', ['unchanged'])
        with recording.recording_context_manager(prior):
            await check(fail, prior)
        assert_unset()
asyncio.run(checks())
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr.decode())
        self.assertEqual(process.stdout, b"")

    def test_process_creation_is_recorded_not_denied(self):
        # A real child runs under the real audit hook; the inventory records it,
        # while network and writes outside /tmp stay denied in the parent.
        script = """
import socket, subprocess, sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as bootstrap
sys.addaudithook(bootstrap.audit)
done = subprocess.run([sys.executable, '-c', 'print(7)'], capture_output=True, check=True)
assert done.stdout.strip() == b'7'
subprocess.run([sys.executable, '-c', 'pass'], check=True)
records = bootstrap.executed()
assert records == [dict(program=sys.executable, count=2)], records
for attempt in (lambda: socket.getaddrinfo('localhost', 80), lambda: open('/sidecar-write', 'w')):
    try:
        attempt()
    except canonical.SideEffectDenied:
        pass
    else:
        raise AssertionError('side effect allowed')
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 capture_output=True, timeout=20)
        self.assertEqual(process.returncode, 0, process.stderr.decode())

    def test_process_inventory_program_names_and_bounds(self):
        saved = dict(bootstrap.EXECUTED)
        try:
            bootstrap.EXECUTED.clear()
            bootstrap.audit("subprocess.Popen", (None, ["/usr/bin/tesseract", "in", "stdout"], None, None))
            bootstrap.audit("subprocess.Popen", (b"/usr/bin/tesseract", ["x"], None, None))
            bootstrap.audit("os.system", (b"ls",))
            bootstrap.audit("os.fork", ())
            self.assertEqual(bootstrap.executed(), [dict(program="/bin/sh", count=1), dict(program="/usr/bin/tesseract", count=2),
                                                    dict(program="os.fork", count=1)])
            for args in (("bad\x00name", []), ("x" * (bootstrap.MAX_PROGRAM_BYTES + 1), [])):
                with self.assertRaises(c.SideEffectDenied):
                    bootstrap.audit("subprocess.Popen", args)
            with patch.object(bootstrap, "MAX_RECORDED_PROGRAMS", 3), self.assertRaises(c.SideEffectDenied):
                bootstrap.audit("subprocess.Popen", ("/bin/new", ["/bin/new"], None, None))
        finally:
            bootstrap.EXECUTED.clear()
            bootstrap.EXECUTED.update(saved)

    def test_process_inventory_is_thread_safe(self):
        import threading
        saved = dict(bootstrap.EXECUTED)
        old = sys.getswitchinterval()
        try:
            bootstrap.EXECUTED.clear()
            sys.setswitchinterval(1e-6)
            def record():
                for _ in range(20000):
                    bootstrap.record_process("subprocess.Popen", ("/usr/bin/tesseract", [], None, None))
            threads = [threading.Thread(target=record) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(bootstrap.executed(), [dict(program="/usr/bin/tesseract", count=160000)])
        finally:
            sys.setswitchinterval(old)
            bootstrap.EXECUTED.clear()
            bootstrap.EXECUTED.update(saved)

    def test_result_records_executed_programs(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        chunk = dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="text")
        programs = [dict(program="/usr/bin/tesseract", count=3)]
        self.assertEqual(json.loads(c.serialize_result(request, [chunk], capture, {}, None, programs))["executed"], programs)
        self.assertNotIn("executed", json.loads(c.serialize_result(request, [chunk], capture, {}, None, [])))
        for bad in ([dict(program="", count=1)], [dict(program="x", count=0)], [dict(program="x", count=True)],
                    [dict(program="x", count=1, extra=1)], ["x"]):
            with self.subTest(bad=bad), self.assertRaisesRegex(c.BoundaryError, "executed"):
                c.serialize_result(request, [chunk], capture, {}, None, bad)

    def test_audit_denials_are_not_swallowed_by_exception_handlers(self):
        for event, args in (("socket.connect", ()), ("socket.bind", ()), ("socket.getaddrinfo", ()),
                            ("open", ("/home/jo/rf/ragflow_p1/file", "r", 0)),
                            ("open", ("/sidecar/vendor/file", "w", 1)),
                            ("open", ("/lab-assets/conf/service_conf.yaml", "r", 0))):
            with self.subTest(event=event), self.assertRaises(c.SideEffectDenied):
                bootstrap.audit(event, args)

    @unittest.skipIf(LAB_RUNTIME, "the lab runtime is the approved runtime")
    def test_cli_fails_without_approved_runtime_and_empty_stdout(self):
        process = subprocess.run([sys.executable, "-B", str(Path(c.__file__))],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(process.stdout, b"")
        self.assertEqual(process.stderr, b"canonical: isolated_python_required\n")

    def test_pinned_runtime_stdlib_read_only(self):
        root = bootstrap.RUNTIME_STDLIB
        for path in (root / "copy.py", root / "__pycache__/copy.cpython-313.pyc",
                     root / "lib-dynload/_socket.cpython-313-x86_64-linux-gnu.so",
                     bootstrap.RUNTIME_ARCHIVE):
            with self.subTest(path=path):
                bootstrap.audit("open", (str(path), "r", os.O_RDONLY))
                bootstrap.audit("open", (os.fsencode(path), "rb", os.O_RDONLY))
                for mode, flags in (("w", os.O_WRONLY), ("r+", os.O_RDWR),
                                    (None, os.O_CREAT | os.O_WRONLY)):
                    with self.assertRaisesRegex(c.SideEffectDenied, "file_write_denied"):
                        bootstrap.audit("open", (str(path), mode, flags))
        for path in (root.parent / "libpython3.13.so", root / "../private",
                     root.parent / "python312.zip", root.parent / "python313.zip.private",
                     root.with_name("python3.130") / "copy.py",
                     str(root).replace("3.13.11-linux", "3.13.12-linux") + "/copy.py",
                     "/root/.ssh/id_rsa", "/root/.local/share/uv/python/private"):
            with self.subTest(path=path), self.assertRaisesRegex(c.SideEffectDenied, "file_read_denied"):
                bootstrap.audit("open", (str(path), "r", os.O_RDONLY))

    def test_image_mime_registry_read_only(self):
        path = "/etc/mime.types"
        bootstrap.audit("open", (path, "r", os.O_RDONLY))
        bootstrap.audit("open", (os.fsencode(path), "rb", os.O_RDONLY))
        for mode, flags in (("w", os.O_WRONLY), ("r+", os.O_RDWR),
                            (None, os.O_CREAT | os.O_WRONLY)):
            with self.subTest(mode=mode), self.assertRaisesRegex(c.SideEffectDenied, "file_write_denied"):
                bootstrap.audit("open", (path, mode, flags))
        for neighbor in ("/etc", "/etc/mime.types.private", "/etc/mime.types.d/registry",
                         "/etc/passwd"):
            with self.subTest(path=neighbor), self.assertRaisesRegex(c.SideEffectDenied, "file_read_denied"):
                bootstrap.audit("open", (neighbor, "r", os.O_RDONLY))

    def test_failure_diagnostic_has_only_class_and_module(self):
        try:
            raise ValueError("secret config /root/private document content")
        except ValueError as error:
            self.assertEqual(c.failure_code(error), "runtime_failure:ValueError:test_canonical")
        self.assertEqual(c.failure_code(c.SideEffectDenied("unsafe /path")), "boundary_failure")
        invalid = type("secret class", (Exception,), {})()
        self.assertEqual(c.failure_code(invalid), "runtime_failure:unknown:unknown")
        for module in ("private path/secret", "x" * 129):
            namespace = {"__name__": module}
            try:
                exec("raise RuntimeError('secret content')", namespace)
            except RuntimeError as error:
                self.assertEqual(c.failure_code(error), "runtime_failure:RuntimeError:unknown")

    def test_allowed_root_symlink_cannot_escape(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            link = Path(tmp) / "stdlib.py"
            link.symlink_to("/root/.ssh/id_rsa")
            with self.assertRaisesRegex(c.SideEffectDenied, "file_read_denied"):
                bootstrap.audit("open", (str(link), "r", os.O_RDONLY))

    def test_actual_config_loader_uses_local_override_and_lock(self):
        # Import the real small configuration module in a fresh process; no
        # fixture modules, parser imports or production configuration are used.
        script = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
os.environ['RAGFLOW_CONFIG'] = sys.argv[2]
os.environ['RAG_PROJECT_BASE'] = sys.argv[3]
from common import config_utils as config
assert config.CONFIGS == {'mysql': {'name': 'canonical_isolated'}, 'redis': {}}
assert config.conf_realpath('service_conf.yaml') == sys.argv[2]
assert config.conf_realpath('local.service_conf.yaml') == str(Path(sys.argv[2]).with_name('local.service_conf.yaml'))
opened = []
def observe(event, args):
    if event == 'open' and isinstance(args[0], str):
        opened.append(args[0])
sys.addaudithook(observe)
config.update_config('housekeeping_unit', True)
assert config.read_config()['housekeeping_unit'] is True
assert str(Path(sys.argv[2]).with_name('.lock')) in opened
"""
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            config = Path(tmp) / "service_conf.yaml"
            config.write_text("mysql:\n  name: canonical_isolated\nredis: {}\n")
            process = subprocess.run([sys.executable, "-B", "-c", script,
                                      str(Path(c.__file__).parent / "vendor"), str(config),
                                      str(Path(tmp) / "absent_assets")],
                                     capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr.decode())
        self.assertEqual(process.stdout, b"")

    def test_cli_runtime_failure_diagnostic_unit_only(self):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap
canonical_bootstrap.isolate = lambda: None
def unavailable(*args):
    raise ImportError('secret-content-must-not-leak /private/path')
canonical_bootstrap.load_chunk_service = unavailable
raise SystemExit(canonical.main())
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 1)
        self.assertEqual(process.stdout, b"")
        self.assertEqual(process.stderr, b"canonical: runtime_failure:ImportError:__main__\n")

    def test_cli_sanitizes_import_failure_unit_only(self):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap
canonical_bootstrap.isolate = lambda: None
def unavailable(*args):
    raise ModuleNotFoundError('secret-content-must-not-leak', name='optional_module')
canonical_bootstrap.load_chunk_service = unavailable
raise SystemExit(canonical.main())
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 1)
        self.assertEqual(process.stdout, b"")
        self.assertEqual(process.stderr, b"canonical: missing_dependency:optional_module\n")

    def test_cli_fake_build_unit_only_suppresses_native_logs(self):
        script = """
import os, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, str(Path(sys.argv[1]) / 'vendor'))
import canonical, canonical_bootstrap
canonical_bootstrap.isolate = lambda: None
def load(request, capture, metadata, progress):
    async def fake_build(source):
        print('private-fork-log')
        os.write(1, b'private-native-log')
        os.write(2, b'private-native-error')
        return [dict(id='chunk', doc_id='doc', kb_id='kb', content_with_weight='unit')]
    return fake_build, {}
canonical_bootstrap.load_chunk_service = load
raise SystemExit(canonical.main())
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(process.stderr, b"")
        self.assertEqual(json.loads(process.stdout)["chunks"],
                         [dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="unit")])


FAILURE_GOLDEN = Path(__file__).resolve().parent / "testdata" / "fork_failure_document.json"

# Canonical mode through the real main(): the fake build reports what argv[2] names with the message whose code
# points are argv[3] (argv cannot carry NUL or a lone surrogate).
CANONICAL_FAILURE_MAIN = """
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, str(Path(sys.argv[1]) / 'vendor'))
import canonical, canonical_bootstrap
canonical_bootstrap.isolate = lambda *args: None
mode, message = sys.argv[2], "".join(map(chr, json.loads(sys.argv[3])))
class OcrLanguageReviewRequired(RuntimeError):
    pass
def load(request, capture, metadata, progress):
    async def build(source):
        if mode == "raise":
            # chunk_builder.run_chunking's catch-all around the parser's raise
            try:
                raise OcrLanguageReviewRequired(message)
            except Exception as e:
                progress("task", 0, 100, -1, msg="Internal server error while chunking: %s" % str(e).replace("'", ""))
                raise
        if mode == "callback":
            progress("task", 0, 100, -1, message)
            return []
        progress("task", 0, 100, 0.5, "working")
        if mode == "partial":
            canonical.record_failure_message(message)
            real = os.fdopen
            class Partial:
                def __init__(self, fd):
                    self.fd = fd
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    return False
                def write(self, data):
                    os.write(self.fd, data[:7])
                    raise OSError("pipe closed")
            calls = []
            def fdopen(fd, *args, **kwargs):
                calls.append(fd)
                return Partial(fd) if len(calls) == 1 else real(fd, *args, **kwargs)
            os.fdopen = fdopen
        return [dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="unit")]
    return build, {}
canonical_bootstrap.load_chunk_service = load
if mode == "document_raises":
    def broken():
        raise RuntimeError("document write failed")
    canonical.failure_document = broken
    mode = "callback"
if mode == "write_raises":
    # The document is built; the stdout stream it is written to fails.
    class Broken:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def write(self, data):
            raise OSError("pipe closed")
    os.fdopen = lambda fd, *args, **kwargs: Broken()
    mode = "callback"
raise SystemExit(canonical.main())
"""

# Index mode through canonical.py run as __main__ (its sys.modules["canonical"] alias), with the fork's step
# replaced after import by one that reports through the real ProgressRecorder.
INDEX_FAILURE_MAIN = """
import importlib.abc, importlib.machinery, json, runpy, sys
from pathlib import Path
here, mode, message = sys.argv[1], sys.argv[2], "".join(map(chr, json.loads(sys.argv[3])))
sys.path.insert(0, here)
def patch_bootstrap(module):
    module.isolate = lambda *args: None
def patch_index(ci):
    async def index(request, binary):
        recorder = ci.ProgressRecorder()
        recorder.progress("task", 0, 10, 0.5, "working")
        if mode == "failure":
            recorder.progress("task", 0, 10, -1, msg=message)
        recorder.check()
        return {}
    ci.index, ci.read_index_request, ci.endpoints = index, lambda blob: ({}, b""), lambda request: []
    ci.serialize_index_result = lambda request, outcome, executed: b'{"indexed":true}\\n'
PATCHES = {"canonical_bootstrap": patch_bootstrap, "canonical_index": patch_index}
class AfterImport(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name not in PATCHES:
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        run = spec.loader.exec_module
        def exec_module(module):
            run(module)
            PATCHES[name](module)
        spec.loader.exec_module = exec_module
        return spec
sys.meta_path.insert(0, AfterImport())
sys.argv = [str(Path(here) / "canonical.py")]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class FailureDocumentTests(unittest.TestCase):
    """The fork-failure.v1 stdout document (P1 design): the fork's last negative-progress text, beside the stderr
    code and never instead of it."""

    def setUp(self):
        c.FAILURE_MESSAGE = None
        self.addCleanup(setattr, c, "FAILURE_MESSAGE", None)

    @staticmethod
    def golden():
        return json.loads(FAILURE_GOLDEN.read_text())

    @staticmethod
    def document(message):
        return (json.dumps({"schema": "fork-failure.v1", "progress_msg": message}, separators=(",", ":"))
                + "\n").encode()

    def canonical_main(self, mode, message="", request=None):
        process = subprocess.run(
            [sys.executable, "-B", "-c", CANONICAL_FAILURE_MAIN, str(Path(c.__file__).parent), mode,
             json.dumps([ord(ch) for ch in message])],
            input=json.dumps(request or fixture()).encode(), capture_output=True, timeout=20)
        return process.returncode, process.stdout, process.stderr

    def index_main(self, mode, message=""):
        process = subprocess.run(
            [sys.executable, "-B", "-c", INDEX_FAILURE_MAIN, str(Path(c.__file__).parent), mode,
             json.dumps([ord(ch) for ch in message])],
            input=b'{"schema":"fork-index.v1"}', capture_output=True, timeout=20)
        return process.returncode, process.stdout, process.stderr

    def test_a_raised_ocr_refusal_reaches_the_document(self):
        # P1: the fork's catch-all text, the one the vendored chunk_builder writes, beside the unchanged code.
        source = (Path(c.__file__).parent / "vendor/rag/svr/task_executor_refactor/chunk_builder.py").read_text()
        self.assertIn('ctx.progress_cb(-1, msg="Internal server error while chunking: %s" % str(e).replace("\'", ""))',
                      source)
        reason = "OCR_REVIEW_REQUIRED: automatic language confidence 0.314 is below 0.700"
        code, stdout, stderr = self.canonical_main("raise", reason)
        self.assertEqual((code, stderr), (1, b"canonical: parser_failure\n"))
        self.assertEqual(stdout, self.document("Internal server error while chunking: " + reason))

    def test_a_negative_callback_reaches_the_document(self):
        # P2: naive.py's callback(-1, text) shape.
        code, stdout, stderr = self.canonical_main("callback", "Docling parsing failed: no pages")
        self.assertEqual((code, stderr), (1, b"canonical: parser_failure\n"))
        self.assertEqual(stdout, self.document("Docling parsing failed: no pages"))

    def test_success_writes_the_result_only(self):
        # P3, canonical and index.
        code, stdout, stderr = self.canonical_main("success")
        self.assertEqual((code, stderr), (0, b""))
        self.assertNotIn(b"fork-failure.v1", stdout)
        self.assertEqual(json.loads(stdout)["chunks"], [dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="unit")])
        self.assertEqual(self.index_main("success"), (0, b'{"indexed":true}\n', b""))

    def test_a_failure_without_a_negative_progress_writes_nothing(self):
        # P4: a refusal before any fork work.
        request = fixture()
        request["task"]["parser_id"] = "book"
        self.assertEqual(self.canonical_main("callback", "never reached", request),
                         (1, b"", b"canonical: unsupported_parser\n"))

    def test_the_golden_documents(self):
        # P9, P10: the shared golden (Go reads the same file): the cut, astral characters at the cut and at the
        # bound, controls, a code-like line and a lone surrogate, all as ASCII JSON.
        for case in self.golden():
            message = "".join(map(chr, case["message_code_points"]))
            for name, record in (("canonical", lambda m: c.progress("task", 0, 100, -1, m)),
                                 ("index", lambda m: ci_recorder().progress("task", 0, 100, -1, m))):
                with self.subTest(case=case["name"], path=name):
                    c.FAILURE_MESSAGE = None
                    try:
                        record(message)
                    except c.SideEffectDenied as denied:
                        self.assertEqual(str(denied), "parser_failure")
                    document = c.failure_document()
                    self.assertEqual(document, case["document_bytes"].encode("ascii"))
                    decoded = json.loads(document or b"null")
                    self.assertEqual(set(decoded), {"schema", "progress_msg"})
                    self.assertLessEqual(len(decoded["progress_msg"]), c.MAX_FAILURE_MESSAGE)
                    if len(message) > c.MAX_FAILURE_MESSAGE:
                        self.assertEqual(decoded["progress_msg"], message[:1999] + "…")
                    else:
                        self.assertEqual(decoded["progress_msg"], message)

    def test_a_code_like_message_line_never_reaches_stderr(self):
        # P10 through main: the message's own lines stay inside the document.
        message = "".join(map(chr, next(case for case in self.golden()
                                        if case["name"] == "controls_and_a_code_line")["message_code_points"]))
        code, stdout, stderr = self.canonical_main("callback", message)
        self.assertEqual((code, stderr), (1, b"canonical: parser_failure\n"))
        self.assertEqual(stdout, self.document(message))
        self.assertTrue(stdout.isascii())

    def test_no_document_after_a_partial_result(self):
        # P11: a result write that failed part-way leaves only its own bytes; a message recorded (here directly)
        # never follows them.
        code, stdout, stderr = self.canonical_main("partial", "recorded before the result")
        self.assertEqual(code, 1)
        self.assertEqual(stdout, b'{"schem')
        self.assertTrue(stderr.startswith(b"canonical: runtime_failure:OSError:"), stderr)

    def test_index_mode_records_into_the_main_modules_holder(self):
        # P12: canonical.py as __main__; canonical_index reaches the same holder through sys.modules["canonical"].
        self.assertEqual(self.index_main("failure", "Insert chunk error: doc store refused"),
                         (1, self.document("Insert chunk error: doc store refused"), b"canonical: parser_failure\n"))

    def test_an_unprintable_message_records_nothing(self):
        # P13: recording is total; the code stays parser_failure.
        class Unprintable:
            def __str__(self):
                raise ValueError("no text")
        unprintable: Any = Unprintable()
        with self.assertRaisesRegex(c.SideEffectDenied, "^parser_failure$"):
            c.progress("task", 0, 100, -1, unprintable)
        self.assertIsNone(c.failure_document())
        recorder = ci_recorder()
        recorder.progress("task", 0, 100, -1, unprintable)
        self.assertIsNone(c.failure_document())
        with self.assertRaisesRegex(c.SideEffectDenied, "^parser_failure$"):
            recorder.check()
        for empty in (None, ""):
            c.record_failure_message(empty)
            self.assertIsNone(c.FAILURE_MESSAGE)
        c.record_failure_message(404)
        self.assertEqual(c.FAILURE_MESSAGE, "404")

    def test_a_failing_document_write_keeps_the_code(self):
        # P14: building the document fails, and writing the built document fails.
        self.assertEqual(self.canonical_main("document_raises", "lost"), (1, b"", b"canonical: parser_failure\n"))
        self.assertEqual(self.canonical_main("write_raises", "lost"), (1, b"", b"canonical: parser_failure\n"))


def ci_recorder():
    import canonical_index
    return canonical_index.ProgressRecorder()


class TenantLookupTests(unittest.TestCase):
    def test_tenant_row_serves_only_the_task_model_columns(self):
        row = bootstrap.TenantRow({"img2txt_id": "", "llm_id": "chat@Factory", "embd_id": "jina@HuggingFace"})
        self.assertEqual((row.img2txt_id, row.llm_id, row.asr_id), ("", "chat@Factory", None))
        with self.assertRaisesRegex(c.SideEffectDenied, "^tenant_field$"):
            _ = row.rerank_id

    @unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
    def test_figure_lookup_takes_the_fork_no_default_path(self):
        # DeepDOC figure description asks for the tenant's VISION default. With
        # none set, the fork raises an ordinary Exception, which its caller turns
        # into "no figure description"; a denial would fail the whole range. The
        # real loader patches process-wide state, so it runs in a fresh process.
        script = """
import json, sys
sys.path.insert(0, sys.argv[1])
import canonical as c, canonical_bootstrap as bootstrap
request = json.loads(sys.argv[2])
bootstrap.isolate()
bootstrap.load_chunk_service(request, c.Closed(), c.Closed(), lambda *args, **kwargs: None)
from api.db.joint_services import tenant_model_service
from common.constants import LLMType
try:
    tenant_model_service.get_tenant_default_model_by_type("tenant", LLMType.VISION)
    raise SystemExit("no exception")
except c.SideEffectDenied as denied:
    raise SystemExit("denied: %s" % denied)
except Exception as error:
    assert "No default" in str(error), error
try:
    tenant_model_service.TenantService.get_joined_tenants_by_user_id("tenant")
    raise SystemExit("an unrelated tenant call was served")
except c.SideEffectDenied as denied:
    assert str(denied) == "side_effect_denied", denied
try:
    tenant_model_service.get_tenant_default_model_by_type("foreign", LLMType.VISION)
    raise SystemExit("foreign tenant served")
except c.SideEffectDenied as denied:
    assert str(denied) == "tenant_scope", denied
"""
        request = fixture()
        request["task"]["img2txt_id"] = ""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent), json.dumps(request)],
                                 capture_output=True, timeout=300)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-2000:])


class DoclingBoundaryTests(unittest.TestCase):
    @unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
    def test_partial_docling_conversion_fails_closed(self):
        # The fork's parser never checks ConversionResult.status. The stub stands
        # in for the real convert before the loader wraps it.
        script = """
import json, sys
sys.path.insert(0, sys.argv[1])
import canonical as c, canonical_bootstrap as bootstrap
from types import SimpleNamespace
request = json.loads(sys.argv[2])
bootstrap.isolate()
from docling.document_converter import DocumentConverter
from docling.datamodel.base_models import ConversionStatus
state = {"status": ConversionStatus.PARTIAL_SUCCESS}
def stub(self, *args, **kwargs):
    if state["status"] is None:
        raise ValueError("raised")
    return SimpleNamespace(status=state["status"], document=object(), errors=[])
DocumentConverter.convert = stub
bootstrap.load_chunk_service(request, c.Closed(), c.Closed(), lambda *args, **kwargs: None)
assert DocumentConverter.convert is not stub
converter = object.__new__(DocumentConverter)
for status in ConversionStatus:
    if status is ConversionStatus.SUCCESS:
        continue
    state["status"] = status
    try:
        DocumentConverter.convert(converter, "x")
        raise SystemExit(f"{status} conversion accepted")
    except c.SideEffectDenied as denied:
        assert str(denied) == "docling_partial", denied
state["status"] = ConversionStatus.SUCCESS
assert DocumentConverter.convert(converter, "x").status is ConversionStatus.SUCCESS
state["status"] = None
try:
    DocumentConverter.convert(converter, "x")
    raise SystemExit("raise swallowed")
except ValueError as error:
    assert str(error) == "raised"
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent), json.dumps(fixture())],
                                 capture_output=True, timeout=300)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-2000:])


EPUB_PARSE = """
import asyncio, io, json, sys
here, request_text, limits, out_path = sys.argv[1:5]  # the fork's loader rewrites sys.argv
sys.path.insert(0, here)
import canonical as c, canonical_bootstrap as bootstrap
for key, value in json.loads(limits).items():
    setattr(c, key, value)
request, binary = c.read_request(io.BytesIO(request_text.encode()))
bootstrap.isolate()
try:
    result = asyncio.run(c.compute(request, binary))
except BaseException as error:
    result = json.dumps({"failure": c.failure_code(error)}).encode()
with open(out_path, "wb") as out:
    out.write(result)
"""


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class EpubParseTests(unittest.TestCase):
    """The fork's own naive EPUB branch through parse mode (no model, no network)."""

    def parse(self, images, limits=None):
        request = epub_fixture(epub_bytes(images))
        # Small chunks: each paragraph is its own chunk, so each image its own object.
        request["task"]["parser_config"]["chunk_token_num"] = 8
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "result.json")
            process = subprocess.run([sys.executable, "-B", "-c", EPUB_PARSE, str(Path(c.__file__).parent),
                                      json.dumps(request), json.dumps(limits or {}), out], capture_output=True, timeout=600)
            self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])
            with open(out, "rb") as stream:
                return json.loads(stream.read())

    def test_epub_parses_with_text_and_images(self):
        # R1: text chunks and image chunks; each chunk's pseudo-page is its index + 1 (add_positions([[ii] * 5])),
        # every image chunk's img_id is a captured object of this scope.
        result = self.parse(images=2)
        self.assertNotIn("failure", result)
        chunks = result["chunks"]
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(any("meridian chart" in chunk["content_with_weight"] for chunk in chunks))
        pages = [chunk["page_num_int"] for chunk in chunks]
        for chunk in chunks:
            page = chunk["page_num_int"][0]
            self.assertEqual(len(chunk["page_num_int"]), 1)
            self.assertEqual(chunk["position_int"], [[page, page - 1, page - 1, page - 1, page - 1]])
        # One pseudo-page per chunk, 1..n (the result's order is not the merge order).
        self.assertEqual(sorted(p[0] for p in pages), list(range(1, len(chunks) + 1)))
        objects = {"kb-" + o["key"] for o in result["objects"]}
        image_ids = {chunk["img_id"] for chunk in chunks if chunk.get("img_id")}
        self.assertEqual(len(image_ids), 2)
        self.assertEqual(image_ids, objects)
        self.assertTrue(all(base64.b64decode(o["bytes_b64"])[:3] == b"\xff\xd8\xff" for o in result["objects"]))

    def test_epub_every_image_is_its_own_image_chunk(self):
        # C14 (RC-49): vision off, three images -> three image chunks (caption = alt), each with its own captured
        # object; text chunks carry no image.
        result = self.parse(images=3)
        self.assertNotIn("failure", result)
        images = [chunk for chunk in result["chunks"] if chunk.get("doc_type_kwd") == "image"]
        self.assertEqual(sorted(chunk["content_with_weight"] for chunk in images), ["figure 0", "figure 1", "figure 2"])
        self.assertEqual(len(result["objects"]), 3)
        self.assertEqual({chunk["img_id"] for chunk in images}, {"kb-" + o["key"] for o in result["objects"]})
        self.assertFalse([chunk for chunk in result["chunks"] if chunk.get("img_id") and chunk not in images])

    def test_epub_images_over_the_object_budget_fail_the_range(self):
        # R4: the lab's aggregate object bounds fail the only range closed (the fork would drop and continue).
        self.assertEqual(self.parse(images=2, limits={"MAX_OBJECTS": 1}), {"failure": "object_limit"})
        self.assertEqual(self.parse(images=2, limits={"MAX_OBJECT_BYTES": 1}), {"failure": "object_limit"})
        self.assertNotIn("failure", self.parse(images=2, limits={"MAX_OBJECTS": 2}))


class ResourceLimitTests(unittest.TestCase):
    @unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
    def test_isolate_sets_no_address_space_limit_raises_oom_score_and_seeds_no_rng(self):
        script = """
import pickle, random, resource, sys
import numpy
sys.path.insert(0, sys.argv[1])
import canonical_bootstrap as bootstrap
before = pickle.dumps(random.getstate()), pickle.dumps(numpy.random.get_state())
bootstrap.isolate()
assert resource.getrlimit(resource.RLIMIT_AS) == (resource.RLIM_INFINITY, resource.RLIM_INFINITY)
assert open("/proc/self/oom_score_adj").read().strip() == "1000"
assert pickle.dumps(random.getstate()) == before[0], "isolate() must not seed or draw from random (fork defect F-D6-2)"
assert pickle.dumps(numpy.random.get_state()) == before[1], "isolate() must not seed or draw from NumPy (fork defect F-D6-2)"
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 capture_output=True, timeout=300)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-2000:])

    @unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
    def test_isolate_shows_the_gpu_only_to_parse_and_index_modes_with_the_device(self):
        script = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import canonical_bootstrap as bootstrap
bootstrap.GPU_DEVICE = Path(sys.argv[3])
bootstrap.isolate(sys.argv[2])
print(repr(os.environ["CUDA_VISIBLE_DEVICES"]), os.environ["DEVICE"])
"""
        cases = [("canonical", "/dev/null", "'0' cuda"), ("index", "/dev/null", "'0' cuda"),
                 ("canonical", "/nonexistent", "'' cpu"), ("index", "/nonexistent", "'' cpu"),
                 ("plan", "/dev/null", "'' cpu"), ("enrich", "/dev/null", "'' cpu"),
                 ("query", "/dev/null", "'' cpu"), ("answer", "/dev/null", "'' cpu")]
        for mode, device, expected in cases:
            with self.subTest(mode=mode, device=device):
                process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent), mode, device],
                                         capture_output=True, timeout=300)
                self.assertEqual(process.returncode, 0, process.stderr.decode()[-2000:])
                self.assertEqual(process.stdout.decode().strip(), expected)


class CanonicalWorkdirTests(unittest.TestCase):
    # P5 range parallelism U1: Go passes each canonical call its own Docling directory.
    WORKDIR = "/tmp/docling/0123456789abcdef0123456789abcdef"

    def test_canonical_mode_takes_the_per_call_directory_of_exactly_the_go_shape(self):
        env = {bootstrap.CANONICAL_WORKDIR_ENV: self.WORKDIR}
        self.assertEqual(bootstrap.canonical_workdir(env, "canonical"), self.WORKDIR)
        self.assertEqual(bootstrap.canonical_workdir({}, "canonical"), "/tmp/docling")
        for bad in ("", "/tmp/docling", "/tmp/docling/", "/tmp/docling/0123456789ABCDEF0123456789ABCDEF",
                    "/tmp/docling/0123456789abcdef", self.WORKDIR + "0", self.WORKDIR + "/x", "/tmp/docling/../etc",
                    "/tmp/docling/../" + "0" * 29, "/tmp/other/" + "0" * 32, "tmp/docling/" + "0" * 32):
            with self.subTest(bad=bad), self.assertRaisesRegex(c.BoundaryError, "^canonical_workdir$"):
                bootstrap.canonical_workdir({bootstrap.CANONICAL_WORKDIR_ENV: bad}, "canonical")

    def test_other_modes_keep_the_shared_directory(self):
        for mode in ("index", "plan", "enrich", "visual_graph", "query", "validate", "admit", "answer"):
            with self.subTest(mode=mode):
                self.assertEqual(bootstrap.canonical_workdir({bootstrap.CANONICAL_WORKDIR_ENV: "bad"}, mode), "/tmp/docling")

    @unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
    def test_isolate_puts_the_docling_copy_and_the_inert_config_in_the_per_call_directory(self):
        script = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import canonical_bootstrap as bootstrap
bootstrap.isolate(sys.argv[2])
docling = os.environ["DOCLING_OUTPUT_DIR"]
assert docling == "/tmp/docling" or Path(docling).is_dir(), docling
print(docling, Path(os.environ["RAGFLOW_CONFIG"]).parent.parent, bootstrap.CANONICAL_WORKDIR_ENV in os.environ)
"""
        cases = [("canonical", self.WORKDIR, f"{self.WORKDIR} {self.WORKDIR} False"),
                 ("canonical", None, "/tmp/docling /tmp False"),
                 ("plan", self.WORKDIR, "/tmp/docling /tmp False")]
        base = {k: v for k, v in os.environ.items() if k != bootstrap.CANONICAL_WORKDIR_ENV}
        for mode, workdir, expected in cases:
            with self.subTest(mode=mode, workdir=workdir):
                env = {**base, bootstrap.CANONICAL_WORKDIR_ENV: workdir} if workdir else base
                process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent), mode],
                                         capture_output=True, timeout=300, env=env)
                self.assertEqual(process.returncode, 0, process.stderr.decode()[-2000:])
                self.assertEqual(process.stdout.decode().strip(), expected)
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent), "canonical"],
                                 capture_output=True, timeout=300, env={**base, bootstrap.CANONICAL_WORKDIR_ENV: "/tmp/x"})
        self.assertNotEqual(process.returncode, 0)
        self.assertIn(b"canonical_workdir", process.stderr)


if __name__ == "__main__":
    unittest.main()
