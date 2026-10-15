"""Step M script of PB-3 remedy B (harness/fq21b_measure.py; fq21_remedy_b_plan.md Q7) against a fake Qdrant.

The host driver runs in-process; the relay runs as a real subprocess (`fq21b_measure.py relay <url>`) talking HTTP to
an in-memory fake on 127.0.0.1. Docker, memory, disk, SQL and the snapshot copy-out are faked through the Host
interface. Stdlib only; host python3."""
import contextlib
import copy
import hashlib
import http.server
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import re
import signal
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "harness" / "fq21b_measure.py"
_spec = importlib.util.spec_from_file_location("fq21b_measure", SCRIPT)
measure = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(measure)
CLAUSE = (HERE / "testdata" / "fq21_unembedded_clause.json").read_text()
ORIG = measure.ORIGINAL
KB, OTHER_KB = "kb1", "kb2"
RUN = "r20261015t120000"
READ_POSTS = re.compile(r"^/collections/[^/]+/points(/scroll|/count|/query)?$")


# ------------------------------------------------------------------------------------------------ fake Qdrant
def _cond(point, pid, c):
    payload, vector = point["payload"], point["vector"]
    if "has_id" in c:
        return pid in {str(x) for x in c["has_id"]}
    if "has_vector" in c:
        return c["has_vector"] in vector
    if "is_empty" in c:
        return payload.get(c["is_empty"]["key"]) in (None, [], "")
    if "key" in c:
        v = payload.get(c["key"])
        m = c.get("match")
        if m is not None:
            return v == m["value"] if "value" in m else v in m["any"]
        r = c.get("range") or {}
        return not (("lt" in r and not (v is not None and v < r["lt"])))
    return _filter(point, pid, c)


def _filter(point, pid, f):
    if not f:
        return True
    if not all(_cond(point, pid, c) for c in f.get("must") or []):
        return False
    if any(_cond(point, pid, c) for c in f.get("must_not") or []):
        return False
    should = f.get("should")
    return not should or any(_cond(point, pid, c) for c in should)


def _score(vec, q, n=0):
    """Dense: dot. Sparse: dot times an IDF-like factor of the index's vector count `n` (a rebuild changes it)."""
    if isinstance(q, dict):
        d = dict(zip(vec.get("indices", []), vec.get("values", [])))
        return sum(d.get(i, 0.0) * v for i, v in zip(q["indices"], q["values"])) * (1 + math.log(1 + n))
    return sum(a * b for a, b in zip(vec, q))


class Fake:
    def __init__(self, points, rebuild="full", fail=None):
        self.cols = {ORIG: self.collection(points)}
        self.snapshots = {}
        self.calls = []
        self.bodies = []
        self.rebuild = rebuild  # "full": segments and sparse index change; "segments_only"; "status_only"; "none"
        self.fail = fail or {}
        self.delay = 0.0
        self.noop_delete = False
        self.resurrect = None           # a name re-created at the next GET /collections after its first DELETE
        self.pending = None
        self.recover_delay = 0.0
        self.recover_creates = True
        self.info_offset = 0            # info's points_count is approximate in Qdrant
        self.reject_checksum_field = False
        self.reject_tenant = 0          # an HTTP status refusing is_tenant, or 0
        self.hnsw_rebuild = True
        self.lock = threading.Lock()

    @staticmethod
    def live(col, name):
        return sum(1 for p in col["points"].values() if name in p["vector"])

    @staticmethod
    def collection(points):
        return {"points": points, "status": "green", "optimizer_status": "ok", "segments_count": 4,
                "config": {"params": {"vectors": {"dense": {"size": 4, "distance": "Cosine"}},
                                      "sparse_vectors": {"sparse": {"modifier": "idf"},
                                                         "text_lexical": {"modifier": "idf"}}},
                           "hnsw_config": {"m": 16}, "optimizer_config": {"deleted_threshold": 0.2}},
                "payload_schema": {"kb_id": {"data_type": "keyword"}, "doc_id": {"data_type": "keyword"}},
                "n_index": None}

    def info(self, c):
        col = self.cols[c]
        status = col["status"]
        if col.get("yellow_reads"):
            col["yellow_reads"] -= 1
            status = "yellow"
        return {"status": status, "optimizer_status": col["optimizer_status"],
                "points_count": len(col["points"]) + self.info_offset, "segments_count": col["segments_count"],
                "indexed_vectors_count": sum(1 for p in col["points"].values() if "dense" in p["vector"]),
                "config": col["config"], "payload_schema": col["payload_schema"]}

    @staticmethod
    def shape(pid, p, with_vector, with_payload=True):
        out = {"id": pid}
        if with_payload is True:
            out["payload"] = p["payload"]
        elif isinstance(with_payload, list):
            out["payload"] = {k: p["payload"][k] for k in with_payload if k in p["payload"]}
        if with_vector is True:
            out["vector"] = p["vector"]
        elif isinstance(with_vector, list):
            out["vector"] = {k: v for k, v in p["vector"].items() if k in with_vector}
        return out

    def handle(self, method, path, body):
        self.calls.append((method, path))
        self.bodies.append((method, path, body))
        if self.delay:
            time.sleep(self.delay)
        bare = path.split("?", 1)[0]
        for (m, pattern), status in self.fail.items():
            if m == method and re.search(pattern, bare):
                return status, {"status": {"error": "injected"}}
        if bare == "/telemetry" and method == "GET":
            cols = [{"id": n, "shards": [{"local": {"segments": [
                {"info": {"segment_type": "indexed", "num_points": len(c["points"])},
                 "vector_index_searches": [{"unfiltered_hnsw": {"count": c.get("searches", 0)}}]}]}}]}
                for n, c in self.cols.items()]
            return 200, {"result": {"collections": {"collections": cols}}}
        if bare == "/collections" and method == "GET":
            if self.pending is not None:
                self.cols[self.pending[0]] = self.pending[1]
                self.pending = None
            return 200, {"result": {"collections": [{"name": n} for n in self.cols]}}
        m = re.match(r"^/collections/([^/]+)(/.*)?$", bare)
        name, rest = m.group(1), m.group(2) or ""
        col = self.cols.get(name)
        if rest == "" and method == "GET":
            return (200, {"result": self.info(name)}) if col else (404, {"status": {"error": "not found"}})
        if rest == "" and method == "DELETE":
            gone = self.cols.pop(name, None)
            if gone is not None and name == self.resurrect:
                self.resurrect, self.pending = None, (name, gone)
            return 200, {"result": gone is not None}
        if rest == "" and method == "PUT":
            self.cols[name] = self.collection({})
            self.cols[name]["config"]["params"] = {k: body[k] for k in ("vectors", "sparse_vectors")}
            return 200, {"result": True}
        if rest == "" and method == "PATCH" and ("hnsw_config" in body or "vectors" in body):
            col.setdefault("hnsw_patches", []).append(body)
            if self.hnsw_rebuild:
                col["segments_count"] += 1
            return 200, {"result": True}
        if rest.startswith("/index/") and method == "DELETE":
            col["payload_schema"].pop(rest[len("/index/"):], None)
            return 200, {"result": {"status": "completed"}}
        if rest == "" and method == "PATCH":
            col["config"]["optimizer_config"].update(body.get("optimizers_config") or {})
            if self.rebuild in ("full", "segments_only", "segments_reorder"):
                col["segments_count"] += 1
            if self.rebuild == "full":
                col["n_index"] = self.live(col, "sparse")
            if self.rebuild == "status_only":
                col["yellow_reads"] = 2
            if self.rebuild == "segments_reorder":
                col["reverse_ties"] = True
            return 200, {"result": True}
        if rest == "/index" and method == "PUT":
            if isinstance(body["field_schema"], dict) and self.reject_tenant:
                return self.reject_tenant, {"status": {"error": "unknown field `is_tenant`"}}
            col["payload_schema"][body["field_name"]] = {"data_type": body["field_schema"],
                                                         "points": len(col["points"])}
            return 200, {"result": {"status": "completed"}}
        if rest == "/cluster" and method == "GET":
            return 200, {"result": {"peer_id": 1, "shard_count": 1, "local_shards": [
                {"shard_id": 0, "points_count": len(col["points"]), "state": "Active"}]}}
        if rest == "/snapshots" and method == "GET":
            return 200, {"result": [{"name": sn, "size": 10, "checksum": hashlib.sha256(("snap:" + sn).encode())
                                     .hexdigest()} for (cn, sn) in self.snapshots if cn == name]}
        if rest == "/snapshots" and method == "POST":
            sname = "%s-%d.snapshot" % (name, len(self.snapshots))
            self.snapshots[(name, sname)] = copy.deepcopy(col)
            return 200, {"result": {"name": sname, "size": 10,
                                    "checksum": hashlib.sha256(("snap:" + sname).encode()).hexdigest()}}
        if rest == "/snapshots/recover" and method == "PUT":
            if "checksum" in body and self.reject_checksum_field:
                return 422, {"status": {"error": "Json deserialize error: unknown field `checksum`"}}
            loc = re.match(r"^file:///qdrant/snapshots/([^/]+)/(.+)$", body["location"])
            if "checksum" in body and body["checksum"] != hashlib.sha256(("snap:" + loc.group(2)).encode()).hexdigest():
                return 400, {"status": {"error": "Snapshot checksum mismatch"}}
            self.cols[name] = copy.deepcopy(self.snapshots[(loc.group(1), loc.group(2))])
            self.cols[name]["n_index"] = self.live(self.cols[name], "sparse")   # the index as built
            return 200, {"result": True}
        if rest == "/points/scroll" and method == "POST":
            ids = sorted(pid for pid, p in col["points"].items() if _filter(p, pid, body.get("filter")))
            if body.get("offset") is not None:
                ids = [i for i in ids if i >= body["offset"]]
            limit = body.get("limit", 10)
            page, nxt = ids[:limit], (ids[limit] if len(ids) > limit else None)
            return 200, {"result": {"points": [self.shape(i, col["points"][i], body.get("with_vector"),
                                                          body.get("with_payload", True)) for i in page],
                                    "next_page_offset": nxt}}
        if rest == "/points/count" and method == "POST":
            return 200, {"result": {"count": sum(1 for pid, p in col["points"].items()
                                                 if _filter(p, pid, body.get("filter")))}}
        if rest == "/points" and method == "POST":
            return 200, {"result": [self.shape(str(i), col["points"][str(i)], body.get("with_vector"),
                                               body.get("with_payload", True))
                                    for i in body["ids"] if str(i) in col["points"]]}
        if rest == "/points" and method == "PUT":
            for p in body["points"]:
                col["points"][str(p["id"])] = {"payload": p.get("payload") or {}, "vector": dict(p["vector"])}
            return 200, {"result": {"status": "completed"}}
        if rest == "/points/vectors/delete" and method == "POST":
            if "vectors" in body:
                return 400, {"status": {"error": "unknown field `vectors`"}}
            if self.noop_delete:
                return 200, {"result": {"status": "completed"}}
            targets = [str(i) for i in body["points"]] if "points" in body else \
                [pid for pid, p in col["points"].items() if _filter(p, pid, body["filter"])]
            for pid in targets:
                for n in body["vector"]:
                    col["points"][pid]["vector"].pop(n, None)
            return 200, {"result": {"status": "completed"}}
        if rest == "/points/query" and method == "POST":
            col["searches"] = col.get("searches", 0) + 1
            return 200, {"result": {"points": self.query(col, body)}, "time": 0.001}
        return 404, {"status": {"error": "unhandled %s %s" % (method, path)}}

    def query(self, col, body):
        def leaf(node):
            out = []
            n = col["n_index"] if col["n_index"] is not None else self.live(col, node["using"])
            for pid, p in col["points"].items():
                if node["using"] in p["vector"] and _filter(p, pid, node.get("filter")):
                    score = _score(p["vector"][node["using"]], node["query"], n)
                    if score or not isinstance(node["query"], dict):   # sparse search returns overlapping points
                        out.append((pid, score))
            out.sort(key=lambda x: x[0], reverse=bool(col.get("reverse_ties")))
            out.sort(key=lambda x: -x[1])
            return out[:node.get("limit", 10)]
        if body.get("prefetch"):
            fused = {}
            for node in body["prefetch"]:
                for rank, (pid, _) in enumerate(leaf(node)):
                    fused[pid] = fused.get(pid, 0.0) + 1.0 / (rank + 1)
            ranked = sorted(fused.items(), key=lambda x: (-x[1], x[0]))[:body.get("limit", 10)]
        else:
            ranked = leaf(body)
        return [{"id": pid, "score": s} for pid, s in ranked]


