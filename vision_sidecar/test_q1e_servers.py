"""Gate Q1 slice Q1-e1 oracle servers (harness/q1e_qdrant_proxy.py, harness/q1e_model_server.py, harness/q1e_common.py).

Pins: the `ro` admit rule (every write route refused and never forwarded, every listed read admitted, the canned
answers), keying (empty-body GETs on different paths, repeats in recorded order, past-count and unknown failures),
the R9 exact transform at every prefetch depth and in the top-level params, and the case windows (traffic outside a
window fails; one closing owner; generation tokens; occurrence records instead of a retry verdict). Standard library
only; loopback servers, so it runs under --network none.
"""
import email.message
import http.client
import io
import json
import os
import re
import socket
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "harness"))
import q1e_common as qc  # noqa: E402
import q1e_model_server as qm  # noqa: E402
import q1e_qdrant_proxy as qp  # noqa: E402


class FakeUpstream:
    """Records every request; answers {"n": <count>, "upstream": label, "method", "path", "body"} so repeats differ."""

    def __init__(self, label="upstream"):
        self.requests, self.label = [], label
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                outer.requests.append((self.command, self.path, body, dict(self.headers.items())))
                answer = json.dumps({"n": len(outer.requests), "upstream": outer.label, "method": self.command, "path": self.path,
                                     "body": body.decode("utf-8", "replace")}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _serve

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def call(port, method, path, body=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), method=method, data=data,
                                     headers={"Content-Type": "application/json"} if data is not None else {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers.items()), err.read()


class Harness(unittest.TestCase):
    """A server under test on ephemeral loopback ports with a fresh store root."""

    def setUp(self):
        self.upstream = FakeUpstream()
        self.root = tempfile.mkdtemp(prefix="q1e-test-")
        self.logs = []
        self.servers = []

    def tearDown(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()
        self.upstream.close()

    def start(self, core, endpoints):
        self.core = core
        self.servers = qc.serve(core, [(e, "127.0.0.1", 0) for e in endpoints], 0)
        self.ports = {e: s.server_address[1] for e, s in zip(endpoints, self.servers)}
        self.control = self.servers[-1].server_address[1]

    def ctl(self, method, path, doc=None):
        status, _, body = call(self.control, method, path, doc)
        return status, json.loads(body)

    def mode(self, doc):
        status, answer = self.ctl("PUT", "/_q1e/mode", doc)
        self.assertEqual(status, 200, answer)

    def begin(self, case):
        status, answer = self.ctl("POST", "/_q1e/begin", {"case": case})
        self.assertEqual((status, answer.get("ack")), (200, case), answer)

    def end(self, case):
        return self.end_full(case)["summary"]

    def end_full(self, case):
        status, answer = self.ctl("POST", "/_q1e/end", {"case": case})
        self.assertEqual(status, 200, answer)
        return answer

    def stored(self, store, case):
        with open(os.path.join(self.root, store, case + ".json"), encoding="utf-8") as stream:
            return json.load(stream)


class ProxyHarness(Harness):
    def setUp(self):
        super().setUp()
        self.start(qp.build_core(self.root, self.upstream.url, log=self.logs.append), [""])
        self.port = self.ports[""]


C = "ragflow_abc123_vision"
READS = [("GET", "/", None), ("GET", "/collections", None), ("GET", "/collections/%s" % C, None),
         ("GET", "/collections/%s/exists" % C, None), ("POST", "/collections/%s/points/query" % C, {"limit": 3}),
         ("POST", "/collections/%s/points/scroll" % C, {"limit": 3}),
         ("POST", "/collections/%s/points" % C, {"ids": [1]})]
WRITES = [("PUT", "/collections/%s/points" % C, {"points": []}),
          ("POST", "/collections/%s/points/delete" % C, {"points": [1]}),
          ("POST", "/collections/%s/points/payload" % C, {"payload": {}, "points": [1]}),
          ("PUT", "/collections/%s/points/payload" % C, {"payload": {}, "points": [1]}),
          ("POST", "/collections/%s/points/payload/delete" % C, {"keys": ["a"], "points": [1]}),
          ("POST", "/collections/%s/points/payload/clear" % C, {"points": [1]}),
          ("POST", "/collections/%s/points/batch" % C, {"operations": []}),
          ("PUT", "/collections/%s/points/vectors" % C, {"points": []}),
          ("POST", "/collections/%s/points/vectors/delete" % C, {"points": [1], "vector": ["v"]}),
          ("DELETE", "/collections/%s" % C, None),
          ("PATCH", "/collections/%s" % C, {"optimizers_config": {}}),
          ("DELETE", "/collections/%s/index/content_with_weight" % C, None),
          ("POST", "/collections/aliases", {"actions": []}),
          ("POST", "/collections/%s/snapshots" % C, None),
          ("POST", "/collections/%s/points/search" % C, {"vector": [1.0], "limit": 1}),
          ("POST", "/collections/%s/points/count" % C, {"exact": True}),
          ("PUT", "/collections/%s/points?wait=true" % C, {"points": []}),
          ("POST", "/collections/../points", {"ids": [1]}),
          ("GET", "/collections/%s/../../snapshots" % C, None),
          ("GET", "/_q1e/state", None), ("PUT", "/_q1e/mode", {"qdrant": {"mode": "pass"}}),
          ("HEAD", "/collections", None)]


class AdmitRuleTests(ProxyHarness):
    def test_every_write_route_is_refused_and_never_forwarded(self):
        self.mode({"qdrant": {"mode": "pass"}})
        for method, path, body in WRITES:
            status, headers, _ = call(self.port, method, path, body)
            self.assertEqual(status, 403, (method, path))
            if method != "HEAD":
                self.assertEqual(headers.get(qc.FAILURE_HEADER), "refused", (method, path))
        self.assertEqual(self.upstream.requests, [])
        self.assertEqual(self.core.counts["refused"], len(WRITES))
        self.assertEqual(self.core.config["qdrant"]["mode"], "pass")  # the data port never reaches control

    def test_every_listed_read_is_admitted(self):
        self.mode({"qdrant": {"mode": "pass"}})
        for method, path, body in READS:
            status, _, answer = call(self.port, method, path, body)
            self.assertEqual(status, 200, (method, path))
            self.assertEqual(json.loads(answer)["path"], path)
        self.assertEqual([(m, p) for m, p, _, _ in self.upstream.requests], [(m, p) for m, p, _ in READS])
        self.assertEqual(self.core.counts["refused"], 0)

    def test_index_and_create_are_answered_locally(self):
        self.mode({"qdrant": {"mode": "record", "write": "P"}})
        self.begin("k1")
        index = {"field_name": "content_with_weight", "field_schema": {"type": "text"}}
        status, _, body = call(self.port, "PUT", "/collections/%s/index?wait=true" % C, index)
        self.assertEqual((status, body), (200, qp.INDEX_ANSWER))
        status, _, body = call(self.port, "PUT", "/collections/%s" % C, {"vectors": {}})
        self.assertEqual((status, body), (200, qp.CREATE_ANSWER))
        self.end("k1")
        self.assertEqual(self.upstream.requests, [])
        self.assertEqual([e["source"] for e in self.stored("P", "k1")["entries"]], ["canned", "canned"])

    def test_the_canned_index_answer_is_the_go_gateways_literal(self):
        gateway = Path(__file__).resolve().parent.parent / "internal" / "forkquery" / "gateway.go"
        if not gateway.is_file():
            self.skipTest("internal/forkquery/gateway.go is not mounted (lab-runtime suite); host and mutation runs read it")
        source = gateway.read_text(encoding="utf-8")
        body = re.search(r"func \(g \*Gateway\) answerIndex\(.*?\n}\n", source, re.S).group(0)
        literals = re.findall(r"w\.Write\(\[\]byte\(`([^`]*)`\)\)", body)
        self.assertEqual(literals, [qp.INDEX_ANSWER.decode()])

    def test_off_is_the_start_state(self):
        status, headers, _ = call(self.port, "GET", "/collections")
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (403, "refused"))
        self.assertEqual(self.upstream.requests, [])


class KeyingTests(ProxyHarness):
    def record(self, case, requests):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin(case)
        answers = [call(self.port, m, p, b)[2] for m, p, b in requests]
        self.end(case)
        return answers

    def replay(self, case, requests):
        self.mode({"qdrant": {"mode": "replay", "read": "L"}})
        self.begin(case)
        out = [call(self.port, m, p, b) for m, p, b in requests]
        return out, self.end(case)

    def test_empty_body_gets_on_different_paths_do_not_collide(self):
        reqs = [("GET", "/collections/%s" % C, None), ("GET", "/collections/%s/exists" % C, None),
                ("GET", "/collections", None)]
        recorded = self.record("k", reqs)
        before = len(self.upstream.requests)
        out, summary = self.replay("k", list(reversed(reqs)))
        self.assertEqual([b for _, _, b in out], list(reversed(recorded)))
        self.assertEqual(len(self.upstream.requests), before)
        self.assertEqual(summary["unconsumed"], [])

    def test_identical_requests_replay_in_recorded_order_then_fail_past_count(self):
        q = ("POST", "/collections/%s/points/query" % C, {"query": [0.1], "limit": 2})
        recorded = self.record("k", [q, q])
        self.assertNotEqual(recorded[0], recorded[1])
        out, summary = self.replay("k", [q, q, q])
        self.assertEqual([b for _, _, b in out[:2]], recorded)
        status, headers, body = out[2]
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "past_count"))
        self.assertNotEqual(body, b"")
        self.assertEqual(summary["counts"]["past_count"], 1)
        self.assertEqual(self.core.counts["past_count"], 1)

    def test_unknown_request_fails_loudly(self):
        self.record("k", [("POST", "/collections/%s/points/query" % C, {"limit": 2})])
        out, summary = self.replay("k", [("POST", "/collections/%s/points/query" % C, {"limit": 3}),
                                         ("POST", "/collections/%s/points/query?timeout=5" % C, {"limit": 2}),
                                         ("POST", "/collections/other/points/query", {"limit": 2})])
        self.assertEqual([(s, h.get(qc.FAILURE_HEADER)) for s, h, _ in out], [(500, "unknown")] * 3)
        self.assertEqual(summary["counts"]["unknown"], 3)
        self.assertEqual(len(summary["unconsumed"]), 1)

    def test_canonical_body_ignores_key_order_and_whitespace(self):
        path = "/collections/%s/points/scroll" % C
        recorded = self.record("k", [("POST", path, {"a": 1, "b": [1, 2]})])
        self.mode({"qdrant": {"mode": "replay", "read": "L"}})
        self.begin("k")
        status, _, body = call(self.port, "POST", path, raw=b'{ "b": [1, 2],\n "a": 1 }')
        self.end("k")
        self.assertEqual((status, body), (200, recorded[0]))

    def test_the_store_keeps_status_content_type_and_body(self):
        self.record("k", [("GET", "/collections", None)])
        entry = self.stored("L", "k")["entries"][0]
        self.assertEqual((entry["status"], entry["content_type"], entry["request"]), (200, "application/json", ""))
        self.assertEqual(json.loads(entry["response"])["path"], "/collections")


