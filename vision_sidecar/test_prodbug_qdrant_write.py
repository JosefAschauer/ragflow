"""F-Q-21 remedy B (production bug register PB-3), pins B0, B5 and B6 (fq21_remedy_b_plan.md §4, Q3, Q4).

A tokenized chunk row (`content_with_weight` and `content_ltks` both strings) whose `chunk_embedding_text` is empty
carries no text similarity vector: `_make_point` writes it with `vector={}` and the lexical marker and refuses a row
that carries a dense or sparse vector anyway (`unexpected_text_vector`, the whole batch fails); every other row
without a dense vector keeps `missing_dense_vector`. `update()` rewrites the vectors when a chunk row gains or loses
evidence text and no longer fabricates a dense vector in a text collection. B0 checks the bytes qdrant-client puts
on the wire for such a point through a loopback HTTP server.

The vendored QdrantConnection runs against a fake client that captures every call (no network). Lab runtime only."""
import copy
import http.server
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
TEXT = "ragflow_tenant1"
VISION = "ragflow_tenant1_kb1_vision"
META = "ragflow_doc_meta_tenant1"
_FORK = None


def fork():
    global _FORK
    if _FORK is None:
        cwd = os.getcwd()
        sys.path.insert(0, str(HERE))
        import canonical_bootstrap as b
        b.write_inert_config()
        b.load_query_modules()
        os.chdir(cwd)
        import nltk
        for path in ("/lab-assets/nltk_data", "/lab-assets/ragflow_deps/nltk_data"):
            if path not in nltk.data.path:
                nltk.data.path.append(path)
        from rag.utils import qdrant_conn, text_lexical
        _FORK = SimpleNamespace(q=qdrant_conn, lex=text_lexical)
    return _FORK


class FakeClient:
    def __init__(self):
        self.calls = []

    def upsert(self, **kwargs):
        self.calls.append(("upsert", kwargs))

    def overwrite_payload(self, **kwargs):
        self.calls.append(("overwrite_payload", kwargs))


def connection(points=()):
    f = fork()

    class Conn(f.q.QdrantConnection):
        def __init__(self):
            self.client = FakeClient()
            self.logger = __import__("logging").getLogger("test.qdrant.write")
            self.stored = list(points)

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

        def _scroll_points(self, index_name, condition, fields, with_vectors):
            return copy.deepcopy(self.stored)

    return Conn()


DENSE = [0.1, 0.2, 0.3, 0.4]
SPARSE = {"indices": [3, 7], "values": [0.5, 0.25]}


def row(**fields):
    base = {"id": "c1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "Real text.",
            "content_ltks": "real text", "title_tks": "book"}
    base.update(fields)
    return {k: v for k, v in base.items() if v is not None}


def blank(**fields):
    return row(content_with_weight="<table><tr><td> </td></tr></table>", content_ltks="", **fields)


def make(conn, doc, index=TEXT, lexical=True):
    return conn._make_point(index, copy.deepcopy(doc), "kb1", include_text_lexical=lexical)[2]


def stored(pid="c1", vector=None, **payload):
    base = dict({"kb_id": "kb1", "id": pid, "doc_id": "d1", "docnm_kwd": "Book.pdf"}, **payload)
    return SimpleNamespace(id=pid, payload=base, vector=vector if vector is not None else {})


