#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""Production bug register RC-14(b), RC-16, RC-17, RC-18: the toc extractor and the flow email parser.

Ported from the Go lab pins (vision_sidecar/test_prodbug_index_writers.py, B19ExtractorEmailTests and the email part of
B18DataflowTextShapeTests; designs rc16_rc18_extractor_email_design.md, rc14_rc15_dataflow_text_design.md). Pin IDs are
kept in the test names.

- RC-16: the Extractor (field_name "toc") appends the result of `_build_TOC` even when it is None (T1, T2).
- RC-14(b): the `.msg` branch takes `msg.htmlBody` (bytes in extract_msg) as the text without decoding it (E1-E3).
- RC-17: the `.eml` body parts are read from the outer message instead of the part (E4-E7).
- RC-18: email attachments are decoded unconditionally, and the `.msg` date is a raw datetime (A1-A8, D1, M1-M3).

The end-to-end pins drive both dataflow executors (DataflowService.run_dataflow and the legacy
task_executor.run_dataflow) with stand-ins for the pipeline, the model, the document metadata and the store.
"""

import asyncio
import contextlib
import copy
import datetime
import json
import logging
import sys
from email.message import EmailMessage
from types import SimpleNamespace
from unittest import mock

# The legacy executor imports umap; without TensorFlow it emits an ImportWarning that the suite's
# filterwarnings=error turns into a failure (same stand-in as task_executor_refactor/conftest.py).
sys.modules.setdefault("umap.parametric_umap", mock.MagicMock())
sys.modules.setdefault("umap", mock.MagicMock())

import extract_msg
import numpy as np
import pytest

from rag.utils.sparse_vector import TokenSparseEmbeddingModel

EMAIL_FIELDS = ["from", "to", "cc", "bcc", "date", "subject", "body", "attachments", "metadata"]
B18_MSG_HTML = "<p>Hello café</p>"
B19_DATE = "Thu, 01 Oct 2026 12:00:00 +0200"
B19_PDF = b"%PDF-1.4\n\x00\xff\xfe\x80binary"
B19_TEXTS = ["Alpha text about rivers.", "Beta text about floods."]


@pytest.fixture(autouse=True)
def _real_sparse_space():
    with mock.patch("rag.svr.task_executor_refactor.embedding_utils.get_sparse_embedding_model", return_value=TokenSparseEmbeddingModel()):
        yield


def run(coro):
    return asyncio.run(coro)


def dense_keys(row):
    return [k for k in row if k.startswith("q_") and k.endswith("_vec") and k != "q_sparse_vec"]


def b19_date():
    return datetime.datetime(2026, 10, 1, 12, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=2)))


def assert_stock_json(output):
    # api_utils replaces json.dumps process-wide once imported; the stock encoder is the real check
    json.JSONEncoder(ensure_ascii=False).encode(output)


# --- stand-ins -------------------------------------------------------------------------------------


class Dense:
    """Dense model stand-in: records every encode call; vector = [len(text), 1, 1, 1]."""

    max_length = 8192

    def __init__(self):
        self.calls = []

    def encode(self, texts):
        self.calls.append(list(texts))
        return np.array([[float(len(t)), 1.0, 1.0, 1.0] for t in texts], dtype=np.float32), len(texts)

    def supports_sparse(self):
        return False


class Limiter:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class RawPipeline:
    """Pipeline stand-in whose run() returns the given pipeline output itself."""

    output = None

    def __init__(self, *a, **k):
        pass

    async def run(self, **_k):
        return copy.deepcopy(RawPipeline.output)

    def __str__(self):
        return "pipeline"


class FakeClient:
    def __init__(self):
        self.calls = []

    def upsert(self, **kwargs):
        self.calls.append(("upsert", kwargs))


def qdrant_connection():
    """The fork's QdrantConnection.insert on a fake client (no network)."""
    from rag.utils.qdrant_conn import QdrantConnection

    class Conn(QdrantConnection):
        def __init__(self):
            self.client = FakeClient()
            self.logger = logging.getLogger("test.prodbug.email")

        def index_exist(self, index_name, dataset_id=None):
            return True

        def _ensure_sparse_schema(self, name):
            pass

        def _ensure_text_indexes(self, name):
            pass

        def _collection_has_text_lexical_vector(self, name):
            return True

        def _assert_text_lexical_ready(self, name):
            pass

        def _assert_text_lexical_writable(self, name):
            pass

        def _collection_dense_size(self, name):
            return 4

    return Conn()