THREE_STAGE = {
    "query": [[0.1, 0.2]], "using": "vision_late", "limit": 10, "score_threshold": 0.2,
    "params": {"quantization": {"rescore": True, "oversampling": 2.0}},
    "prefetch": [
        {"query": [0.3], "using": "vision_pooled", "limit": 64,
         "prefetch": {"query": [0.4], "using": "vision_global", "limit": 512,
                      "filter": {"must": [{"key": "kb_id", "match": {"any": ["kb"]}}]}}},
        {"query": {"indices": [1], "values": [0.5]}, "using": "vision_sparse", "limit": 10,
         "filter": {"must": []}},
    ],
}


def every_node(body):
    """(depth, node) for the top level and every prefetch at every depth."""
    out = [(0, body)]

    def walk(node, depth):
        if isinstance(node, list):
            for item in node:
                walk(item, depth)
        elif isinstance(node, dict):
            out.append((depth, node))
            walk(node.get("prefetch"), depth + 1)
    walk(body.get("prefetch"), 1)
    return out


class ExactTransformTests(ProxyHarness):
    def test_transform_sets_exact_everywhere_and_keeps_the_rescore(self):
        out = qp.exact_body(THREE_STAGE)
        nodes = every_node(out)
        self.assertEqual(sorted({d for d, _ in nodes}), [0, 1, 2])
        self.assertEqual(len(nodes), 4)
        for depth, node in nodes:
            self.assertIs(node["params"]["exact"], True, depth)
        self.assertEqual(out["params"]["quantization"], {"rescore": True, "oversampling": 2.0})
        self.assertNotIn("params", THREE_STAGE["prefetch"][0])  # the argument stays untouched
        self.assertEqual(out["prefetch"][0]["prefetch"]["filter"], THREE_STAGE["prefetch"][0]["prefetch"]["filter"])

    def test_text_hybrid_and_bare_bodies(self):
        hybrid = {"query": {"fusion": "rrf"}, "limit": 5, "prefetch": [
            {"query": [0.1], "using": "dense", "limit": 5, "score_threshold": 0.1, "params": {"hnsw_ef": 64}},
            {"query": {"indices": [3], "values": [1.0]}, "using": "sparse", "limit": 5}]}
        out = qp.exact_body(hybrid)
        self.assertEqual([n["params"] for _, n in every_node(out)],
                         [{"exact": True}, {"hnsw_ef": 64, "exact": True}, {"exact": True}])
        self.assertEqual(qp.exact_body({"query": [0.1], "limit": 1, "params": None})["params"], {"exact": True})

    def test_proxy_stores_the_untouched_body_forwards_the_copy_and_keys_on_the_untouched(self):
        path = "/collections/%s/points/query" % C
        self.mode({"qdrant": {"mode": "record", "write": "L", "exact": True}})
        self.begin("k")
        call(self.port, "POST", path, THREE_STAGE)
        call(self.port, "POST", "/collections/%s/points/scroll" % C, {"limit": 1, "params": {"x": 1}})
        self.end("k")
        sent = json.loads(self.upstream.requests[0][2])
        self.assertTrue(all(node["params"]["exact"] is True for _, node in every_node(sent)))
        scroll_sent = json.loads(self.upstream.requests[1][2])
        self.assertEqual(scroll_sent, {"limit": 1, "params": {"x": 1}})
        entry, scroll = self.stored("L", "k")["entries"]
        self.assertEqual(json.loads(entry["request"]), THREE_STAGE)
        self.assertEqual(json.loads(entry["request_raw"]), THREE_STAGE)
        self.assertEqual(json.loads(entry["transformed"]), sent)
        self.assertNotIn("transformed", scroll)
        self.mode({"qdrant": {"mode": "replay", "read": "L"}})
        self.begin("k")
        status, _, _ = call(self.port, "POST", path, THREE_STAGE)
        self.end("k")
        self.assertEqual(status, 200)

    def test_an_internal_error_is_a_loud_failure_not_a_dropped_connection(self):
        self.mode({"qdrant": {"mode": "record", "write": "L", "exact": True}})
        self.begin("k")
        status, headers, body = call(self.port, "POST", "/collections/%s/points/query" % C, raw=b"not json")
        summary = self.end("k")
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "internal"))
        self.assertNotEqual(body, b"")
        self.assertEqual((self.core.counts["internal"], summary["counts"]["internal"]), (1, 1))
        self.assertEqual(self.upstream.requests, [])

    def test_without_exact_the_bytes_are_forwarded_unchanged(self):
        raw = b'{"limit": 1,  "query": [0.1]}'
        self.mode({"qdrant": {"mode": "pass"}})
        call(self.port, "POST", "/collections/%s/points/query" % C, raw=raw)
        self.assertEqual(self.upstream.requests[0][2], raw)