def full_vectors():
    f = fork()
    sparse = f.q.models.SparseVector(indices=[3, 7], values=[0.5, 0.25])
    return {"dense": list(DENSE), "sparse": sparse, "text_lexical": sparse}


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class B0WireTests(unittest.TestCase):
    def test_b0_qdrant_client_sends_an_empty_vector_object_and_the_marker(self):
        f = fork()
        conn = connection()
        point = make(conn, blank())
        bodies = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_PUT(self):
                bodies.append(self.rfile.read(int(self.headers.get("content-length", 0))).decode())
                out = json.dumps({"result": {"operation_id": 1, "status": "completed"}, "status": "ok",
                                  "time": 0}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_POST = do_PUT

            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            from qdrant_client import QdrantClient
            client = QdrantClient(url="http://127.0.0.1:%d" % server.server_port, prefer_grpc=False,
                                  check_compatibility=False)
            client.upsert(collection_name="x", points=[point], wait=True)
        finally:
            server.shutdown()
        body = json.loads(bodies[-1])
        self.assertEqual(body["points"][0]["vector"], {})
        self.assertEqual(body["points"][0]["payload"][f.lex.TEXT_LEXICAL_GENERATION_FIELD],
                         f.lex.TEXT_LEXICAL_GENERATION)


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class B5MakePointTests(unittest.TestCase):
    def test_b5_a_chunk_row_without_evidence_text_has_no_vectors_and_the_marker(self):
        f = fork()
        conn = connection()
        for doc in (blank(), row(content_with_weight="", content_ltks=""), row(content_with_weight="  \n"),
                    blank(question_kwd=["", "<br>"]), blank(artifact_label="")):
            point = make(conn, doc)
            self.assertEqual(point.vector, {}, doc)
            self.assertEqual(point.payload[f.lex.TEXT_LEXICAL_GENERATION_FIELD], f.lex.TEXT_LEXICAL_GENERATION)
            self.assertEqual(point.payload["content_with_weight"], doc["content_with_weight"])
        # include_text_lexical=False (collection created by this insert): no marker, still no vectors
        point = make(conn, blank(), lexical=False)
        self.assertEqual(point.vector, {})
        self.assertNotIn(f.lex.TEXT_LEXICAL_GENERATION_FIELD, point.payload)

    def test_b5_evidence_text_without_dense_is_missing_dense_vector(self):
        conn = connection()
        for doc in (row(), blank(question_kwd=["What is shown?"]), blank(artifact_label="Figure 1")):
            with self.assertRaisesRegex(ValueError, "missing_dense_vector"):
                make(conn, doc)

    def test_b5_vectors_on_a_row_without_evidence_text_are_refused(self):
        conn = connection()
        with self.assertRaisesRegex(ValueError, "unexpected_text_vector"):
            make(conn, blank(q_4_vec=list(DENSE)))
        with self.assertRaisesRegex(ValueError, "unexpected_text_vector"):
            make(conn, blank(q_sparse_vec=dict(SPARSE)))
        # the whole batch fails
        errors = conn.insert([row(q_4_vec=list(DENSE)), blank(q_4_vec=list(DENSE))], TEXT, "kb1")
        self.assertTrue(errors and "unexpected_text_vector" in errors[0])
        self.assertEqual(conn.client.calls, [])

    def test_b5_rows_that_are_not_chunk_rows_keep_missing_dense_vector(self):
        conn = connection()
        # F9 shapes: build meta, deletion meta, dataset_graph meta, the wiki map-state marker, the wiki ES row
        for doc in ({"id": "m1", "knowledge_graph_kwd": "kg_build_meta", "build_timestamp_flt": 1.0},
                    {"id": "m2", "knowledge_graph_kwd": "doc_deleted", "deleted_doc_id": "d1"},
                    {"id": "m3", "knowledge_graph_kwd": "dataset_graph", "compile_kwd": "x"},
                    {"id": "m4", "content_with_weight": "{}", "wiki_kwd": "map_state"},
                    {"id": "m5", "content_with_weight": "", "wiki_commit_kwd": "content"}):
            with self.assertRaisesRegex(ValueError, "missing_dense_vector"):
                make(conn, doc)

    def test_pb4_compiled_rows_are_not_chunk_rows(self):
        # PB-4 (fork 109e9bfbf): a compiled row (compile_kwd) that carries content_ltks without evidence text is
        # refused without a dense vector like any non-chunk row, never written with vector={}
        conn = connection()
        for kind in ("wiki_page", "skill"):
            with self.assertRaisesRegex(ValueError, "missing_dense_vector"):
                make(conn, {"id": "w1", "content_with_weight": "", "content_ltks": "", "compile_kwd": kind})
        point = make(conn, {"id": "w2", "content_with_weight": "", "content_ltks": "", "compile_kwd": "wiki_page",
                            "q_4_vec": list(DENSE)})
        self.assertEqual(point.vector["dense"], DENSE)

    def test_b5_checkpoint_vision_and_metadata_are_unchanged(self):
        f = fork()
        conn = connection()
        checkpoint = make(conn, {"id": "g1", "knowledge_graph_kwd": "graph", "available_int": 0,
                                 "content_with_weight": "{}"})
        self.assertEqual(checkpoint.vector["dense"], [0.0] * 4)
        meta = make(conn, {"id": "x1", "meta_fields": {}}, index=META)
        self.assertEqual(meta.vector, {"dense": [0.0]})
        vision = make(conn, blank(**{f.q.VISION_DENSE_VECTOR_FIELD: [0.1, 0.2],
                                     f.q.VISION_LATE_VECTOR_FIELD: [[0.1, 0.2]]}), index=VISION)
        self.assertIn(f.q.VISION_DENSE_VECTOR_NAME, vision.vector)
        with self.assertRaisesRegex(ValueError, "missing_vision_vector"):
            make(conn, blank(), index=VISION)

    def test_b5_a_row_with_evidence_text_keeps_all_three_vectors(self):
        f = fork()
        point = make(connection(), row(q_4_vec=list(DENSE), q_sparse_vec=dict(SPARSE)))
        self.assertEqual(set(point.vector), {"dense", "sparse", f.lex.TEXT_LEXICAL_VECTOR_NAME})

    def test_b5_a_batch_with_a_row_without_evidence_text_inserts_and_logs_once(self):
        conn = connection()
        with self.assertLogs("test.qdrant.write", level="INFO") as logs:
            errors = conn.insert([row(q_4_vec=list(DENSE)), blank()], TEXT, "kb1")
        self.assertEqual(errors, [])
        name, kwargs = conn.client.calls[-1]
        self.assertEqual(name, "upsert")
        self.assertEqual([p.vector == {} for p in kwargs["points"]], [False, True])
        self.assertEqual(len(logs.records), 1)
        self.assertIn("without text vectors=1", logs.records[0].getMessage())


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class B6UpdateTests(unittest.TestCase):
    def written(self, conn):
        upserts = [kw["points"] for name, kw in conn.client.calls if name == "upsert"]
        return upserts[-1][0] if upserts else None

    def test_b6_a_blank_edit_writes_no_vectors(self):
        f = fork()
        conn = connection([stored(vector=full_vectors(), content_with_weight="Real text.", content_ltks="real text")])
        self.assertTrue(conn.update({"id": "c1"}, {"content_with_weight": "<br>", "content_ltks": ""}, TEXT, "kb1"))
        point = self.written(conn)
        self.assertEqual(point.vector, {})
        self.assertEqual(point.payload[f.lex.TEXT_LEXICAL_GENERATION_FIELD], f.lex.TEXT_LEXICAL_GENERATION)

    def test_b6_a_blank_edit_with_vectors_fails(self):
        conn = connection([stored(vector=full_vectors(), content_with_weight="Real text.", content_ltks="real text")])
        with self.assertLogs("test.qdrant.write", level="ERROR") as logs:
            ok = conn.update({"id": "c1"}, {"content_with_weight": "<br>", "content_ltks": "", "q_4_vec": DENSE},
                             TEXT, "kb1")
        self.assertFalse(ok)
        self.assertIn("unexpected_text_vector", logs.output[0])
        self.assertEqual(conn.client.calls, [])

    def test_b6_unblank_with_a_patch_writes_three_vectors(self):
        f = fork()
        conn = connection([stored(content_with_weight="<br>", content_ltks="")])
        self.assertTrue(conn.update({"id": "c1"}, {"content_with_weight": "New text.", "content_ltks": "new text",
                                                   "q_4_vec": DENSE, "q_sparse_vec": SPARSE}, TEXT, "kb1"))
        self.assertEqual(set(self.written(conn).vector), {"dense", "sparse", f.lex.TEXT_LEXICAL_VECTOR_NAME})
        # a dense-only patch (no sparse model) gets the shape _make_point writes: an empty sparse vector
        conn = connection([stored(content_with_weight="<br>", content_ltks="")])
        self.assertTrue(conn.update({"id": "c1"}, {"content_with_weight": "New text.", "content_ltks": "new text",
                                                   "q_4_vec": DENSE}, TEXT, "kb1"))
        vector = self.written(conn).vector
        self.assertEqual(set(vector), {"dense", "sparse", f.lex.TEXT_LEXICAL_VECTOR_NAME})
        self.assertEqual(list(vector["sparse"].indices), [])
        made = make(conn, row(content_with_weight="New text.", content_ltks="new text", q_4_vec=list(DENSE))).vector
        self.assertEqual({k: vector[k] for k in ("dense", "sparse")}, {k: made[k] for k in ("dense", "sparse")})

    def test_b6_a_non_chunk_text_row_rewritten_without_sparse_gets_the_insert_shape(self):
        # 579a3348a: a non-chunk text row (no content_ltks) whose stored sparse vector is absent is rewritten with an
        # empty sparse vector, the shape _make_point writes (the Go gateway admits all three names or none)
        f = fork()
        stored_vectors = {"dense": list(DENSE), "text_lexical": f.q.models.SparseVector(indices=[3], values=[1.0])}
        conn = connection([stored(vector=stored_vectors, knowledge_graph_kwd="entity", content_with_weight="{}")])
        self.assertTrue(conn.update({"id": "c1"}, {"q_4_vec": [0.4, 0.3, 0.2, 0.1]}, TEXT, "kb1"))
        vector = self.written(conn).vector
        self.assertEqual(set(vector), {"dense", "sparse", f.lex.TEXT_LEXICAL_VECTOR_NAME})
        self.assertEqual(list(vector["sparse"].indices), [])

    def test_b6_unblank_without_a_patch_fails(self):
        conn = connection([stored(content_with_weight="<br>", content_ltks="")])
        self.assertFalse(conn.update({"id": "c1"}, {"content_with_weight": "New text.", "content_ltks": "new text"},
                                     TEXT, "kb1"))
        self.assertEqual(conn.client.calls, [])

    def test_b6_a_question_only_flip_takes_the_vector_branch(self):
        f = fork()
        conn = connection([stored(vector=full_vectors(), content_with_weight="<br>", content_ltks="",
                                  question_kwd=["Why?"])])
        with self.assertLogs("test.qdrant.write", level="INFO") as logs:
            self.assertTrue(conn.update({"id": "c1"}, {"question_kwd": []}, TEXT, "kb1"))
        self.assertEqual(self.written(conn).vector, {})
        self.assertIn("lost evidence text=1", logs.records[-1].getMessage())
        conn = connection([stored(content_with_weight="<br>", content_ltks="")])
        self.assertTrue(conn.update({"id": "c1"}, {"question_kwd": ["Why?"], "q_4_vec": DENSE}, TEXT, "kb1"))
        self.assertIn(f.lex.TEXT_LEXICAL_VECTOR_NAME, self.written(conn).vector)
        self.assertEqual(self.written(conn).vector["dense"], DENSE)

    def test_b6_a_payload_only_edit_of_a_row_without_text_stays_payload_only(self):
        conn = connection([stored(content_with_weight="<br>", content_ltks="")])
        self.assertTrue(conn.update({"id": "c1"}, {"available_int": 0}, TEXT, "kb1"))
        self.assertEqual([name for name, _ in conn.client.calls], ["overwrite_payload"])

    def test_b6_non_chunk_rows_keep_todays_behaviour_without_a_fabricated_vector(self):
        # a meta row (no content_ltks) is not a chunk row: no flip logic, and no _metadata_vector() in a text
        # collection, so a vector rewrite without a dense vector fails with missing_dense_vector
        conn = connection([stored(knowledge_graph_kwd="kg_build_meta", build_timestamp_flt=1.0)])
        self.assertTrue(conn.update({"id": "c1"}, {"build_timestamp_flt": 2.0}, TEXT, "kb1"))
        self.assertEqual([name for name, _ in conn.client.calls], ["overwrite_payload"])
        conn = connection([stored(knowledge_graph_kwd="kg_build_meta", content_with_weight="")])
        with self.assertLogs("test.qdrant.write", level="ERROR") as logs:
            self.assertFalse(conn.update({"id": "c1"}, {"content_with_weight": "x", "q_sparse_vec": SPARSE},
                                         TEXT, "kb1"))
        self.assertIn("missing_dense_vector", logs.output[0])
        # a non-chunk row (content without content_ltks) blanked with a vector patch keeps its vectors: no
        # unexpected_text_vector, never written as {}
        conn = connection([stored(vector=full_vectors(), content_with_weight="x")])
        self.assertTrue(conn.update({"id": "c1"}, {"content_with_weight": "", "q_4_vec": DENSE}, TEXT, "kb1"))
        self.assertEqual(self.written(conn).vector["dense"], DENSE)
        # the metadata index keeps its one-dimensional vector
        conn = connection([stored(vector={}, meta_fields={})])
        self.assertTrue(conn.update({"id": "c1"}, {"q_4_vec": [0.5]}, META, "kb1"))
        self.assertEqual(self.written(conn).vector, {"dense": [0.5]})

    def test_pb4_wiki_page_edit_clear_refill_keeps_its_dense_vector(self):
        # PB-4 (fork 109e9bfbf): update_wiki_page writes content_with_weight into a wiki page row (which carries
        # content_ltks) without re-embedding it. Each write is stored back, so every step sees the previous result:
        # clearing the page must not drop its vectors, and the refill after it must still succeed.
        conn = connection([stored(vector=full_vectors(), compile_kwd="wiki_page", content_with_weight="Old page.",
                                  content_ltks="old page")])

        def upsert(**kwargs):
            conn.client.calls.append(("upsert", kwargs))
            (point,) = kwargs["points"]
            conn.stored[0] = SimpleNamespace(id=conn.stored[0].id, payload=copy.deepcopy(point.payload),
                                             vector=copy.deepcopy(point.vector))

        def overwrite_payload(**kwargs):
            conn.client.calls.append(("overwrite_payload", kwargs))
            conn.stored[0].payload = copy.deepcopy(kwargs["payload"])
        conn.client.upsert, conn.client.overwrite_payload = upsert, overwrite_payload
        for content in ("New page text.", "", "Refilled page."):
            self.assertTrue(conn.update({"id": "c1"}, {"content_with_weight": content}, TEXT, "kb1"), content)
            self.assertEqual(conn.stored[0].payload["content_with_weight"], content)
            self.assertEqual(conn.stored[0].vector.get("dense"), DENSE, content)


if __name__ == "__main__":
    unittest.main()