def assert_inserts_with_vectors(rows):
    """Every row inserts through the fork's Qdrant writer and each point carries a dense vector."""
    conn = qdrant_connection()
    assert conn.insert(copy.deepcopy(rows), "ragflow_tenant1", "kb1") == []
    points = conn.client.calls[-1][1]["points"]
    assert len(points) == len(rows)
    assert all(p.vector for p in points)


def outcome():
    return SimpleNamespace(model=Dense(), progress=[], inserted=None, logged=0, metadata=[])


def refactored(output):
    """DataflowService.run_dataflow on the given pipeline output."""
    from rag.svr.task_executor_refactor import dataflow_service as dfs
    from rag.svr.task_executor_refactor.recording_context import NullRecordingContext

    res = outcome()
    ctx = SimpleNamespace(doc_id="d1", kb_id="kb1", tenant_id="t1", name="Book.pdf", id="t1", dataflow_id="flow",
                          task_type="dataflow", language="English", file=None, embed_limiter=Limiter(),
                          progress_cb=lambda **k: res.progress.append(k), has_canceled_func=lambda _id: False,
                          recording_context=NullRecordingContext(), write_interceptor=None)
    ds = dfs.DataflowService(ctx, embedding_batch_size=2, doc_bulk_size=4)

    def kb(cls, kb_id):
        return True, SimpleNamespace(embd_id="e@x@F", tenant_embd_id=None)

    class Bundle:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return res.model

        def __exit__(self, *exc):
            return False

    async def insert(self, task_id, tenant_id, kb_id, rows):
        res.inserted = rows
        return True

    def log(self, *a):
        res.logged += 1

    def metadata(self, doc_id, meta):
        res.metadata.append(meta)

    RawPipeline.output = output
    DS = dfs.DataflowService
    with mock.patch.object(DS, "_load_dsl", new=mock.AsyncMock(return_value=({}, "flow"))), \
            mock.patch.object(dfs, "Pipeline", RawPipeline), \
            mock.patch.object(DS, "_update_document_metadata", metadata), \
            mock.patch.object(DS, "_get_kb_by_id", classmethod(kb)), \
            mock.patch.object(dfs, "resolve_model_config", lambda *a, **k: {}), \
            mock.patch("api.db.services.llm_service.LLMBundle", Bundle), \
            mock.patch.object(DS, "_insert_chunks", insert), mock.patch.object(DS, "_record_pipeline_log", log), \
            mock.patch.object(dfs.DocumentService, "credit_task_chunks", lambda *a, **k: None):
        run(ds.run_dataflow())
    return res


def legacy(output):
    """The legacy run_dataflow (rag/svr/task_executor.py) on the given pipeline output."""
    from rag.svr import task_executor as te

    res = outcome()
    task = {"dataflow_id": "flow", "doc_id": "d1", "id": "t1", "kb_id": "kb1", "task_type": "dataflow",
            "tenant_id": "t1", "name": "Book.pdf", "language": "English"}

    def kb(kb_id):
        return True, SimpleNamespace(embd_id="e@x@F", tenant_embd_id=None)

    async def insert(task_id, tenant_id, kb_id, rows, callback, **_kw):
        res.inserted = rows
        return True

    def log(**_k):
        res.logged += 1

    meta = SimpleNamespace(document_metadata_lock=lambda _d: contextlib.nullcontext(),
                           get_document_metadata=lambda _d: {},
                           update_document_metadata=lambda _d, m: res.metadata.append(m) or True)
    RawPipeline.output = output
    with mock.patch("rag.flow.pipeline.Pipeline", RawPipeline), \
            mock.patch.object(te, "DocMetadataService", meta), \
            mock.patch("api.db.services.canvas_service.UserCanvasService.get_by_id",
                       lambda *_a: (True, SimpleNamespace(dsl="{}"))), \
            mock.patch.object(te, "KnowledgebaseService", SimpleNamespace(get_by_id=kb)), \
            mock.patch.object(te, "resolve_model_config", lambda *a, **k: {}), \
            mock.patch.object(te, "LLMBundle", lambda *a, **k: res.model), \
            mock.patch.object(te, "embed_limiter", Limiter()), \
            mock.patch.object(te, "set_progress", lambda _tid, **k: res.progress.append(k)), \
            mock.patch.object(te, "insert_chunks", insert), \
            mock.patch.object(te.PipelineOperationLogService, "create", log), \
            mock.patch.object(te.DocumentService, "credit_task_chunks", lambda *a, **k: None):
        run(_with_null_recording_context(te.run_dataflow, task))
    return res


