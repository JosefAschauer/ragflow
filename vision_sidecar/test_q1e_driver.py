"""Q1-e2a driver: contract checks against stub servers (stdlib unittest, loopback only; no docker).

Two kinds of stub: the real Q1-e1 servers (q1e_common.Core behind q1e_qdrant_proxy / q1e_model_server, with a fake
upstream), and a scripted control stub for the misbehaviours a real core cannot be made to show on demand (end_busy,
a control timeout, a 500 control_error, counter deltas, late lists). The driver reaches both through its real control
transport (the CLIENT program on a local interpreter instead of `docker exec`).
Plan: docs/develop/audits/go_query_seam_20261008/q1e2_plan_v2*.md; contract: q1e1_implementation_report.md "Q1-e2
driver contract (revised in fix round 3, amended in fix round 4)"."""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "harness"))
import q1e_common as qc  # noqa: E402
import q1e_driver as drv  # noqa: E402
import q1e_model_server as ms  # noqa: E402
import q1e_qdrant_proxy as qp  # noqa: E402


def blk(run, label="", rundir="/nonexistent"):
    """A block entry with one label on every kind ("" gives the unlabelled names <kind>.<run>)."""
    return {"name": "b", "run": run, "cases": [], "labels": {k: label for k in drv.BLOCK_KINDS}, "rundir": rundir}


