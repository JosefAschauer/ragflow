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
                          kb_parser_config={}, from_page=0, to_page=100, language="English", location="unit", pagerank=0),
                image_model_config=None, image_model_unresolvable=False, chat_model_config=None)


CHAT_REF = "chat@default@OpenAI-API-Compatible"
DOC_CHAT_REF = "doc-chat@default@VLLM"


def chat_slot(ref=CHAT_REF, **overrides):
    """The extras' chat slot of a parse request (canonical_index.check_chat_config's fields)."""
    return dict(dict(ref=ref, llm_factory="OpenAI-API-Compatible", llm_name="chat-x", model_type="chat",
                     api_base="http://127.0.0.1:9/v1", max_tokens=8192, mode="stub"), **overrides)


def extras_fixture(parser_config=None, kb_parser_config=None, slot=True, llm_id=CHAT_REF):
    """A parse request whose task runs the given extras, with the tenant's llm_id and Go's slot for the effective id."""
    request = fixture()
    task = request["task"]
    task["parser_config"].update(parser_config or {})
    task["kb_parser_config"].update(kb_parser_config or {})
    task["llm_id"] = llm_id
    if slot:
        request["chat_model_config"] = chat_slot(c.chat_llm_id(task["parser_config"], llm_id))
    return request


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


# The three parse results of go_parse_result_metadata.json (P-PARSERS T2 4.3, M12): numbers with their spelling, a list of
# dicts whose items differ only in key order, an enum schema.
METADATA_RESULTS = {
    "outline only": [{"writer": "outline", "meta": {"outline": [{"ord": 0, "title": "Intro", "depth": 0, "page": 1},
                                                               {"ord": 1, "title": "Part", "depth": 1, "page": 12}]}}],
    "all three writers": [
        {"writer": "outline", "meta": {"outline": [{"ord": 0, "title": "Intro", "depth": 0, "page": 1}]}},
        {"writer": "extracted", "meta": {"author": "Ann", "score": 1.50, "big": 123456789012345678901234567890,
                                         "pairs": [{"a": 1, "b": 2}, {"b": 2, "a": 1}], "domain": ["TCM"]},
         "schema": {"type": "object", "properties": {"author": {"type": "string"}, "score": {"type": "number"},
                                                      "big": {"type": "integer"}, "pairs": {"type": "array"},
                                                      "domain": {"type": "array", "items": {"enum": ["TCM", "Law"]}}},
                    "additionalProperties": False}},
        {"writer": "built_in", "meta": {"update_time": "2026-12-03 10:00:00", "file_name": "unit.pdf"}}],
    "extracted only": [{"writer": "extracted", "meta": {"topic": ["a,b", "c"]},
                        "schema": {"type": "object", "properties": {"topic": {"type": "array"}}}}],
}