async def _with_null_recording_context(fn, *args):
    """The legacy executor reads the task's recording context; bind a null one inside the run's own context copy
    so nothing leaks into other tests."""
    from rag.svr.task_executor_refactor.recording_context import NullRecordingContext, set_recording_context

    set_recording_context(NullRecordingContext())
    return await fn(*args)


EXECUTORS = [pytest.param(refactored, id="refactored"), pytest.param(legacy, id="legacy")]


def encoded(res):
    return [t for call in res.model.calls for t in call]


# --- RC-16: the toc extractor (B19 T1, T2) ---------------------------------------------------------


def extract_toc(toc):
    """Extractor._invoke with field_name "toc" and a stubbed _build_TOC returning `toc`."""
    from rag.flow.extractor import extractor as ex

    obj = ex.Extractor.__new__(ex.Extractor)
    obj._param = ex.ExtractorParam()
    obj._param.field_name = "toc"
    # the default user prompt "{sys.query}" reads one canvas variable: a string, so the chunks stay the input
    obj._canvas = SimpleNamespace(_doc_id="d1", get_variable_value=lambda _exp: "")
    obj.callback = lambda *a, **k: None
    out = {}
    obj.set_output = out.__setitem__
    chunks = [{"text": t} for t in B19_TEXTS]
    with mock.patch.object(ex.Extractor, "_build_TOC", mock.AsyncMock(return_value=toc)):
        run(obj._invoke(output_format="chunks", chunks=chunks))
    return out["chunks"]


def test_b19_t1_an_empty_toc_appends_no_chunk():
    """RC-16: an empty TOC (None from _build_TOC) must not append a None chunk."""
    assert [c["text"] for c in extract_toc(None)] == B19_TEXTS


@pytest.mark.parametrize("executor", EXECUTORS)
def test_b19_t1_an_extractor_last_without_toc_inserts(executor):
    """RC-16 end to end: a pipeline ending at the toc Extractor with no TOC still indexes its chunks in both
    executors (unfixed: the None chunk fails embedding, caught, no insert).

    Crosses the dataflow path (inv-185, not yet ported): it needs only the RC-16 extractor fix, since its rows are
    plain `chunks` with string text."""
    res = executor({"chunks": extract_toc(None)})
    assert res.inserted is not None, res.progress
    assert [r["content_with_weight"] for r in res.inserted] == B19_TEXTS
    assert encoded(res) == B19_TEXTS
    assert_inserts_with_vectors(res.inserted)


def test_b19_t2_a_toc_is_appended():
    """RC-16 (retained behaviour): a real TOC row is still appended after the chunks."""
    toc = {"id": "toc1", "text": "Beta text about floods.", "toc_kwd": "toc", "content_with_weight": "[]"}
    chunks = extract_toc(toc)
    assert ([c["text"] for c in chunks[:2]], chunks[2:]) == (B19_TEXTS, [toc])


# --- the email parser -------------------------------------------------------------------------------


def parse_email(name, blob, output_format="json", fields=EMAIL_FIELDS, stock_json=True):
    """The flow parser's email branch on `blob`, its outputs by name. The B19 pins also encode every json output
    with the stock encoder; the B18 pins (as in the lab) do not, so the executor half of E1 is reached."""
    from rag.flow.parser import parser as pa

    parser = pa.Parser.__new__(pa.Parser)
    parser._param = SimpleNamespace(setups={"email": {"output_format": output_format, "fields": list(fields)}})
    parser.callback = lambda *a, **k: None
    out = {}
    parser.set_output = out.__setitem__
    parser._email(name, blob)
    if output_format == "json" and stock_json:
        assert_stock_json(out["json"])
    return out


def single_part_eml(*, html=False, charset=None, body=""):
    """A single-part mail with raw 8-bit bytes (`body` encoded with `charset`, or gb2312 when undeclared)."""
    ctype = "text/html" if html else "text/plain"
    header = "Content-Type: %s%s\r\n" % (ctype, "; charset=%s" % charset if charset else "")
    return (b"From: a@example.org\r\nSubject: S\r\nMIME-Version: 1.0\r\n" + header.encode()
            + b"Content-Transfer-Encoding: 8bit\r\n\r\n" + body.encode(charset or "gb2312"))