class Upstream:
    """A fake upstream: 200 JSON for everything, or the status in `self.status_for[path]` (popped per call)."""

    def __init__(self):
        self.status_for = {}
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _serve(self):
                n = int(self.headers.get("Content-Length") or 0)
                if n:
                    self.rfile.read(n)
                statuses = outer.status_for.get(self.path)
                status = statuses.pop(0) if statuses else 200
                body = json.dumps({"result": {"path": self.path}, "status": "ok"}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_PUT = _serve
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def post(url, body=b"{}", method="POST"):
    req = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


class RealServers:
    """q1e-lab-proxy and q1e-model as in Q1-e1, on loopback, with fake upstreams."""

    def __init__(self, root):
        self.upstream = Upstream()
        self.proxy = qp.build_core(root, self.upstream.url, log=lambda r: None)
        self.model = ms.build_core(root, self.upstream.url, self.upstream.url, log=lambda r: None)
        # Port 0 everywhere, read back from the bound servers (data listeners in order, control last): no free-port race.
        proxy = qc.serve(self.proxy, [("", "127.0.0.1", 0)], 0)
        model = qc.serve(self.model, [("embed", "127.0.0.1", 0), ("rerank", "127.0.0.1", 0)], 0)
        self.proxy_port, self.proxy_ctl = (srv.server_address[1] for srv in proxy)
        self.embed_port, self.rerank_port, self.model_ctl = (srv.server_address[1] for srv in model)
        self.servers = proxy + model

    def driver_servers(self, timeout=20):
        return {"proxy": drv.Server("proxy", drv.Control("proxy", self.proxy_ctl, [], python=sys.executable,
                                                         timeout=timeout)),
                "model": drv.Server("model", drv.Control("model", self.model_ctl, [], python=sys.executable,
                                                         timeout=timeout))}

    def lab_traffic(self, rerank=False, extra=None):
        """What the lab api sends for one retrieval: a collection read, points/query, /embed, /pooling, (rerank)."""
        post("http://127.0.0.1:%d/collections/c1" % self.proxy_port, b"", "GET")
        post("http://127.0.0.1:%d/collections/c1/points/query" % self.proxy_port, b'{"limit": 3}')
        post("http://127.0.0.1:%d/embed" % self.embed_port, b'{"inputs": ["q"]}')
        post("http://127.0.0.1:%d/pooling" % self.embed_port, b'{"input": ["q"]}')
        if rerank:
            post("http://127.0.0.1:%d/v1/score" % self.rerank_port, b'{"text_1": "q"}')
        if extra:
            extra(self)

    def close(self):
        for s in self.servers:
            s.shutdown()
            s.server_close()
        self.upstream.close()


OK_ANSWER = {"http": 200, "body": {"code": 0, "data": {"chunks": [{"id": "c"}], "total": 1}}, "seconds": 0.1}


class ScriptedControl:
    """A control stub: answers each (method, path) from a script list (status, doc[, delay]); counts every call."""

    def __init__(self, script):
        self.script, self.calls = script, []
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _serve(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                outer.calls.append((self.command, self.path, body))
                items = outer.script.get((self.command, self.path)) or [(200, {})]
                item = items.pop(0) if len(items) > 1 else items[0]
                status, doc = item[0], item[1]
                if len(item) > 2:
                    time.sleep(item[2])
                if callable(doc):
                    doc = doc(body)
                data = json.dumps(doc).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            do_GET = do_POST = do_PUT = _serve
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def count(self, method, path):
        return len([c for c in self.calls if c[0] == method and c[1] == path])

    def close(self):
        self.server.shutdown()
        self.server.server_close()


PROC = {"counts": {"forwarded": 4}, "late": {}}


def clean_script(proc=PROC, end_doc=None, counts=None, state_late=None):
    end = end_doc or (lambda body: {"summary": {"case": body["case"], "failures": [], "inflight_at_close": 0,
                                                "occurrences": []},
                                    "late_failures": [], "process": proc})
    return {("PUT", "/_q1e/mode"): [(200, {"config": {}})],
            ("POST", "/_q1e/begin"): [(200, lambda body: {"ack": body["case"], "process": proc})],
            ("POST", "/_q1e/end"): [(200, end)],
            ("GET", "/_q1e/counts"): [(200, counts or proc)],
            ("GET", "/_q1e/state"): [(200, {"late": state_late or {}, "config": {}})]}


class DriverTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="q1e-driver-test-")
        self.root = os.path.join(self.tmp, "stores")
        os.makedirs(self.root)
        self.out = os.path.join(self.tmp, "out")
        self.slept = []
        self.stubs = []

    def tearDown(self):
        for s in self.stubs:
            s.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def stub(self, script, timeout=20):
        s = ScriptedControl(script)
        self.stubs.append(s)
        return s, drv.Server("stub", drv.Control("stub", s.port, [], python=sys.executable, timeout=timeout))

    def phase(self, servers, request, modes=None, name="t"):
        modes = modes or {n: ({"qdrant": {"mode": "off"}} if n == "proxy" else {"embedding": {"mode": "off"}})
                          for n in servers}
        return drv.Phase(name, servers, modes, request, self.out, settle_s=drv.SETTLE_S, sleep=self.slept.append)


class ControlTransportTests(DriverTestBase):
    def test_status_and_body_come_back_through_the_client(self):
        s, server = self.stub({("GET", "/_q1e/state"): [(409, {"error": "x"})], ("GET", "/_q1e/counts"): [(200, PROC)]})
        self.assertEqual(server.control.call("GET", "/_q1e/state"), (409, {"error": "x"}))
        self.assertEqual(server.counts(), PROC)

    def test_a_control_timeout_raises_control_timeout(self):
        s, server = self.stub({("GET", "/_q1e/counts"): [(200, PROC, 4)]}, timeout=1)
        with self.assertRaises(drv.ControlTimeout):
            server.counts()

    def test_the_driver_control_timeout_covers_the_servers_drain(self):
        self.assertGreaterEqual(drv.CONTROL_TIMEOUT, qc.UPSTREAM_TIMEOUT + qc.DRAIN_S + 5)
        self.assertGreaterEqual(drv.SETTLE_S, qc.DRAIN_S + 10)


class PhaseContractTests(DriverTestBase):
    def setUp(self):
        super().setUp()
        self.real = RealServers(self.root)

    def tearDown(self):
        self.real.close()
        super().tearDown()

    def request(self, rerank=False, answer=OK_ANSWER, extra=None):
        def go(payload):
            self.real.lab_traffic(rerank=payload.get("rerank_id") is not None, extra=extra)
            return answer
        return go

    def test_a_clean_run_passes_writes_the_stores_and_turns_every_class_off(self):
        servers = self.real.driver_servers()
        result = drv.Phase("p1", servers, drv.p1_modes(blk("r1")), self.request(), self.out, sleep=self.slept.append).run(
            [("k1", {"question": "a"}), ("k2", {"question": "a", "rerank_id": "x"})])
        self.assertTrue(result["ok"], json.dumps(result)[:3000])
        self.assertEqual(self.slept, [drv.SETTLE_S])
        self.assertEqual(drv.p1_store_acceptance(self.root, "L.r1", "M.r1", "k1", False), ([], []))
        self.assertEqual(drv.p1_store_acceptance(self.root, "L.r1", "M.r1", "k2", True), ([], []))
        for core in (self.real.proxy, self.real.model):
            self.assertTrue(all(cfg["mode"] == "off" for cfg in core.config.values()))
        for f in ("request.json", "response.json", "begin.proxy.json", "end.model.json"):
            self.assertTrue(os.path.exists(os.path.join(self.out, "k1", f)), f)

    def test_a_failure_inside_a_window_fails_the_case(self):
        def refused(real):
            post("http://127.0.0.1:%d/collections/c1/points/delete" % real.proxy_port, b"{}")
        result = self.phase(self.real.driver_servers(), self.request(extra=refused),
                            modes=drv.p1_modes(blk("r2"))).run([("k1", {"question": "a"})])
        self.assertFalse(result["ok"])
        failures = result["cases"]["k1"]["failures"]
        self.assertTrue(any(f.get("rule") == 1 and f.get("server") == "proxy" for f in failures), failures)
        self.assertEqual(result["run_failures"], [])

    def test_an_api_answer_without_chunks_or_with_a_code_fails_the_case(self):
        for answer in ({"http": 200, "body": {"code": 0, "data": {"chunks": []}}},
                       {"http": 200, "body": {"code": 100, "message": "ReadTimeout", "data": {"chunks": [{"id": "c"}]}}},
                       {"http": None, "error": "helper rc=1"}):
            with self.subTest(answer=answer):
                shutil.rmtree(self.root)
                os.makedirs(self.root)
                result = self.phase(self.real.driver_servers(), self.request(answer=answer),
                                    modes=drv.p1_modes(blk("r3"))).run([("k1", {"question": "a"})])
                self.assertFalse(result["ok"])
                self.assertTrue(any("api" in f for f in result["cases"]["k1"]["failures"]))

    def test_store_acceptance_names_what_is_missing(self):
        result = drv.Phase("p1", self.real.driver_servers(), drv.p1_modes(blk("r4")),
                           lambda payload: (self.real.lab_traffic(rerank=False), OK_ANSWER)[1], self.out,
                           sleep=self.slept.append).run([("k1", {"rerank_id": "x"})])
        self.assertTrue(result["ok"])
        problems, _ = drv.p1_store_acceptance(self.root, "L.r4", "M.r4", "k1", True)
        self.assertEqual(problems, ["M.r4/k1 has no rerank exchange"])
        problems, _ = drv.p1_store_acceptance(self.root, "L.r4", "M.r4", "k9", False)
        self.assertEqual(problems, ["L.r4/k9 missing", "M.r4/k9 missing"])

    def test_store_acceptance_requires_pooling_and_points_query(self):
        def only_embed(payload):
            post("http://127.0.0.1:%d/collections/c1" % self.real.proxy_port, b"", "GET")
            post("http://127.0.0.1:%d/embed" % self.real.embed_port, b'{"inputs": ["q"]}')
            return OK_ANSWER
        drv.Phase("p1", self.real.driver_servers(), drv.p1_modes(blk("r5")), only_embed, self.out,
                  sleep=self.slept.append).run([("k1", {})])
        problems, _ = drv.p1_store_acceptance(self.root, "L.r5", "M.r5", "k1", False)
        self.assertEqual(problems, ["L.r5/k1 has no points/query", "M.r5/k1 has no /pooling"])

    def test_p1_fails_on_a_non_2xx_upstream_answer(self):
        # finding 4 (main-session ruling): a recorded 5xx fails P1 although the API answered code 0 with chunks
        self.real.upstream.status_for["/embed"] = [503]
        cases = [{"id": "k1", "rerank": False}]
        result = drv.Phase("p1", self.real.driver_servers(), drv.p1_modes(blk("r7")), self.request(), self.out,
                           sleep=self.slept.append).run([("k1", {})])
        self.assertTrue(result["ok"], result)                 # the phase itself (rules 1/2/6, the API answer) is clean
        acceptance, ok = drv.p1_acceptance(self.root, blk("r7"), self.out, cases, result)
        self.assertFalse(ok)
        self.assertEqual(acceptance["k1"]["store_problems"], [])
        self.assertEqual([(e["path"], e["status"]) for e in acceptance["k1"]["non2xx"]], [("/embed", 503)])
        self.assertEqual(acceptance["k1"]["occurrence_non2xx"], ["model occurrence POST /embed answered 503"])

    def test_the_smoke_requires_every_occurrence_2xx_and_each_route(self):
        servers = self.real.driver_servers()
        ok = drv.run_smoke("s1", self.out, servers, self.request(), root=self.root, sleep=self.slept.append)
        self.assertTrue(ok["ok"], ok)
        self.real.upstream.status_for["/embed"] = [503]
        bad = drv.run_smoke("s2", os.path.join(self.tmp, "out2"), servers, self.request(), root=self.root,
                            sleep=self.slept.append)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["smoke_problems"], ["model occurrence POST /embed answered 503"])

    def test_the_smoke_requires_pooling_and_points_query(self):
        def no_pooling(payload):
            post("http://127.0.0.1:%d/collections/c1/points/query" % self.real.proxy_port, b"{}")
            post("http://127.0.0.1:%d/embed" % self.real.embed_port, b"{}")
            return OK_ANSWER
        bad = drv.run_smoke("s3", self.out, self.real.driver_servers(), no_pooling, root=self.root,
                            sleep=self.slept.append)
        self.assertEqual(bad["smoke_problems"], ["q1e-model smoke window has no /pooling"])
        self.assertFalse(bad["ok"])

    def test_a_request_after_the_last_end_fails_the_run_at_the_settle_read(self):
        servers = self.real.driver_servers()

        def straggle(seconds):
            post("http://127.0.0.1:%d/collections/c1/points/query" % self.real.proxy_port, b"{}")
        phase = drv.Phase("p1", servers, drv.p1_modes(blk("r6")), self.request(), self.out, sleep=straggle)
        result = phase.run([("k1", {})])
        self.assertFalse(result["ok"])
        self.assertTrue(any(f["rule"] == 2 and f.get("after") == "settle" and f["server"] == "proxy"
                            for f in result["run_failures"]), result["run_failures"])


