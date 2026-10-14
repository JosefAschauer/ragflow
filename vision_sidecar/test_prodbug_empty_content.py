"""F-Q-21 (production bug register PB-3): rows whose embedding text is "None" (no questions, no label, empty content)
are excluded from text-collection similarity legs only, and blank-text rows are counted, never rewritten
(q1e3_prodbug_fix_plan.md §3.2-§3.4).

The vendored QdrantConnection runs against a fake client that captures every call (no network). The clause must be
byte-equal to testdata/fq21_unembedded_clause.json, the fixture the Go gateway and the comparison normaliser use;
E0 checks the bytes qdrant-client puts on the wire through a loopback HTTP server. Lab runtime only."""
import http.server
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
CLAUSE = (HERE / "testdata" / "fq21_unembedded_clause.json").read_text()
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
        from rag.utils import qdrant_conn
        from common.doc_store import doc_store_base as base
        _FORK = SimpleNamespace(q=qdrant_conn, base=base)
    return _FORK


class FakeClient:
    def __init__(self, points=()):
        self.calls = []
        self.points = list(points)

    def query_points(self, **kwargs):
        self.calls.append(("query_points", kwargs))
        return SimpleNamespace(points=list(self.points))

    def scroll(self, **kwargs):
        self.calls.append(("scroll", kwargs))
        return list(self.points), None


def connection(points=()):
    f = fork()

    class Conn(f.q.QdrantConnection):
        def __init__(self):
            self.client = FakeClient(points)
            self.logger = __import__("logging").getLogger("test.qdrant")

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

    return Conn()


def point(pid, **payload):
    return SimpleNamespace(id=pid, payload=dict({"kb_id": "kb1", "id": pid}, **payload), score=0.5, vector=None)


def dumped(flt):
    return None if flt is None else flt.model_dump(exclude_none=True)


def clause():
    return json.loads(CLAUSE)


def must_not(flt):
    return (dumped(flt) or {}).get("must_not") or []


def dense():
    return fork().base.MatchDenseExpr("q_4_vec", [0.1, 0.2, 0.3, 0.4], "float", "cosine", 10, {"similarity": 0.2})


def sparse(name="sparse"):
    return fork().base.MatchSparseExpr(name, fork().base.SparseVector([1, 2], [0.5, 0.5]), "dot", 10)