def alternative_eml():
    msg = EmailMessage()
    msg["Subject"] = "S"
    msg.set_content("plain body")
    msg.add_alternative("<p>html body</p>", subtype="html")
    return msg


# B18 E4-E7 (RC-17): .eml body parts, fields: body


def test_b18_e4_a_text_plain_eml_with_a_declared_charset_is_decoded():
    """RC-17 (retained behaviour on a single-part mail): the declared charset decodes the body."""
    row = parse_email("m.eml", single_part_eml(charset="koi8-r", body="привет"), fields=["body"], stock_json=False)["json"][0]
    # the fallback chain would decode these bytes differently (gb2312 first): only the declared charset gives this
    assert (row["text"], row["text_html"]) == ("привет", "")


def test_b18_e5_a_text_html_eml_without_a_charset_is_decoded_by_the_fallback():
    """RC-17 (retained behaviour on a single-part mail): an undeclared charset falls back through the chain."""
    row = parse_email("m.eml", single_part_eml(html=True, body="<p>中文</p>"), fields=["body"], stock_json=False)["json"][0]
    assert (row["text"], row["text_html"]) == ("", "<p>中文</p>")


def test_b18_e6_a_multipart_alternative_eml_reads_its_parts():
    """RC-17: a multipart/alternative body is read from its parts (unfixed: None.decode on the outer message)."""
    row = parse_email("m.eml", alternative_eml().as_bytes(), fields=["body"], stock_json=False)["json"][0]
    assert (row["text"], row["text_html"]) == ("plain body\n", "<p>html body</p>\n")


def test_b18_e7_a_multipart_mixed_eml_reads_its_nested_alternative():
    """RC-17: a multipart/mixed mail reads the nested alternative's parts."""
    msg = alternative_eml()
    msg.add_attachment(b"\x00\x01", maintype="application", subtype="octet-stream", filename="a.bin")
    assert msg.get_content_type() == "multipart/mixed"
    row = parse_email("m.eml", msg.as_bytes(), fields=["body"], stock_json=False)["json"][0]
    assert (row["text"], row["text_html"]) == ("plain body\n", "<p>html body</p>\n")


# B18 E1-E3 (RC-14(b)): the .msg HTML bytes body, fields: body


def parse_msg_body(body, html_body, output_format="json"):
    """The .msg branch with an extract_msg.Message stand-in of the real types (body None or str, htmlBody bytes,
    date None, no attachments)."""
    msg = SimpleNamespace(sender="a@example.org", to="b@example.org", cc=None, bcc=None, date=None, subject="S",
                          messageId=None, inReplyTo=None, body=body, htmlBody=html_body, attachments=[])
    with mock.patch.object(extract_msg, "Message", lambda _blob: msg):
        return parse_email("m.msg", b"msg", output_format, fields=["body"], stock_json=False)


def test_b18_e1_a_msg_html_bytes_body_is_decoded():
    """RC-14(b): an empty plain body falls back to htmlBody, which extract_msg gives as bytes: it must be decoded."""
    row = parse_msg_body(None, B18_MSG_HTML.encode())["json"][0]
    assert row["text"] == B18_MSG_HTML


def test_b18_e2_a_msg_html_bytes_body_is_in_the_text_output():
    """RC-14(b): the text output keeps the decoded HTML body (unfixed: the bytes body is silently dropped)."""
    assert "text:%s\n" % B18_MSG_HTML in parse_msg_body(None, B18_MSG_HTML.encode(), "text")["text"]


def test_b18_e3_a_msg_str_body_is_unchanged():
    """RC-14(b) (retained behaviour): a str plain body is taken as is."""
    assert parse_msg_body("Plain body", B18_MSG_HTML.encode())["json"][0]["text"] == "Plain body"
    assert "text:Plain body\n" in parse_msg_body("Plain body", B18_MSG_HTML.encode(), "text")["text"]


@pytest.mark.parametrize("executor", EXECUTORS)
def test_b18_e1_a_msg_html_body_is_encoded_and_inserted(executor):
    """RC-14(b) end to end: the parser's .msg json row with an HTML-only body is encoded and inserted by both
    executors (unfixed: bytes text fails truncate, caught embedding error, no insert).

    Crosses the dataflow path (inv-185, not yet ported): it needs only the RC-14(b) parser fix, since the output is
    `json` (the RC-14(a) scalar normalization is not reached)."""
    try:
        rows = parse_msg_body(None, B18_MSG_HTML.encode())["json"]
    except Exception as error:  # the parser half of the defect; the executor half is the point here
        pytest.fail(f"the parser did not produce the json row: {error!r}")
    res = executor({"json": rows})
    assert res.inserted is not None, res.progress
    assert encoded(res) == [B18_MSG_HTML]
    assert [r["content_with_weight"] for r in res.inserted] == [B18_MSG_HTML]
    assert_inserts_with_vectors(res.inserted)