class ScriptedContractTests(DriverTestBase):
    def run_one(self, server, cases=(("k1", {}),)):
        return self.phase({"model": server}, lambda payload: OK_ANSWER).run(list(cases))

    def test_a_counter_delta_between_end_and_the_next_begin_fails_the_run(self):
        moved = {"counts": {"forwarded": 4, "outside_window": 1}, "late": {}}
        script = clean_script()
        script[("POST", "/_q1e/begin")] = [(200, lambda b: {"ack": b["case"], "process": PROC}),
                                           (200, lambda b: {"ack": b["case"], "process": moved})]
        script[("POST", "/_q1e/end")] = [(200, lambda b: {"summary": {"failures": [], "inflight_at_close": 0},
                                                          "late_failures": [], "process": PROC}),
                                         (200, lambda b: {"summary": {"failures": [], "inflight_at_close": 0},
                                                          "late_failures": [], "process": moved})]
        script[("GET", "/_q1e/counts")] = [(200, moved)]
        s, server = self.stub(script)
        result = self.run_one(server, (("k1", {}), ("k2", {})))
        self.assertFalse(result["ok"])
        self.assertEqual(result["run_failures"], [{"rule": 2, "server": "model", "before_case": "k2",
                                                   "delta": {"counts.outside_window": [0, 1]}}])
        self.assertTrue(all(not c["failures"] for c in result["cases"].values()))

    def test_a_late_failure_seen_at_the_settle_read_fails_the_run(self):
        late = {"counts": PROC["counts"], "late": {"k1#1": 1}}
        s, server = self.stub(clean_script(counts=late, state_late={"k1#1": [{"failure": "closing"}]}))
        result = self.run_one(server)
        self.assertFalse(result["ok"])
        rules = sorted(f["rule"] for f in result["run_failures"])
        self.assertEqual(rules, [2, 6])

    def test_late_failures_and_inflight_in_the_end_answer_fail_the_case(self):
        for doc in ({"summary": {"failures": [], "inflight_at_close": 0}, "late_failures": [{"failure": "closing"}],
                     "process": PROC},
                    {"summary": {"failures": [], "inflight_at_close": 1}, "late_failures": [], "process": PROC},
                    {"summary": {"failures": [{"failure": "unknown"}], "inflight_at_close": 0}, "late_failures": [],
                     "process": PROC}):
            with self.subTest(doc=doc):
                s, server = self.stub(clean_script(end_doc=doc))
                result = self.run_one(server)
                self.assertFalse(result["ok"])
                self.assertEqual(len(result["cases"]["k1"]["failures"]), 1)
                self.assertEqual(result["cases"]["k1"]["failures"][0]["rule"], 1)

    def test_end_busy_is_never_retried(self):
        script = clean_script()
        script[("POST", "/_q1e/end")] = [(409, {"error": "end(k1) closing in progress", "window": "k1"})]
        s, server = self.stub(script)
        other, other_server = self.stub(clean_script())
        result = self.phase({"model": server, "proxy": other_server}, lambda p: OK_ANSWER).run([("k1", {})])
        self.assertFalse(result["ok"])
        self.assertIn("409", result["aborted"])
        self.assertEqual(s.count("POST", "/_q1e/end"), 1)
        self.assertEqual(s.count("GET", "/_q1e/state"), 1)
        self.assertEqual(other.count("POST", "/_q1e/end"), 0)       # no closer after an abort
        self.assertEqual(s.count("PUT", "/_q1e/mode"), 1)            # modes are not reset over an open window

    def test_a_control_timeout_fails_the_run_and_end_is_never_resent(self):
        script = clean_script()
        script[("POST", "/_q1e/end")] = [(200, {"summary": {}}, 4)]
        s, server = self.stub(script, timeout=1)
        result = self.run_one(server)
        self.assertFalse(result["ok"])
        self.assertTrue(result["aborted"].startswith("ControlTimeout"), result["aborted"])
        time.sleep(3.5)
        self.assertEqual(s.count("POST", "/_q1e/end"), 1)
        self.assertEqual(s.count("GET", "/_q1e/counts"), 0)

    def test_a_control_error_aborts_without_a_retry(self):
        script = clean_script()
        script[("POST", "/_q1e/end")] = [(500, {"error": "OSError: disk full", "window": "k1"})]
        s, server = self.stub(script)
        result = self.run_one(server, (("k1", {}), ("k2", {})))
        self.assertFalse(result["ok"])
        self.assertIn("control_error", result["aborted"])
        self.assertEqual(s.count("POST", "/_q1e/end"), 1)
        self.assertEqual(s.count("POST", "/_q1e/begin"), 1)
        self.assertEqual(s.count("GET", "/_q1e/counts"), 0)

    def test_a_refused_begin_aborts(self):
        script = clean_script()
        script[("POST", "/_q1e/begin")] = [(409, {"error": "write store L.r/k1 exists; never overwritten"})]
        s, server = self.stub(script)
        result = self.run_one(server)
        self.assertFalse(result["ok"])
        self.assertIn("begin(k1) refused", result["aborted"])