class WindowTests(ProxyHarness):
    def test_record_and_replay_outside_a_window_fail(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        status, headers, _ = call(self.port, "GET", "/collections")
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "outside_window"))
        self.begin("k")
        call(self.port, "GET", "/collections")
        self.end("k")
        status, headers, _ = call(self.port, "GET", "/collections")
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "outside_window"))
        self.mode({"qdrant": {"mode": "replay", "read": "L"}})
        status, headers, _ = call(self.port, "GET", "/collections")
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "outside_window"))
        self.assertEqual(len(self.upstream.requests), 1)
        self.assertEqual(self.core.counts["outside_window"], 3)

    def test_canned_answers_need_a_window_too(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        status, headers, _ = call(self.port, "PUT", "/collections/%s/index?wait=true" % C, {})
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "outside_window"))

    def test_window_control_rules(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        self.assertEqual(self.ctl("POST", "/_q1e/begin", {"case": "k2"})[0], 409)   # one window at a time
        self.assertEqual(self.ctl("PUT", "/_q1e/mode", {"qdrant": {"mode": "pass"}})[0], 409)
        self.assertEqual(self.ctl("POST", "/_q1e/end", {"case": "other"})[0], 409)
        self.end("k")
        self.assertEqual(self.ctl("POST", "/_q1e/begin", {"case": "k"})[0], 409)    # never overwritten
        self.assertEqual(self.ctl("POST", "/_q1e/begin", {"case": "../x"})[0], 409)
        self.mode({"qdrant": {"mode": "replay", "read": "L"}})
        self.assertEqual(self.ctl("POST", "/_q1e/begin", {"case": "missing"})[0], 409)
        self.assertEqual(self.ctl("PUT", "/_q1e/mode", {"qdrant": {"mode": "replay"}})[0], 409)

    def test_stores_are_persisted_per_case_and_replayed_per_case(self):
        q = ("POST", "/collections/%s/points/query" % C, {"limit": 1})
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        recorded = {}
        for case in ("k1", "k2"):
            self.begin(case)
            recorded[case] = call(self.port, *q)[2]
            self.end(case)
        self.mode({"qdrant": {"mode": "replay", "read": "L"}})
        for case in ("k2", "k1"):
            self.begin(case)
            self.assertEqual(call(self.port, *q)[2], recorded[case])
            self.end(case)

    def test_replay_fallback_routes_answer_from_the_startup_store(self):
        self.mode({"qdrant": {"mode": "record", "write": "P"}})
        self.begin("startup")
        root_answer = call(self.port, "GET", "/")[2]
        self.end("startup")
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        call(self.port, "GET", "/collections/%s" % C)
        self.end("k")
        self.mode({"qdrant": {"mode": "replay", "read": "L",
                              "fallback": {"store": "P", "case": "startup", "routes": ["GET /", "GET /collections"]}}})
        self.begin("k")
        self.assertEqual(call(self.port, "GET", "/")[2], root_answer)
        self.assertEqual(call(self.port, "GET", "/collections/%s" % C)[0], 200)   # unlisted route: from L, not P
        self.assertEqual(call(self.port, "GET", "/collections/%s" % C)[1].get(qc.FAILURE_HEADER), "past_count")
        status, headers, _ = call(self.port, "GET", "/collections")   # listed route, not recorded: still loud
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "unknown"))
        summary = self.end("k")
        self.assertEqual(summary["unconsumed"], [])

    def test_a_failed_end_keeps_the_window_and_a_retry_persists_it(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        call(self.port, "GET", "/collections")
        real, calls = qc.write_json_exclusive, []

        def failing(path, doc, log=None):
            calls.append(path)
            if len(calls) == 1:
                raise OSError(28, "No space left on device")
            return real(path, doc, log=log)
        qc.write_json_exclusive = failing
        try:
            status, answer = self.ctl("POST", "/_q1e/end", {"case": "k"})
            self.assertEqual((status, answer["window"]), (500, "k"))
            self.assertIn("No space left", answer["error"])
            self.assertEqual(self.ctl("GET", "/_q1e/state")[1]["window"], "k")
            self.assertEqual(self.core.counts["control_error"], 1)
            self.end("k")
        finally:
            qc.write_json_exclusive = real
        self.assertEqual(len(self.stored("L", "k")["entries"]), 1)
        self.assertEqual(self.ctl("GET", "/_q1e/state")[1]["window"], None)

    def test_end_never_overwrites_a_store_that_appeared_meanwhile(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        call(self.port, "GET", "/collections")
        os.makedirs(os.path.join(self.root, "L"), exist_ok=True)
        with open(os.path.join(self.root, "L", "k.json"), "w") as stream:
            stream.write('{"other": "writer"}')
        status, answer = self.ctl("POST", "/_q1e/end", {"case": "k"})
        self.assertEqual((status, answer["window"]), (500, "k"))
        self.assertEqual(self.stored("L", "k"), {"other": "writer"})
        self.assertEqual(len(self.core.window.entries["L"]), 1)   # entries kept for the operator
        self.assertEqual([n for n in os.listdir(os.path.join(self.root, "L")) if ".tmp." in n], [])

    def test_a_lone_surrogate_in_a_body_is_persisted_and_replayed(self):
        path = "/collections/%s/points/scroll" % C
        raw = b'{"filter": {"must": [{"key": "content", "match": {"text": "\\ud800"}}]}}'
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        recorded = call(self.port, "POST", path, raw=raw)[2]
        self.end("k")
        self.mode({"qdrant": {"mode": "replay", "read": "L"}})
        self.begin("k")
        self.assertEqual(call(self.port, "POST", path, raw=raw), (200, unittest.mock.ANY, recorded))
        self.end("k")

    def test_a_failed_upstream_call_is_timed_flagged_and_carries_the_case(self):
        dead = socket.socket()
        dead.bind(("127.0.0.1", 0))
        port = dead.getsockname()[1]
        dead.close()
        self.core.upstreams[""] = "http://127.0.0.1:%d" % port
        self.core.slow_ms = -1
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        status, headers, _ = call(self.port, "GET", "/collections")
        summary = self.end("k")
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (502, "upstream_error"))
        self.assertEqual(summary["counts"]["slow"], 1)
        self.assertEqual([(r["case"], "error" in r) for r in summary["slow"]], [("k", True)])
        self.assertEqual(summary["failures"][0]["case"], "k")

    def blocked_handler(self, release, path="/collections"):
        """A data handler whose answer write blocks until `release`, then fails as a hung-up client."""
        class Gone(io.RawIOBase):
            def write(self, data):
                release.wait(10)
                raise BrokenPipeError(32, "Broken pipe")
        handler = object.__new__(qc.make_data_handler(self.core, ""))
        handler.headers, handler.rfile, handler.wfile = email.message.Message(), io.BytesIO(b""), Gone()
        handler.command, handler.path, handler.request_version = "GET", path, "HTTP/1.1"
        handler.requestline, handler.client_address = "GET %s HTTP/1.1" % path, ("127.0.0.1", 0)
        thread = threading.Thread(target=handler._serve, daemon=True)
        thread.start()
        for _ in range(500):
            if self.core.window is not None and self.core.window.inflight == 1:
                break
            threading.Event().wait(0.01)
        self.assertEqual(self.core.window.inflight, 1)
        return thread

    def test_end_waits_for_an_answer_in_flight_so_its_client_gone_lands_in_its_case(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        release, result = threading.Event(), {}
        writer = self.blocked_handler(release)
        ender = threading.Thread(target=lambda: result.update(answer=self.end_full("k")), daemon=True)
        ender.start()
        ender.join(0.5)
        self.assertTrue(ender.is_alive())                            # end(k) waits for the answer in flight
        self.assertTrue(self.ctl("GET", "/_q1e/state")[1]["closing"])
        release.set()
        writer.join(5)
        ender.join(5)
        summary = result["answer"]["summary"]
        self.assertEqual([(f["failure"], f["case"]) for f in summary["failures"]], [("client_gone", "k")])
        self.assertEqual((summary["inflight_at_close"], result["answer"]["late_failures"]), (0, []))

    def test_a_client_gone_after_a_timed_out_drain_goes_to_its_own_case_late_list(self):
        self.core.drain_s = 0.3
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        release = threading.Event()
        writer = self.blocked_handler(release)
        summary = self.end("k")
        self.assertEqual((summary["inflight_at_close"], summary["failures"]), (1, []))
        self.begin("k2")
        release.set()
        writer.join(5)
        self.assertEqual(self.end("k2")["failures"], [])             # never attributed to the next case
        self.assertEqual([f["case"] for f in self.core.late["k#1"]], ["k"])
        self.assertEqual(self.ctl("GET", "/_q1e/counts")[1]["late"], {"k#1": 1})

    def test_a_client_that_hangs_up_is_recorded_as_client_gone(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")

        class Gone(io.RawIOBase):
            def write(self, data):
                raise BrokenPipeError(32, "Broken pipe")
        handler = object.__new__(qc.make_data_handler(self.core, ""))
        headers = email.message.Message()
        handler.headers, handler.rfile, handler.wfile = headers, io.BytesIO(b""), Gone()
        handler.command, handler.path, handler.request_version = "GET", "/collections", "HTTP/1.1"
        handler.requestline, handler.client_address = "GET /collections HTTP/1.1", ("127.0.0.1", 0)
        handler._serve()
        summary = self.end("k")
        self.assertEqual(summary["counts"]["client_gone"], 1)
        self.assertEqual([(f["failure"], f["case"]) for f in summary["failures"]], [("client_gone", "k")])
        self.assertEqual(len(self.stored("L", "k")["entries"]), 1)   # the upstream answer is still recorded

    def test_counter_snapshots_at_end_and_begin_show_a_request_between_cases(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k1")
        call(self.port, "GET", "/collections")
        ended = self.end_full("k1")["process"]
        status, headers, _ = call(self.port, "GET", "/collections")     # a late retry between the cases
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "outside_window"))
        status, begun = self.ctl("POST", "/_q1e/begin", {"case": "k2"})
        delta = {k: begun["process"]["counts"][k] - ended["counts"][k] for k in ended["counts"]}
        self.assertEqual({k: v for k, v in delta.items() if v}, {"outside_window": 1})
        self.assertEqual(begun["process"]["late"], {"-": 1})
        self.assertEqual(self.ctl("GET", "/_q1e/counts")[1], begun["process"])
        self.end("k2")

    def test_timeout_candidates_are_per_call_facts_and_repeats_are_occurrence_records(self):
        self.core.margin_ms = -1
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        call(self.port, "GET", "/collections")
        call(self.port, "GET", "/collections")
        summary = self.end("k")
        self.assertEqual([c["timeout_candidate"] for c in summary["timeout_candidates"]], [["margin"], ["margin"]])
        self.assertEqual(summary["slow"], [])                         # below the 10 s slow flag
        self.core.margin_ms = qc.MARGIN_MS
        self.begin("k2")
        call(self.port, "GET", "/collections")                        # two identical successful GETs: no verdict
        call(self.port, "GET", "/collections")
        summary = self.end("k2")
        self.assertEqual(summary["timeout_candidates"], [])
        self.assertEqual([(o["occurrence"], o["status"], o["source"], o["failure"], o["path"])
                          for o in summary["occurrences"]],
                         [(1, 200, "upstream", None, "/collections"), (2, 200, "upstream", None, "/collections")])
        self.assertEqual(len({o["key"] for o in summary["occurrences"]}), 1)
        self.assertTrue(all(isinstance(o["latency_ms"], int) for o in summary["occurrences"]))
        self.assertEqual(qp.build_core(self.root, "http://x").margin_ms, 8000)

    def test_replayed_answers_and_their_failures_are_occurrence_records(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        call(self.port, "GET", "/collections")
        self.end("k")
        self.mode({"qdrant": {"mode": "replay", "read": "L"}})
        self.begin("k")
        call(self.port, "GET", "/collections")
        call(self.port, "GET", "/collections")                        # past L's count
        summary = self.end("k")
        self.assertEqual([(o["occurrence"], o["status"], o["source"], o["failure"], o["latency_ms"])
                          for o in summary["occurrences"]],
                         [(1, 200, "replay:L", None, 0), (2, 500, None, "past_count", 0)])

    def test_an_upstream_error_is_an_occurrence_with_its_status(self):
        dead = socket.socket()
        dead.bind(("127.0.0.1", 0))
        port = dead.getsockname()[1]
        dead.close()
        self.core.upstreams[""] = "http://127.0.0.1:%d" % port
        self.mode({"qdrant": {"mode": "pass"}})
        self.begin("k")
        call(self.port, "GET", "/collections")
        summary = self.end("k")
        self.assertEqual([(o["status"], o["source"], o["failure"]) for o in summary["occurrences"]],
                         [(502, "upstream", "upstream_error")])
        self.assertEqual([c["timeout_candidate"] for c in summary["timeout_candidates"]], [["error"]])

    def overlap(self, case, after_wait):
        """Open `case` with one answer in flight, run end(case) with `after_wait(window)` injected right after the
        drain's Condition wait (under the lock, as a concurrent closer would act), and return end's answer."""
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin(case)
        call(self.port, "GET", "/collections")
        release, real = threading.Event(), self.core.drain_wait
        writer = self.blocked_handler(release)
        window = self.core.window

        def hook(timeout):
            release.set()
            real(timeout)
            after_wait(window)
        self.core.drain_wait = hook
        try:
            answer = self.ctl("POST", "/_q1e/end", {"case": case})
        finally:
            self.core.drain_wait = real
        writer.join(5)
        return answer

    def test_a_second_end_while_the_first_drains_is_refused_and_the_next_window_is_intact(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        call(self.port, "GET", "/collections")
        release, waiting, real, result = threading.Event(), threading.Event(), self.core.drain_wait, {}
        writer = self.blocked_handler(release)

        def hook(timeout):
            waiting.set()              # still under the lock: end#2 can only run once the wait below releases it
            real(timeout)
        self.core.drain_wait = hook
        ender = threading.Thread(target=lambda: result.update(first=self.ctl("POST", "/_q1e/end", {"case": "k"})),
                                 daemon=True)
        ender.start()
        self.assertTrue(waiting.wait(5))
        status, answer = self.ctl("POST", "/_q1e/end", {"case": "k"})
        self.assertEqual((status, answer["window"]), (409, "k"))
        self.assertIn("closing in progress", answer["error"])
        self.assertEqual((self.core.counts["end_busy"], self.core.counts["control_error"]), (1, 0))
        release.set()
        writer.join(5)
        ender.join(5)
        self.core.drain_wait = real
        status, first = result["first"]
        self.assertEqual(status, 200, first)
        self.assertEqual([(f["failure"], f["case"]) for f in first["summary"]["failures"]], [("client_gone", "k")])
        self.begin("k2")
        call(self.port, "GET", "/collections")
        window = self.core.window
        self.assertEqual((window.case, window.closing, window.inflight, len(window.entries["L"])), ("k2", False, 0, 1))
        self.assertEqual(self.end("k2")["entries"], {"L": 1})
        self.assertEqual((len(self.stored("L", "k")["entries"]), len(self.stored("L", "k2")["entries"])), (2, 1))

    def test_a_closer_whose_window_was_replaced_during_the_drain_stops_and_never_touches_the_new_one(self):
        # Defence in depth behind the 409: the hook emulates a concurrent closer that closed k and a begin(k2).
        def replace(window):
            self.core.window = None
            self.core.control("POST", "/_q1e/begin", json.dumps({"case": "k2"}).encode())
        status, answer = self.overlap("k", replace)
        self.assertEqual((status, answer.get("window")), (409, "k2"), answer)
        self.assertIn("closed by another end", answer["error"])
        self.assertEqual(self.core.window.case, "k2")
        self.assertFalse(os.path.exists(os.path.join(self.root, "L", "k.json")))
        self.assertEqual((self.core.window.failures, self.core.window.entries["L"]), ([], []))

    def test_a_snapshot_frozen_during_the_drain_is_kept(self):
        # Defence in depth behind the 409: the hook emulates a concurrent closer that froze the snapshot first.
        frozen = {"summary": {"case": "k", "frozen": "by the other closer"}, "entries": {"L": []}}
        status, answer = self.overlap("k", lambda window: setattr(window, "snapshot", frozen))
        self.assertEqual((status, answer["summary"]), (200, frozen["summary"]))
        self.assertEqual(self.stored("L", "k")["summary"], frozen["summary"])
        self.assertIsNone(self.core.window)

    def test_end_clears_only_its_own_window(self):
        # Defence in depth behind the 409: the window is replaced while end(k) publishes its stores.
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        call(self.port, "GET", "/collections")
        real = qc.write_json_exclusive

        def publish_then_replace(path, doc, log=None):
            real(path, doc, log=log)
            self.core.window = None
            self.core.control("POST", "/_q1e/begin", json.dumps({"case": "k2"}).encode())
        qc.write_json_exclusive = publish_then_replace
        try:
            self.end("k")
        finally:
            qc.write_json_exclusive = real
        self.assertIsNotNone(self.core.window)
        self.assertEqual((self.core.window.case, self.core.window.closing), ("k2", False))
        self.assertEqual(len(self.stored("L", "k")["entries"]), 1)

    def test_a_straggler_of_an_earlier_window_with_the_same_case_id_never_touches_the_new_one(self):
        self.core.drain_s = 0.3
        self.mode({"qdrant": {"mode": "pass"}})
        self.begin("k")
        old_release, new_release = threading.Event(), threading.Event()
        old = self.blocked_handler(old_release)
        self.assertEqual(self.end("k")["inflight_at_close"], 1)
        self.begin("k")                                               # case id reused: allowed, new generation
        new = self.blocked_handler(new_release)
        old_release.set()
        old.join(5)
        self.assertEqual((self.core.window.inflight, self.core.window.failures), (1, []))
        self.assertEqual([f["failure"] for f in self.core.late["k#1"]], ["client_gone"])
        new_release.set()
        new.join(5)
        answer = self.end_full("k")
        summary = answer["summary"]
        self.assertEqual(([f["failure"] for f in summary["failures"]], summary["inflight_at_close"]),
                         (["client_gone"], 0))
        self.assertEqual(answer["late_failures"], [])                # the old generation keeps its own
        self.assertEqual(sorted(self.core.late), ["k#1"])

    def test_state_is_a_copy_serialised_outside_the_lock(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        state = self.core.control("GET", "/_q1e/state", b"")[1]
        self.assertIsNot(state["counts"], self.core.counts)
        self.assertIsNot(state["late"], self.core.late)
        self.assertIsNot(state["config"], self.core.config)

    def test_an_internal_error_while_closing_is_a_control_error_not_a_refusal(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        self.core.window.unconsumed = lambda: {}["boom"]
        status, answer = self.ctl("POST", "/_q1e/end", {"case": "k"})
        self.assertEqual((status, answer["window"]), (500, "k"))
        self.assertEqual((self.core.counts["control_error"], self.core.counts["control_refused"]), (1, 0))

    def test_an_exception_escaping_handle_releases_the_inflight_slot(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")

        def broken(record):
            raise OSError(5, "stderr gone")
        self.core.log = broken
        try:
            with self.assertRaises(OSError):
                self.core.handle("", "DELETE", "/collections/%s" % C, "", {}, b"")
        finally:
            self.core.log = self.logs.append
        self.assertEqual(self.core.window.inflight, 0)
        self.assertEqual(self.end("k")["inflight_at_close"], 0)

    def test_chunked_and_oversize_refusals_are_failures_of_the_window(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        path = "/collections/%s/points/query" % C
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", path, body=iter([b'{"limit": 1}']), headers={"Content-Type": "application/json"},
                     encode_chunked=True)
        response = conn.getresponse()
        self.assertEqual((response.status, response.getheader(qc.FAILURE_HEADER)), (411, "refused"))
        conn.close()
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.putrequest("POST", path)
        conn.putheader("Content-Length", str(qc.MAX_BODY + 1))
        conn.endheaders()
        response = conn.getresponse()
        self.assertEqual((response.status, response.getheader(qc.FAILURE_HEADER)), (413, "refused"))
        conn.close()
        summary = self.end("k")
        self.assertEqual([(f["failure"], f["case"], f["path"]) for f in summary["failures"]],
                         [("refused", "k", path)] * 2)
        self.assertEqual(summary["counts"]["refused"], 2)
        self.assertEqual(self.upstream.requests, [])

    def test_a_temp_file_cleanup_error_never_fails_a_published_store(self):
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        call(self.port, "GET", "/collections")
        real = qc.os.unlink

        def failing_unlink(path, *a, **k):
            if ".tmp." in str(path):
                raise PermissionError(13, "Permission denied")
            return real(path, *a, **k)
        qc.os.unlink = failing_unlink
        try:
            answer = self.end_full("k")
        finally:
            qc.os.unlink = real
        self.assertEqual(answer["summary"]["entries"], {"L": 1})
        self.assertEqual(len(self.stored("L", "k")["entries"]), 1)
        self.assertTrue(any(r.get("warning") == "temp file not removed" for r in self.logs))
        self.assertIsNone(self.core.window)

    def test_slow_calls_are_flagged(self):
        self.core.slow_ms = -1
        self.mode({"qdrant": {"mode": "record", "write": "L"}})
        self.begin("k")
        call(self.port, "GET", "/collections")
        call(self.port, "GET", "/collections")
        summary = self.end("k")
        self.assertEqual([s["attempt"] for s in summary["slow"]], [1, 2])
        self.assertTrue(all("elapsed_ms" in r for r in self.logs if "call" in r))


class ModelServerTests(Harness):
    def setUp(self):
        super().setUp()
        self.rerank_upstream = FakeUpstream("rerank")
        self.start(qm.build_core(self.root, self.upstream.url, self.rerank_upstream.url, log=self.logs.append),
                   ["embed", "rerank"])

    def tearDown(self):
        super().tearDown()
        self.rerank_upstream.close()

    def test_score_on_the_two_listeners_does_not_collide(self):
        self.mode({c: {"mode": "record", "write": "M"} for c in qm.CLASSES})
        self.begin("k")
        a = call(self.ports["embed"], "POST", "/score", {"text_1": "q"})[2]
        b = call(self.ports["rerank"], "POST", "/score", {"text_1": "q"})[2]
        self.end("k")
        self.assertNotEqual(a, b)
        self.assertEqual((len(self.upstream.requests), len(self.rerank_upstream.requests)), (1, 1))
        self.mode({c: {"mode": "replay", "read": "M"} for c in qm.CLASSES})
        self.begin("k")
        self.assertEqual(call(self.ports["rerank"], "POST", "/score", {"text_1": "q"})[2], b)
        self.assertEqual(call(self.ports["embed"], "POST", "/score", {"text_1": "q"})[2], a)
        self.end("k")

    def test_classes_and_refused_routes(self):
        self.mode({"embedding": {"mode": "record", "write": "M"}, "visual": {"mode": "off"},
                   "rerank": {"mode": "record", "write": "M"}})
        self.begin("k")
        self.assertEqual(call(self.ports["embed"], "POST", "/embed", {"inputs": ["x"]})[0], 200)
        self.assertEqual(call(self.ports["embed"], "POST", "/pooling", {"input": "x"})[0], 403)   # class off
        for port, method, path in ((self.ports["embed"], "GET", "/v1/models"), (self.ports["embed"], "POST", "/rerank"),
                                   (self.ports["rerank"], "POST", "/embed"), (self.ports["rerank"], "GET", "/health")):
            status, headers, _ = call(port, method, path, {} if method == "POST" else None)
            self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (403, "refused"), (method, path))
        self.end("k")
        self.assertEqual([e["class"] for e in self.stored("M", "k")["entries"]], ["embedding"])

    def test_record_on_miss_replays_hits_forwards_misses_and_writes_both(self):
        self.mode({c: {"mode": "record", "write": "M"} for c in qm.CLASSES})
        self.begin("k")
        hit = call(self.ports["rerank"], "POST", "/score", {"text_1": "seen"})[2]
        call(self.ports["embed"], "POST", "/embed", {"inputs": ["q"]})
        self.end("k")
        self.mode({"embedding": {"mode": "replay", "read": "M"}, "visual": {"mode": "replay", "read": "M"},
                   "rerank": {"mode": "record-on-miss", "read": "M", "write": "R"}})
        self.begin("k")
        self.assertEqual(call(self.ports["rerank"], "POST", "/score", {"text_1": "seen"})[2], hit)
        miss = call(self.ports["rerank"], "POST", "/score", {"text_1": "seen"})   # past M's count: a miss
        self.assertEqual(miss[0], 200)
        self.assertEqual(call(self.ports["embed"], "POST", "/embed", {"inputs": ["q"]})[0], 200)
        status, headers, _ = call(self.ports["embed"], "POST", "/embed", {"inputs": ["new"]})
        self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "unknown"))
        self.end("k")
        self.assertEqual(len(self.rerank_upstream.requests), 2)
        self.assertEqual(len(self.upstream.requests), 1)
        self.assertEqual([e["source"] for e in self.stored("R", "k")["entries"]], ["replay:M", "upstream"])

    def test_end_freezes_the_window_and_a_retry_publishes_the_snapshot(self):
        self.mode({"embedding": {"mode": "record", "write": "M1"}, "rerank": {"mode": "record", "write": "R1"}})
        self.begin("k")
        call(self.ports["embed"], "POST", "/embed", {"inputs": ["a"]})
        call(self.ports["rerank"], "POST", "/score", {"text_1": "a"})
        real = qc.write_json_exclusive

        def second_fails(path, doc, log=None):
            if os.sep + "R1" + os.sep in path:
                raise OSError(28, "No space left on device")
            return real(path, doc, log=log)
        qc.write_json_exclusive = second_fails
        try:
            status, answer = self.ctl("POST", "/_q1e/end", {"case": "k"})
            self.assertEqual((status, answer["window"]), (500, "k"))
            status, headers, _ = call(self.ports["embed"], "POST", "/embed", {"inputs": ["late"]})   # a late retry
            self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "closing"))
            self.assertEqual(self.ctl("POST", "/_q1e/begin", {"case": "k2"})[0], 409)
        finally:
            qc.write_json_exclusive = real
        retry = self.end_full("k")
        m1, r1 = self.stored("M1", "k"), self.stored("R1", "k")
        self.assertEqual((len(m1["entries"]), len(r1["entries"])), (1, 1))
        self.assertEqual(m1["summary"], r1["summary"])
        self.assertEqual(retry["summary"], m1["summary"])
        self.assertEqual(retry["summary"]["entries"], {"M1": 1, "R1": 1})
        self.assertEqual([f["failure"] for f in retry["late_failures"]], ["closing"])
        self.assertEqual(retry["process"]["counts"]["closing"], 1)
        self.assertEqual(len(self.upstream.requests), 1)              # the late request never went upstream

    def test_no_upstream_fails_loudly(self):
        core = qm.build_core(self.root, None, None, log=self.logs.append)
        servers = qc.serve(core, [("embed", "127.0.0.1", 0)], 0)
        try:
            call(servers[-1].server_address[1], "PUT", "/_q1e/mode", {"embedding": {"mode": "pass"}})
            status, headers, _ = call(servers[0].server_address[1], "POST", "/embed", {"inputs": ["x"]})
            self.assertEqual((status, headers.get(qc.FAILURE_HEADER)), (500, "no_upstream"))
        finally:
            for server in servers:
                server.shutdown()
                server.server_close()


COMPOSE_EGRESS = Path(__file__).resolve().parents[1] / "docker" / "compose.go-egress.yml"


def harness_imports(name, harness=Path(__file__).parent / "harness"):
    """The harness modules `name` imports at module level, transitively (function-level imports are lazy)."""
    import ast
    seen, todo = set(), [name]
    while todo:
        tree = ast.parse((harness / (todo.pop() + ".py")).read_text(encoding="utf-8"))
        for node in ast.walk(ast.Module(body=[n for n in tree.body if not isinstance(n, (ast.FunctionDef,
                                                                                           ast.AsyncFunctionDef,
                                                                                           ast.ClassDef))],
                                        type_ignores=[])):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else []
            for mod in mods:
                if (harness / (mod + ".py")).exists() and mod not in seen:
                    seen.add(mod)
                    todo.append(mod)
    return seen


@unittest.skipUnless(COMPOSE_EGRESS.exists(), "the repository's docker/ tree is not beside this copy")
class ComposeMountTests(unittest.TestCase):
    def test_every_q1e_server_mounts_the_harness_modules_it_imports(self):
        """A /q1e/ entrypoint whose module-level harness import is not bind-mounted dies at start-up (the lab
        proxy lost q1e_prodbug.py: ModuleNotFoundError, window enter stopped at profile_start)."""
        services = re.split(r"(?m)^  ([a-z0-9-]+):$", COMPOSE_EGRESS.read_text(encoding="utf-8"))
        checked = {}
        for svc, block in zip(services[1::2], services[2::2]):
            entry = re.search(r'"/q1e/(\w+)\.py"', block)
            if not entry:
                continue
            mounted = set(re.findall(r"source: \S+/vision_sidecar/harness/(\w+)\.py, target: /q1e/\1\.py,", block))
            want = harness_imports(entry.group(1)) | {entry.group(1)}
            checked[svc] = sorted(want)
            with self.subTest(service=svc):
                self.assertEqual(sorted(want - mounted), [])
        self.assertEqual(sorted(checked), ["q1e-lab-proxy", "q1e-model"])


if __name__ == "__main__":
    unittest.main()