# B19 A1-A3, A7, D1 (RC-18 / RC-17): .eml through Parser._email with the default fields


def eml_attachments(attach, output_format="json"):
    msg = EmailMessage()
    msg["From"] = "a@example.org"
    msg["Subject"] = "S"
    msg.set_content("plain body")
    attach(msg)
    out = parse_email("m.eml", msg.as_bytes(), output_format)
    return out["json"][0]["attachments"] if output_format == "json" else out["text"]


def test_b19_a1_an_eml_text_attachment_with_a_declared_charset_is_decoded():
    """RC-18(a): a text attachment decodes with its declared charset. On the unfixed fork this mail (multipart/mixed)
    already fails on the RC-17 body read before the attachment is reached."""
    att = eml_attachments(lambda m: m.add_attachment("привет".encode("koi8-r"), maintype="text", subtype="plain",
                                                     filename="a.txt", params={"charset": "koi8-r"}))
    # the fallback chain would decode these bytes differently: only the declared charset gives this
    assert att == [{"filename": "a.txt", "payload": "привет"}]


def test_b19_a2_an_eml_text_attachment_without_a_charset_is_decoded():
    """RC-18(a): a text attachment without a declared charset decodes (unfixed: .decode(None) raises TypeError)."""
    att = eml_attachments(lambda m: m.add_attachment("café ü".encode(), maintype="text", subtype="plain",
                                                     filename="a.txt"))
    assert att == [{"filename": "a.txt", "payload": "café ü"}]


def test_b19_a3_an_eml_binary_attachment_keeps_its_filename_with_an_empty_payload():
    """RC-18(a): a binary attachment keeps its filename with payload "" (unfixed: the parse fails)."""
    def attach(m):
        m.add_attachment(B19_PDF, maintype="application", subtype="pdf", filename="a.pdf")
    assert eml_attachments(attach) == [{"filename": "a.pdf", "payload": ""}]
    assert eml_attachments(attach, "text").endswith("a.pdf:\n")


def test_b19_a7_an_eml_message_attachment_has_an_empty_payload():
    """RC-18(a): a message/rfc822 attachment (payload None) has payload "" (unfixed: AttributeError)."""
    inner = EmailMessage()
    inner["Subject"] = "Inner"
    inner.set_content("inner body")
    att = eml_attachments(lambda m: m.add_attachment(inner))
    assert [a["payload"] for a in att] == [""]


def test_b19_d1_an_empty_eml_body_is_an_empty_text():
    """RC-17/RC-18 (retained behaviour): an empty single-part body is an empty text, no attachments."""
    blob = (b"From: a@example.org\r\nSubject: S\r\nMIME-Version: 1.0\r\nContent-Type: text/plain; charset=utf-8\r\n"
            b"\r\n")
    row = parse_email("m.eml", blob)["json"][0]
    assert (row["text"], row["text_html"], row["attachments"]) == ("", "", [])


# B19 A4-A6, A8, M1-M3 (RC-18): .msg with an extract_msg.Message stand-in, default fields


def msg_stub(attachments=(), date=None):
    return SimpleNamespace(sender="a@example.org", to="b@example.org", cc=None, bcc=None, date=date, subject="S",
                           messageId=None, inReplyTo=None, body="Plain body", htmlBody=None,
                           attachments=list(attachments))


def parse_msg(msg, output_format="json"):
    with mock.patch.object(extract_msg, "Message", lambda _blob: msg):
        return parse_email("m.msg", b"msg", output_format)


def msg_attachments(*attachments, output_format="json"):
    out = parse_msg(msg_stub(attachments), output_format)
    return out["json"][0]["attachments"] if output_format == "json" else out["text"]


def test_b19_a4_a_msg_utf8_attachment_is_decoded():
    """RC-18(a) (retained behaviour): a UTF-8 .msg attachment is decoded."""
    att = msg_attachments(SimpleNamespace(name="a.txt", data="café ü".encode()))
    assert att == [{"filename": "a.txt", "payload": "café ü"}]