class P1AcceptanceTests(unittest.TestCase):
    """p1_acceptance on hand-written stores and end(k) answers: each non-2xx source fails P1 on its own."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="q1e-p1-acceptance-")
        self.root, self.out = os.path.join(self.tmp, "stores"), os.path.join(self.tmp, "out")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, store_status=200, occurrence_status=200):
        lab = {"store": "L.r", "entries": [{"method": "POST", "path": "/collections/c/points/query", "status": 200}]}
        model = {"store": "M.r", "entries": [
            {"endpoint": "embed", "path": "/embed", "class": "embedding", "method": "POST", "status": store_status},
            {"endpoint": "embed", "path": "/pooling", "class": "visual", "method": "POST", "status": 200}]}
        for store, doc in (("L.r", lab), ("M.r", model)):
            drv.write_json(qc.store_path(self.root, store, "k1"), doc)
        drv.write_json(os.path.join(self.out, "k1", "end.proxy.json"), {"summary": {"occurrences": [
            {"method": "POST", "path": "/collections/c/points/query", "status": 200}]}})
        drv.write_json(os.path.join(self.out, "k1", "end.model.json"), {"summary": {"occurrences": [
            {"method": "POST", "path": "/embed", "status": occurrence_status}]}})

    def accept(self):
        return drv.p1_acceptance(self.root, blk("r"), self.out, [{"id": "k1", "rerank": False}],
                                 {"ok": True, "cases": {"k1": {"failures": []}}})

    def test_clean_stores_and_occurrences_pass(self):
        self.write()
        self.assertTrue(self.accept()[1], self.accept()[0])

    def test_a_non_2xx_store_entry_alone_fails_p1(self):
        self.write(store_status=500)
        acceptance, ok = self.accept()
        self.assertFalse(ok)
        self.assertEqual(acceptance["k1"]["occurrence_non2xx"], [])

    def test_a_non_2xx_occurrence_alone_fails_p1(self):
        self.write(occurrence_status=404)
        acceptance, ok = self.accept()
        self.assertFalse(ok)
        self.assertEqual(acceptance["k1"]["non2xx"], [])


class CasesTests(unittest.TestCase):
    def test_gold_questions_filter_by_dataset_dedupe_and_append_managed(self):
        lines = [json.dumps({"question": "q1", "provenance": {"citation": {"dataset_id": "D"}}}),
                 json.dumps({"question": "q1 ", "provenance": {"citation": {"dataset_id": "D"}}}),
                 json.dumps({"question": "other", "provenance": {"citation": {"dataset_id": "E"}}}),
                 "not json", ""]
        self.assertEqual(drv.gold_questions(lines, {"cases": [{"question": "m1"}, {"question": "q1"}]}, "D"),
                         ["q1", "m1"])
        self.assertEqual(drv.gold_questions(lines, [], "X"), [])

    def test_the_heading_rule_is_ordered_and_skips_one_word_headings(self):
        points = [{"id": "b", "doc_id": "d2", "page": [5], "top": [1], "content": "x\n## Zweites Kapitel hier"},
                  {"id": "a", "doc_id": "d2", "page": [3], "top": [9], "content": "# Vorwort\ntext\n# Die Angst"},
                  {"id": "c", "doc_id": "d1", "page": [1], "top": [0], "content": "no heading"},
                  {"id": "d", "doc_id": "d3", "page": [1], "top": [0], "content": "### Third doc title"},
                  {"id": "e", "doc_id": "d0", "page": [9], "top": [0], "content": "#Not a heading"}]
        got = drv.heading_questions(points)
        self.assertEqual([(g["doc_id"], g["question"]) for g in got], [("d2", "Die Angst"), ("d3", "Third doc title")])

    def test_both_sides_get_the_same_payload_with_the_dialogs_verbatim_rerank_ref(self):
        dialog = {"id": "d1", "kb_ids": ["kb"], "similarity_threshold": 0.2, "vector_similarity_weight": 0.3,
                  "top_k": 1024, "top_n": 8, "rerank_candidates_count": 64, "rerank_id": drv.RERANK_REF}
        for rerank in (False, True):
            case = drv.matrix_case("mus-q1-r%d" % rerank, "music", 1, {"question": "a", "source": "gold_set"}, dialog,
                                   rerank)
            self.assertEqual(case["lab"], case["prod"])
            self.assertEqual(case["lab"].get("rerank_id"), drv.RERANK_REF if rerank else None)
        self.assertEqual(drv.RERANK_REF, "jinaai/jina-reranker-m0@default@VLLM")

    def test_entered_run_needs_every_enter_step_done(self):
        log = [{"step": s, "started": "t", "done": "t"} for s in drv.ENTER_STEPS]
        self.assertEqual(drv.entered_run({"run": "r", "entered": True, "log": log}), "r")
        log[-1]["done"] = None
        self.assertIsNone(drv.entered_run({"run": "r", "entered": True, "log": log}))

    def test_entered_run_refuses_a_window_a_leave_has_touched(self):
        # finding 12: after a partial leave (L1 done, L2 failed) p1 is refused up front
        log = [{"step": s, "started": "t", "done": "t"} for s in drv.ENTER_STEPS]
        log += [{"step": "L1", "started": "t", "done": "t"}, {"step": "L2", "started": "t", "done": None}]
        self.assertIsNone(drv.entered_run({"run": "r", "entered": True, "log": log}))


if __name__ == "__main__":
    unittest.main()