# The three parse results of go_parse_result_extras.json (P-PARSERS T2 U12): two chunks, no call failed, some, all.
EXTRAS_FAILURE_RESULTS = {"none failed": {"keywords": 0, "questions": 0, "metadata": 0},
                          "some failed": {"keywords": 1, "questions": 0, "metadata": 2},
                          "all failed": {"keywords": 2, "questions": 2, "metadata": 2}}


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
        """G1 (P-PARSERS T2 9.2): a task that runs a chat extra, each gate in turn, is admitted with Go's slot of the
        effective id; configs that run none are admitted without one."""
        schema = {"metadata": {"type": "object", "properties": {}}}
        for name, pc in {"keywords": {"auto_keywords": 3}, "questions": {"auto_questions": 2},
                         "metadata fields": dict(schema, enable_metadata=True),
                         "built-in metadata only": {"enable_metadata": True, "built_in_metadata": [{"key": "file_name"}]},
                         "document llm_id": {"auto_keywords": 3, "llm_id": DOC_CHAT_REF}}.items():
            with self.subTest(name):
                request = extras_fixture(pc)
                self.assertEqual(read(request)[0]["chat_model_config"], request["chat_model_config"])
        none = [lambda r: r["task"]["parser_config"].update(schema),
                lambda r: r["task"]["parser_config"].update(schema, enable_metadata=True) or
                r["task"]["kb_parser_config"].update(enable_metadata=False),
                lambda r: r["task"]["kb_parser_config"].update(auto_keywords=3, auto_questions=2, enable_metadata=True,
                                                               **schema),
                lambda r: r["task"]["parser_config"].update(tag_kb_ids=["other"])]
        for mutate in none:
            request = fixture()
            mutate(request)
            with self.subTest(request=request):
                read(request)

    def test_extras_inputs_guard(self):
        """G2, G3, G4 (9.2): an extras task without the slot, a task without extras with one, and a slot whose ref is
        not the effective id (the document's llm_id beats the tenant's) are refused before any parse work."""
        cases = {
            "extras_inputs": [extras_fixture({"auto_keywords": 3}, slot=False),
                              extras_fixture({"enable_metadata": True, "metadata": [{"key": "a"}]}, slot=False),
                              dict(fixture(), chat_model_config=chat_slot())],
            "chat_model_ref": [dict(extras_fixture({"auto_keywords": 3, "llm_id": DOC_CHAT_REF}), chat_model_config=chat_slot()),
                               dict(extras_fixture({"auto_keywords": 3}), chat_model_config=chat_slot("other@default@P"))],
        }
        # An unusable effective id (a list; over 512 characters) never matches a valid slot ref.
        for llm_id in (["m"], "x" * 513):
            request = extras_fixture({"auto_keywords": 3})
            request["task"]["parser_config"]["llm_id"] = llm_id
            cases["chat_model_ref"].append(request)
        for code, requests in cases.items():
            for request in requests:
                with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, "^" + code + "$"):
                    read(request)

    def test_tag_sets_stay_refused(self):
        """G5, G5b (9.2): tag sets are refused first, with or without a slot, and beside a valid extras slot."""
        tags = {"tag_kb_ids": ["other"]}
        for name, request in {"tags, no slot": extras_fixture(kb_parser_config=tags, slot=False),
                              "tags, a slot": dict(extras_fixture(kb_parser_config=tags, slot=False), chat_model_config=chat_slot()),
                              "tags beside keywords, a valid slot": extras_fixture({"auto_keywords": 3}, kb_parser_config=tags)}.items():
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "^unsupported_model_capability$"):
                read(request)

    def test_chat_slot_fields(self):
        """G6 (9.2): the slot's own field checks are the TOC slot's (check_chat_config)."""
        base = extras_fixture({"auto_keywords": 3})
        for code, slot in {"chat_model_credential": dict(chat_slot(), api_key="k"),
                           "chat_model_payload": dict(chat_slot(), api_key_payload={}),
                           "chat_model_id": dict(chat_slot(), id="x"),
                           "chat_model_type": chat_slot(model_type="vision"),
                           "chat_model_mode": chat_slot(mode="local"),
                           "chat_model_config": chat_slot(max_tokens=None)}.items():
            with self.subTest(code), self.assertRaisesRegex(c.BoundaryError, "^" + code + "$"):
                read(dict(base, chat_model_config=slot))

    def test_cloud_slot_needs_its_key_before_any_work(self):
        """S6 (9.2): cloud mode without the chat key file (or with an empty one) is chat_model_key while the request
        is read, before load_chunk_service."""
        import canonical_index as ci
        request = extras_fixture({"auto_keywords": 3})
        request["chat_model_config"]["mode"] = "cloud"
        with tempfile.TemporaryDirectory() as folder:
            for content in (None, ""):
                path = os.path.join(folder, "key")
                if content is not None:
                    with open(path, "w") as stream:
                        stream.write(content)
                with self.subTest(content=content), patch.object(ci, "CHAT_KEY_FILE", path), \
                        self.assertRaisesRegex(c.BoundaryError, "^chat_model_key$"):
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
        # LLM extras need Go's chat slot for an EPUB too.
        request = epub_fixture()
        request["task"]["parser_config"]["auto_keywords"] = 1
        with self.assertRaisesRegex(c.BoundaryError, "^extras_inputs$"):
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

    def test_metadata_capture_records_each_writer(self):
        """M1, M2, M4, M5 (P-PARSERS T2 9.4): each view records its writer's fresh input in call order on one capture;
        merge_extracted_metadata returns True with its schema; a second write by one writer is metadata_conflict; a
        foreign document, a non-dict meta or schema, and any other method are denied."""
        request, _ = read(fixture())
        metadata = c.MetadataCapture(request)
        outline_view, extras_view = c.MetadataView(metadata, "outline"), c.MetadataView(metadata, "built_in", extracted=True)
        outline = [{"title": "Intro", "depth": 0, "page": 1, "ord": 0}]
        # The fork's outline write: lock, read, update_metadata_to, update.
        with outline_view.document_metadata_lock("doc") as handle:
            self.assertTrue(handle)
            self.assertEqual(outline_view.get_document_metadata("doc"), {})
            self.assertTrue(outline_view.update_document_metadata("doc", {"outline": outline}))
        outline.append({"title": "mutated"})
        schema = {"type": "object", "properties": {"author": {"type": "string"}}}
        self.assertIs(extras_view.merge_extracted_metadata("doc", {"author": "Ann"}, schema), True)
        with extras_view.document_metadata_lock("doc"):
            self.assertTrue(extras_view.update_document_metadata("doc", {"file_name": "unit.pdf"}))
        self.assertEqual(metadata.writes, [
            {"writer": "outline", "meta": {"outline": [{"title": "Intro", "depth": 0, "page": 1, "ord": 0}]}},
            {"writer": "extracted", "meta": {"author": "Ann"}, "schema": schema},
            {"writer": "built_in", "meta": {"file_name": "unit.pdf"}}])
        for code, call in (("metadata_conflict", lambda: outline_view.update_document_metadata("doc", {"outline": []})),
                           ("metadata_conflict", lambda: extras_view.merge_extracted_metadata("doc", {}, {})),
                           ("metadata_conflict", lambda: extras_view.update_document_metadata("doc", {})),
                           ("metadata_scope", lambda: outline_view.get_document_metadata("foreign")),
                           ("metadata_scope", lambda: extras_view.document_metadata_lock("foreign").__enter__()),
                           ("side_effect_denied", lambda: outline_view.merge_extracted_metadata("doc", {}, {})),
                           ("side_effect_denied", lambda: extras_view.delete_document_metadata("doc", "kb"))):
            with self.subTest(code), self.assertRaisesRegex(c.SideEffectDenied, "^" + code + "$"):
                call()
        for call in (lambda m: c.MetadataView(m, "outline").update_document_metadata("doc", "outline"),
                     lambda m: c.MetadataView(m, "built_in", extracted=True).merge_extracted_metadata("doc", ["a"], {}),
                     lambda m: c.MetadataView(m, "built_in", extracted=True).merge_extracted_metadata("doc", {}, "schema")):
            with self.assertRaisesRegex(c.SideEffectDenied, "^metadata_shape$"):
                call(c.MetadataCapture(request))

    def test_progress_accepts_fork_task_context_binding(self):
        # TaskContext binds partial(progress, task_id, from_page, to_page).
        c.progress("task", 0, 100, 0.1, "Start to parse.")
        c.progress("task", 0, 100, prog=None, msg="ok")
        with self.assertRaises(c.SideEffectDenied):
            c.progress("task", 0, 100, -1, "failed")

    def test_result_carries_metadata_writes_and_rejects_delimiter_children(self):
        """M12's Python half and the result's shape (P-PARSERS T2 4.3): document_metadata_writes is the capture's
        list as written, absent without writes; a wrong shape is refused. go_parse_result_metadata.json holds the
        three results Go's reader decodes (T2_UPDATE_GOLDEN=1 rewrites it)."""
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        chunk = dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="text")
        provenance = dict(fork_commit="a" * 40, manifest_sha256="b" * 64)
        golden = {name: json.loads(c.serialize_result(request, [chunk], capture, provenance, writes))
                  for name, writes in METADATA_RESULTS.items()}
        for name, writes in METADATA_RESULTS.items():
            self.assertEqual(golden[name]["document_metadata_writes"], writes)
        path = Path(__file__).resolve().parent / "testdata" / "go_parse_result_metadata.json"
        text = json.dumps(golden, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
        if os.environ.get("T2_UPDATE_GOLDEN") == "1":
            path.write_text(text, "utf-8")
        self.assertEqual(path.read_text("utf-8"), text)
        self.assertNotIn("document_metadata_writes", json.loads(c.serialize_result(request, [chunk], capture, {})))
        self.assertNotIn("document_metadata_writes", json.loads(c.serialize_result(request, [chunk], capture, {}, [])))
        outline, extracted, built_in = METADATA_RESULTS["all three writers"]
        for bad in ({"writer": "outline"}, [outline, outline], [built_in, outline], [outline, extracted, built_in, built_in],
                    [dict(outline, schema={})], [{"writer": "extracted", "meta": {}}], [dict(outline, meta=[])],
                    [dict(extracted, schema="s")], [{"writer": "tags", "meta": {}}], [dict(outline, extra=1)], ["outline"]):
            with self.subTest(bad=bad), self.assertRaisesRegex(c.BoundaryError, "^document_metadata_writes$"):
                c.serialize_result(request, [chunk], capture, {}, bad)
        for key in ("mom", "mom_with_weight"):
            with self.subTest(key=key), self.assertRaisesRegex(c.BoundaryError, "delimiter_child"):
                c.serialize_result(request, [chunk | {key: "parent"}], capture, {})

    def test_result_carries_the_extras_failure_count(self):
        """U12 (P-PARSERS T2, a lab addition): extras_failures holds, per chat extra, the chunks whose model call failed;
        absent without the chat slot; a wrong shape or a count over the chunks is refused.
        go_parse_result_extras.json holds the three results Go's reader decodes (T2_UPDATE_GOLDEN=1 rewrites it)."""
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        chunks = [dict(id="chunk-%d" % i, doc_id="doc", kb_id="kb", content_with_weight="text %d" % i) for i in range(2)]
        provenance = dict(fork_commit="a" * 40, manifest_sha256="b" * 64)
        golden = {name: json.loads(c.serialize_result(request, chunks, capture, provenance, None, None, counts))
                  for name, counts in EXTRAS_FAILURE_RESULTS.items()}
        for name, counts in EXTRAS_FAILURE_RESULTS.items():
            self.assertEqual(golden[name]["extras_failures"], counts)
        path = Path(__file__).resolve().parent / "testdata" / "go_parse_result_extras.json"
        text = json.dumps(golden, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
        if os.environ.get("T2_UPDATE_GOLDEN") == "1":
            path.write_text(text, "utf-8")
        self.assertEqual(path.read_text("utf-8"), text)
        self.assertNotIn("extras_failures", json.loads(c.serialize_result(request, chunks, capture, provenance)))
        for bad in ({"keywords": 0, "questions": 0}, {"keywords": 0, "questions": 0, "metadata": 0, "tags": 0},
                    {"keywords": -1, "questions": 0, "metadata": 0}, {"keywords": 3, "questions": 0, "metadata": 0},
                    {"keywords": True, "questions": 0, "metadata": 0}, {"keywords": 1.0, "questions": 0, "metadata": 0}, []):
            with self.subTest(bad=bad), self.assertRaisesRegex(c.BoundaryError, "^extras_failures$"):
                c.serialize_result(request, chunks, capture, provenance, None, None, bad)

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
        if mode == "swallowed":
            # A recorded failure whose carrier a handler swallowed: build returns chunks (L5).
            canonical.record_failure("parser_failure", message)
            return [dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="unit")]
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
        c.FAILURE = None
        self.addCleanup(setattr, c, "FAILURE_MESSAGE", None)
        self.addCleanup(setattr, c, "FAILURE", None)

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
                    c.FAILURE_MESSAGE, c.FAILURE = None, None
                    try:
                        record(message)
                    except c.SideEffectDenied as denied:
                        self.assertEqual(str(denied), "parser_failure")
                    document = c.failure_document("parser_failure")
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
        self.assertEqual(c.FAILURE, ("parser_failure", None))
        self.assertIsNone(c.failure_document("parser_failure"))
        c.FAILURE = None
        recorder = ci_recorder()
        recorder.progress("task", 0, 100, -1, unprintable)
        self.assertIsNone(c.failure_document("parser_failure"))
        with self.assertRaisesRegex(c.SideEffectDenied, "^parser_failure$"):
            recorder.check()
        for empty in (None, ""):
            c.record_failure_message(empty)
            self.assertIsNone(c.FAILURE_MESSAGE)
        c.record_failure_message(404)
        self.assertEqual(c.FAILURE_MESSAGE, "404")

    def test_a_swallowed_carrier_still_fails_the_parse(self):
        # L5: build returns chunks after a failure was recorded; compute ends the parse with the recorded code.
        code, stdout, stderr = self.canonical_main("swallowed", "figure job failed")
        self.assertEqual((code, stdout, stderr), (1, self.document("figure job failed"), b"canonical: parser_failure\n"))

    def test_progress_does_not_read_the_record(self):
        # L6: through the fork's binding partial(progress, task_id, from_page, to_page), a non-negative progress after
        # a recorded failure returns; only a negative one raises, with its own code.
        import functools
        callback = functools.partial(c.progress, "task", 0, 100)
        c.record_failure("side_effect_denied")
        self.assertIsNone(callback(0.75, ""))
        self.assertIsNone(callback(prog=0.8, msg="Visual model error: x"))
        with self.assertRaisesRegex(c.SideEffectDenied, "^parser_failure$"):
            callback(-1, "provider error")

    def test_the_first_failure_keeps_its_code_and_message(self):
        # L7: code and message come from one failure; a later one changes neither.
        c.record_failure("side_effect_denied")
        with self.assertRaisesRegex(c.SideEffectDenied, "^parser_failure$"):
            c.progress("task", 0, 100, -1, "B")
        self.assertEqual(c.FAILURE, ("side_effect_denied", None))
        self.assertIsNone(c.failure_document("parser_failure"))
        self.assertIsNone(c.failure_document("side_effect_denied"))
        c.FAILURE = None
        for msg in ("A", "B"):
            with self.assertRaisesRegex(c.SideEffectDenied, "^parser_failure$"):
                c.progress("task", 0, 100, -1, msg)
        self.assertEqual(c.FAILURE, ("parser_failure", "A"))
        self.assertEqual(c.failure_document("parser_failure"), self.document("A"))
        self.assertIsNone(c.failure_document("side_effect_denied"))

    def test_a_recorded_runtime_failure_keeps_its_code(self):
        # Review F2: a figure job ending in a BaseException other than SideEffectDenied records its failure_code
        # (runtime_failure:<Name>:<module>); the parse ends with exactly that code, not boundary_failure.
        class Interrupted(BaseException):
            pass

        def describe(*args, **kwargs):
            raise Interrupted()
        job = bootstrap.figure_job(describe, RuntimeError)
        with self.assertRaises(RuntimeError):
            job()
        assert c.FAILURE is not None
        recorded = c.FAILURE[0]
        self.assertEqual(recorded, "runtime_failure:Interrupted:test_canonical")
        with self.assertRaises(c.SideEffectDenied) as raised:
            c.raise_recorded_failure()
        self.assertEqual(c.failure_code(raised.exception), recorded)

    def test_a_failing_document_write_keeps_the_code(self):
        # P14: building the document fails, and writing the built document fails.
        self.assertEqual(self.canonical_main("document_raises", "lost"), (1, b"", b"canonical: parser_failure\n"))
        self.assertEqual(self.canonical_main("write_raises", "lost"), (1, b"", b"canonical: parser_failure\n"))


def ci_recorder():
    import canonical_index
    return canonical_index.ProgressRecorder()


# The tenant's image default of a figure-describing task and Go's resolved slot for it (T1 design 4.2).
IMAGE_REF = "vlm-x@default@OpenRouter"


def image_config(**overrides):
    return dict(dict(ref=IMAGE_REF, llm_factory="OpenRouter", llm_name="vlm-x", model_type="vision",
                     api_base="http://chat-stub:8080/v1", max_tokens=8192, mode="stub"), **overrides)


def described(config=None, unresolvable=False, request=None, img2txt_id=IMAGE_REF):
    """A parse request whose task has the tenant default img2txt_id, with the given slot."""
    request = fixture() if request is None else request
    request["task"]["img2txt_id"] = img2txt_id
    request["image_model_config"], request["image_model_unresolvable"] = config, unresolvable
    return request


class ImageSlotTests(unittest.TestCase):
    """The parse request's image slot and its guard (T1 design 4.2 and 6, pins S2 to S13)."""

    def refused(self, request, code):
        with self.assertRaisesRegex(c.BoundaryError, "^" + code + "$"):
            read(request)

    def test_accepted_states(self):
        # resolved, unresolvable, and no default (the fixture's task has no img2txt_id)
        read(described(image_config()))
        read(described(None, True))
        read(fixture())
        # The optional keys of the chat slot's shape.
        read(described(image_config(profile=None, runtime_model_name="rt", is_tools=False)))

    def test_envelope_keys_are_required(self):
        for key in ("image_model_config", "image_model_unresolvable"):
            with self.subTest(key=key):
                request = fixture()
                del request[key]
                self.refused(request, "envelope_fields")
        not_bools: tuple[Any, ...] = (None, 0, "false")
        for value in not_bools:
            with self.subTest(value=value):
                self.refused(described(None, value, img2txt_id=""), "image_model_unresolvable")

    def test_a_figure_document_carries_a_decision(self):
        # S2
        self.refused(described(None, False), "figure_inputs")

    def test_no_other_document_carries_a_model(self):
        # S3: an EPUB, a Docling PDF, and a task without a default.
        self.refused(described(image_config(), request=epub_fixture()), "figure_inputs")
        docling = described(image_config())
        docling["task"]["parser_config"]["layout_recognize"] = "Docling"
        self.refused(docling, "figure_inputs")
        self.refused(described(image_config(), img2txt_id=""), "figure_inputs")

    def test_config_and_flag_exclude_each_other(self):
        # S4
        self.refused(described(image_config(), True), "figure_inputs")

    def test_ref_is_the_tasks_default(self):
        # S5
        self.refused(described(image_config(ref="other@default@OpenRouter")), "image_model_ref")

    def test_model_type_is_vision(self):
        # S6
        for model_type in ("image2text", "chat"):
            with self.subTest(model_type=model_type):
                self.refused(described(image_config(model_type=model_type)), "image_model_type")

    def test_no_credential_payload_or_id(self):
        # S7
        for key, code in (("api_key", "image_model_credential"), ("api_key_payload", "image_model_payload"),
                          ("id", "image_model_id")):
            with self.subTest(key=key):
                self.refused(described(image_config(**{key: "x"})), code)

    def test_endpoint(self):
        # S8
        self.refused(described(image_config(api_base="")), "image_model_config")
        for base in ("ftp://host/v1", "file:///etc/passwd", "host:80"):
            with self.subTest(base=base):
                self.refused(described(image_config(api_base=base)), "model_endpoint")
        import canonical_index as ci
        self.assertEqual(ci.image_endpoint(c.read_request(io.BytesIO(json.dumps(described(
            image_config(api_base="https://openrouter.ai/api/v1", mode="stub"))).encode()))[0]), ("openrouter.ai", 443))

    def test_other_shapes(self):
        for name, config in {"mode": image_config(mode="paid"), "unknown key": image_config(extra=1),
                             "missing key": {k: v for k, v in image_config().items() if k != "llm_name"},
                             "max_tokens null": image_config(max_tokens=None), "max_tokens negative": image_config(max_tokens=-1),
                             "empty factory": image_config(llm_factory=""), "is_tools not a bool": image_config(is_tools=1),
                             "not an object": [], "long profile": image_config(profile="p" * 513)}.items():
            with self.subTest(name):
                with self.assertRaises(c.BoundaryError) as caught:
                    read(described(config))
                self.assertIn(str(caught.exception), ("image_model_config", "image_model_mode"))

    def test_cloud_mode_needs_its_key_before_any_work(self):
        # S9: no file, an empty file.
        import canonical_index as ci
        with tempfile.TemporaryDirectory() as tmp:
            missing, empty = os.path.join(tmp, "missing"), os.path.join(tmp, "empty")
            Path(empty).write_text("  \n")
            for path in (missing, empty):
                with self.subTest(path=os.path.basename(path)), patch.object(ci, "IMAGE_KEY_FILE", path):
                    self.refused(described(image_config(mode="cloud", api_base="https://openrouter.ai/api/v1")),
                                 "image_model_key")

    def test_stub_mode_never_opens_the_key(self):
        # S10
        import canonical_index as ci
        with tempfile.TemporaryDirectory() as tmp:
            key = os.path.join(tmp, "key")
            Path(key).write_text("real-key")
            with patch.object(ci, "IMAGE_KEY_FILE", key), patch.object(ci, "_secret", side_effect=AssertionError("opened")):
                read(described(image_config(mode="stub")))
                self.assertEqual(ci.image_model_key("stub"), ci.CHAT_KEY_PLACEHOLDER)

    def test_each_key_from_its_own_file(self):
        # S11: the image key and the chat key are separate secrets; parse mode may read only the image key's path.
        import canonical_index as ci
        self.assertEqual(ci.IMAGE_KEY_FILE, "/run/secrets/image-model-api-key")
        self.assertEqual(bootstrap.CANONICAL_READS, frozenset({Path("/run/secrets/image-model-api-key")}))
        with tempfile.TemporaryDirectory() as tmp:
            image, chat = os.path.join(tmp, "image"), os.path.join(tmp, "chat")
            Path(image).write_text("image-key\n")
            Path(chat).write_text("chat-key\n")
            with patch.object(ci, "IMAGE_KEY_FILE", image), patch.object(ci, "CHAT_KEY_FILE", chat):
                self.assertEqual((ci.image_model_key("cloud"), ci.chat_model_key("cloud")), ("image-key", "chat-key"))

    def test_cloud_image_slot_with_a_stub_chat_slot(self):
        # T3a (image_model: cloud, chat_model: stub): a parse request with a cloud image slot and a stub extras chat
        # slot is read, the image key is opened from its own file only, and the chat key file is never opened.
        import canonical_index as ci
        opened = []

        def secret(path, code):
            opened.append(path)
            if path == ci.CHAT_KEY_FILE:
                raise AssertionError("the chat key file was opened")
            return "image-key"

        request = described(image_config(mode="cloud", api_base="https://openrouter.ai/api/v1"),
                            request=extras_fixture({"auto_keywords": 3}))
        self.assertEqual(request["chat_model_config"]["mode"], "stub")
        with patch.object(ci, "IMAGE_KEY_FILE", "/run/secrets/image-model-api-key"), \
                patch.object(ci, "CHAT_KEY_FILE", "/run/secrets/chat-model-api-key"), patch.object(ci, "_secret", secret):
            parsed, _ = read(request)
            image = ci.image_model_lookup(parsed, None)("tenant", ci.IMAGE_MODEL_TYPE, IMAGE_REF)
            chat = ci.chat_model_lookup(parsed)("tenant", ci.CHAT_MODEL_TYPE, CHAT_REF)
        self.assertEqual((image["api_key"], chat["api_key"]), ("image-key", ci.CHAT_KEY_PLACEHOLDER))
        self.assertEqual(set(opened), {"/run/secrets/image-model-api-key"})

    def test_a_task_with_a_tenant_img2txt_id_is_refused(self):
        # S12
        request = described(image_config())
        request["task"]["tenant_img2txt_id"] = "7a3c2e10b00c11f1b27127838a5dd4f4"
        self.refused(request, "task_tenant_img2txt_id")
        request = fixture()
        request["task"]["tenant_img2txt_id"] = ""
        read(request)

    def test_go_requests(self):
        # S1: the three requests Go's canonicalRange built (internal/ingestion/forkrun/figure_test.go writes the file).
        entries = json.loads((Path(__file__).resolve().parent / "testdata" / "go_parse_request_image.json").read_bytes())
        states = {}
        for entry in entries:
            request, _ = read(entry["request"])
            # P-RC267 U4 (Q2, Q5): Go records these at vision generation 17 (forkrun wireGeneration); the parse
            # reader's open task set admits the key and passes it on.
            self.assertEqual(request["task"]["vision_generation"], 17)
            states[entry["name"]] = (request["image_model_config"] is not None, request["image_model_unresolvable"],
                                     bool(request["task"].get("img2txt_id")))
        self.assertEqual(states, {"resolved": (True, False, True), "unresolvable": (False, True, True),
                                  "none": (False, False, False)})

    def test_go_extras_requests(self):
        # P-PARSERS T2 S1: the four requests Go's canonicalRange built (internal/ingestion/forkrun/extras_test.go writes the
        # file): read_request admits each, and the slot it yields is the stored one, for the task's effective id.
        entries = json.loads((Path(__file__).resolve().parent / "testdata" / "go_parse_request_extras.json").read_bytes())
        states = {}
        for entry in entries:
            request, _ = read(entry["request"])
            slot, task = request["chat_model_config"], request["task"]
            self.assertEqual(task["vision_generation"], 17)  # P-RC267 U4 (Q2, Q5), as test_go_requests
            self.assertEqual(slot, entry["request"]["chat_model_config"])
            states[entry["name"]] = (slot["ref"] if slot else None, c.chat_llm_id(task["parser_config"], task.get("llm_id")),
                                     c.llm_extras(task["parser_config"], task["kb_parser_config"]).needs_chat)
        self.assertEqual(states, {"keywords, the tenant's id": ("chat-model@default@OpenAI-API-Compatible",) * 2 + (True,),
                                  "questions, a document-level id": ("doc-chat@default@VLLM",) * 2 + (True,),
                                  "metadata only": ("chat-model@default@OpenAI-API-Compatible",) * 2 + (True,),
                                  "no extras": (None, "chat-model@default@OpenAI-API-Compatible", False)})

    def test_the_flag_only_on_a_figure_document(self):
        # S13: the unresolvable flag on an EPUB and on a task without a default.
        self.refused(described(None, True, request=epub_fixture()), "figure_inputs")
        self.refused(described(None, True, img2txt_id=""), "figure_inputs")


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