def test_b19_a5_a_msg_binary_attachment_keeps_its_filename_with_an_empty_payload():
    """RC-18(a): a binary .msg attachment keeps its filename with payload "" (unfixed: UnicodeDecodeError)."""
    t = SimpleNamespace(name="a.pdf", data=B19_PDF)
    assert msg_attachments(t) == [{"filename": "a.pdf", "payload": ""}]
    assert "a.pdf:\n" in msg_attachments(t, output_format="text")


def test_b19_a6_a_msg_attachment_whose_data_is_not_bytes_has_an_empty_payload():
    """RC-18(a): an embedded message (data is an MSGFile) or a missing data has payload "" (unfixed: AttributeError)."""
    # an embedded message's data is the message (an MSGFile); None only as a defensive stand-in
    embedded = extract_msg.Message.__new__(extract_msg.Message)
    att = msg_attachments(SimpleNamespace(name="inner.msg", data=embedded),
                          SimpleNamespace(name="missing.bin", data=None))
    assert att == [{"filename": "inner.msg", "payload": ""}, {"filename": "missing.bin", "payload": ""}]


def test_b19_a8_a_msg_web_attachment_keeps_its_filename_with_an_empty_payload():
    """RC-18(a): an Outlook web-reference attachment (WebAttachment.data raises NotImplementedError) keeps its
    filename with payload "" (unfixed: the parse fails)."""
    from extract_msg.attachments.web_att import WebAttachment

    # the real WebAttachment.data property (it raises NotImplementedError); only the name is a stand-in
    web = type("Web", (WebAttachment,), {"name": "cloud.pdf", "__init__": lambda self: None})()
    with pytest.raises(NotImplementedError):
        web.data
    assert msg_attachments(web) == [{"filename": "cloud.pdf", "payload": ""}]


def test_b19_m1_a_msg_date_is_rfc_2822_through_pipeline_run():
    """RC-18(b): the .msg date is the RFC 2822 string through the real Pipeline.run (File -> Parser), END callback
    included (unfixed: a datetime, which the stock JSON encoder rejects). Stand-ins for the log store, the blob, the
    image store and the task progress (no database)."""
    from rag.flow import pipeline as pl
    from rag.flow.parser import parser as pa

    email = {"suffix": ["eml", "msg"], "fields": EMAIL_FIELDS, "output_format": "json"}
    dsl = {"components": {
        "File": {"obj": {"component_name": "File", "params": {}}, "downstream": ["Parser:0"], "upstream": []},
        "Parser:0": {"obj": {"component_name": "Parser", "params": {"setups": {"email": email}}},
                     "downstream": [], "upstream": ["File"]}}, "path": []}

    class Logs:
        def __init__(self):
            self.store = {}

        def get(self, key):
            return self.store.get(key)

        def set_obj(self, key, value, _exp=None):
            self.store[key] = json.dumps(value)

    progress, msg = [], msg_stub(date=b19_date())
    with mock.patch.object(pl, "REDIS_CONN", Logs()), mock.patch.object(pl, "has_canceled", lambda _t: False), \
            mock.patch.object(pl.TaskService, "update_progress", lambda *a: progress.append(a)), \
            mock.patch.object(pa.FileService, "get_blob", lambda *_a: b"msg"), \
            mock.patch.object(pa.settings, "STORAGE_IMPL", SimpleNamespace(put=lambda *a, **k: None)), \
            mock.patch.object(extract_msg, "Message", lambda _blob: msg):
        pipeline = pl.Pipeline(dsl, tenant_id="t1", task_id="task1", flow_id="flow")
        out = run(pipeline.run(file=[{"name": "m.msg", "id": "f1", "created_by": "u1"}]))
    assert (pipeline.error, progress, pipeline.path) == ("", [], ["File", "Parser:0"])
    assert out["json"][0]["date"] == B19_DATE
    assert_stock_json(out["json"])


def test_b19_m2_a_msg_date_is_in_the_text_output():
    """RC-18(b): the text output carries the date line (unfixed: a datetime is not a str and is dropped)."""
    assert "date:%s\n" % B19_DATE in parse_msg(msg_stub(date=b19_date()), "text")["text"]


def test_b19_m3_a_msg_without_a_date_keeps_none():
    """RC-18(b) (retained behaviour): a .msg without a date keeps None."""
    assert parse_msg(msg_stub(date=None))["json"][0]["date"] is None