def search(conn, index, exprs, condition=None):
    return conn.search(["content_with_weight"], [], dict(condition or {"available_int": 1}), exprs,
                       fork().base.OrderByExpr(), 0, 10, index, ["kb1"])


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class UnembeddedTextTests(unittest.TestCase):
    def test_e0_qdrant_client_sends_exactly_the_fixture(self):
        f = fork()
        bodies = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                bodies.append(self.rfile.read(int(self.headers.get("content-length", 0))).decode())
                out = json.dumps({"result": {"points": []}, "status": "ok", "time": 0}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            from qdrant_client import QdrantClient, models
            client = QdrantClient(url="http://127.0.0.1:%d" % server.server_port, prefer_grpc=False,
                                  check_compatibility=False)
            client.query_points(collection_name="x", query=[0.1], using="dense", limit=1,
                                query_filter=models.Filter(must_not=[f.q.unembedded_text_filter()]))
        finally:
            server.shutdown()
        self.assertIn('"must_not":[' + CLAUSE + "]", bodies[-1])

    def test_e1_hybrid_text_search_carries_the_clause_on_both_prefetches(self):
        conn = connection()
        search(conn, TEXT, [dense(), sparse()])
        name, kwargs = conn.client.calls[-1]
        self.assertEqual(name, "query_points")
        for prefetch in kwargs["prefetch"]:
            clauses = must_not(prefetch.filter)
            self.assertIn(clause(), clauses)
            self.assertIn({"key": "available_int", "range": {"lt": 1.0}}, clauses)

    def test_e2_dense_only_text_search_carries_the_clause(self):
        conn = connection()
        search(conn, TEXT, [dense()])
        name, kwargs = conn.client.calls[-1]
        self.assertEqual(must_not(kwargs["query_filter"]).count(clause()), 1)

    def test_e3_vision_search_does_not(self):
        conn = connection()
        search(conn, VISION, [dense()])
        flt = dumped(conn.client.calls[-1][1]["query_filter"])
        self.assertNotIn(clause(), must_not(conn.client.calls[-1][1]["query_filter"]))
        self.assertIn("vision_context_only_b", json.dumps(flt))

    def test_e4_scrolls_and_by_id_reads_do_not(self):
        conn = connection()
        search(conn, TEXT, [])
        search(conn, TEXT, [], {"id": ["c1", "c2"], "available_int": 1})
        search(conn, TEXT, [], {"doc_id": ["d1"], "available_int": 1})
        self.assertEqual([c[0] for c in conn.client.calls], ["scroll"] * 3)
        for _, kwargs in conn.client.calls:
            self.assertNotIn(clause(), must_not(kwargs["scroll_filter"]))

    def test_e5_metadata_index_does_not(self):
        conn = connection()
        search(conn, META, [dense()], {})
        _, kwargs = conn.client.calls[-1]
        self.assertNotIn(clause(), must_not(kwargs.get("query_filter")))

    def test_e6_the_in_memory_check_mirrors_the_store(self):
        q = fork().q
        cond = {q.UNEMBEDDED_TEXT_CONDITION: True}
        self.assertFalse(q.QdrantConnection._matches_condition("a", {"content_with_weight": ""}, cond))
        self.assertFalse(q.QdrantConnection._matches_condition(
            "a", {"content_with_weight": "", "question_kwd": [], "artifact_label": ""}, cond))
        for payload in ({"content_with_weight": "", "question_kwd": ["what is shown?"]},
                        # an empty-string question_kwd is a value for IsEmptyCondition: the store keeps the row,
                        # so memory must keep it too (fix round 1, R8)
                        {"content_with_weight": "", "question_kwd": ""},
                        {"content_with_weight": "", "artifact_label": "Figure 1"},
                        {"content_with_weight": "text"}, {"content_with_weight": "  \n"}):
            self.assertTrue(q.QdrantConnection._matches_condition("a", payload, cond), payload)
        # A store that ignored the clause: the returned row is still dropped.
        conn = connection([point("p1", content_with_weight=""), point("p2", content_with_weight="kept")])
        res = search(conn, TEXT, [dense()])
        self.assertEqual([h["_id"] for h in res["hits"]["hits"]], ["p2"])

    def test_e7_blank_text_rows_are_counted_never_rewritten(self):
        q = fork().q
        conn = connection()
        rows = [{"content_with_weight": ""}, {"content_with_weight": "  \n"},
                {"content_with_weight": "\n</td>\n</tr></table>"}, {"content_with_weight": "text"},
                {"content_with_weight": "", "question_kwd": ["q"]}]
        before = json.dumps(rows)
        with self.assertLogs("test.qdrant", level="INFO") as logs:
            counts = conn._log_blank_text_rows("insert", TEXT, rows)
        self.assertEqual(counts, {"unembedded": 1, "whitespace": 1, "markup_only": 1})
        self.assertIn("unembedded=1 whitespace=1 markup_only=1", logs.records[0].getMessage())
        self.assertEqual(json.dumps(rows), before)
        self.assertEqual(conn._log_blank_text_rows("insert", VISION, rows), {"unembedded": 0, "whitespace": 0,
                                                                              "markup_only": 0})
        # insert() and update() count on the way through and pass the bytes on unchanged.
        made = []
        with mock.patch.object(type(conn), "_make_point", lambda self, name, doc, kb, include_text_lexical=True:
                               made.append(doc) or (None, None, {"id": 1, "payload": doc})), \
                mock.patch.object(type(conn), "_assert_text_lexical_writable", lambda self, name: None), \
                mock.patch.object(conn.client, "upsert", create=True, new=lambda **kw: None), \
                mock.patch.object(type(conn), "_log_blank_text_rows", wraps=conn._log_blank_text_rows) as spy:
            conn.insert([{"content_with_weight": "  \n"}], TEXT, "kb1")
        self.assertEqual(made[0]["content_with_weight"], "  \n")
        self.assertEqual(spy.call_args.args[:2], ("insert", TEXT))

        class Stop(Exception):
            pass

        def stop(self, name):
            raise Stop()
        # an update carries only the changed fields: blank new content is logged by its content alone, never as
        # unembedded (the stored questions and label are unknown; fix round 1, R10)
        for content, kind in (("", "content_cleared"), (" ", "whitespace"), ("<br>", "markup_only"), ("x", None)):
            with mock.patch.object(type(conn), "_assert_text_lexical_writable", stop), \
                    mock.patch.object(type(conn), "_log_cleared_content", wraps=conn._log_cleared_content) as spy:
                with self.assertRaises(Stop):
                    conn.update({"id": "c1"}, {"content_with_weight": content}, TEXT, "kb1")
            self.assertEqual(spy.call_args.args, (TEXT, content))
            self.assertEqual(conn._log_cleared_content(TEXT, content), kind)
        with self.assertLogs("test.qdrant", level="INFO") as logs:
            conn._log_cleared_content(TEXT, "")
        self.assertIn("content_cleared", logs.records[0].getMessage())
        self.assertNotIn("unembedded", logs.records[0].getMessage())
        self.assertIsNone(conn._log_cleared_content(VISION, ""))
        self.assertIsInstance(q.blank_text_class({"content_with_weight": "  "}), str)

    def test_e8_sparse_only_text_search_carries_the_clause(self):
        conn = connection()
        search(conn, TEXT, [sparse("text_lexical")])
        name, kwargs = conn.client.calls[-1]
        self.assertEqual(name, "query_points")
        self.assertEqual(kwargs["using"], "text_lexical")
        self.assertIn(clause(), must_not(kwargs["query_filter"]))


if __name__ == "__main__":
    unittest.main()