def serve(fake):
    class H(http.server.BaseHTTPRequestHandler):
        def _go(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            if fake.recover_delay and self.command == "PUT" and "/snapshots/recover" in self.path:
                # Qdrant runs the recover to its end even when the client is gone, and only then creates it
                time.sleep(fake.recover_delay)
                if not fake.recover_creates:
                    fake.calls.append(("PUT", self.path + "#abandoned"))
                    return
            with fake.lock:
                status, out = fake.handle(self.command, self.path, body)
            raw = json.dumps(out).encode()
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except OSError:
                pass

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _go

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# ------------------------------------------------------------------------------------------------ fixtures
def point(kb, doc, content, ltks="tok", questions=None, label=None, sparse=(3, 4, 5, 6), lex=(200, 201, 202)):
    payload = {"id": "c-" + doc, "kb_id": kb, "doc_id": doc, "available_int": 1}
    if content is not None:
        payload["content_with_weight"] = content
    if ltks is not None:
        payload["content_ltks"] = ltks
    if questions is not None:
        payload["question_kwd"] = questions
    if label is not None:
        payload["artifact_label"] = label
    return {"payload": payload, "vector": {"dense": [0.1, 0.2, 0.3, 0.4],
                                           "sparse": {"indices": list(sparse), "values": [1.0] * len(sparse)},
                                           "text_lexical": {"indices": list(lex), "values": [1.0] * len(lex)}}}


def corpus():
    pts = {}

    def add(n, p):
        pid = "00000000-0000-0000-0000-%012d" % n
        p["payload"]["id"] = "chunk-%d" % n
        pts[pid] = p
    # 1, 2: the tokens every selected row shares; 7 and 9: the documents' title terms
    title = dict(ltks="", sparse=(1, 2, 7), lex=(100, 101))
    add(1, point(KB, "d1", "", **title))                      # selected: empty content
    add(2, point(KB, "d1", "<td></td>", **title))             # selected: markup-only
    add(3, point(KB, "d1", "", questions=["", ""], **title))  # selected: blank questions, empty content
    add(4, point(OTHER_KB, "d9", "   ", ltks="", sparse=(1, 2, 9), lex=(100, 102)))  # selected: other dataset
    add(5, point(KB, "d1", "real text about qi"))            # evidence
    add(6, point(KB, "d1", "content", questions=["", ""]))    # evidence: blank questions fall back to content
    add(7, point(KB, "d2", "", ltks=None))                    # not a chunk row (no content_ltks)
    add(8, point(KB, "d2", "", label="Figure 1", **title))    # evidence: label
    for n in range(9, 20):
        add(n, point(KB, "d3", "more text %d" % n))
    return pts, ["00000000-0000-0000-0000-%012d" % n for n in (1, 2, 3, 4)]


def store_body(clause=True):
    def flt():
        must_not = [{"key": "available_int", "range": {"lt": 1.0}}] + (["__CLAUSE__"] if clause else [])
        return {"must": [{"key": "kb_id", "match": {"any": [KB]}}, {"is_empty": {"key": "artifact_group_kind"}}],
                "must_not": must_not}
    body = {"limit": 10, "prefetch": [
        {"filter": flt(), "limit": 10, "query": [0.1, 0.2, 0.3, 0.4], "score_threshold": 0.0, "using": "dense"},
        {"filter": flt(), "limit": 10, "query": {"indices": [1, 3], "values": [1.0, 1.0]}, "using": "sparse"}],
        "query": {"fusion": "rrf"}, "with_payload": True, "with_vector": False}
    return json.dumps(body, sort_keys=True, separators=(",", ":")).replace('"__CLAUSE__"', CLAUSE)


def write_stores(root):
    for case in measure.CASES:
        req = store_body()
        entry = {"class": "qdrant", "method": "POST", "path": "/collections/%s/points/query" % ORIG, "seq": "3",
                 "request": req, "request_raw": req, "key": "k", "query": "", "endpoint": "", "status": "200"}
        (Path(root) / (case + ".json")).write_text(json.dumps({"case": case, "entries": [entry]}))


class FakeHost:
    def __init__(self, used=1 * 1024 ** 3, task_times=None, later_used=None, after_calls=0):
        self.used = used
        self.later_used, self.after_calls, self.mem_calls = later_used, after_calls, 0
        self.task_times = list(task_times or [])

    def docker_mem(self):
        self.mem_calls += 1
        used = self.later_used if self.later_used is not None and self.mem_calls > self.after_calls else self.used
        return {"raw": "fake", "used": used, "limit": 12 * 1024 ** 3}

    def mem_available(self):
        return 13 * 1000 ** 3

    def docker_stats(self, name):
        return {"Name": name, "CPUPerc": "1.00%", "at": "now"}

    def disk_free(self, path):
        return 500 * 1000 ** 3

    def task_time(self):
        value = self.task_times.pop(0) if self.task_times else "2026-10-14 20:15:29"
        return {"sql": measure.TASK_TIME_SQL, "value": value, "error": None, "verified": False}

    def copy_snapshot(self, collection, name, dest_dir):
        os.makedirs(dest_dir)
        path = os.path.join(dest_dir, name)
        Path(path).write_bytes(("snap:" + name).encode())
        return path


class FakeQdrantCase(unittest.TestCase):
    """The fake Qdrant, the fake host and the in-process driver with a real relay subprocess."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.stores, self.evidence, self.backup = root / "stores", root / "main", root / "backups"
        for d in (self.stores, self.evidence):
            d.mkdir()
        write_stores(self.stores)
        pts, self.selected = corpus()
        self.fake = Fake(pts)
        self.original = copy.deepcopy(pts)
        self.server = serve(self.fake)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.old = (measure.POLL_S, measure.SETTLE_S)
        measure.POLL_S, measure.SETTLE_S = 0.01, 0.2
        self.lock = root / "fq21b.lock"
        self.factory_calls = []

    def tearDown(self):
        measure.POLL_S, measure.SETTLE_S = self.old
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def relay(self, log=None):
        self.factory_calls.append(signal.getsignal(signal.SIGTERM))
        return measure.Relay([sys.executable, "-I", "-B", str(SCRIPT), "relay", self.url], ORIG, RUN, log)

    def run_main(self, *extra, host=None):
        argv = ["--evidence-root", str(self.evidence), "--run", RUN, "--stores", str(self.stores),
                "--main-harness", str(HERE / "harness"), "--backup-root", str(self.backup), "--expect-total", "4",
                "--rebuild-wait", "1", "--lock-file", str(self.lock)] + list(extra)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = measure.main(argv, host=host or FakeHost(), relay_factory=lambda: self.relay())
        return rc, out.getvalue(), err.getvalue()

    def evidence_dir(self):
        return self.evidence / measure.EVIDENCE_REL / RUN

    def writes(self):
        return [(m, p) for m, p in self.fake.calls if not (m == "GET" or (m == "POST" and READ_POSTS.match(
            p.split("?", 1)[0])))]


class MeasureTests(FakeQdrantCase):
    def test_guard_admits_only_reads_and_the_snapshot_on_the_original(self):
        g = lambda m, p: measure.guard(m, p, ORIG, RUN)  # noqa: E731
        for m, p in (("GET", "/collections"), ("GET", "/collections/" + ORIG),
                     ("POST", "/collections/%s/points/scroll" % ORIG), ("POST", "/collections/%s/points" % ORIG),
                     ("POST", "/collections/%s/points/count" % ORIG), ("POST", "/collections/%s/points/query" % ORIG),
                     ("POST", "/collections/%s/snapshots?wait=true" % ORIG),
                     ("PUT", "/collections/fq21b_scratch_%s/snapshots/recover" % RUN),
                     ("DELETE", "/collections/fq21b_compare_%s?timeout=600" % RUN),
                     ("PATCH", "/collections/fq21b_scratch_" + RUN)):
            g(m, p)
        for m, p in (("PUT", "/collections/%s/points" % ORIG), ("POST", "/collections/%s/points/delete" % ORIG),
                     ("POST", "/collections/%s/points/vectors/delete" % ORIG), ("DELETE", "/collections/" + ORIG),
                     ("PATCH", "/collections/" + ORIG), ("PUT", "/collections/%s/snapshots/recover" % ORIG),
                     ("DELETE", "/collections/fq21b_scratch_r20000101t000000"), ("PUT", "/collections/other"),
                     ("GET", "/cluster"), ("PUT", "/collections/%s/index" % ORIG)):
            with self.assertRaises(measure.Refused, msg=(m, p)):
                g(m, p)
        with self.assertRaises(measure.Refused):
            measure.drop(None, ORIG, RUN, ORIG)

    def test_selection_is_the_worktree_rule_on_chunk_rows_and_stable(self):
        su = measure.load_string_utils(str(HERE / "vendor" / "common" / "string_utils.py"))
        relay = self.relay()
        try:
            a = measure.select(relay, ORIG, su, str(HERE / "vendor" / "common" / "string_utils.py"))
            b = measure.select(relay, ORIG, su, str(HERE / "vendor" / "common" / "string_utils.py"))
        finally:
            relay.close()
        self.assertEqual([r["storage_id"] for r in a["rows"]], self.selected)
        self.assertEqual(a["non_chunk_rows"], 1)
        self.assertEqual(a["by_kb"], {KB: 3, OTHER_KB: 1})
        self.assertEqual(a["sha256"], b["sha256"])
        self.assertEqual(self.writes(), [])

    def test_dry_run_reads_only_and_writes_no_file(self):
        rc, out, err = self.run_main("--dry-run")
        self.assertEqual(rc, 0, err)
        report = json.loads(out)
        self.assertEqual(report["summary"]["selection_rows"], 4)
        self.assertEqual(report["problems"], [])
        self.assertTrue(report["planned_steps"])
        self.assertEqual(self.writes(), [])
        self.assertFalse(self.backup.exists())
        self.assertFalse((self.evidence / "docs").exists())
        self.assertEqual(self.fake.cols[ORIG]["points"], self.original)

    def test_refuses_to_start_when_an_fq21b_collection_exists(self):
        self.fake.cols["fq21b_scratch_r20000101t000000"] = Fake.collection({})
        rc, _, err = self.run_main()
        self.assertEqual(rc, 4, err)
        self.assertIn("fq21b_* collections exist", err)
        self.assertEqual(self.writes(), [])
        self.assertIn("fq21b_scratch_r20000101t000000", self.fake.cols)

    def test_memory_precondition_stops_before_any_write(self):
        rc, _, err = self.run_main(host=FakeHost(used=4 * 1024 ** 3))
        self.assertEqual(rc, 4, err)
        self.assertEqual(self.writes(), [])

    def check_full_run(self, rc, err):
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(self.fake.cols), [ORIG])
        self.assertEqual(self.fake.cols[ORIG]["points"], self.original)
        on_original = [(m, p) for m, p in self.writes() if p.startswith("/collections/%s" % ORIG)]
        self.assertEqual(on_original, [("POST", "/collections/%s/snapshots?wait=true" % ORIG)])
        ev = self.evidence_dir()
        for name in ("m0_preconditions.json", "fq21b_selection.json", "m0_snapshot.json", "m2_latency.json",
                     "m3_exact_pre.json", "m4_delete.json", "m5_after_delete.json", "m5_idf.json",
                     "m4d_upsert_probe.json", "summary.json", "calls.json", "end.json", "fq21b_measure.py"):
            self.assertTrue((ev / name).exists(), name)
        m4 = json.loads((ev / "m4_delete.json").read_text())
        self.assertEqual(m4["vectors_key"]["status"], 400)
        self.assertEqual(m4["verification"]["selected_with_vector"], {"dense": 0, "sparse": 0, "text_lexical": 0})
        self.assertEqual(m4["verification"]["without_dense"], 4)
        self.assertEqual(m4["idempotence"]["status"], 200)
        m5 = json.loads((ev / "m5_after_delete.json").read_text())
        for state in ("tombstoned", "rebuilt"):
            for case, c in m5[state]["checks"].items():
                self.assertTrue(c["dense_vs_m3_has_id"]["equal_ids_and_scores"], (state, case))
                self.assertEqual(c["selected_in_answers"], [], (state, case))
        end = json.loads((ev / "end.json").read_text())
        self.assertEqual((end["rc"], end["failure"]), (0, None))
        return json.loads((ev / "summary.json").read_text())

    def test_full_run_with_an_observed_rebuild(self):
        rc, _, err = self.run_main()
        summary = self.check_full_run(rc, err)
        self.assertTrue(summary["rebuild_observed"])
        self.assertTrue(summary["rebuild_effective"])
        self.assertFalse(any("fq21b_compare_" in p for _, p in self.fake.calls))
        sel = json.loads((self.evidence_dir() / "fq21b_selection.json").read_text())
        self.assertEqual([r["storage_id"] for r in sel["rows"]], self.selected)
        probes = json.loads((self.evidence_dir() / "m1_probes.json").read_text())
        # review #7: the title probe keeps only indices no selected row of another document has
        self.assertEqual(probes["sparse_title"]["body"]["query"]["indices"], [7])
        idf = json.loads((self.evidence_dir() / "m5_idf.json").read_text())
        self.assertTrue(idf["compare"]["tombstoned_vs_pre"]["sparse_noshare"]["identical"])
        self.assertFalse(idf["compare"]["rebuilt_vs_tombstoned"]["sparse_noshare"]["identical"])
        m5 = json.loads((self.evidence_dir() / "m5_after_delete.json").read_text())
        for state in ("tombstoned", "rebuilt"):
            for case, c in m5[state]["checks"].items():
                self.assertTrue(c["hybrid_vs_m3_has_id_both"]["equal_ids"], (state, case))
                self.assertIn("hybrid_vs_m3_has_id_dense_only", c["informational"])
                self.assertEqual(len(c["approx"]["per_send"]), 5)
                self.assertIsNotNone(c["scratch_pre_without_median_ms"])
        end = json.loads((self.evidence_dir() / "end.json").read_text())
        self.assertEqual(end["journal"], ["fq21b_scratch_" + RUN, "fq21b_upsertprobe_" + RUN])

    def fallback_run(self):
        rc, _, err = self.run_main()
        summary = self.check_full_run(rc, err)
        m5 = json.loads((self.evidence_dir() / "m5_after_delete.json").read_text())
        self.assertEqual(m5["rebuilt"]["fallback"], "fresh comparison collection")
        self.assertTrue(m5["rebuilt"]["verification"]["ok"])
        self.assertEqual(m5["rebuilt"]["vector_counts"]["dense"], len(self.original) - 4)
        # review #1: the selection is written as vector {} during the fill; no delete pass on compare
        compare = "fq21b_compare_" + RUN
        empties = [pt["id"] for m, p, b in self.fake.bodies if m == "PUT" and p.startswith(
            "/collections/%s/points" % compare) for pt in b["points"] if pt["vector"] == {}]
        self.assertEqual(sorted(empties), self.selected)
        self.assertFalse([p for m, p in self.fake.calls if "vectors/delete" in p and compare in p])
        # one extra collection at a time: scratch is dropped before compare is created
        events = [m for m, p in self.fake.calls if m in ("PUT", "DELETE")
                  and re.match(r"^/collections/fq21b_[a-z]+_%s(/snapshots/recover)?(\?.*)?$" % RUN, p)]
        self.assertEqual(events[:6], ["PUT", "DELETE", "PUT", "DELETE", "PUT", "DELETE"])
        return summary

    def test_full_run_falls_back_to_a_fresh_collection_without_a_rebuild(self):
        self.fake.rebuild = "none"
        summary = self.fallback_run()
        self.assertFalse(summary["rebuild_observed"])

    def test_a_segment_change_without_an_index_change_is_not_a_rebuild(self):
        # review #5: segments changed, but the no-shared-term probe's scores did not: the fallback is used
        self.fake.rebuild = "segments_only"
        summary = self.fallback_run()
        self.assertTrue(summary["rebuild_observed"])
        self.assertFalse(summary["rebuild_effective"])

    def test_a_status_flip_alone_is_not_a_rebuild(self):
        # review #5: yellow -> green after the PATCH without a segment or index change
        self.fake.rebuild = "status_only"
        summary = self.fallback_run()
        self.assertFalse(summary["rebuild_observed"])
        m5 = json.loads((self.evidence_dir() / "m5_after_delete.json").read_text())
        self.assertIn("yellow", json.dumps(m5["rebuilt"]["observation"]["states"]))

    def test_an_incomplete_delete_stops_before_m5(self):
        # review #2
        self.fake.noop_delete = True
        rc, _, err = self.run_main()
        self.assertEqual(rc, 4, err)
        self.assertIn("delete is incomplete", err)
        self.assertFalse([p for m, p in self.fake.calls if m == "PATCH"])
        self.assertEqual(sorted(self.fake.cols), [ORIG])
        m4 = json.loads((self.evidence_dir() / "m4_delete.json").read_text())
        self.assertFalse(m4["verification"]["ok"])

    def test_a_failure_drops_the_scratch_collection_through_a_fresh_relay(self):
        self.fake.fail = {("PATCH", r"^/collections/fq21b_scratch_"): 500}
        self.fake.resurrect = "fq21b_scratch_" + RUN     # an in-flight recover lands after the cleanup DELETE
        rc, _, err = self.run_main()
        self.assertEqual(rc, 2, err)
        self.assertEqual(sorted(self.fake.cols), [ORIG])
        end = json.loads((self.evidence_dir() / "end.json").read_text())
        self.assertIn("PATCH", end["failure"])
        self.assertEqual(end["dropped"], ["fq21b_scratch_" + RUN])
        self.assertEqual([r["name"] for r in end["reappeared"]], ["fq21b_scratch_" + RUN])
        self.assertEqual(self.fake.cols[ORIG]["points"], self.original)
        # review #3/#11: cleanup ran through a second relay, with SIGTERM ignored
        self.assertEqual(len(self.factory_calls), 2)
        self.assertIs(self.factory_calls[1], signal.SIG_IGN)
        self.assertIsNot(signal.getsignal(signal.SIGTERM), signal.SIG_IGN)

    def test_a_same_run_collection_it_did_not_create_is_never_dropped(self):
        # review #4
        mine = "fq21b_scratch_" + RUN
        self.fake.cols[mine] = Fake.collection({})
        rc, _, err = self.run_main()
        self.assertEqual(rc, 4, err)
        self.assertIn(mine, self.fake.cols)
        self.assertFalse([p for m, p in self.fake.calls if m == "DELETE"])

    def test_a_held_lock_refuses_a_second_invocation(self):
        held = measure.take_lock(str(self.lock), "r20261015t000000")
        try:
            rc, _, err = self.run_main()
        finally:
            held.close()
        self.assertEqual(rc, 4)
        self.assertIn("holds", err)
        self.assertEqual(self.fake.calls, [])

    def test_a_hung_relay_is_stopped_and_never_reused(self):
        removed = []
        hang = [sys.executable, "-I", "-B", "-c", "import time; time.sleep(60)"]
        relay = measure.Relay(hang, ORIG, RUN, name="fq21b-relay-test", remove=lambda n: removed.append(n) or {},
                              present=lambda n: False)
        old = measure.READ_MARGIN_S
        measure.READ_MARGIN_S = 0
        try:
            with self.assertRaises(TimeoutError):
                relay.call("GET", "/collections", timeout=0.3)
        finally:
            measure.READ_MARGIN_S = old
        self.assertTrue(relay.broken)
        self.assertEqual(removed, ["fq21b-relay-test"])
        self.assertIsNotNone(relay.proc.poll())
        with self.assertRaises(RuntimeError):
            relay.call("GET", "/collections")
        relay.close()

    def test_a_selected_id_in_any_approximate_send_is_reported(self):
        # review #8
        ref = [["a", 1.0], ["b", 0.5]]
        run = {"sends": [{"answer": [["a", 1.0], ["s1", 0.9]]}] + [{"answer": ref}] * 4}
        out = measure.latency_checks(run, ref, {"s1"})
        self.assertEqual(out["selected_any_send"], ["s1"])
        self.assertEqual([p["selected"] for p in out["per_send"]], [["s1"], [], [], [], []])

    def test_the_selection_digest_ignores_the_predicate_path(self):
        # review #13
        rows = [{"storage_id": "x"}]
        self.assertEqual(measure.selection_sha256(rows, "abc"), measure.selection_sha256(rows, "abc"))
        self.assertNotEqual(measure.selection_sha256(rows, "abc"), measure.selection_sha256(rows, "abd"))

    def test_a_failed_task_time_query_stops_before_the_snapshot(self):
        # review #10
        host = FakeHost()
        host.task_time = lambda: {"sql": "x", "value": None, "error": "denied", "verified": False}
        rc, _, err = self.run_main(host=host)
        self.assertEqual(rc, 4, err)
        self.assertIn("task_time_ok", err)
        self.assertEqual(self.writes(), [])

    def test_every_call_is_bounded_by_its_timeout(self):
        self.fake.delay = 1.0
        relay = self.relay()
        try:
            start = time.monotonic()
            out = relay.call("GET", "/collections", timeout=0.2, ok=None)
        finally:
            relay.close()
        self.assertIsNone(out["status"])
        self.assertIn("timed out", out["error"])
        self.assertLess(time.monotonic() - start, 5)

    def interrupted_recover(self, creates):
        # The host gives up on the recover after ~1 s (relay aborted) while 9 s of the recover budget remain.
        self.fake.recover_delay, self.fake.recover_creates = 2.0, creates
        old = (measure.READ_MARGIN_S, dict(measure.BUDGET))
        measure.BUDGET["recover"] = 10
        measure.READ_MARGIN_S = -9
        try:
            rc, _, err = self.run_main()
        finally:
            measure.READ_MARGIN_S = old[0]
            measure.BUDGET.clear()
            measure.BUDGET.update(old[1])
        return rc, err, json.loads((self.evidence_dir() / "end.json").read_text())

    def test_a_recover_that_lands_after_the_interruption_is_dropped(self):
        # review F1
        rc, err, end = self.interrupted_recover(creates=True)
        self.assertEqual(rc, 2, err)
        self.assertIn("TimeoutError", end["failure"])
        self.assertEqual(end["recover_pending"]["name"], "fq21b_scratch_" + RUN)
        self.assertEqual([r["name"] for r in end["reappeared"]], ["fq21b_scratch_" + RUN])
        self.assertEqual(end["errors"], [])
        time.sleep(0.3)
        self.assertEqual(sorted(self.fake.cols), [ORIG])

    def test_a_recover_that_never_lands_is_a_cleanup_error(self):
        # review F1
        rc, err, end = self.interrupted_recover(creates=False)
        self.assertEqual(rc, 2, err)
        self.assertTrue(any("recover may still be running" in e for e in end["errors"]), end["errors"])

    def test_a_relay_side_recover_timeout_keeps_the_recover_pending(self):
        # review F1: the relay's own HTTP timeout (status None) is no answer; the recover may still land
        self.fake.recover_delay, self.fake.recover_creates = 2.0, True
        old = dict(measure.BUDGET)
        measure.BUDGET["recover"] = 1
        try:
            rc, _, err = self.run_main()
        finally:
            measure.BUDGET.clear()
            measure.BUDGET.update(old)
        end = json.loads((self.evidence_dir() / "end.json").read_text())
        self.assertEqual(rc, 2, err)
        self.assertIn("recover answered None", end["failure"])
        self.assertEqual(end["recover_pending"]["name"], "fq21b_scratch_" + RUN)
        self.assertTrue(any("recover may still be running" in e for e in end["errors"]), end["errors"])

    def test_an_unconfirmed_relay_removal_is_a_cleanup_error_and_the_recorded_rc(self):
        # review F2 and F4: docker rm -f fails twice, docker ps still lists the container
        tries = []

        def factory():
            self.factory_calls.append(signal.getsignal(signal.SIGTERM))
            return measure.Relay([sys.executable, "-I", "-B", str(SCRIPT), "relay", self.url], ORIG, RUN,
                                 name="fq21b-relay-%s-%d" % (RUN, len(self.factory_calls)),
                                 remove=lambda n: tries.append(n) or {"rc": 124}, present=lambda n: True)
        argv = ["--evidence-root", str(self.evidence), "--run", RUN, "--stores", str(self.stores), "--main-harness",
                str(HERE / "harness"), "--backup-root", str(self.backup), "--expect-total", "4", "--rebuild-wait", "1",
                "--lock-file", str(self.lock)]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = measure.main(argv, host=FakeHost(), relay_factory=factory)
        end = json.loads((self.evidence_dir() / "end.json").read_text())
        self.assertEqual(rc, 5)
        self.assertEqual(end["rc"], 5)
        self.assertTrue(any("may still exist" in e for e in end["errors"]), end["errors"])
        self.assertEqual(tries, ["fq21b-relay-%s-1" % RUN] * 2)
        self.assertFalse(end["old_relay_removed"]["ok"])

    def test_a_tie_reorder_without_a_score_change_is_not_a_rebuild(self):
        # review F3
        self.fake.rebuild = "segments_reorder"
        summary = self.fallback_run()
        self.assertTrue(summary["rebuild_observed"])
        self.assertFalse(summary["rebuild_effective"])
        self.assertFalse(measure.rebuild_effective({"common": 5, "equal_scores": True, "identical": False}))
        self.assertTrue(measure.rebuild_effective({"common": 5, "equal_scores": False, "identical": False}))
        self.assertFalse(measure.rebuild_effective({"common": 0, "equal_scores": True, "identical": False}))

    def test_a_changed_original_refuses_the_fallback(self):
        # review F6: the task time moved between M0 and the fallback
        self.fake.rebuild = "none"
        rc, _, err = self.run_main(host=FakeHost(task_times=["t0", "t1"]))
        self.assertEqual(rc, 4, err)
        self.assertIn("original changed", err)
        self.assertFalse([p for m, p in self.fake.calls if "fq21b_compare_" in p])
        self.assertEqual(sorted(self.fake.cols), [ORIG])

    def test_totals_are_exact_counts_not_info(self):
        # review F7: info's points_count is approximate
        self.fake.info_offset = 3
        rc, _, err = self.run_main()
        self.check_full_run(rc, err)

    def test_the_module_imports_without_a_temporary_directory(self):
        # The relay imports this file in a read-only container with no writable temporary directory.
        import tempfile
        saved = tempfile.gettempdir
        tempfile.gettempdir = lambda: (_ for _ in ()).throw(FileNotFoundError("no usable temporary directory"))
        try:
            spec = importlib.util.spec_from_file_location("fq21b_measure_import_check", SCRIPT)
            spec.loader.exec_module(importlib.util.module_from_spec(spec))
        finally:
            tempfile.gettempdir = saved

    def test_the_has_id_exclusion_goes_into_dense_leaves_only(self):
        body = json.loads(store_body(clause=False))
        out = measure.with_has_id(body, ["a", "b"])
        dense, sparse = out["prefetch"]
        self.assertIn({"has_id": ["a", "b"]}, dense["filter"]["must_not"])
        self.assertNotIn({"has_id": ["a", "b"]}, sparse["filter"]["must_not"])
        self.assertNotIn("has_id", json.dumps(body))
        self.assertEqual(measure.dense_only(body)["using"], "dense")


class PriorSnapshot:
    """A previous step-M run whose snapshot --mode legs/indexes may reuse."""
    PRIOR = "r20261015t125812"

    def prior_snapshot(self, **identity):
        """A previous step-M run's m0_snapshot.json and its host copy, and the snapshot in the fake's list."""
        name = ORIG + "-prior.snapshot"
        self.fake.snapshots[(ORIG, name)] = copy.deepcopy(self.fake.cols[ORIG])
        copy_dir = self.backup / self.PRIOR
        copy_dir.mkdir(parents=True)
        (copy_dir / name).write_bytes(("snap:" + name).encode())
        digest = hashlib.sha256(("snap:" + name).encode()).hexdigest()
        su = measure.load_string_utils(str(HERE / "vendor" / "common" / "string_utils.py"))
        relay = self.relay()
        try:
            sel = measure.select(relay, ORIG, su, str(HERE / "vendor" / "common" / "string_utils.py"))
        finally:
            relay.close()
        self.factory_calls.clear()
        ident = {"points_count": len(self.original), "selection_sha256": sel["sha256"],
                 "task_time": {"value": "2026-10-14 20:15:29"}, "snapshot_sha256": digest}
        ident.update(identity)
        rec = {"name": name, "qdrant_checksum": digest, "copy": str(copy_dir / name), "copy_sha256": digest,
               "size": 10, "identity": ident}
        prior = self.evidence / measure.EVIDENCE_REL / self.PRIOR
        prior.mkdir(parents=True)
        (prior / "m0_snapshot.json").write_text(json.dumps(rec))
        return name


class LegsTests(PriorSnapshot, FakeQdrantCase):
    """--mode legs against the fake: snapshot reuse under N10, the variants, alternation, exact sends, states."""

    def run_legs(self, *extra):
        return self.run_main("--mode", "legs", "--reuse-snapshot-from", self.PRIOR, *extra)

    def test_legs_reuses_the_snapshot_and_measures_every_leg(self):
        name = self.prior_snapshot()
        self.fake.calls.clear()
        rc, _, err = self.run_legs()
        self.assertEqual(rc, 0, err)
        self.assertFalse([c for c in self.fake.calls if c == ("POST", "/collections/%s/snapshots?wait=true" % ORIG)])
        self.assertTrue(any(name in json.dumps(b) for m, p, b in self.fake.bodies if "recover" in p))
        self.assertEqual(sorted(self.fake.cols), [ORIG])
        self.assertEqual(self.fake.cols[ORIG]["points"], self.original)
        ev = self.evidence_dir()
        timings = json.loads((ev / "legs_timings.json").read_text())
        self.assertEqual(sorted(timings), ["pre", "rebuilt", "tombstoned"])
        post = {"hybrid_without", "hybrid_without_nopayload", "dense_without", "sparse_without",
                "dense_without_payload_on", "dense_kb_only"}
        pre = post | {"hybrid_with", "hybrid_with_nopayload", "dense_with", "sparse_with"}
        for state, rec in timings.items():
            self.assertEqual(sorted(rec["cases"]), sorted(measure.CASES))
            self.assertEqual(sorted(rec["warmup"]), sorted(measure.CASES))
            for case, variants in rec["cases"].items():
                self.assertEqual(set(variants), pre if state == "pre" else post, (state, case))
                self.assertEqual(set(rec["warmup"][case]), set(variants))
                for v, r in variants.items():
                    self.assertEqual(len(r["sends"]), 5)
                    self.assertTrue(all("qdrant_time" in x and "ms" in x and "answer" in x for x in r["sends"]))
                    self.assertIn("exact", r)
                    self.assertIn("median_ms_r1", r)
                detail = rec["detail"][case]
                self.assertEqual(len(detail["load"]), 5)
                self.assertIn("loadavg", detail["load"][0])
                self.assertIn(measure.WATCH_CONTAINER, json.dumps(detail["load"][0]["watch"]))
                # every variant's 5 sends counted between the before and after telemetry reads
                searches = detail["telemetry_delta"]["shards"][0]["local"]["segments"][0]["vector_index_searches"]
                self.assertEqual(searches[0]["unfiltered_hnsw"]["count"], 5 * len(variants))
        states = json.loads((ev / "legs_states.json").read_text())
        for state_name, st in states.items():
            self.assertIn("vector_index_searches", st["detail"]["segments"][0])
            self.assertIn("collection_hnsw", st["full_scan_threshold"])
            counts = st["filter_counts"]["tcm-q7-r0"]
            self.assertEqual(sorted(counts["hybrid_without"]), ["dense", "sparse"])
            self.assertGreater(counts["dense_kb_only"]["dense"], counts["dense_without"]["dense"] - 1)
            if state_name == "pre":
                self.assertLess(counts["dense_with"]["dense"], counts["dense_without"]["dense"])
            self.assertIn("hnsw_config", st["config"])
            self.assertEqual(sorted(st["base_filter_indexes"]), sorted(measure.BASE_FILTER_FIELDS))
            self.assertEqual(st["base_filter_indexes"]["kb_id"], {"data_type": "keyword"})
            self.assertIsNone(st["base_filter_indexes"]["available_int"])
            self.assertEqual(len(st["detail"]["segments"]), 1)
            self.assertIn("local_shards", st["detail"]["cluster"])
            self.assertIn(measure.WATCH_CONTAINER, st["docker_stats"])
        summary = json.loads((ev / "legs_summary.json").read_text())
        self.assertTrue(summary["reuse"]["reuse"])
        self.assertIn(measure.WATCH_CONTAINER, summary["docker_stats_start"])
        self.assertIn(measure.WATCH_CONTAINER, summary["docker_stats_end"])
        self.assertTrue(summary["delete"]["verification"]["ok"])
        self.assertEqual(len(summary["table"]["pre"]["tcm-q7-r0"]["dense_kb_only"]), len(measure.TABLE_COLUMNS))
        self.assertTrue(summary["recover"]["recover"]["checksum_sent"])
        self.assertFalse(summary["recover"]["recover"]["retried_without_checksum"])
        recover = [b for m, p, b in self.fake.bodies if "recover" in p]
        self.assertEqual(recover[0]["checksum"], hashlib.sha256(("snap:" + name).encode()).hexdigest())

    def test_legs_retries_the_recover_without_a_refused_checksum_field(self):
        self.prior_snapshot()
        self.fake.reject_checksum_field = True
        rc, _, err = self.run_legs()
        self.assertEqual(rc, 0, err)
        summary = json.loads((self.evidence_dir() / "legs_summary.json").read_text())
        self.assertTrue(summary["recover"]["recover"]["retried_without_checksum"])
        self.assertEqual(summary["recover"]["recover"]["first_status"], 422)

    def test_legs_refuses_reuse_when_the_listed_size_differs(self):
        self.prior_snapshot(points_count=len(self.original))
        rec_path = self.evidence / measure.EVIDENCE_REL / self.PRIOR / "m0_snapshot.json"
        rec = json.loads(rec_path.read_text())
        rec["size"] = 11
        rec_path.write_text(json.dumps(rec))
        rc, out, err = self.run_legs("--dry-run")
        self.assertEqual(rc, 0, err)
        self.assertFalse(json.loads(out)["summary"]["reuse"]["checks"]["listed_size"])

    def test_legs_takes_a_new_snapshot_when_the_task_time_changed(self):
        self.prior_snapshot(task_time={"value": "earlier"})
        self.fake.calls.clear()
        rc, _, err = self.run_legs()
        self.assertEqual(rc, 0, err)
        self.assertIn(("POST", "/collections/%s/snapshots?wait=true" % ORIG), self.fake.calls)
        summary = json.loads((self.evidence_dir() / "legs_summary.json").read_text())
        self.assertFalse(summary["reuse"]["reuse"])
        self.assertFalse(summary["reuse"]["checks"]["task_time"])
        self.assertIn("new_snapshot", summary)

    def test_legs_refuses_reuse_when_the_copy_changed(self):
        name = self.prior_snapshot()
        (self.backup / self.PRIOR / name).write_bytes(b"tampered")
        rc, out, err = self.run_legs("--dry-run")
        self.assertEqual(rc, 0, err)
        report = json.loads(out)
        self.assertFalse(report["summary"]["reuse"]["checks"]["copy_sha256"])
        self.assertEqual(self.writes(), [])

    def test_legs_skips_the_rebuilt_state_without_an_effective_rebuild(self):
        self.prior_snapshot()
        self.fake.rebuild = "segments_reorder"
        rc, _, err = self.run_legs()
        self.assertEqual(rc, 0, err)
        timings = json.loads((self.evidence_dir() / "legs_timings.json").read_text())
        self.assertEqual(sorted(timings), ["pre", "tombstoned"])
        summary = json.loads((self.evidence_dir() / "legs_summary.json").read_text())
        self.assertIn("rebuilt_skipped", summary)

    def test_legs_stops_after_an_incomplete_delete(self):
        self.prior_snapshot()
        self.fake.noop_delete = True
        rc, _, err = self.run_legs()
        self.assertEqual(rc, 4, err)
        self.assertIn("delete is incomplete", err)
        timings = json.loads((self.evidence_dir() / "legs_timings.json").read_text())
        self.assertEqual(sorted(timings), ["pre"])
        self.assertEqual(sorted(self.fake.cols), [ORIG])

    def test_the_kb_only_body_keeps_only_the_kb_condition(self):
        body = json.loads(store_body(clause=False))
        dense = measure.leaf_only(body, "dense")
        kb = measure.kb_only(dense)
        self.assertEqual(kb["filter"], {"must": [{"key": "kb_id", "match": {"any": [KB]}}]})
        self.assertEqual(kb["query"], dense["query"])
        self.assertEqual(measure.leaf_only(body, "sparse")["using"], "sparse")
        self.assertNotIn("prefetch", dense)

    def test_warmup_then_alternating_rounds_then_all_exact_sends(self):
        seen = []

        class Rec:
            def call(self, method, path, body=None, timeout=120, ok=(200,)):
                if path.endswith("/points/query"):
                    seen.append((body.get("tag"), bool((body.get("params") or {}).get("exact"))))
                    return {"result": {"points": []}, "elapsed_ms": 1.0, "time": 0.001}
                return {"status": 200, "result": {}, "error": None}

        class Px:
            @staticmethod
            def exact_body(b):
                return dict(b, params={"exact": True})

        class Args:
            watch_container = "w"
        variants = {"k1": {"a": {"tag": "a"}, "b": {"tag": "b"}}, "k2": {"c": {"tag": "c"}}}
        out = measure.measure_state(Rec(), FakeHost(), Args(), "c", variants, Px(), sends=3)
        tags = [t for t, _ in seen]
        exact = [e for _, e in seen]
        # warm-up over every variant of every case, then the rounds per case (alternating), then every exact send
        self.assertEqual(tags, ["a", "b", "c", "a", "b", "b", "a", "a", "b", "c", "c", "c", "a", "b", "c"])
        self.assertEqual(exact, [False] * 12 + [True] * 3)
        self.assertEqual(sorted(out["warmup"]), ["k1", "k2"])
        self.assertEqual([x["round"] for x in out["cases"]["k1"]["a"]["sends"]], [0, 1, 2])


class IndexesTests(PriorSnapshot, FakeQdrantCase):
    """--mode indexes: the legs machinery plus payload indexes on scratch only."""

    def run_legs(self, *extra):
        return self.run_main("--mode", "indexes", "--reuse-snapshot-from", self.PRIOR, *extra)

    STATES = ["deleted_indexed_hnsw_rebuilt", "indexed", "indexed_hnsw_rebuilt", "indexed_plus_clause_fields",
              "post_unindexed", "pre", "rebuilt", "tombstoned"]

    def test_indexes_measures_every_state_on_scratch_only(self):
        self.prior_snapshot()
        self.fake.calls.clear()
        rc, _, err = self.run_legs()
        self.assertEqual(rc, 0, err)
        index_puts = [p for m, p in self.fake.calls if m == "PUT" and p.split("?")[0].endswith("/index")]
        self.assertEqual(len(index_puts), 2 * len(measure.INDEX_FIELDS) + len(measure.CLAUSE_INDEX_FIELDS))
        self.assertTrue(all(p.startswith("/collections/fq21b_scratch_%s/" % RUN) for p in index_puts))
        index_drops = [p for m, p in self.fake.calls if m == "DELETE" and "/index/" in p]
        self.assertEqual(len(index_drops), len(measure.INDEX_FIELDS) + len(measure.CLAUSE_INDEX_FIELDS))
        self.assertTrue(all(p.startswith("/collections/fq21b_scratch_%s/" % RUN) for p in index_drops))
        self.assertEqual(self.fake.cols[ORIG]["payload_schema"], Fake.collection({})["payload_schema"])
        self.assertEqual(sorted(self.fake.cols), [ORIG])
        ev = self.evidence_dir()
        timings = json.loads((ev / "indexes_timings.json").read_text())
        self.assertEqual(sorted(timings), self.STATES)
        for st in ("pre", "indexed", "indexed_plus_clause_fields", "indexed_hnsw_rebuilt", "post_unindexed"):
            self.assertIn("hybrid_with", timings[st]["cases"]["tcm-q7-r0"], st)
        for st in ("tombstoned", "rebuilt", "deleted_indexed_hnsw_rebuilt"):
            self.assertNotIn("hybrid_with", timings[st]["cases"]["tcm-q7-r0"], st)
        states = json.loads((ev / "indexes_states.json").read_text())
        built = states["indexed"]["indexes_built"]
        self.assertEqual([c["field"] for c in built["created"]], [f for f, _ in measure.INDEX_FIELDS])
        self.assertEqual(built["created"][0]["schema"], "keyword")          # kb_id plain by default
        self.assertEqual(built["payload_schema"]["available_int"]["data_type"], "integer")
        self.assertTrue(built["green"])
        self.assertTrue(built["memory"]["ok"])
        self.assertIn("points", built["payload_schema"]["doc_id"])
        self.assertEqual(built["coverage"]["kb_id"], {"payload_schema_points": len(self.original),
                                                      "non_empty_count": len(self.original)})
        self.assertFalse(built["rebuild_seen"])         # a payload index alone changes no segment in the fake
        clause = states["indexed_plus_clause_fields"]["indexes_built"]
        self.assertEqual(sorted(c["field"] for c in clause["created"]), ["artifact_label", "question_kwd"])
        self.assertEqual(clause["coverage"]["question_kwd"]["non_empty_count"], 2)   # rows 3 and 6: ["", ""]
        self.assertEqual(states["indexed"]["base_filter_indexes"]["navigation_kind_kwd"]["data_type"], "keyword")
        hnsw = states["indexed_hnsw_rebuilt"]["hnsw_rebuild"]
        self.assertEqual((hnsw["patch"], hnsw["level"]), ({"hnsw_config": {"ef_construct": 101}}, "collection"))
        self.assertTrue(hnsw["observation"]["observed"])
        dropped = states["post_unindexed"]["indexes_dropped"]
        self.assertEqual(len(dropped["dropped"]), 7)
        self.assertTrue(all(v is None for v in states["post_unindexed"]["base_filter_indexes"].values()))
        self.assertIsNone(states["tombstoned"]["base_filter_indexes"]["kb_id"])
        self.assertIsNotNone(states["deleted_indexed_hnsw_rebuilt"]["base_filter_indexes"]["kb_id"])
        self.assertIn("hnsw_rebuild", states["deleted_indexed_hnsw_rebuilt"])
        for st in ("indexed", "indexed_plus_clause_fields", "indexed_hnsw_rebuilt", "post_unindexed"):
            for case, rows in states[st]["equality_vs_pre"].items():
                for v, row in rows.items():
                    self.assertTrue(row["exact"]["equal_ids_and_scores"], (st, case, v))
        for st in ("tombstoned", "rebuilt", "deleted_indexed_hnsw_rebuilt"):
            for case, rows in states[st]["equality_vs_pre"].items():
                self.assertNotIn("dense_with", rows)
                for v, row in rows.items():
                    self.assertTrue(row["exact"]["prefix_equal"], (st, case, v))
        summary = json.loads((ev / "indexes_summary.json").read_text())
        self.assertEqual(summary["mode"], "indexes")
        self.assertEqual((summary["equality_ok"], summary["equality_failures"]), (True, []))
        self.assertEqual(summary["state_labels"]["indexed"], measure.STATE_LABELS["indexed"])
        self.assertIn("payload index only", summary["state_labels"]["indexed_plus_clause_fields"])
        self.assertIn("text index", summary["note_clause_content"])
        self.assertEqual(summary["indexes_rebuild_seen"], {"indexed": False, "indexed_plus_clause_fields": False,
                                                           "deleted_indexed_hnsw_rebuilt": False})
        self.assertEqual(summary["hnsw_rebuild_observed"], {"indexed_hnsw_rebuilt": True,
                                                            "deleted_indexed_hnsw_rebuilt": True})
        self.assertEqual(summary["table_columns"][:2], ["exact_ms", "exact_qdrant_s"])
        row = summary["table"]["indexed"]["tcm-q7-r0"]["dense_without"]
        self.assertEqual(row[0], timings["indexed"]["cases"]["tcm-q7-r0"]["dense_without"]["exact"]["ms"])

    def test_indexes_records_an_unobserved_hnsw_rebuild_and_still_measures(self):
        self.prior_snapshot()
        self.fake.hnsw_rebuild = False
        rc, _, err = self.run_legs()
        self.assertEqual(rc, 0, err)
        summary = json.loads((self.evidence_dir() / "indexes_summary.json").read_text())
        self.assertEqual(summary["hnsw_rebuild_observed"], {"indexed_hnsw_rebuilt": False,
                                                            "deleted_indexed_hnsw_rebuilt": False})
        timings = json.loads((self.evidence_dir() / "indexes_timings.json").read_text())
        self.assertEqual(sorted(timings), self.STATES)

    def test_the_hnsw_patch_goes_to_the_dense_vector_when_it_sets_ef_construct(self):
        self.fake.cols[ORIG]["config"]["params"]["vectors"]["dense"]["hnsw_config"] = {"ef_construct": 64}
        self.prior_snapshot()
        rc, _, err = self.run_legs()
        self.assertEqual(rc, 0, err)
        states = json.loads((self.evidence_dir() / "indexes_states.json").read_text())
        hnsw = states["indexed_hnsw_rebuilt"]["hnsw_rebuild"]
        self.assertEqual((hnsw["patch"], hnsw["level"]),
                         ({"vectors": {"dense": {"hnsw_config": {"ef_construct": 65}}}}, "dense vector"))

    def test_memory_before_an_index_build_refuses(self):
        # passes the precondition and the recover gate, then qdrant-go grows past the index allowance
        self.prior_snapshot()
        host = FakeHost(later_used=int(9.5 * 1024 ** 3), after_calls=2)
        rc, _, err = self.run_main("--mode", "indexes", "--reuse-snapshot-from", self.PRIOR, host=host)
        self.assertEqual(rc, 4, err)
        self.assertIn("memory before the index build", err)
        self.assertFalse([p for m, p in self.fake.calls if m == "PUT" and "/index" in p])
        self.assertEqual(sorted(self.fake.cols), [ORIG])

    def test_a_tenant_failure_other_than_a_refusal_raises(self):
        self.prior_snapshot()
        self.fake.reject_tenant = 500
        rc, _, err = self.run_legs("--kb-tenant")
        self.assertEqual(rc, 2, err)
        self.assertIn("payload index kb_id answered 500", err)
        self.assertEqual(sorted(self.fake.cols), [ORIG])

    def test_equality_ok_uses_the_exact_checks_only(self):
        eq = {"indexed": {"k": {"dense_without": {"exact": {"equal_ids_and_scores": False},
                                                  "approx_round1": {"equal_ids_and_scores": False}},
                                "dense_kb_only": {"exact": {"equal_ids_and_scores": True},
                                                  "approx_round1": {"equal_ids_and_scores": False}}}},
              "tombstoned": {"k": {"dense_without": {"exact": {"prefix_equal": True},
                                                     "approx_round1": {"prefix_equal": False}}}}}
        self.assertEqual(measure.equality_ok(eq), (False, ["indexed/k/dense_without"]))
        eq["indexed"]["k"]["dense_without"]["exact"]["equal_ids_and_scores"] = True
        self.assertEqual(measure.equality_ok(eq), (True, []))
        eq["tombstoned"]["k"]["dense_without"]["exact"]["prefix_equal"] = False
        self.assertEqual(measure.equality_ok(eq), (False, ["tombstoned/k/dense_without"]))

    def test_indexes_tries_a_tenant_index_and_falls_back_when_refused(self):
        self.prior_snapshot()
        self.fake.reject_tenant = 400
        rc, _, err = self.run_legs("--kb-tenant")
        self.assertEqual(rc, 0, err)
        states = json.loads((self.evidence_dir() / "indexes_states.json").read_text())
        kb = states["indexed"]["indexes_built"]["created"][0]
        self.assertEqual((kb["field"], kb["schema"], kb["tenant_refused"]), ("kb_id", "keyword", True))

    def test_indexes_accepted_tenant_index_is_recorded(self):
        self.prior_snapshot()
        rc, _, err = self.run_legs("--kb-tenant")
        self.assertEqual(rc, 0, err)
        states = json.loads((self.evidence_dir() / "indexes_states.json").read_text())
        kb = states["indexed"]["indexes_built"]["created"][0]
        self.assertEqual(kb["schema"], {"type": "keyword", "is_tenant": True})
        self.assertNotIn("tenant_refused", kb)

    def test_the_guard_refuses_an_index_on_the_original(self):
        with self.assertRaises(measure.Refused):
            measure.guard("PUT", "/collections/%s/index?wait=true" % ORIG, ORIG, RUN)
        relay = self.relay()
        try:
            with self.assertRaises(measure.Refused):
                measure.create_indexes(relay, FakeHost(), ORIG, measure.INDEX_FIELDS)
        finally:
            relay.close()
        self.assertFalse([c for c in self.fake.calls if c[0] == "PUT"])

    def test_equality_after_the_delete_drops_the_selected_ids(self):
        pre = {"cases": {"k": {"dense_without": {"exact": {"answer": [["a", 3], ["s", 2], ["b", 1]]},
                                                 "sends": [{}, {"answer": [["a", 3], ["b", 1]]}]}}}}
        post = {"cases": {"k": {"dense_without": {"exact": {"answer": [["a", 3], ["b", 1], ["c", 0.5]]},
                                                  "sends": [{}, {"answer": [["b", 1], ["a", 3]]}]}}}}
        row = measure.equality_vs_pre(pre, post, {"s"}, True)["k"]["dense_without"]
        self.assertTrue(row["exact"]["prefix_equal"])
        self.assertFalse(row["approx_round1"]["prefix_equal"])
        self.assertEqual(row["approx_round1"]["overlap"], 2)
        same = measure.equality_vs_pre(pre, pre, set(), False)["k"]["dense_without"]
        self.assertTrue(same["exact"]["equal_ids_and_scores"])


class LegBodyTests(unittest.TestCase):
    def test_payload_variants_differ_from_their_controls_only_in_with_payload(self):
        b = {"with": json.loads(store_body(clause=True)), "without": json.loads(store_body(clause=False))}
        out = measure.leg_bodies(b, True)
        for form in ("with", "without"):
            self.assertIs(out["hybrid_" + form]["with_payload"], True)
            self.assertIs(out["hybrid_%s_nopayload" % form]["with_payload"], False)
            self.assertEqual(dict(out["hybrid_%s_nopayload" % form], with_payload=True), out["hybrid_" + form])
        self.assertIs(out["dense_without"]["with_payload"], False)
        self.assertIs(out["dense_without_payload_on"]["with_payload"], True)
        self.assertEqual(dict(out["dense_without_payload_on"], with_payload=False), out["dense_without"])
        self.assertEqual(sorted(measure.leg_bodies(b, False)), ["dense_kb_only", "dense_without",
                                                               "dense_without_payload_on", "hybrid_without",
                                                               "hybrid_without_nopayload", "sparse_without"])

    def test_the_r1_median_leaves_round_zero_out(self):
        ms = iter([9.0, 0.5, 1.0, 2.0, 3.0, 4.0])          # warm-up, then rounds 0..4

        class Rec:
            def call(self, method, path, body=None, timeout=120, ok=(200,)):
                if path.endswith("/points/query"):
                    if (body.get("params") or {}).get("exact"):
                        return {"result": {"points": []}, "elapsed_ms": 7.0, "time": 0.007}
                    v = next(ms)
                    return {"result": {"points": []}, "elapsed_ms": v, "time": v / 1000}
                return {"status": 200, "result": {}, "error": None}

        class Px:
            @staticmethod
            def exact_body(b):
                return dict(b, params={"exact": True})

        class Args:
            watch_container = "w"
        out = measure.measure_state(Rec(), FakeHost(), Args(), "c", {"k": {"a": {}}}, Px(), sends=5)
        r = out["cases"]["k"]["a"]
        self.assertEqual(out["warmup"]["k"]["a"]["ms"], 9.0)
        self.assertEqual((r["median_ms"], r["median_ms_r1"]), (2.0, 3.0))
        self.assertEqual(r["exact"]["ms"], 7.0)


if __name__ == "__main__":
    unittest.main()
