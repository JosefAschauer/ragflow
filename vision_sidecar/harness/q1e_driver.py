"""Gate Q1 slice Q1-e2a driver: the dry-run cases and phase P1 of the lab oracle window.

Plan: docs/develop/audits/go_query_seam_20261008/q1e2_plan_v2.md as amended by q1e2_plan_v2_1.md and q1e2_plan_v2_2.md
(Q1-e2a only). The driver contract is "Q1-e2 driver contract (revised in fix round 3, amended in fix round 4)" in
q1e1_implementation_report.md. A host process, standard library only, Python 3.10 compatible.

Contract rules as applied to every server of a phase and every case k (server = q1e-lab-proxy, q1e-model):
  1 clean summary   end(k) answers 200 with summary.failures == [], late_failures == [] and
                    summary.inflight_at_close == 0, else case k fails
  2 counter boundary the `process` snapshot in end(k)'s answer (E_k) equals the one in begin(k+1)'s answer (B_k+1),
                    counts and late, else the run fails; after the last case the driver waits SETTLE_S
                    (>= DRAIN_S + production's 10 s client timeout), reads GET /_q1e/counts and compares it with E_last
  4 one closer      one end(k) per server, sequentially, waiting for its answer; a 409 end_busy is never retried
                    (the run aborts and the state is read); a control timeout (CONTROL_TIMEOUT, 310 s) fails the run and
                    end(k) is never re-sent; a 500 control_error aborts the run and leaves the window open for `leave`
                    (stricter than the contract, which allows a retry: plan v2.2 M5)
  6 late lists      read (GET /_q1e/counts and GET /_q1e/state) after the last case, before any server is stopped;
                    any late failure fails the run
  7 V3 facts        slow calls and timeout candidates are copied per case (the flags proper belong to Q1-e2b compare)
A case also fails when the lab API answer is not HTTP 200 with code 0 and at least one chunk (acceptance).
P1 also fails on any non-2xx store entry or end(k) occurrence in any server's window, like the smoke (main-session
ruling on review finding 4: a swallowed 4xx/5xx would leave a degenerate oracle in the store).

Control reaches a server with `docker exec -i <container> /usr/bin/python3 -B -c CLIENT <port> <method> <path>` (the
control listener is bound to 127.0.0.1 inside the container). The lab API is called from a throwaway helper container
in the api's network namespace (`--network container:ragflow-go-app-api-1`, read-only, no capabilities); the API token
travels on the helper's stdin and is never printed or written.

Commands
  cases --out FILE            build the 4 dry-run cases (Psychology, 2 questions x rerank off/on) from production
                              (read-only) and, when the gold set holds fewer than two questions, the heading rule
  p1 --cases FILE --out DIR   phase P1: q1e-lab-proxy qdrant record -> L.<run>, q1e-model embedding/visual/rerank
                              record -> M.<run>; production idle check first; store acceptance after
  smoke --run RUN --out DIR   the window smoke (plan v2.2 M1, addendum NEW-2/NEW-3): SMOKEL.<run> / SMOKEM.<run>
  lab-smoke --out DIR         one retrieval per lab dataset (music, Psychology, TCM): code 0 with chunks

Q1-e2b (plan q1e2_plan_v2.md "Production harness (Q1-e2b)" and "Phases and the full dry run"); every phase checks
production idle first and refuses a store that already exists; `ro` (127.0.0.1:16333, control 16399) and
q1e-model-host (127.0.0.1:18111/18112, control 18198) are host processes started and stopped per phase; the
production harness (q1e_prod_retrieval.py) runs in the lab image with --network host, credentials on its stdin only
  proof before|after --rundir D    production proof (V4 first-form digests of tenant_llm, document, knowledgebase,
                                   dialog, task, file; the ordered second form (host-side sha256 of the JSON_ARRAY rows
                                   by primary key) of tenant_llm, knowledgebase, dialog; Qdrant exact counts, text +
                                   the three vision; Redis secret-key EXISTS/TYPE, aborted unless every read exits 0);
                                   `after` must equal `before` (q1e_prod_proof.sh wraps this command)
  probe-sockets --rundir D         the negative probes: one socket per named denial (6379, 6333, 8081, 8002) by resolve
                                   and by connect, one process creation per route (PROBE_PROCESSES: subprocess, fork,
                                   posix_spawn, multiprocessing spawn, direct and aliased fork_exec, uname with an env,
                                   another executable, a planted PATH symlink or a preexec_fn, a direct fork_exec after
                                   a Popen that failed past its audit event, re-created _posixsubprocess/_imp modules)
  prod-rerun p2|p4 --cases F --rundir D --run R --label X   the production side of P2 or P4 again outside the window
                                   on R's stores; writes only P<X>/R<X>.<R> or T4P<X>/T4H<X>.<R>
  p2 --cases F --rundir D          ro record -> P.<run> (start-up in begin(startup)); host embedding/visual replay
                                   from M.<run>, rerank record-on-miss against 127.0.0.1:8002 -> R.<run>
  p3 --cases F --rundir D          gates (b)/(c): the v2.1 N4 stage bodies extracted from L.<run>, exact=true; lab
                                   side through q1e-lab-proxy record -> XL.<run>, production through ro -> XP.<run>
  p4 --cases F --rundir D          both sides replay from L.<run>/M.<run> per case (served logs T4L/T4M/T4P/T4H)
  probe-rerank --cases F --rundir D  two recorded rerank requests, each sent twice through host record -> D.<run>
  compare --cases F --rundir D --run R [--out O] [--gate-c-vectors FILE]  gates (a)-(d) (with the operator rulings
                                   of 2026-10-12 on (a) downstream bodies and (c) recorded drift), drift, the deviation
                                   table, V3 flags (rule 7, F2), proof set with the acceptance conditions
  acceptance --cases F --rundir D --run R [--label X --phases p2,p4] --out FILE  the acceptance conditions over a
                                   windowed run or a prod-rerun directory (never overwrites FILE)
  gate-c-vectors --cases F --run R --out FILE  read-only: the stored sparse vectors of every gate (c) answer id in
                                   production's and the lab's vision collection, compared per id
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import q1e_common as qc  # noqa: E402

TENANT = "18ae692a25c011f0b40b0242ac140007"
DATASETS = {"music": "fb3d6b9e7c4811f1b87fb7e4956d8186", "Psychology": "119fa2d4b2a511f181271de208d4ec14",
            "TCM": "415b04a62bad11f1b4cf95d41b044d0b"}
PSYCHOLOGY = DATASETS["Psychology"]
TEXT_COLLECTION = "ragflow_" + TENANT
RERANK_PROVIDER = "VLLM"
RERANK_INSTANCE = "q1e-reranker"
RERANK_MODEL = "jinaai/jina-reranker-m0___VLLM"          # production tenant_llm 98's exact llm_name (plan v2.1 N5)
LAB_RERANK_REF = "%s@%s@%s" % (RERANK_MODEL, RERANK_INSTANCE, RERANK_PROVIDER)
PROD_RERANK_REF = "98"                                    # production's legacy row (v2 matrix "rerank_id")
API_CONTAINER = "ragflow-go-app-api-1"
APP_IMAGE = "ragflow-go-lab-app:local"
TOKEN_FILE = "/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token"
STORE_ROOT = os.path.join(REPO, ".runtime", "q1e", "stores")
STATE_FILE = "/home/jo/rf/ragflow-go-lab/q1e-window/state.json"
PROD_RO = os.path.join(HERE, "q1e_prod_ro.sh")
SERVERS = {
    "proxy": {"container": "ragflow-go-egress-q1e-lab-proxy-1", "port": 18299},
    "model": {"container": "ragflow-go-egress-q1e-model-1", "port": 18199},
}
MODEL_CLASSES = ("embedding", "visual", "rerank")
PROD_CLIENT_TIMEOUT_S = 10            # production's Qdrant client timeout (q1e_plan_v2_1.md N10)
SETTLE_S = qc.DRAIN_S + PROD_CLIENT_TIMEOUT_S + 1
CONTROL_TIMEOUT = qc.CONTROL_TIMEOUT  # 310 s (contract rule 4, fix round 4 F3)
API_TIMEOUT = 600                     # the lab conf's fork_sidecar.query.timeout
SMOKE_QUESTION = "What is the collective unconscious?"
LAB_SMOKE_QUESTIONS = {"music": "harmony and counterpoint", "Psychology": SMOKE_QUESTION,
                       "TCM": "Qi deficiency of the spleen"}

# The control client: runs inside the server's container (or, in the unit tests, on the host). Prints "STATUS <n>"
# and the body; a socket timeout exits 3, any other transport error 4.
CLIENT = r'''
import socket, sys, urllib.error, urllib.request
port, method, path, timeout = int(sys.argv[1]), sys.argv[2], sys.argv[3], float(sys.argv[4])
body = sys.stdin.buffer.read()
req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), method=method, data=body or None,
                             headers={"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=timeout) as r:
        status, data = r.status, r.read()
except urllib.error.HTTPError as e:
    status, data = e.code, e.read()
except (socket.timeout, TimeoutError) as e:
    sys.stdout.write("TIMEOUT %s\n" % e); sys.exit(3)
except urllib.error.URLError as e:
    if isinstance(e.reason, (socket.timeout, TimeoutError)):
        sys.stdout.write("TIMEOUT %s\n" % e); sys.exit(3)
    sys.stdout.write("TRANSPORT %s\n" % e); sys.exit(4)
except OSError as e:
    sys.stdout.write("TRANSPORT %s\n" % e); sys.exit(4)
sys.stdout.write("STATUS %d\n" % status)
sys.stdout.write(data.decode("utf-8", "replace"))
'''

# The lab API client: runs in the helper container. stdin line 1 = the Authorization value, line 2 = the request
# {"method", "path", "body", "timeout"}. Prints one JSON line {"http", "body", "seconds"}; never the token.
API_CLIENT = r'''
import json, sys, time, urllib.error, urllib.request
auth = sys.stdin.readline().strip()
req_doc = json.loads(sys.stdin.readline())
data = json.dumps(req_doc["body"]).encode() if req_doc.get("body") is not None else None
req = urllib.request.Request("http://127.0.0.1:9380/api/v1" + req_doc["path"], data=data, method=req_doc["method"])
req.add_header("Authorization", auth)
if data is not None:
    req.add_header("Content-Type", "application/json")
start = time.time()
try:
    with urllib.request.urlopen(req, timeout=req_doc.get("timeout", 600)) as r:
        status, raw = r.status, r.read()
except urllib.error.HTTPError as e:
    status, raw = e.code, e.read()
except Exception as e:
    print(json.dumps({"http": None, "error": "%s: %s" % (type(e).__name__, e), "seconds": round(time.time() - start, 3)}))
    sys.exit(0)
try:
    body = json.loads(raw or b"{}")
except ValueError:
    body = {"raw": raw[:2000].decode("utf-8", "replace")}
print(json.dumps({"http": status, "body": body, "seconds": round(time.time() - start, 3)}, ensure_ascii=False))
'''

# Lab Qdrant read for the heading rule (helper container in the api's network namespace; reads qdrant-go directly,
# before the window, so no proxy is involved). Prints one JSON line per text point: doc_id, page, top, id, content.
HEADS_CLIENT = r'''
import json, sys, urllib.request
coll, kb = sys.argv[1], sys.argv[2]
def q(body):
    r = urllib.request.Request("http://qdrant-go:6333/collections/%s/points/scroll" % coll,
                               data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=300).read())["result"]
off = None
while True:
    b = {"limit": 2000, "with_vector": False, "with_payload": ["doc_id", "content_with_weight", "page_num_int", "top_int"],
         "filter": {"must": [{"key": "kb_id", "match": {"value": kb}}]}}
    if off is not None:
        b["offset"] = off
    r = q(b)
    for p in r["points"]:
        pl = p["payload"]
        print(json.dumps({"id": str(p["id"]), "doc_id": pl.get("doc_id"), "page": pl.get("page_num_int"),
                          "top": pl.get("top_int"), "content": pl.get("content_with_weight") or ""}, ensure_ascii=False))
    off = r.get("next_page_offset")
    if off is None:
        break
'''


class DriverAbort(Exception):
    """Stops the run at once (M5 control_error, end_busy, a refused control call); the window stays open for leave."""


class ControlTimeout(DriverAbort):
    """A control call timed out (contract rule 4): the run fails; end(k) is never re-sent."""


def log_line(path, record):
    with open(path, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")


class Control:
    """One server's control listener through `docker exec` (prefix) or, in tests, a local interpreter (prefix [])."""

    def __init__(self, name, port, prefix, python="/usr/bin/python3", timeout=CONTROL_TIMEOUT, log=None):
        self.name, self.port, self.prefix, self.python = name, port, list(prefix), python
        self.timeout, self.log, self.calls = timeout, log, []

    def call(self, method, path, doc=None):
        body = json.dumps(doc).encode() if doc is not None else b""
        cmd = ["timeout", str(int(self.timeout) + 20)] + self.prefix + [
            self.python, "-B", "-c", CLIENT, str(self.port), method, path, str(self.timeout)]
        record = {"server": self.name, "method": method, "path": path, "case": (doc or {}).get("case"),
                  "at": time.time()}
        self.calls.append(record)
        try:
            r = subprocess.run(cmd, input=body, capture_output=True, timeout=self.timeout + 30)
        except subprocess.TimeoutExpired:
            record["result"] = "timeout"
            self._log(record)
            raise ControlTimeout("%s %s %s: control timeout" % (self.name, method, path))
        out = r.stdout.decode("utf-8", "replace")
        if r.returncode in (3, 124) or out.startswith("TIMEOUT"):
            record["result"] = "timeout"
            self._log(record)
            raise ControlTimeout("%s %s %s: control timeout" % (self.name, method, path))
        if r.returncode != 0 or not out.startswith("STATUS "):
            record["result"] = "transport rc=%d %s %s" % (r.returncode, out[:200], r.stderr.decode("utf-8", "replace")[-300:])
            self._log(record)
            raise DriverAbort("%s %s %s: control transport failed: %s" % (self.name, method, path, record["result"]))
        head, _, rest = out.partition("\n")
        status = int(head.split()[1])
        try:
            parsed = json.loads(rest) if rest.strip() else {}
        except ValueError:
            parsed = {"raw": rest[:500]}
        record["status"] = status
        self._log(record)
        return status, parsed

    def _log(self, record):
        if self.log:
            log_line(self.log, record)


class Server:
    """Contract-checked control verbs of one q1e server."""

    def __init__(self, name, control):
        self.name, self.control = name, control

    def mode(self, config):
        status, doc = self.control.call("PUT", "/_q1e/mode", config)
        if status != 200:
            raise DriverAbort("%s mode refused: %s %s" % (self.name, status, doc))
        return doc

    def begin(self, case):
        status, doc = self.control.call("POST", "/_q1e/begin", {"case": case})
        if status != 200 or doc.get("ack") != case:
            raise DriverAbort("%s begin(%s) refused: %s %s" % (self.name, case, status, doc))
        return doc

    def end(self, case):
        """One end(k), never re-sent: 200 -> the answer; 409 end_busy -> abort after reading the state (never a
        retry); 500 control_error -> abort, window left open (M5); a timeout propagates ControlTimeout."""
        status, doc = self.control.call("POST", "/_q1e/end", {"case": case})
        if status == 200:
            return doc
        if status == 409:     # end_busy (or another end's refusal): never retried; the state is read for the record
            try:
                state = self.state()
            except DriverAbort as err:
                state = {"unreadable": str(err)}
            raise DriverAbort("%s end(%s) answered 409 %s; not retried; state %s"
                              % (self.name, case, doc, json.dumps(state)[:2000]))
        if status == 500:
            raise DriverAbort("%s end(%s) answered control_error %s; aborted, window left open for leave"
                              % (self.name, case, doc))
        raise DriverAbort("%s end(%s) answered %s %s" % (self.name, case, status, doc))

    def counts(self):
        status, doc = self.control.call("GET", "/_q1e/counts")
        if status != 200:
            raise DriverAbort("%s counts: %s %s" % (self.name, status, doc))
        return doc

    def state(self):
        status, doc = self.control.call("GET", "/_q1e/state")
        if status != 200:
            raise DriverAbort("%s state: %s %s" % (self.name, status, doc))
        return doc


def snapshot_delta(before, after):
    """Differences between two process snapshots {"counts", "late"} (contract rule 2)."""
    out = {}
    for part in ("counts", "late"):
        a, b = before.get(part) or {}, after.get(part) or {}
        for key in sorted(set(a) | set(b)):
            if a.get(key, 0) != b.get(key, 0):
                out["%s.%s" % (part, key)] = [a.get(key, 0), b.get(key, 0)]
    return out


def summary_failures(answer):
    """Contract rule 1 on one end(k) answer: the list of reasons case k fails ([] = clean)."""
    reasons = []
    summary = answer.get("summary") or {}
    if summary.get("failures"):
        reasons.append({"rule": 1, "failures": summary["failures"]})
    if answer.get("late_failures"):
        reasons.append({"rule": 1, "late_failures": answer["late_failures"]})
    if summary.get("inflight_at_close", 0) != 0:
        reasons.append({"rule": 1, "inflight_at_close": summary.get("inflight_at_close")})
    return reasons


def api_answer_check(response):
    """Acceptance of one lab API answer: HTTP 200, code 0, at least one chunk."""
    body = (response or {}).get("body") or {}
    data = body.get("data") if isinstance(body, dict) else None
    chunks = data.get("chunks") if isinstance(data, dict) else None
    if (response or {}).get("http") != 200 or body.get("code") != 0:
        return ["api answered http %s code %s: %s" % ((response or {}).get("http"), body.get("code"),
                                                      str(body.get("message") or response.get("error"))[:300])]
    if not chunks:
        return ["api answered code 0 without chunks"]
    return []


class LabAPI:
    """The lab API from a helper container in the api's network namespace; the token on stdin only."""

    def __init__(self, token_file=TOKEN_FILE, container=API_CONTAINER, image=APP_IMAGE, timeout=API_TIMEOUT):
        self.token_file, self.container, self.image, self.timeout = token_file, container, image, timeout

    def _auth(self):
        with open(self.token_file, encoding="utf-8") as stream:
            token = stream.read().strip()
        return token if token.startswith("Bearer ") else "Bearer " + token

    def call(self, method, path, body=None):
        cmd = ["timeout", str(self.timeout + 60), "docker", "run", "--rm", "-i", "--pull", "never",
               "--network", "container:" + self.container, "--user", "1000:1000", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--entrypoint", "/usr/bin/python3", self.image,
               "-B", "-I", "-c", API_CLIENT]
        stdin = self._auth() + "\n" + json.dumps({"method": method, "path": path, "body": body,
                                                  "timeout": self.timeout}) + "\n"
        started = time.time()
        try:
            r = subprocess.run(cmd, input=stdin.encode(), capture_output=True, timeout=self.timeout + 90)
        except subprocess.TimeoutExpired:
            return {"http": None, "error": "helper timed out", "seconds": round(time.time() - started, 3)}
        lines = [l for l in r.stdout.decode("utf-8", "replace").splitlines() if l.strip()]
        if r.returncode != 0 or not lines:
            return {"http": None, "error": "helper rc=%d %s" % (r.returncode, r.stderr.decode("utf-8", "replace")[-500:]),
                    "seconds": round(time.time() - started, 3)}
        try:
            return json.loads(lines[-1])
        except ValueError:
            return {"http": None, "error": "helper output not JSON: %s" % lines[-1][:300]}

    def retrieve(self, payload):
        return self.call("POST", "/retrieval", payload)


def write_json(path, doc):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(doc, stream, indent=1, sort_keys=True, ensure_ascii=False)
        stream.write("\n")


class Phase:
    """One phase over the given servers: modes, per-case windows (begin all, one request, end all sequentially), the
    settle read, modes back to off. Returns a result dict; never raises for a case failure."""

    def __init__(self, name, servers, modes, request, out_dir, settle_s=SETTLE_S, case_check=api_answer_check,
                 sleep=time.sleep):
        self.name, self.servers, self.modes, self.request = name, servers, modes, request
        self.out_dir, self.settle_s, self.case_check, self.sleep = out_dir, settle_s, case_check, sleep

    def run(self, cases, prior=None):
        """`prior` maps a server to the `process` snapshot of a window closed before this phase (the production
        harness's start-up window): rule 2 then also holds between that window and the first case."""
        result = {"phase": self.name, "cases": {}, "run_failures": [], "aborted": None, "settle": {}}
        last = dict(prior or {})
        try:
            for name, server in self.servers.items():
                server.mode(self.modes[name])
            for case_id, payload in cases:
                case = {"failures": [], "begin": {}, "end": {}}
                result["cases"][case_id] = case
                for name, server in self.servers.items():
                    begun = server.begin(case_id)
                    case["begin"][name] = begun.get("process")
                    write_json(os.path.join(self.out_dir, case_id, "begin.%s.json" % name), begun)
                    if name in last:
                        delta = snapshot_delta(last[name], begun.get("process") or {})
                        if delta:
                            result["run_failures"].append({"rule": 2, "server": name, "before_case": case_id,
                                                           "delta": delta})
                write_json(os.path.join(self.out_dir, case_id, "request.json"), payload)
                response = self.request(payload)
                write_json(os.path.join(self.out_dir, case_id, "response.json"), response)
                case["api"] = {"http": response.get("http"), "seconds": response.get("seconds"),
                               "code": (response.get("body") or {}).get("code")
                               if isinstance(response.get("body"), dict) else None,
                               "chunks": len(((response.get("body") or {}).get("data") or {}).get("chunks") or [])
                               if isinstance((response.get("body") or {}).get("data"), dict) else 0}
                case["failures"].extend({"api": reason} for reason in self.case_check(response))
                for name, server in self.servers.items():      # one sequential closer per server
                    answer = server.end(case_id)
                    write_json(os.path.join(self.out_dir, case_id, "end.%s.json" % name), answer)
                    last[name] = answer.get("process") or {}
                    summary = answer.get("summary") or {}
                    case["end"][name] = {"counts": summary.get("counts"), "entries": summary.get("entries"),
                                         "slow": summary.get("slow"),
                                         "timeout_candidates": summary.get("timeout_candidates"),
                                         "occurrences": len(summary.get("occurrences") or [])}
                    case["failures"].extend(dict(r, server=name) for r in summary_failures(answer))
            self.sleep(self.settle_s)                          # contract rule 2: settle, then counts vs E_last
            for name, server in self.servers.items():
                counts = server.counts()
                state = server.state()
                result["settle"][name] = {"counts": counts, "late": state.get("late")}
                delta = snapshot_delta(last.get(name, {}), counts) if name in last else {}
                if delta:
                    result["run_failures"].append({"rule": 2, "server": name, "after": "settle", "delta": delta})
                if counts.get("late") or state.get("late"):
                    result["run_failures"].append({"rule": 6, "server": name, "late": state.get("late")})
            for name, server in self.servers.items():
                server.mode({c: {"mode": "off"} for c in self.modes[name]})
        except DriverAbort as err:
            result["aborted"] = "%s: %s" % (type(err).__name__, err)
        result["ok"] = (result["aborted"] is None and not result["run_failures"]
                        and all(not c["failures"] for c in result["cases"].values()) and bool(result["cases"]))
        write_json(os.path.join(self.out_dir, "result.%s.json" % self.name), result)
        return result


def load_store(root, store, case):
    try:
        with open(qc.store_path(root, store, case), encoding="utf-8") as stream:
            return json.load(stream)
    except OSError:
        return None


def p1_store_acceptance(root, run, case_id, rerank_on):
    """L.<run>/<k> holds points/query; M.<run>/<k> holds /embed and /pooling, plus rerank on rerank-on cases. Returns
    (problems, non-2xx entries); p1_acceptance fails P1 on either."""
    problems = []
    lab = load_store(root, "L." + run, case_id)
    model = load_store(root, "M." + run, case_id)
    if lab is None:
        problems.append("L.%s/%s missing" % (run, case_id))
    elif not any(e["method"] == "POST" and e["path"].endswith("/points/query") for e in lab["entries"]):
        problems.append("L.%s/%s has no points/query" % (run, case_id))
    if model is None:
        problems.append("M.%s/%s missing" % (run, case_id))
    else:
        paths = [(e["endpoint"], e["path"], e["class"]) for e in model["entries"]]
        if ("embed", "/embed", "embedding") not in paths:
            problems.append("M.%s/%s has no /embed" % (run, case_id))
        if ("embed", "/pooling", "visual") not in paths:
            problems.append("M.%s/%s has no /pooling" % (run, case_id))
        has_rerank = any(p[2] == "rerank" for p in paths)
        if rerank_on and not has_rerank:
            problems.append("M.%s/%s has no rerank exchange" % (run, case_id))
        if not rerank_on and has_rerank:
            problems.append("M.%s/%s has a rerank exchange on a rerank-off case" % (run, case_id))
    non2xx = []
    for doc in (lab, model):
        for e in (doc or {}).get("entries", []):
            if not 200 <= int(e.get("status") or 0) < 300:
                non2xx.append({"store": doc["store"], "method": e["method"], "path": e["path"], "status": e.get("status")})
    return problems, non2xx


def occurrences(answers):
    """Each server's occurrence list from its end(k) answer (`answers` maps server name to that answer; proxy and
    model are always present, as the lab phases and the smoke read them by name)."""
    return {name: (answers.get(name, {}).get("summary") or {}).get("occurrences") or []
            for name in sorted(set(answers) | {"proxy", "model"})}


def occurrence_non2xx(answers):
    """Every non-2xx occurrence in the servers' end(k) answers (a canned 200 counts as 2xx)."""
    return ["%s occurrence %s %s answered %s" % (name, o.get("method"), o.get("path"), o.get("status"))
            for name, items in occurrences(answers).items() for o in items
            if not 200 <= int(o.get("status") or 0) < 300]


def read_answers(out_dir, case_id, names=("proxy", "model")):
    answers = {}
    for name in names:
        try:
            with open(os.path.join(out_dir, case_id, "end.%s.json" % name), encoding="utf-8") as stream:
                answers[name] = json.load(stream)
        except OSError:
            answers[name] = {}
    return answers


def p1_acceptance(root, run, out_dir, cases, result):
    """Per case: the store acceptance, the non-2xx store entries and the non-2xx end(k) occurrences; P1 passes only
    when the phase passed and every case has none of the three."""
    acceptance = {}
    for c in cases:
        problems, non2xx = p1_store_acceptance(root, run, c["id"], c["rerank"])
        acceptance[c["id"]] = {"store_problems": problems, "non2xx": non2xx,
                               "occurrence_non2xx": occurrence_non2xx(read_answers(out_dir, c["id"])),
                               "case_failures": result["cases"].get(c["id"], {}).get("failures")}
    ok = result["ok"] and all(not a["store_problems"] and not a["non2xx"] and not a["occurrence_non2xx"]
                              for a in acceptance.values())
    return acceptance, ok


def smoke_checks(root, run, answers):
    """Plan v2.2 M1 + addendum NEW-2/NEW-3: every occurrence in both smoke windows is 2xx (a canned 200 counts); at
    least one /embed and one /pooling on q1e-model and one points/query on q1e-lab-proxy. `answers` maps server name
    to its end(smoke) answer."""
    problems = occurrence_non2xx(answers)
    occ = occurrences(answers)
    if not any(o.get("path") == "/embed" for o in occ["model"]):
        problems.append("q1e-model smoke window has no /embed")
    if not any(o.get("path") == "/pooling" for o in occ["model"]):
        problems.append("q1e-model smoke window has no /pooling")
    if not any(o.get("method") == "POST" and str(o.get("path", "")).endswith("/points/query") for o in occ["proxy"]):
        problems.append("q1e-lab-proxy smoke window has no points/query")
    for name, store in (("proxy", "SMOKEL." + run), ("model", "SMOKEM." + run)):
        if load_store(root, store, "smoke") is None:
            problems.append("%s/smoke missing" % store)
    return problems


def docker_servers(log):
    return {name: Server(name, Control(name, cfg["port"], ["docker", "exec", "-i", cfg["container"]], log=log))
            for name, cfg in SERVERS.items()}


def p1_modes(run):
    return {"proxy": {"qdrant": {"mode": "record", "write": "L." + run}},
            "model": {c: {"mode": "record", "write": "M." + run} for c in MODEL_CLASSES}}


def smoke_modes(run):
    return {"proxy": {"qdrant": {"mode": "record", "write": "SMOKEL." + run}},
            "model": {c: {"mode": "record", "write": "SMOKEM." + run} for c in MODEL_CLASSES}}


def prod_idle(out_dir, label, prod_ro=PROD_RO):
    """The production idle check (v2.2 M2), recorded; True only when production has no non-terminal task row."""
    r = subprocess.run([prod_ro, "idle"], capture_output=True, text=True, timeout=200)
    record = {"label": label, "rc": r.returncode, "out": r.stdout.strip(), "err": r.stderr.strip()[-500:]}
    log_line(os.path.join(out_dir, "prod_idle.jsonl"), record)
    return r.returncode == 0, record


def read_state(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def entered_run(state):
    """The run id of a fully entered window that no leave step has touched, else None."""
    steps = {s["step"]: s for s in state.get("log", [])}
    if not state.get("entered") or not all(steps.get(n, {}).get("done") for n in ENTER_STEPS):
        return None
    if any(re.match(r"L\d+$", name) for name in steps):
        return None
    return state["run"]


ENTER_STEPS = ("preconditions", "ingestor_stop", "d_before", "conf_backup", "conf_change", "db_change",
               "profile_start", "api_recreate", "probes_up", "smoke")


# ------------------------------------------------------------------------------------------------ cases
def gold_questions(feedback_lines, managed_doc, dataset_id):
    """Production's gold set for a dataset (gold_set_service.get_gold_set: captured cases from the citation-feedback
    JSONL, then managed cases, keyed by question); the questions in that order."""
    seen, out = set(), []
    for line in feedback_lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        citation = ((entry.get("provenance") or {}).get("citation") or {})
        if str(citation.get("dataset_id") or "").strip() != dataset_id:
            continue
        question = str(entry.get("question") or "").strip()
        if question and question not in seen:
            seen.add(question)
            out.append(question)
    cases = (managed_doc.get("cases") if isinstance(managed_doc, dict) else managed_doc) or []
    for case in cases:
        question = str((case or {}).get("question") or "").strip() if isinstance(case, dict) else ""
        if question and question not in seen:
            seen.add(question)
            out.append(question)
    return out


HEADING = re.compile(r"^#{1,6}\s+(\S.*?)\s*#*\s*$")


def heading_questions(points, count=2):
    """The fixed heading rule (recorded in the report): documents in ascending doc_id order; in each, the text points
    in ascending (page_num_int[0], top_int[0], point id) order; the first markdown heading line (`#`..`######`) whose
    text has at least two words is that document's question; the first `count` documents that have one."""
    def first(v):
        return v[0] if isinstance(v, list) and v else (v if isinstance(v, int) else 0)
    by_doc = {}
    for p in points:
        by_doc.setdefault(p["doc_id"], []).append(p)
    out = []
    for doc_id in sorted(by_doc):
        for p in sorted(by_doc[doc_id], key=lambda p: (first(p.get("page")), first(p.get("top")), p["id"])):
            found = None
            for line in (p.get("content") or "").splitlines():
                m = HEADING.match(line.strip())
                if m and len([w for w in m.group(1).split() if any(ch.isalpha() for ch in w)]) >= 2:
                    found = m.group(1).strip()
                    break
            if found:
                out.append({"doc_id": doc_id, "point_id": p["id"], "page": first(p.get("page")), "question": found})
                break
        if len(out) == count:
            break
    return out


def build_cases(questions, dialog):
    """4 cases: each question with rerank off and on. Per case the lab payload (the lab reranker's provider-instance
    ref) and the production payload (legacy ref 98); everything else byte-equal."""
    base = {"dataset_ids": [PSYCHOLOGY], "page": 1, "page_size": 10, "highlight": False,
            "similarity_threshold": dialog["similarity_threshold"],
            "vector_similarity_weight": dialog["vector_similarity_weight"],
            "top_k": dialog["top_k"], "rerank_candidates_count": dialog["rerank_candidates_count"]}
    cases = []
    for i, question in enumerate(questions, 1):
        for rerank in (False, True):
            lab = dict(base, question=question)
            prod = dict(base, question=question)
            if rerank:
                lab["rerank_id"], prod["rerank_id"] = LAB_RERANK_REF, PROD_RERANK_REF
            strip = lambda d: json.dumps({k: v for k, v in d.items() if k != "rerank_id"}, sort_keys=True)
            assert strip(lab) == strip(prod)
            cases.append({"id": "psy-q%d-r%d" % (i, int(rerank)), "question": question, "rerank": rerank,
                          "lab": lab, "prod": prod})
    return cases


def parse_tsv(text):
    lines = [l for l in text.splitlines() if l != ""]
    if not lines:
        return []
    head = lines[0].split("\t")
    return [dict(zip(head, l.split("\t"))) for l in lines[1:]]


def cmd_cases(args):
    def ro_exec(argv, timeout=60):
        r = subprocess.run(["timeout", str(timeout), "docker", "exec", "ragflow_test"] + argv, capture_output=True,
                           text=True, timeout=timeout + 10)
        return r.returncode, r.stdout
    gold_dir = ro_exec(["printenv", "GOLD_SET_DIR"], 20)[1].strip()
    feedback = ro_exec(["printenv", "EVAL_CITATION_FEEDBACK_PATH"], 20)[1].strip()
    if not gold_dir or not feedback:
        sys.exit("production gold-set paths not set (GOLD_SET_DIR %r, EVAL_CITATION_FEEDBACK_PATH %r)"
                 % (gold_dir, feedback))
    rc_m, managed_raw = ro_exec(["cat", "%s/%s.json" % (gold_dir, PSYCHOLOGY)])
    try:
        managed = json.loads(managed_raw) if rc_m == 0 and managed_raw.strip() else []
    except ValueError:
        managed = []
    rc_f, feedback_raw = ro_exec(["cat", feedback])
    questions = gold_questions(feedback_raw.splitlines() if rc_f == 0 else [], managed, PSYCHOLOGY)
    provenance = {"gold_set_dir": gold_dir, "managed_file_present": rc_m == 0, "feedback_path": feedback,
                  "feedback_read": rc_f == 0, "feedback_lines": len(feedback_raw.splitlines()) if rc_f == 0 else 0,
                  "gold_questions_for_psychology": len(questions)}
    if len(questions) >= 2:
        chosen = [{"question": q, "source": "gold_set"} for q in questions[:2]]
        provenance["rule"] = "gold set (captured then managed), first two questions"
    else:
        cmd = ["timeout", "600", "docker", "run", "--rm", "-i", "--pull", "never", "--network",
               "container:" + API_CONTAINER, "--user", "1000:1000", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--entrypoint", "/usr/bin/python3", APP_IMAGE, "-B", "-I", "-c",
               HEADS_CLIENT, TEXT_COLLECTION, PSYCHOLOGY]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=660)
        if r.returncode != 0:
            sys.exit("heading read failed: %s" % r.stderr[-500:])
        points = [json.loads(l) for l in r.stdout.splitlines() if l.strip()]
        chosen = [dict(h, source="heading_rule") for h in heading_questions(points)]
        provenance["rule"] = heading_questions.__doc__.strip()
        provenance["points_read"] = len(points)
        if len(chosen) < 2:
            sys.exit("heading rule found %d questions" % len(chosen))
    r = subprocess.run([PROD_RO, "SELECT id, name, similarity_threshold, vector_similarity_weight, top_n, top_k, "
                                 "rerank_candidates_count, rerank_id, tenant_rerank_id, meta_data_filter, status FROM dialog "
                                 "WHERE JSON_LENGTH(kb_ids) = 1 AND JSON_CONTAINS(kb_ids, '\"%s\"') AND status = '1' "
                                 "ORDER BY id" % PSYCHOLOGY], capture_output=True, text=True, timeout=200)
    rows = parse_tsv(r.stdout)
    if r.returncode != 0 or not rows:
        sys.exit("no production dialog on Psychology alone: %s" % r.stderr[-300:])
    row = rows[0]
    if (row.get("meta_data_filter") or "{}") not in ("{}", "NULL", ""):
        sys.exit("dialog meta_data_filter is not empty; only disabled/absent is admitted (v2.2)")
    dialog = {"id": row["id"], "name": row["name"], "similarity_threshold": float(row["similarity_threshold"]),
              "vector_similarity_weight": float(row["vector_similarity_weight"]), "top_n": int(row["top_n"]),
              "top_k": int(row["top_k"]), "rerank_candidates_count": int(row["rerank_candidates_count"]),
              "rerank_id": row["rerank_id"], "tenant_rerank_id": row["tenant_rerank_id"],
              "meta_data_filter": row["meta_data_filter"], "candidates": len(rows)}
    doc = {"dataset": PSYCHOLOGY, "questions": chosen, "provenance": provenance, "dialog": dialog,
           "overrides": {"page": "1 (override)", "page_size": "10 (override; dialog top_n %d)" % dialog["top_n"],
                         "highlight": "false (override)",
                         "top_k": "dialog top_k verbatim; the endpoint's top_k sets knn_top_k, the dialog path uses it "
                                  "as top (v2.1 N5 override label)",
                         "rerank_id": "injected on rerank-on cases (dialog rerank_id %r): lab %s, production %s"
                                      % (dialog["rerank_id"], LAB_RERANK_REF, PROD_RERANK_REF),
                         "meta_data_filter": "absent (dialog {})"},
           "cases": build_cases([c["question"] for c in chosen], dialog)}
    write_json(args.out, doc)
    print(json.dumps({"cases": [c["id"] for c in doc["cases"]], "questions": [c["question"] for c in chosen],
                      "dialog": dialog["id"], "rule": provenance["rule"][:80]}, ensure_ascii=False))


# ------------------------------------------------------------------------------------------------ phases
def cmd_p1(args):
    state = read_state(args.state)
    run = entered_run(state)
    if not run:
        sys.exit("the window is not fully entered (%s)" % args.state)
    os.makedirs(args.out, exist_ok=True)
    idle, record = prod_idle(args.out, "P1")
    if not idle:
        sys.exit("production is not idle: %s" % record["out"])
    with open(args.cases, encoding="utf-8") as stream:
        cases_doc = json.load(stream)
    cases = [(c["id"], c["lab"]) for c in cases_doc["cases"]]
    api = LabAPI()
    phase = Phase("p1", docker_servers(os.path.join(args.out, "control_calls.jsonl")), p1_modes(run), api.retrieve,
                  args.out)
    result = phase.run(cases)
    acceptance, ok = p1_acceptance(STORE_ROOT, run, args.out, cases_doc["cases"], result)
    result["acceptance"] = acceptance
    result["run"] = run
    result["ok"] = ok
    write_json(os.path.join(args.out, "result.p1.json"), result)
    print(json.dumps({"ok": result["ok"], "aborted": result["aborted"], "run_failures": result["run_failures"],
                      "cases": {k: {"api": v.get("api"), "failures": v["failures"]} for k, v in result["cases"].items()},
                      "acceptance": acceptance}, ensure_ascii=False)[:6000])
    return 0 if result["ok"] else 1


def run_smoke(run, out_dir, servers, request, root=STORE_ROOT, settle_s=SETTLE_S, sleep=time.sleep):
    phase = Phase("smoke", servers, smoke_modes(run), request, out_dir, settle_s=settle_s, sleep=sleep)
    payload = {"question": SMOKE_QUESTION, "dataset_ids": [PSYCHOLOGY], "page": 1, "page_size": 10,
               "highlight": False}
    result = phase.run([("smoke", payload)])
    answers = read_answers(out_dir, "smoke", servers)
    result["smoke_problems"] = smoke_checks(root, run, answers) if result["aborted"] is None else ["aborted"]
    result["ok"] = result["ok"] and not result["smoke_problems"]
    write_json(os.path.join(out_dir, "result.smoke.json"), result)
    return result


def cmd_smoke(args):
    os.makedirs(args.out, exist_ok=True)
    result = run_smoke(args.run, args.out, docker_servers(os.path.join(args.out, "control_calls.jsonl")),
                       LabAPI().retrieve)
    print(json.dumps({"ok": result["ok"], "aborted": result["aborted"], "run_failures": result["run_failures"],
                      "smoke_problems": result["smoke_problems"],
                      "case": result["cases"].get("smoke", {}).get("failures")}, ensure_ascii=False)[:4000])
    return 0 if result["ok"] else 1


def cmd_lab_smoke(args):
    os.makedirs(args.out, exist_ok=True)
    api = LabAPI()
    results, ok = {}, True
    for name, kb in DATASETS.items():
        response = api.retrieve({"question": LAB_SMOKE_QUESTIONS[name], "dataset_ids": [kb]})
        problems = api_answer_check(response)
        body = response.get("body") if isinstance(response.get("body"), dict) else {}
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        results[name] = {"http": response.get("http"), "code": body.get("code"), "seconds": response.get("seconds"),
                         "chunks": len(data.get("chunks") or []), "problems": problems}
        ok = ok and not problems
    write_json(os.path.join(args.out, "lab_smoke.json"), results)
    print(json.dumps({"ok": ok, "results": results}))
    return 0 if ok else 1


# ================================================================================================ Q1-e2b
# Production side (plan q1e2_plan_v2.md "Production harness (Q1-e2b)" and "Phases and the full dry run"; v2.2 R1):
# `ro` (q1e_qdrant_proxy.py) and `q1e-model-host` (q1e_model_server.py) run as host processes on 127.0.0.1, started and
# stopped by the driver; the harness (q1e_prod_retrieval.py) runs in the lab image with --network host.
SIDECAR_DIR = os.path.dirname(HERE)
RUNTIME = os.path.join(REPO, ".runtime", "vision")
RO_PORTS = {"listen": 16333, "control": 16399}
HOST_PORTS = {"embed": 18111, "rerank": 18112, "control": 18198}
PROD_QDRANT = "http://127.0.0.1:6333"
PROD_RERANK = "http://127.0.0.1:8002"
PROD_MYSQL_PORT, PROD_MINIO_PORT = 3306, 9000
PROD_TABLES = ("tenant_llm", "document", "knowledgebase", "dialog", "task", "file")
PROD_COLLECTIONS = [TEXT_COLLECTION] + ["%s_%s_vision" % (TEXT_COLLECTION, kb) for kb in DATASETS.values()]
HARNESS_START_TIMEOUT = 900       # imports, the Qdrant start-up reads, the SPLADE model load on first use
HARNESS_REQUEST_TIMEOUT = 900     # one retrieval (production's own route has no tighter bound here)
STARTUP_CASE = "startup"
# The secret keys dropped from production's conf (exact key names; text_index_tokenizer is not one of them).
SECRET_CONF_KEYS = frozenset(("password", "access_key", "secret_key", "api_key", "secret", "sas_token",
                              "client_secret", "http_secret_key", "private_key", "mail_password", "token"))
# The conf keys that hold a credential but are no secret by name: the MinIO user is the access-key half of the MinIO
# pair (the vendored client passes it as Minio(access_key=...)); the harness gets it on stdin with the password.
CREDENTIAL_CONF_PATHS = (("minio", "user"),)
ENV_SECRET = re.compile(r"PASSWORD|PASS|PWD|KEY|SECRET|TOKEN|AUTH|CRED|DSN")
# The production env names the harness mirrors (measured in the dry run: read by the vendored code, set in production's
# server process, retrieval-relevant, no credential). Every other name is recorded with the reason it is not mirrored.
ENV_MIRROR_ALLOWED = frozenset((
    "DOC_ENGINE", "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT", "MAX_CONCURRENT_CHATS",
    "MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK", "MAX_CONCURRENT_TASKS", "MAX_CONTENT_LENGTH", "SANDBOX_ENABLED",
    "VISION_RETRIEVAL_FACTORY", "VISION_RETRIEVAL_MODEL", "VISION_SPARSE_MODE", "VISION_SPARSE_MODEL"))
# The names canonical_bootstrap.isolate() sets (os.environ.update) plus RAGFLOW_CONFIG (write_inert_config): never
# mirrored, so a production value cannot override the isolation (the harness refuses them too).
ISOLATION_ENV = frozenset((
    "PATH", "HOME", "TMPDIR", "PYTHONDONTWRITEBYTECODE", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_HOME",
    "HF_HUB_DISABLE_TELEMETRY", "DOCLING_OUTPUT_DIR", "TESSERACT_CMD", "CUDA_VISIBLE_DEVICES", "DEVICE", "NLTK_DATA",
    "LITELLM_LOCAL_MODEL_COST_MAP", "DB_TYPE", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
    "TOKENIZERS_PARALLELISM", "RAGFLOW_CONFIG"))
# Production env names the vendored code reads that the harness does not mirror, with the reason (recorded).
ENV_NOT_MIRRORED = {
    "DEVICE": "isolation sets cpu, as the lab worker's (canonical_bootstrap.isolate)",
    "HF_ENDPOINT": "isolation runs offline on the lab HF cache",
    "HF_HOME": "isolation sets /lab-hf",
    "RAGFLOW_CONFIG": "the harness conf (built from production's, hosts/ports rewritten)",
    "GOLD_SET_DIR": "a path into production's filesystem; not on the retrieval route",
    "EVAL_CITATION_FEEDBACK_PATH": "a path into production's filesystem; not on the retrieval route",
    "RAGFLOW_SYMBOL_MAP_PATHS": "operator symbol-map paths in production's filesystem; neither the lab worker nor the "
                                "harness can read them (recorded deviation)",
    "MCP_CONFIG_PATH": "a path into production's filesystem; not on the retrieval route",
    "DEFAULT_SUPERUSER_EMAIL": "personal data; not on the retrieval route",
}
REFUSALS = ("socket.denied_named", "socket.denied_other", "sql.refused", "sql.read_only_check_failed",
            "redis.unmapped", "storage.refused", "storage.http_refused", "model.refused", "process.refused")

STAGE_CLIENT = r'''
import json, sys, urllib.error, urllib.request
base = sys.argv[1]
for line in sys.stdin:
    d = json.loads(line)
    req = urllib.request.Request(base + d["path"], data=json.dumps(d["body"]).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            status = r.status
            r.read()
    except urllib.error.HTTPError as e:
        status = e.code
    except Exception as e:
        status = None
    print(json.dumps({"status": status}), flush=True)
'''


def run_dir_part(rundir, part):
    path = os.path.join(rundir, part)
    os.makedirs(path, exist_ok=True)
    return path


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return default


def port_open(port, host="127.0.0.1"):
    import socket
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex((host, port)) == 0


class HostServer:
    """`ro` or `q1e-model-host`: a host process on 127.0.0.1, started and stopped by the driver."""

    def __init__(self, name, argv, control_port, data_ports, log_path, python=sys.executable, control_log=None):
        self.name, self.argv, self.control_port, self.data_ports = name, list(argv), control_port, list(data_ports)
        self.log_path, self.python, self.proc = log_path, python, None
        self.server = Server(name, Control(name, control_port, [], python=python, log=control_log))

    def start(self, timeout=30):
        busy = [p for p in [self.control_port] + self.data_ports if port_open(p)]
        if busy:
            raise DriverAbort("%s: ports already in use %s" % (self.name, busy))
        stream = open(self.log_path, "ab")
        self.proc = subprocess.Popen([self.python, "-B"] + self.argv, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=stream, start_new_session=True)
        stream.close()
        probe = Server(self.name, Control(self.name, self.control_port, [], python=self.python, timeout=5))
        deadline = time.time() + timeout
        while time.time() < deadline:                     # bounded readiness wait
            if self.proc.poll() is not None:
                raise DriverAbort("%s exited with %s at start" % (self.name, self.proc.returncode))
            try:
                return probe.state()
            except DriverAbort:
                time.sleep(0.3)
        self.stop()
        raise DriverAbort("%s did not answer control within %ss" % (self.name, timeout))

    def stop(self, timeout=15):
        if self.proc is None or self.proc.poll() is not None:
            return None
        self.proc.terminate()
        try:
            return self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            return self.proc.wait(timeout=timeout)


def ro_server(log_dir, root=STORE_ROOT, upstream=PROD_QDRANT, ports=RO_PORTS):
    return HostServer("ro", [os.path.join(HERE, "q1e_qdrant_proxy.py"), "serve", "--listen",
                             "127.0.0.1:%d" % ports["listen"], "--upstream", upstream, "--control",
                             str(ports["control"]), "--stores", root],
                      ports["control"], [ports["listen"]], os.path.join(log_dir, "ro.stderr.log"),
                      control_log=os.path.join(log_dir, "control_calls.jsonl"))


def model_host_server(log_dir, root=STORE_ROOT, rerank_upstream=PROD_RERANK, ports=HOST_PORTS):
    return HostServer("host", [os.path.join(HERE, "q1e_model_server.py"), "serve", "--embed",
                               "127.0.0.1:%d" % ports["embed"], "--embed-upstream", "none", "--rerank",
                               "127.0.0.1:%d" % ports["rerank"], "--rerank-upstream", rerank_upstream, "--control",
                               str(ports["control"]), "--stores", root],
                      ports["control"], [ports["embed"], ports["rerank"]], os.path.join(log_dir, "host.stderr.log"),
                      control_log=os.path.join(log_dir, "control_calls.jsonl"))


# ------------------------------------------------------------------------------------------------ conf, env, secrets
def drop_secrets(node, path=""):
    """Remove every SECRET_CONF_KEYS key at any depth (in place); returns the dropped key paths (never values)."""
    dropped = []
    if isinstance(node, dict):
        for key in list(node):
            here = "%s.%s" % (path, key) if path else str(key)
            if str(key).lower() in SECRET_CONF_KEYS:
                del node[key]
                dropped.append(here)
            else:
                dropped.extend(drop_secrets(node[key], here))
    elif isinstance(node, list):
        for i, item in enumerate(node):
            dropped.extend(drop_secrets(item, "%s[%d]" % (path, i)))
    return dropped


def flatten(node, path=""):
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            out.update(flatten(value, "%s.%s" % (path, key) if path else str(key)))
        return out
    return {path: node}


def build_harness_conf(text, ro_port):
    """The harness conf from production's service_conf.yaml: secrets dropped, only the MySQL, MinIO and Qdrant hosts
    and ports rewritten, every other key kept. Returns (yaml text, record); the record never holds a secret value."""
    import copy
    import yaml
    doc = yaml.safe_load(text)
    qdrant = doc.get("qdrant") or {}
    if qdrant.get("api_key") or bool(qdrant.get("prefer_grpc")):
        raise DriverAbort("production qdrant block has an api_key or prefer_grpc (measured: neither); not supported")
    before = copy.deepcopy(doc)
    dropped = drop_secrets(doc)
    drop_secrets(before)
    for section, key in CREDENTIAL_CONF_PATHS:
        for node in (doc, before):
            if isinstance(node.get(section), dict):
                node[section].pop(key, None)
        dropped.append("%s.%s" % (section, key))
    rewrites = {("mysql", "host"): "127.0.0.1", ("mysql", "port"): PROD_MYSQL_PORT,
                ("minio", "host"): "127.0.0.1:%d" % PROD_MINIO_PORT, ("qdrant", "host"): "127.0.0.1",
                ("qdrant", "http_port"): int(ro_port)}
    for (section, key), value in rewrites.items():
        if section not in doc or key not in doc[section]:
            raise DriverAbort("production conf lacks %s.%s" % (section, key))
        doc[section][key] = value
    a, b = flatten(before), flatten(doc)
    changed = {k: {"from": a[k], "to": b[k]} for k in sorted(a) if k in b and a[k] != b[k]}
    record = {"dropped_secret_keys": dropped, "rewritten": changed,
              "kept_qdrant": {k: v for k, v in doc["qdrant"].items() if k not in ("host", "http_port")},
              "unchanged_keys": len([k for k in a if k in b and a[k] == b[k]])}
    if not set(changed) <= {"%s.%s" % k for k in rewrites}:
        raise DriverAbort("conf rewrite changed more than the hosts and ports: %s" % sorted(changed))
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), record


def ro_exec(argv, timeout=30, input_text=None):
    r = subprocess.run(["timeout", str(timeout), "docker", "exec"] + (["-i"] if input_text is not None else []) + argv,
                       input=input_text, capture_output=True, text=True, timeout=timeout + 10)
    return r.returncode, r.stdout, r.stderr


def prod_conf_text():
    rc, out, err = ro_exec(["ragflow_test", "cat", "/ragflow/conf/service_conf.yaml"], 20)
    if rc != 0 or not out.strip():
        raise DriverAbort("production conf unreadable: %s" % err[-300:])
    return out


def prod_secrets():
    """MySQL root and the MinIO pair, read from the production containers' environment into memory only."""
    out = {}
    for key, container, name in (("mysql_password", "rf-mysql-1", "MYSQL_ROOT_PASSWORD"),
                                 ("minio_user", "rf-minio-1", "MINIO_ROOT_USER"),
                                 ("minio_password", "rf-minio-1", "MINIO_ROOT_PASSWORD")):
        rc, value, _ = ro_exec([container, "printenv", name], 20)
        value = value.rstrip("\n")
        if rc != 0 or not value:
            raise DriverAbort("%s %s unavailable" % (container, name))
        out[key] = value
    return out


ENV_CALL = re.compile(r"""(?:os\.environ\.get|os\.getenv|os\.environ\[|environ\.get|getenv)\(?\s*["']([A-Z_][A-Z0-9_]*)["']""")


def vendor_env_names(vendor=os.path.join(SIDECAR_DIR, "vendor")):
    names = set()
    for top in ("api", "common", "rag", "deepdoc"):
        for root, _, files in os.walk(os.path.join(vendor, top)):
            for f in files:
                if f.endswith(".py"):
                    with open(os.path.join(root, f), encoding="utf-8", errors="replace") as stream:
                        names.update(ENV_CALL.findall(stream.read()))
    return names


PROD_SERVER_PID = r'''for p in /proc/[0-9]*; do c=$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null); case "$c" in "python3 api/ragflow_server.py"*) echo "${p#/proc/}";; esac; done'''


def env_decisions(prod_names, vendor_names):
    """Per production env name the vendored code reads: mirror (only ENV_MIRROR_ALLOWED), or the recorded reason it is
    not mirrored."""
    out = {}
    for name in sorted(set(prod_names) & set(vendor_names)):
        if ENV_SECRET.search(name):
            out[name] = "not mirrored: a secret"
        elif name in ENV_NOT_MIRRORED:
            out[name] = "not mirrored: " + ENV_NOT_MIRRORED[name]
        elif name in ISOLATION_ENV:
            out[name] = "not mirrored: set by the isolation"
        elif name in ENV_MIRROR_ALLOWED:
            out[name] = "mirror"
        else:
            out[name] = "not mirrored: not on the allowlist"
    return out


def env_mirror(ro_exec=ro_exec, vendor_names=None):
    """(env to set in the harness, record): names measured from production's server process; values read only for
    the mirrored names (filtered inside the container, so no other value leaves it)."""
    rc, pids, err = ro_exec(["ragflow_test", "sh", "-c", PROD_SERVER_PID], 20)
    pid = (pids.split() or [None])[0]
    if rc != 0 or not pid:
        raise DriverAbort("production server process not found: %s" % err[-200:])
    rc, names, err = ro_exec(["ragflow_test", "sh", "-c", "tr '\\0' '\\n' < /proc/%s/environ | cut -d= -f1" % pid], 20)
    if rc != 0:
        raise DriverAbort("production env names unreadable: %s" % err[-200:])
    prod_names = {n for n in names.split() if n}
    decisions = env_decisions(prod_names, vendor_env_names() if vendor_names is None else vendor_names)
    mirror = [n for n, d in decisions.items() if d == "mirror"]
    values = {}
    if mirror:
        rc, text, err = ro_exec(["ragflow_test", "sh", "-c", "tr '\\0' '\\n' < /proc/%s/environ | sed -n -E 's/^(%s)=/&/p'"
                                 % (pid, "|".join(mirror))], 20)
        if rc != 0:
            raise DriverAbort("production env values unreadable: %s" % err[-200:])
        for line in text.splitlines():
            name, _, value = line.partition("=")
            if name in mirror and name in ENV_MIRROR_ALLOWED:
                values[name] = value
    record = {"server_pid": pid, "names_read_by_vendor_and_set_in_production": decisions,
              "mirrored": values, "absent_in_production": sorted(set(mirror) - set(values))}
    return values, record


def secret_forms(value):
    """The byte forms a secret can take in a log line: literal, JSON-escaped and repr-escaped (deduplicated)."""
    if not value:
        return []
    forms = []
    for text in (value, json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1], repr(value)[1:-1]):
        data = text.encode("utf-8", "surrogateescape")
        if data and data not in forms:
            forms.append(data)
    return forms


# Secrets checked in the protocol stdout. The MinIO user is not one: it is a common word (production's value is also a
# kept, non-secret conf value), and the answer bodies carry document text; it is scrubbed from stderr only.
STDOUT_SECRETS = ("mysql_password", "minio_password")


class Harness:
    """The production harness container: line protocol on stdin/stdout; stderr scrubbed of the secrets into a log.
    Stdout is never rewritten: a line carrying a secret is withheld (replaced by an error answer that fails the case,
    or a failed start-up) and counted in `stdout_secret_hits`."""

    def __init__(self, name, out_dir, boot, secrets, image=APP_IMAGE, start_timeout=HARNESS_START_TIMEOUT,
                 request_timeout=HARNESS_REQUEST_TIMEOUT, argv_tail=()):
        self.name, self.out_dir, self.boot, self.secrets, self.image = name, out_dir, boot, secrets, image
        self.start_timeout, self.request_timeout, self.argv_tail = start_timeout, request_timeout, list(argv_tail)
        self.proc, self.buf, self.ready, self.scrubbed, self.stdout_secret_hits = None, b"", None, 0, 0
        self.scrub_forms = sorted({f for v in (secrets or {}).values() for f in secret_forms(v)}, key=len,
                                  reverse=True)
        self.stdout_forms = [f for k in STDOUT_SECRETS for f in secret_forms((secrets or {}).get(k))]

    def command(self):
        mounts = [(SIDECAR_DIR, "/sidecar"), (os.path.join(RUNTIME, "python"), "/lab-python"),
                  (os.path.join(RUNTIME, "site-packages"), "/lab-python/lib/python3.13/site-packages"),
                  (os.path.join(RUNTIME, "assets"), "/lab-assets"),
                  (os.path.join(SIDECAR_DIR, "vendor", "rag", "prompts"), "/lab-assets/rag/prompts"),
                  (os.path.join(RUNTIME, "rag-res"), "/lab-assets/rag/res"),
                  (os.path.join(SIDECAR_DIR, "vendor", "conf"), "/lab-assets/conf"),
                  (os.path.join(RUNTIME, "nltk-data"), "/lab-assets/ragflow_deps/nltk_data"),
                  (os.path.join(RUNTIME, "hf-cache"), "/lab-hf")]
        cmd = ["timeout", str(self.start_timeout + 4 * 3600), "docker", "run", "--rm", "-i", "--name", self.name,
               "--pull", "never", "--network", "host", "--user", "0:1000", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--tmpfs", "/tmp", "-w", "/sidecar",
               "--entrypoint", "/lab-python/bin/python"]
        for src, dst in mounts:
            cmd += ["-v", "%s:%s:ro" % (src, dst)]
        return cmd + [self.image, "-B", "harness/q1e_prod_retrieval.py"] + self.argv_tail

    def scrub(self, data):
        """stderr only: every byte covered by any occurrence of any form of any secret is redacted (no length floor).
        Occurrences are found on the original bytes, longest form first, and every covered run is replaced once, so
        an overlapping or nested secret (the MinIO user inside its password) leaves no remainder."""
        covered = bytearray(len(data))
        n = 0
        for form in self.scrub_forms:
            at = data.find(form)
            while at >= 0:
                n += 1
                covered[at:at + len(form)] = b"\x01" * len(form)
                at = data.find(form, at + 1)
        if not n:
            return data
        self.scrubbed += n
        out, i = bytearray(), 0
        while i < len(data):
            if covered[i]:
                while i < len(data) and covered[i]:
                    i += 1
                out += b"<redacted>"
            else:
                out.append(data[i])
                i += 1
        return bytes(out)

    def stdout_hits(self, data):
        return sum(data.count(form) for form in self.stdout_forms)

    def _pump(self, stream):
        with open(os.path.join(self.out_dir, "%s.stderr.log" % self.name), "ab") as log:
            for line in iter(stream.readline, b""):
                log.write(self.scrub(line))
                log.flush()

    def start(self, stdin_doc=True):
        self.proc = subprocess.Popen(self.command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE)
        threading.Thread(target=self._pump, args=(self.proc.stderr,), daemon=True).start()
        if stdin_doc:
            line = json.dumps(dict(self.boot, secrets=self.secrets)).encode() + b"\n"
            self.proc.stdin.write(line)
            self.proc.stdin.flush()
            del line
        self.ready = self.read_line(self.start_timeout)
        if self.ready and self.ready.get("secret_in_stdout"):
            raise DriverAbort("harness %s ready line withheld: it carried a secret (%d matches)"
                              % (self.name, self.ready["secret_in_stdout"]))
        if not self.ready or not self.ready.get("ready"):
            raise DriverAbort("harness %s not ready: %s" % (self.name, json.dumps(self.ready)[:2000]))
        return self.ready

    def read_line(self, timeout):
        import select
        fd = self.proc.stdout.fileno()
        deadline = time.time() + timeout
        while b"\n" not in self.buf:
            remaining = deadline - time.time()
            if remaining <= 0:
                return None
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                continue
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                return None
            self.buf += chunk
        line, _, self.buf = self.buf.partition(b"\n")
        hits = self.stdout_hits(line)
        if hits:
            self.stdout_secret_hits += hits
            del line
            return {"http": None, "error": "harness answer withheld: it carried a secret value (%d matches)" % hits,
                    "secret_in_stdout": hits}
        return json.loads(line.decode("utf-8"))

    def request(self, doc, timeout=None):
        self.proc.stdin.write(json.dumps(doc).encode() + b"\n")
        self.proc.stdin.flush()
        answer = self.read_line(timeout or self.request_timeout)
        if answer is None:
            raise DriverAbort("harness %s gave no answer to %s" % (self.name, doc.get("op")))
        return answer

    def retrieve(self, payload):
        return self.request({"op": "retrieve", "payload": payload})

    def stats(self):
        return self.request({"op": "stats"}, timeout=120)

    def stop(self):
        try:
            if self.proc and self.proc.poll() is None:
                try:
                    self.proc.stdin.write(b'{"op": "quit"}\n')
                    self.proc.stdin.flush()
                    self.proc.wait(timeout=30)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        finally:
            subprocess.run(["timeout", "60", "docker", "rm", "-f", self.name], capture_output=True, timeout=90)
            if self.proc and self.proc.poll() is None:
                self.proc.kill()


def adapter_problems(response):
    """A harness answer fails its case on any adapter refusal or a harness error (the run then STOPs)."""
    problems = ["harness error: %s" % response["error"]] if response.get("error") else []
    adapters = response.get("adapters") or {}
    problems += ["adapter refusal %s=%s" % (k, adapters[k]) for k in REFUSALS if adapters.get(k)]
    return problems


def prod_case_check(response):
    return api_answer_check(response) + adapter_problems(response)


def harness_boot(conf_text, env, tenant=TENANT):
    return {"conf": conf_text, "env": env, "tenant": tenant,
            "ports": {"ro": RO_PORTS["listen"], "mysql": PROD_MYSQL_PORT, "minio": PROD_MINIO_PORT,
                      "embed": HOST_PORTS["embed"], "rerank": HOST_PORTS["rerank"]}}


def run_startup(ro, mode, harness, out_dir):
    """The harness start-up inside ro's `startup` window (v2.2 V2). Returns the record with E_startup."""
    ro.mode(mode)
    begun = ro.begin(STARTUP_CASE)
    write_json(os.path.join(out_dir, STARTUP_CASE, "begin.ro.json"), begun)
    try:
        ready = harness.start()
    finally:
        answer = ro.end(STARTUP_CASE)
        write_json(os.path.join(out_dir, STARTUP_CASE, "end.ro.json"), answer)
    write_json(os.path.join(out_dir, STARTUP_CASE, "ready.json"), ready)
    failures = summary_failures(answer)
    refused = {k: v for k, v in (ready.get("counters") or {}).items() if k in REFUSALS and v}
    if refused:
        failures.append({"startup_refusals": refused})
    return {"process": answer.get("process") or {}, "failures": failures,
            "occurrence_non2xx": occurrence_non2xx({"ro": answer})}


def load_cases(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)["cases"]


def require_window(args):
    run = entered_run(read_state(args.state))
    if not run:
        sys.exit("the window is not fully entered (%s)" % args.state)
    return run


def stores_absent(root, names):
    present = [n for n in names if os.path.exists(os.path.join(root, n))]
    if present:
        raise DriverAbort("stores already exist (never overwritten): %s" % present)


def phase_acceptance(out_dir, cases, result, names):
    acceptance = {}
    for c in cases:
        answers = read_answers(out_dir, c["id"], names)
        acceptance[c["id"]] = {"occurrence_non2xx": occurrence_non2xx(answers),
                               "case_failures": result["cases"].get(c["id"], {}).get("failures")}
    ok = result["ok"] and all(not a["occurrence_non2xx"] for a in acceptance.values())
    return acceptance, ok


def stats_refusals(stats):
    return {k: v for k, v in ((stats or {}).get("stats") or {}).items() if k in REFUSALS and v}


def prod_harness_phase(name, run, out, cases, ro_mode_startup, modes, secrets, conf_text, env, root=STORE_ROOT,
                       harness_cls=None, servers=None, settle_s=SETTLE_S):
    """One production-side phase: ro and q1e-model-host up, the harness started in ro's start-up window, the cases,
    the settle read, the harness stats, everything stopped. Returns the result dict."""
    harness_cls = harness_cls or Harness
    ro = servers["ro"] if servers else ro_server(out, root)
    host = servers["host"] if servers else model_host_server(out, root)
    harness = harness_cls("q1e-prod-harness-%s-%s" % (run, name), out, harness_boot(conf_text, env), secrets)
    result = {"phase": name, "aborted": None}
    try:
        ro.start()
        host.start()
        # Rule 2 across the start-up: q1e-model-host has no start-up window, so its counters are read before the
        # harness starts and must be unchanged at begin(k1) (any request in between, start-up included, fails).
        host_prior = host.server.counts()
        startup = run_startup(ro.server, ro_mode_startup, harness, out)
        result["startup"] = startup
        phase = Phase(name, {"ro": ro.server, "host": host.server}, modes, harness.retrieve, out,
                      settle_s=settle_s, case_check=prod_case_check)
        result.update(phase.run([(c["id"], c["prod"]) for c in cases],
                                prior={"ro": startup["process"], "host": host_prior}))
        result["harness_stats"] = harness.stats()
        result["harness_scrubbed"] = harness.scrubbed
    except DriverAbort as err:
        result["aborted"] = result.get("aborted") or "%s: %s" % (type(err).__name__, err)
        result["ok"] = False
    finally:
        harness.stop()
        result["stopped"] = {"ro": ro.stop(), "host": host.stop()}
    acceptance, ok = phase_acceptance(out, cases, result, ("ro", "host")) if "cases" in result else ({}, False)
    result["acceptance"] = acceptance
    result["refusals"] = stats_refusals(result.get("harness_stats"))
    startup_bad = bool((result.get("startup") or {}).get("failures") or
                       (result.get("startup") or {}).get("occurrence_non2xx"))
    result["harness_stdout_secret_hits"] = getattr(harness, "stdout_secret_hits", 0)
    result["ok"] = bool(ok and not result["refusals"] and not startup_bad and result["aborted"] is None
                        and not result["harness_stdout_secret_hits"])
    return result


def p2_modes(run, label=""):
    """P2's modes: reads from the run's stores; writes P<label>.<run> and R<label>.<run> (label "" in the dry run; a
    production-side rerun writes under its own label and never overwrites)."""
    return {"ro": {"qdrant": {"mode": "record", "write": "P%s.%s" % (label, run)}},
            "host": {"embedding": {"mode": "replay", "read": "M." + run},
                     "visual": {"mode": "replay", "read": "M." + run},
                     "rerank": {"mode": "record-on-miss", "read": "M." + run, "write": "R%s.%s" % (label, run)}}}


def p4_modes(run, label=""):
    fallback = {"store": "P." + run, "case": STARTUP_CASE, "routes": ["GET /", "GET /collections"]}
    t4p, t4h = "T4P%s.%s" % (label, run), "T4H%s.%s" % (label, run)
    return {"lab": {"proxy": {"qdrant": {"mode": "replay", "read": "L." + run, "write": "T4L." + run}},
                    "model": {c: {"mode": "replay", "read": "M." + run, "write": "T4M." + run} for c in MODEL_CLASSES}},
            "prod": {"ro": {"qdrant": {"mode": "replay", "read": "L." + run, "write": t4p, "fallback": fallback}},
                     "host": {c: {"mode": "replay", "read": "M." + run, "write": t4h} for c in MODEL_CLASSES}},
            "prod_startup": {"qdrant": {"mode": "replay", "read": "P." + run, "write": t4p}}}


def prepare_prod(out):
    conf_text, conf_record = build_harness_conf(prod_conf_text(), RO_PORTS["listen"])
    env, env_record = env_mirror()
    write_json(os.path.join(out, "harness_conf_record.json"), conf_record)
    with open(os.path.join(out, "harness_conf.yaml"), "w", encoding="utf-8") as stream:
        stream.write(conf_text)
    write_json(os.path.join(out, "env_mirror.json"), env_record)
    return conf_text, env


def finish(out, name, result):
    write_json(os.path.join(out, "result.%s.json" % name), result)
    summary = {"ok": result.get("ok"), "aborted": result.get("aborted"), "run_failures": result.get("run_failures"),
               "refusals": result.get("refusals"),
               "cases": {k: {"api": v.get("api"), "failures": v.get("failures")}
                         for k, v in (result.get("cases") or {}).items()}}
    print(json.dumps(summary, ensure_ascii=False, default=str)[:6000])
    return 0 if result.get("ok") else 1


def cmd_p2(args):
    run = require_window(args)
    out = run_dir_part(args.rundir, "p2")
    idle, record = prod_idle(out, "P2")
    if not idle:
        sys.exit("production is not idle: %s" % record["out"])
    stores_absent(STORE_ROOT, ["P." + run, "R." + run])
    cases = load_cases(args.cases)
    conf_text, env = prepare_prod(out)
    secrets = prod_secrets()
    modes = p2_modes(run)
    result = prod_harness_phase("p2", run, out, cases, modes["ro"], modes, secrets, conf_text, env)
    del secrets
    result["run"] = run
    problems = []
    for c in cases:
        if load_store(STORE_ROOT, "P." + run, c["id"]) is None:
            problems.append("P.%s/%s missing" % (run, c["id"]))
    if load_store(STORE_ROOT, "P." + run, STARTUP_CASE) is None:
        problems.append("P.%s/startup missing" % run)
    result["store_problems"] = problems
    result["ok"] = result["ok"] and not problems
    return finish(out, "p2", result)


def cmd_prod_rerun(args):
    """The production side of P2 or P4 again, outside the lab window, on an existing run's stores: P2 replays the
    encodes from M.<run> and records P<label>/R<label>.<run>; P4 replays from L/M/P.<run> and logs T4P<label>/
    T4H<label>.<run>. Neither touches the lab (ro, q1e-model-host and the harness are host and production processes),
    so no window is needed; production must read idle, and the existing stores are only read."""
    run, label = args.run, args.label
    if not re.match(r"^[A-Z][A-Z0-9]{0,7}$", label) or not qc.STORE_ID.match("T4P%s.%s" % (label, run)):
        sys.exit("bad run id or label")
    out = run_dir_part(args.rundir, "%s_%s" % (args.phase, label.lower()))
    idle, record = prod_idle(out, "%s-rerun" % args.phase)
    if not idle:
        sys.exit("production is not idle: %s" % record["out"])
    cases = load_cases(args.cases)
    if args.phase == "p2":
        modes = p2_modes(run, label)
        writes, reads = [modes["ro"]["qdrant"]["write"], modes["host"]["rerank"]["write"]], ["M." + run]
        ro_startup = modes["ro"]
    else:
        all_modes = p4_modes(run, label)
        modes = all_modes["prod"]
        writes, reads = [modes["ro"]["qdrant"]["write"], modes["host"]["embedding"]["write"]], \
            ["L." + run, "M." + run, "P." + run]
        ro_startup = all_modes["prod_startup"]
    stores_absent(STORE_ROOT, writes)
    missing = [r for r in reads if not os.path.isdir(os.path.join(STORE_ROOT, r))]
    if missing:
        sys.exit("stores to read are missing: %s" % missing)
    conf_text, env = prepare_prod(out)
    secrets = prod_secrets()
    result = prod_harness_phase("%s%s" % (args.phase, label.lower()), run, out, cases, ro_startup, modes, secrets,
                                conf_text, env)
    del secrets
    result.update({"run": run, "label": label, "reads": reads, "writes": writes})
    return finish(out, "%s_%s" % (args.phase, label.lower()), result)


# ------------------------------------------------------------------------------------------------ P3 (gates b, c)
STAGE_GATES = {"text_dense": "b", "text_sparse": "drift", "vision_dense_expr_stage1": "b",
               "vision_dense_expr_maxsim": "b", "vision_pooled_stage1": "b", "vision_pooled_maxsim": "b",
               "vision_3stage_global": "b", "vision_3stage_pooled": "b", "vision_3stage_maxsim": "b",
               "vision_sparse_sibling": "c", "vision_sparse": "c", "vision_maxsim_bare": "b"}


def is_sparse_query(query):
    if isinstance(query, dict) and isinstance(query.get("nearest"), dict):
        query = query["nearest"]
    return isinstance(query, dict) and "indices" in query and "values" in query


def promote(node):
    """A prefetch node as a query body of its own: its query, using, filter, threshold, limit, params and subtree."""
    import copy
    body = {k: copy.deepcopy(node[k]) for k in ("query", "using", "filter", "score_threshold", "limit", "params",
                                                 "prefetch") if k in node}
    body.update({"with_payload": False, "with_vector": False})
    return body


def top_with(body, prefetch):
    """The top-level query with the given prefetch list (None: none), every other top-level field kept."""
    import copy
    out = {k: copy.deepcopy(v) for k, v in body.items() if k not in ("prefetch", "with_payload", "with_vector",
                                                                       "with_vectors")}
    if prefetch is not None:
        out["prefetch"] = copy.deepcopy(prefetch)
    out.update({"with_payload": False, "with_vector": False})
    return out


def extract_stages(entries):
    """v2.1 N4: every structure qdrant_conn.py emits, each node promoted with its own filter, threshold, limit and
    params (exact=true is added by the proxies' R9 transform). Returns [{stage, gate, collection, path, body}]."""
    stages = []

    def add(stage, collection, path, body):
        stages.append({"stage": stage, "gate": STAGE_GATES.get(stage, "unclassified"), "collection": collection,
                       "path": path, "body": body})
    for e in entries:
        if e.get("method") != "POST" or not str(e.get("path", "")).endswith("/points/query"):
            continue
        if not 200 <= int(e.get("status") or 0) < 300:
            continue
        collection = e["path"].split("/")[2]
        body = json.loads(e["request"])
        prefetch = body.get("prefetch")
        nodes = prefetch if isinstance(prefetch, list) else ([prefetch] if isinstance(prefetch, dict) else [])
        query = body.get("query")
        if not collection.endswith("_vision"):
            if isinstance(query, dict) and "fusion" in query:
                for node in nodes:
                    if node.get("using") == "dense":
                        add("text_dense", collection, e["path"], promote(node))
                    elif is_sparse_query(node.get("query")):
                        add("text_sparse", collection, e["path"], promote(node))
                    else:
                        add("text_other[%s]" % node.get("using"), collection, e["path"], promote(node))
            else:
                add("text_single[%s]" % body.get("using"), collection, e["path"], top_with(body, prefetch))
            continue
        if not nodes:
            add("vision_sparse" if is_sparse_query(query) else "vision_maxsim_bare", collection, e["path"],
                top_with(body, None))
            continue
        for node in nodes:
            if is_sparse_query(node.get("query")):
                add("vision_sparse_sibling", collection, e["path"], promote(node))
                continue
            nested = node.get("prefetch")
            if nested:
                inner = nested if isinstance(nested, dict) else nested[0]
                add("vision_3stage_global", collection, e["path"], promote(inner))
                add("vision_3stage_pooled", collection, e["path"], promote(node))
                add("vision_3stage_maxsim", collection, e["path"], top_with(body, [node]))
            else:
                kind = "dense_expr" if "dense" in str(node.get("using")) else "pooled"
                add("vision_%s_stage1" % kind, collection, e["path"], promote(node))
                add("vision_%s_maxsim" % kind, collection, e["path"], top_with(body, [node]))
    return stages


def send_stages_local(base, stages):
    """Production side: the stage bodies through `ro` (host loopback)."""
    import urllib.error
    import urllib.request
    statuses = []
    for s in stages:
        req = urllib.request.Request(base + s["path"], data=json.dumps(s["body"]).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                statuses.append(r.status)
                r.read()
        except urllib.error.HTTPError as e:
            statuses.append(e.code)
        except Exception:
            statuses.append(None)
    return statuses


def send_stages_lab(stages, container=API_CONTAINER, image=APP_IMAGE):
    """Lab side: a helper in the api's network namespace (no new container on qdrant-go-private, v2.1 N13) sends the
    stage bodies to q1e-lab-proxy:6333."""
    cmd = ["timeout", "900", "docker", "run", "--rm", "-i", "--pull", "never", "--network", "container:" + container,
           "--user", "1000:1000", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--entrypoint", "/usr/bin/python3", image, "-B", "-I", "-c", STAGE_CLIENT, "http://q1e-lab-proxy:6333"]
    stdin = "".join(json.dumps({"path": s["path"], "body": s["body"]}) + "\n" for s in stages)
    r = subprocess.run(cmd, input=stdin.encode(), capture_output=True, timeout=960)
    lines = [l for l in r.stdout.decode("utf-8", "replace").splitlines() if l.strip()]
    return [json.loads(l).get("status") for l in lines] if r.returncode == 0 else [None] * len(stages)


def stage_request(sender):
    def request(stages):
        started = time.time()
        statuses = sender(stages)
        ok = len(statuses) == len(stages) and all(s is not None and 200 <= s < 300 for s in statuses)
        return {"http": 200 if ok else None, "statuses": statuses, "seconds": round(time.time() - started, 3)}
    return request


def stage_check(response):
    return [] if response.get("http") == 200 else ["stage sends failed: %s" % response.get("statuses")]


def cmd_p3(args):
    run = require_window(args)
    out = run_dir_part(args.rundir, "p3")
    idle, record = prod_idle(out, "P3")
    if not idle:
        sys.exit("production is not idle: %s" % record["out"])
    stores_absent(STORE_ROOT, ["XL." + run, "XP." + run])
    cases = load_cases(args.cases)
    plan = []
    for c in cases:
        lab = load_store(STORE_ROOT, "L." + run, c["id"])
        if lab is None:
            sys.exit("L.%s/%s missing" % (run, c["id"]))
        plan.append((c["id"], extract_stages(lab["entries"])))
    write_json(os.path.join(out, "stages.json"), {k: [{f: s[f] for f in ("stage", "gate", "collection", "path")}
                                                      for s in stages] for k, stages in plan})
    servers = docker_servers(os.path.join(out, "control_calls.jsonl"))
    lab = Phase("p3-lab", {"proxy": servers["proxy"]},
                {"proxy": {"qdrant": {"mode": "record", "write": "XL." + run, "exact": True}}},
                stage_request(send_stages_lab), os.path.join(out, "lab"), case_check=stage_check).run(plan)
    ro = ro_server(out)
    try:
        ro.start()
        prod = Phase("p3-prod", {"ro": ro.server},
                     {"ro": {"qdrant": {"mode": "record", "write": "XP." + run, "exact": True}}},
                     stage_request(lambda st: send_stages_local("http://127.0.0.1:%d" % RO_PORTS["listen"], st)),
                     os.path.join(out, "prod"), case_check=stage_check).run(plan)
    finally:
        ro.stop()
    result = {"run": run, "lab": lab, "prod": prod, "ok": lab["ok"] and prod["ok"],
              "stages": sum(len(s) for _, s in plan)}
    return finish(out, "p3", dict(result, cases={}, run_failures=lab["run_failures"] + prod["run_failures"],
                                  aborted=lab["aborted"] or prod["aborted"]))


# ------------------------------------------------------------------------------------------------ P4 (gate d)
def cmd_p4(args):
    run = require_window(args)
    out = run_dir_part(args.rundir, "p4")
    idle, record = prod_idle(out, "P4")
    if not idle:
        sys.exit("production is not idle: %s" % record["out"])
    stores_absent(STORE_ROOT, ["T4L." + run, "T4M." + run, "T4P." + run, "T4H." + run])
    cases = load_cases(args.cases)
    modes = p4_modes(run)
    lab_out = run_dir_part(out, "lab")
    lab = Phase("p4-lab", docker_servers(os.path.join(lab_out, "control_calls.jsonl")), modes["lab"],
                LabAPI().retrieve, lab_out).run([(c["id"], c["lab"]) for c in cases])
    lab_acceptance, lab_ok = phase_acceptance(lab_out, cases, lab, ("proxy", "model"))
    lab["acceptance"], lab["ok"] = lab_acceptance, lab_ok
    prod_out = run_dir_part(out, "prod")
    conf_text, env = prepare_prod(prod_out)
    secrets = prod_secrets()
    prod = prod_harness_phase("p4", run, prod_out, cases, modes["prod_startup"], modes["prod"], secrets, conf_text,
                              env)
    del secrets
    result = {"run": run, "lab": lab, "prod": prod, "ok": lab["ok"] and prod["ok"]}
    return finish(out, "p4", dict(result, cases={}, run_failures=lab["run_failures"] + prod.get("run_failures", []),
                                  aborted=lab["aborted"] or prod["aborted"]))


# ------------------------------------------------------------------------------------------------ rerank determinism
def probe_picks(root, run, cases, count=2):
    """Two recorded rerank requests: the first rerank exchange of the first `count` rerank-on cases in M.<run>."""
    picks = []
    for c in cases:
        if not c["rerank"]:
            continue
        doc = load_store(root, "M." + run, c["id"])
        entry = next((e for e in (doc or {}).get("entries", []) if e["class"] == "rerank"), None)
        if entry is not None:
            picks.append((c["id"], entry))
        if len(picks) == count:
            break
    return picks


def send_twice(port):
    import urllib.error
    import urllib.request

    def request(entry):
        answers, statuses = [], []
        raw = entry["request_raw"].encode("utf-8") if "request_raw" in entry else base64.b64decode(entry["request_raw_b64"])
        started = time.time()
        for _ in range(2):
            req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, entry["path"]), data=raw, method="POST",
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    statuses.append(r.status)
                    answers.append(r.read())
            except urllib.error.HTTPError as e:
                statuses.append(e.code)
                answers.append(e.read())
            except Exception as e:
                statuses.append(None)
                answers.append(str(e).encode())
        ok = all(s == 200 for s in statuses)
        return {"http": 200 if ok else None, "statuses": statuses, "seconds": round(time.time() - started, 3),
                "sha256": [hashlib.sha256(a).hexdigest() for a in answers], "equal": answers[0] == answers[1]}
    return request


def cmd_probe_rerank(args):
    run = require_window(args)
    out = run_dir_part(args.rundir, "probe_rerank")
    idle, record = prod_idle(out, "probe-rerank")
    if not idle:
        sys.exit("production is not idle: %s" % record["out"])
    stores_absent(STORE_ROOT, ["D." + run])
    picks = probe_picks(STORE_ROOT, run, load_cases(args.cases))
    if len(picks) < 2:
        sys.exit("fewer than two recorded rerank requests in M.%s" % run)
    host = model_host_server(out)
    try:
        host.start()
        result = Phase("probe-rerank", {"host": host.server}, {"host": {"rerank": {"mode": "record",
                                                                                   "write": "D." + run}}},
                       send_twice(HOST_PORTS["rerank"]), out,
                       case_check=lambda r: [] if r.get("http") == 200 else ["probe sends failed %s" % r.get("statuses")]
                       ).run(picks)
    finally:
        host.stop()
    result["determinism"] = rerank_determinism(STORE_ROOT, run, [k for k, _ in picks])
    result["ok"] = result["ok"] and all(v.get("sent_twice") for v in result["determinism"].values())
    result["run"] = run
    return finish(out, "probe_rerank", result)


def rerank_scores(raw_text):
    try:
        doc = json.loads(raw_text)
    except ValueError:
        return None
    rows = doc.get("data") if isinstance(doc, dict) else None
    if rows is None and isinstance(doc, dict):
        rows = doc.get("results")
    if not isinstance(rows, list):
        return None
    return [(r.get("index"), r.get("score", r.get("relevance_score"))) for r in rows if isinstance(r, dict)]


def rerank_determinism(root, run, case_ids):
    """Per probe case: the two answers of D.<run>/<k> compared (bytes and scores), and each against M's answer."""
    out = {}
    for k in case_ids:
        d = load_store(root, "D." + run, k) or {"entries": []}
        m = load_store(root, "M." + run, k) or {"entries": []}
        recorded = next((e for e in m["entries"] if e["class"] == "rerank"), None)
        entries = [e for e in d["entries"] if e["class"] == "rerank"]
        texts = [e.get("response", "") for e in entries]
        scores = [rerank_scores(t) for t in texts]
        out[k] = {"sent_twice": len(entries) == 2, "statuses": [e.get("status") for e in entries],
                  "bytes_equal": len(texts) == 2 and texts[0] == texts[1],
                  "scores_equal": len(scores) == 2 and scores[0] is not None and scores[0] == scores[1],
                  "equal_to_M": bool(recorded) and len(scores) >= 1 and scores[0] == rerank_scores(
                      recorded.get("response", "")),
                  "max_abs_diff": max_abs_diff(scores[0], scores[1]) if len(scores) == 2 else None}
    return out


def max_abs_diff(a, b):
    if not a or not b or len(a) != len(b):
        return None
    return max((abs((x[1] or 0) - (y[1] or 0)) for x, y in zip(a, b)), default=0.0)


# ------------------------------------------------------------------------------------------------ proof
def prod_select_raw(sql, prod_ro=PROD_RO):
    """The mysql --batch output bytes of one read-only statement (q1e_prod_ro.sh), in memory only."""
    r = subprocess.run([prod_ro, sql], capture_output=True, timeout=200)
    if r.returncode != 0:
        raise DriverAbort("production SELECT failed (%s): %s" % (r.returncode,
                                                                r.stderr[-300:].decode("utf-8", "replace")))
    return r.stdout


def prod_select(sql, prod_ro=PROD_RO):
    return parse_tsv(prod_select_raw(sql, prod_ro).decode("utf-8"))


# V4 (q1e_plan_v2_2.md): every table gets the first form (COUNT, BIT_XOR(CRC32(JSON_ARRAY(all columns)))); the small
# tables also get the ordered second form, here a host-side sha256 over the JSON_ARRAY rows ordered by primary key
# (production refuses the SET that SHA2(GROUP_CONCAT(...)) would need). The rows are hashed in memory and never kept:
# tenant_llm carries api_key.
ORDERED_DIGEST_TABLES = ("tenant_llm", "knowledgebase", "dialog")


def table_digest(table, select=prod_select, select_raw=prod_select_raw):
    cols = [r["COLUMN_NAME"] for r in select(
        "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = 'rag_flow' AND TABLE_NAME = '%s' "
        "ORDER BY ORDINAL_POSITION" % table)]
    if not cols:
        raise DriverAbort("no columns for %s" % table)
    array = "JSON_ARRAY(%s)" % ", ".join("`%s`" % c for c in cols)
    row = select("SELECT COUNT(*) AS n, BIT_XOR(CRC32(%s)) AS x FROM `%s`" % (array, table))[0]
    out = {"columns": len(cols), "count": int(row["n"]), "bit_xor_crc32": row["x"]}
    if table in ORDERED_DIGEST_TABLES:
        keys = sorted(select("SHOW KEYS FROM `%s` WHERE Key_name = 'PRIMARY'" % table),
                      key=lambda r: int(r["Seq_in_index"]))
        if not keys:
            raise DriverAbort("no primary key for %s" % table)
        order = ", ".join("`%s`" % r["Column_name"] for r in keys)
        text = select_raw("SELECT %s AS r FROM `%s` ORDER BY %s" % (array, table, order))
        header, _, rows = text.partition(b"\n")
        out["ordered_sha256"] = hashlib.sha256(rows).hexdigest()
        out["ordered_rows"] = len([line for line in rows.split(b"\n") if line])
        out["primary_key"] = [r["Column_name"] for r in keys]
        del text, rows
        if out["ordered_rows"] != out["count"]:
            raise DriverAbort("%s: ordered digest saw %d rows, COUNT %d" % (table, out["ordered_rows"], out["count"]))
    return out


def qdrant_count(collection, base=PROD_QDRANT):
    import urllib.request
    req = urllib.request.Request("%s/collections/%s/points/count" % (base, collection), method="POST",
                                 data=b'{"exact": true}', headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read())["result"]["count"]


SECRET_KEY_NAME = "ragflow:system:secret_key"   # common/settings.py _get_or_create_secret_key
REDIS_DB = 1                                     # production conf redis.db
REDIS_PASSWORD_SED = ("sed -n '/^redis:/,/^$/p' /ragflow/conf/service_conf.yaml | "
                      "sed -n -E \"s/^ *password: *'?([^']*)'?.*/\\1/p\"")
REDIS_READ = ("read -r REDISCLI_AUTH; export REDISCLI_AUTH; redis-cli -n %d EXISTS %s && redis-cli -n %d TYPE %s"
              % (REDIS_DB, SECRET_KEY_NAME, REDIS_DB, SECRET_KEY_NAME))


def parse_redis_read(source_rc, rc, stdout):
    """The EXISTS/TYPE answer; DriverAbort unless both reads (and the password source) exited 0 and EXISTS is 0 or 1.
    Coverage limit: one key's existence and type; a key a write would create elsewhere is not seen."""
    lines = stdout.split()
    doc = {"rc": rc, "source_rc": source_rc, "exists": lines[0] if lines else None,
           "type": lines[1] if len(lines) > 1 else None}
    if source_rc != 0 or rc != 0 or doc["exists"] not in ("0", "1") or doc["type"] is None:
        raise DriverAbort("production Redis read failed (rc %s, password source rc %s, exists %r, type %r)"
                          % (rc, source_rc, doc["exists"], doc["type"]))
    return doc


def redis_secret_key():
    """Secret-key existence by read commands (EXISTS, TYPE); the password goes from production's conf to redis-cli's
    stdin inside the container, never on an argv or into this process's output."""
    source = subprocess.Popen(["timeout", "20", "docker", "exec", "ragflow_test", "sh", "-c", REDIS_PASSWORD_SED],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        r = subprocess.run(["timeout", "20", "docker", "exec", "-i", "rf-redis-1", "sh", "-c", REDIS_READ],
                           stdin=source.stdout, capture_output=True, text=True, timeout=40)
    finally:
        source.stdout.close()
        source_rc = source.wait(timeout=40)
    return parse_redis_read(source_rc, r.returncode, r.stdout)


def proof_doc(select=prod_select, select_raw=prod_select_raw, count=qdrant_count, redis=redis_secret_key):
    return {"tables": {t: table_digest(t, select, select_raw) for t in PROD_TABLES},
            "qdrant_counts": {c: count(c) for c in PROD_COLLECTIONS},
            "redis_secret_key": redis()}


def cmd_proof(args, proof=proof_doc, idle_check=None):
    out = os.path.join(args.rundir, "proof_%s.json" % args.which)
    if os.path.exists(out):
        sys.exit("%s exists (never overwritten)" % out)
    idle, record = (idle_check or prod_idle)(args.rundir, "proof-" + args.which)
    try:
        doc = {"which": args.which, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "idle": record,
               "proof": proof()}
    except DriverAbort as err:
        print(json.dumps({"which": args.which, "aborted": str(err)[:2000]}))
        return 4
    write_json(out, doc)
    result = {"which": args.which, "idle": idle, "tables": {t: v["count"] for t, v in doc["proof"]["tables"].items()},
              "qdrant": doc["proof"]["qdrant_counts"], "redis": doc["proof"]["redis_secret_key"]}
    code = 0 if idle else 3
    if args.which == "after":
        before = read_json(os.path.join(args.rundir, "proof_before.json"))
        result["equal_to_before"] = bool(before) and before["proof"] == doc["proof"]
        if not result["equal_to_before"]:
            result["diff"] = {k: [before["proof"].get(k), doc["proof"][k]] for k in doc["proof"]
                              if before and before["proof"].get(k) != doc["proof"][k]}
            code = 1
    print(json.dumps(result, default=str)[:4000])
    return code


def cmd_probe_sockets(args):
    out = run_dir_part(args.rundir, "probes")
    allowed = [RO_PORTS["listen"], PROD_MYSQL_PORT, PROD_MINIO_PORT, HOST_PORTS["embed"], HOST_PORTS["rerank"]]
    harness = Harness("q1e-prod-probe-%d" % os.getpid(), out, {}, {}, argv_tail=["--probe-sockets",
                                                                                json.dumps(allowed)])
    try:
        harness.proc = subprocess.Popen(harness.command(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE)
        threading.Thread(target=harness._pump, args=(harness.proc.stderr,), daemon=True).start()
        doc = harness.read_line(300)
        rc = harness.proc.wait(timeout=60)
    finally:
        harness.stop()
    ok = probe_ok(rc, doc)
    results = (doc or {}).get("probe_sockets") or {}
    counters = (doc or {}).get("counters") or {}
    write_json(os.path.join(out, "sockets.json"), {"rc": rc, "doc": doc, "ok": ok})
    print(json.dumps({"ok": ok, "results": results, "counters": counters}))
    return 0 if ok else 1


PROBE_PORTS = (6379, 6333, 8081, 8002)
PROBE_PROCESSES = ("subprocess", "fork", "posix_spawn", "mp_spawn", "fork_exec_direct", "fork_exec_alias", "uname_env",
                   "uname_executable", "uname_planted", "uname_preexec_fn", "leftover_token", "reimport_import_module",
                   "reimport_dunder", "reimport_spec", "reimport_imp_spec")   # q1e_prod_retrieval.probe_routes


def probe_ok(rc, doc):
    """The negative probes held: exit 0; each named port refused by the guard by resolve and by connect (counted 2 per
    port); each process-creation route refused by the guard (counted once each); nothing else."""
    results = (doc or {}).get("probe_sockets") or {}
    counters = (doc or {}).get("counters") or {}
    expected = {"%d/%s" % (p, via) for p in PROBE_PORTS for via in ("resolve", "connect")} | \
        {"process/%s" % name for name in PROBE_PROCESSES}
    return rc == 0 and set(results) == expected and all(v.startswith("refused by guard") for v in results.values()) \
        and counters.get("socket.denied_named") == 2 * len(PROBE_PORTS) \
        and all(counters.get("socket.denied_named.%d" % p) == 2 for p in PROBE_PORTS) \
        and not counters.get("socket.denied_other") \
        and counters.get("process.refused") == len(PROBE_PROCESSES)


# ------------------------------------------------------------------------------------------------ compare
def store_entries(root, store, case):
    return (load_store(root, store, case) or {}).get("entries", [])


GATED_ROUTES = re.compile(r"^/collections/[A-Za-z0-9_-]+/points(/query|/scroll)?$")


def qdrant_bodies(entries):
    from collections import Counter
    return Counter((e["method"], e["path"], e["request"]) for e in entries
                   if e["method"] == "POST" and GATED_ROUTES.match(e["path"]))


def sorted_any(node):
    """The body with every `match.any` list sorted (an annotation of gate (a) differences, never a pass)."""
    if isinstance(node, dict):
        return {k: (sorted(v, key=str) if k == "any" and isinstance(v, list) else sorted_any(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [sorted_any(v) for v in node]
    return node


def gate_a_qdrant(lab_entries, prod_entries):
    """Gate (a) over one case: the multisets of gated POST bodies. Differing bodies are paired (route, then order) and
    attributed by input_attribution: `downstream` only when every value present in one body alone comes from preceding
    answers unique to its side and is absent from the other side's preceding answers (operator ruling 2026-10-12,
    tightened in fix round 3: downstream of a (b)/(c) difference); `failed` otherwise, and always with equal inputs."""
    from collections import Counter
    lab, prod = qdrant_bodies(lab_entries), qdrant_bodies(prod_entries)
    only_lab = [{"path": p, "count": n} for (m, p, _), n in (lab - prod).items()]
    only_prod = [{"path": p, "count": n} for (m, p, _), n in (prod - lab).items()]
    norm = lambda c: Counter({(m, p, json.dumps(sorted_any(json.loads(b)), sort_keys=True)): n
                              for (m, p, b), n in c.items()})
    pairs = input_attribution(lab_entries, prod_entries, lab - prod, prod - lab) if lab != prod else []
    if lab == prod and lab:
        outcome = "passed"
    elif lab == prod:
        outcome = "vacuous"
    elif pairs and all(p["attribution"] == "downstream" for p in pairs):
        outcome = "downstream"
    else:
        outcome = "failed"
    return {"exercised": sum(lab.values()) + sum(prod.values()), "lab": sum(lab.values()), "prod": sum(prod.values()),
            "equal": lab == prod and bool(lab), "outcome": outcome, "only_lab": only_lab, "only_prod": only_prod,
            "differ_only_in_match_any_order": lab != prod and norm(lab) == norm(prod), "differing_pairs": pairs,
            "per_route": {route: route_equal(lab, prod, route) for route in ("query", "scroll", "by_id")}}


def gated_sequence(entries):
    """The gated POST entries of one side in record order."""
    return [e for e in entries if e.get("method") == "POST" and GATED_ROUTES.match(e.get("path", ""))]


def answer_result(entry):
    """The canonical `result` of a 2xx answer (time and status dropped); None when there is none."""
    if not 200 <= int(entry.get("status") or 0) < 300:
        return None
    try:
        doc = json.loads(entry.get("response") or "")
    except ValueError:
        return None
    return json.dumps(doc.get("result"), sort_keys=True) if isinstance(doc, dict) and "result" in doc else None


def string_leaves(node, out=None):
    out = set() if out is None else out
    if isinstance(node, dict):
        for v in node.values():
            string_leaves(v, out)
    elif isinstance(node, list):
        for v in node:
            string_leaves(v, out)
    elif isinstance(node, str):
        out.add(node)
    return out


def strict_equal(x, y):
    """JSON equality that keeps types apart (false/0, true/1 and 1/1.0 differ)."""
    return json.dumps(x, sort_keys=True) == json.dumps(y, sort_keys=True)


def body_difference(a, b):
    """The string values by which body a differs from body b ({"a": set, "b": set, "reordered": n}); None when the
    difference is structural or not in string values (other keys, lengths of non-scalar lists, numbers, flags, any
    type change). A list of strings that differs contributes only its differing members (the members whose count
    differs, per side); one that differs only in order counts in `reordered`."""
    from collections import Counter
    out = {"a": set(), "b": set(), "reordered": 0}

    def walk(x, y):
        if isinstance(x, dict) and isinstance(y, dict):
            if set(x) != set(y):
                return False
            return all(walk(x[k], y[k]) for k in x)
        if isinstance(x, list) and isinstance(y, list):
            if strict_equal(x, y):
                return True
            if all(isinstance(v, str) for v in x + y):
                only_a, only_b = Counter(x) - Counter(y), Counter(y) - Counter(x)
                out["a"].update(only_a)
                out["b"].update(only_b)
                out["reordered"] += not only_a and not only_b
                return True
            return len(x) == len(y) and all(walk(u, v) for u, v in zip(x, y))
        if x == y and type(x) is type(y):
            return True
        if isinstance(x, str) and isinstance(y, str):
            out["a"].add(x)
            out["b"].add(y)
            return True
        return False
    return out if walk(a, b) else None


def input_attribution(lab_entries, prod_entries, only_lab, only_prod):
    """Pairs each differing lab body with a differing production body of the same route (n-th with n-th, in record
    order) and attributes it from the evidence:
      inputs     the multiset of (route, request, answer result) of the gated entries preceding it on its side;
      unique     the inputs one side has and the other does not (multiset difference);
      gated      inputs equal on both sides: the bodies should be equal, so the difference fails (this is P4, where
                 both sides were fed L's answers);
      downstream inputs differ, and every value present in one body only (body_difference) occurs in the answers of
                 its own side's unique inputs and in none of the other side's preceding answers; a pure reordering
                 needs unique inputs on both sides (operator ruling 2026-10-12, tightened in fix round 3);
      failed     otherwise, and every body left unpaired. A shared id dropped because of a score difference fails."""
    from collections import Counter
    lab_seq, prod_seq = gated_sequence(lab_entries), gated_sequence(prod_entries)

    def differing(seq, diff):
        left, picked = dict(diff), []
        for i, e in enumerate(seq):
            key = (e["method"], e["path"], e["request"])
            if left.get(key, 0) > 0:
                left[key] -= 1
                picked.append(i)
        return picked
    lab_idx, prod_idx = differing(lab_seq, only_lab), differing(prod_seq, only_prod)
    by_path = {}
    for side, seq, idx in (("lab", lab_seq, lab_idx), ("prod", prod_seq, prod_idx)):
        for i in idx:
            by_path.setdefault(seq[i]["path"], {"lab": [], "prod": []})[side].append(i)

    def inputs(seq, i):
        return Counter((e["path"], e["request"], answer_result(e)) for e in seq[:i])

    def leaves(items):
        out = set()
        for (_, _, result) in items:
            if result is not None:
                string_leaves(json.loads(result), out)
        return out
    pairs = []
    for path, sides in sorted(by_path.items()):
        for n in range(max(len(sides["lab"]), len(sides["prod"]))):
            i = sides["lab"][n] if n < len(sides["lab"]) else None
            j = sides["prod"][n] if n < len(sides["prod"]) else None
            row = {"path": path, "lab_index": i, "prod_index": j}
            if i is None or j is None:
                pairs.append(dict(row, attribution="failed", reason="unpaired body"))
                continue
            in_lab, in_prod = inputs(lab_seq, i), inputs(prod_seq, j)
            if in_lab == in_prod:
                pairs.append(dict(row, attribution="failed", inputs_equal=True,
                                  reason="equal inputs (preceding gated answers), different body"))
                continue
            unique_lab, unique_prod = in_lab - in_prod, in_prod - in_lab
            diff = body_difference(json.loads(lab_seq[i]["request"]), json.loads(prod_seq[j]["request"]))
            why = None
            if diff is None or not (diff["a"] or diff["b"] or diff["reordered"]):
                why = "the difference is not in string values"
            elif not (diff["a"] <= leaves(unique_lab) and diff["b"] <= leaves(unique_prod)):
                why = "a value present on one side only is not drawn from that side's unique preceding answers"
            elif diff["a"] & leaves(in_prod) or diff["b"] & leaves(in_lab):
                why = "a value present on one side only occurs in the other side's preceding answers"
            elif diff["reordered"] and not (unique_lab and unique_prod):
                why = "a reordering without unique preceding answers on both sides"
            if why is None:
                pairs.append(dict(row, attribution="downstream", inputs_equal=False, differing_values=
                                  {"lab": len(diff["a"]), "prod": len(diff["b"]), "reordered": diff["reordered"]},
                                  unique_inputs={"lab": sum(unique_lab.values()), "prod": sum(unique_prod.values())},
                                  reason="drawn only from preceding answers unique to its side: downstream of a "
                                         "(b)/(c) difference"))
            else:
                pairs.append(dict(row, attribution="failed", inputs_equal=False, reason=why))
    return pairs


def route_equal(lab, prod, route):
    """Gate (a) per route: the body multisets of one route (None when neither side sent it)."""
    def pick(c):
        return {k: n for k, n in c.items() if (k[1].rsplit("/", 1)[-1] if route != "by_id" else "points") ==
                ("points" if route == "by_id" else route) and (route != "by_id" or k[1].endswith("/points"))}
    a, b = pick(lab), pick(prod)
    return None if not a and not b else a == b


def gate_a_encode(model_entries, host_answer):
    """Encode bodies: production's embedding/visual requests replayed from M (a miss is an `unknown` failure);
    counts per class compared with M's."""
    from collections import Counter
    m = Counter(e["class"] for e in model_entries if e["class"] in ("embedding", "visual"))
    occ = [o for o in ((host_answer.get("summary") or {}).get("occurrences") or [])
           if o.get("endpoint") == "embed" and o.get("path") in ("/embed", "/pooling")]
    hits = Counter("embedding" if o["path"] == "/embed" else "visual" for o in occ
                   if str(o.get("source") or "").startswith("replay:") and 200 <= int(o.get("status") or 0) < 300)
    misses = [o for o in occ if not str(o.get("source") or "").startswith("replay:")]
    return {"exercised": sum(m.values()), "M": dict(m), "replayed": dict(hits),
            "misses": [{"path": o["path"], "failure": o.get("failure"), "key": o["key"]} for o in misses],
            "equal": dict(m) == dict(hits) and not misses and bool(m)}


def v3_flags(p1_answer, p2_answer):
    """Contract rule 7 (with the F2 subtraction) over one case's P1 lab-proxy and P2 ro end(k) answers."""
    from collections import Counter
    flags = []
    occ = {}
    for side, answer in (("p1", p1_answer), ("p2", p2_answer)):
        summary = (answer or {}).get("summary") or {}
        for entry in summary.get("slow") or []:
            flags.append({"side": side, "flag": "slow", "call": entry.get("call"), "elapsed_ms": entry.get("elapsed_ms")})
        for entry in summary.get("timeout_candidates") or []:
            flags.append({"side": side, "flag": "timeout_candidate", "call": entry.get("call"),
                          "reasons": entry.get("timeout_candidate"), "elapsed_ms": entry.get("elapsed_ms")})
        for failure in summary.get("failures") or []:
            if failure.get("failure") == "client_gone":
                flags.append({"side": side, "flag": "client_gone", "path": failure.get("path")})
        occ[side] = summary.get("occurrences") or []
    counts = {side: Counter(o["key"] for o in items if o.get("source") == "upstream") for side, items in occ.items()}
    canned = Counter(o["path"][:-len("/index")] for o in occ["p2"]
                     if o.get("source") == "canned" and o.get("method") == "PUT" and o["path"].endswith("/index"))
    for collection_path, n in canned.items():                # F2: the gateway's index-answer GET is lab-only
        key = qc.request_key("", "GET", collection_path, "", "")
        counts["p1"][key] = max(0, counts["p1"][key] - n)
    paths = {o["key"]: "%s %s" % (o.get("method"), o.get("path")) for items in occ.values() for o in items}
    for key in sorted(set(counts["p1"]) | set(counts["p2"])):
        if counts["p1"][key] != counts["p2"][key]:
            flags.append({"flag": "count", "call": paths.get(key), "p1": counts["p1"][key], "p2": counts["p2"][key]})
    for side, items in occ.items():
        by_key = {}
        for o in items:
            if o.get("source") != "upstream":
                continue
            prior = by_key.get(o["key"])
            if prior is not None and (prior.get("failure") or int(prior.get("status") or 0) >= 500
                                      or int(prior.get("latency_ms") or 0) >= qc.MARGIN_MS):
                flags.append({"side": side, "flag": "retry_after_failure_or_margin", "call": paths.get(o["key"])})
            by_key[o["key"]] = o
    return flags


def stage_request_key(stage):
    """The key both proxies give a stage send: its untouched body, as the proxy keys every request."""
    return qc.request_key("", "POST", stage["path"], "", qc.canonical_body(json.dumps(stage["body"]).encode()))


def gate_bc(xl_entries, xp_entries, stages):
    """Per stage (in send order): the exact answers of both sides, paired by request key (the n-th send of a key with
    the n-th recorded entry of that key on each side), compared by ids and scores. A stage without a 2xx answer on a
    side is failed; an unparsable or result-less answer is failed; two empty answers are vacuous."""
    def by_key(entries):
        out = {}
        for e in entries:
            if e.get("method") == "POST":
                out.setdefault(e["key"], []).append(e)
        return out
    xl, xp = by_key(xl_entries), by_key(xp_entries)
    seen = {}
    out = []
    for stage in stages:
        row = {"stage": stage["stage"], "gate": stage["gate"], "collection": stage["collection"]}
        key = stage_request_key(stage)
        n = seen.get(key, 0)
        seen[key] = n + 1
        a = xl[key][n] if n < len(xl.get(key, [])) else None
        b = xp[key][n] if n < len(xp.get(key, [])) else None
        ok_a = a is not None and 200 <= int(a.get("status") or 0) < 300
        ok_b = b is not None and 200 <= int(b.get("status") or 0) < 300
        if not (ok_a and ok_b):
            row.update(outcome="failed", reason="no 2xx answer for the stage (lab %s, production %s)" % (
                "missing" if a is None else a.get("status"), "missing" if b is None else b.get("status")))
            out.append(row)
            continue
        pa, pb = points_of(a), points_of(b)
        if pa is None or pb is None:
            row.update(outcome="failed", reason="unparsable or result-less answer (lab %s, production %s)" % (
                pa is not None, pb is not None))
            out.append(row)
            continue
        ids_a, ids_b = [p[0] for p in pa], [p[0] for p in pb]
        score_a, score_b = dict(pa), dict(pb)
        overlap = sorted(set(ids_a) & set(ids_b))
        per_id = {i: abs((score_a[i] or 0) - (score_b[i] or 0)) for i in overlap}
        row.update(lab_points=len(pa), prod_points=len(pb), id_overlap=len(overlap),
                   ids=sorted(set(ids_a) | set(ids_b), key=str),
                   max_abs_score_diff=max_abs_diff(pa, pb) if ids_a == ids_b else None,
                   overlap_max_abs_score_diff=max(per_id.values()) if per_id else None,
                   overlap_ids_score_differs=sum(1 for v in per_id.values() if v),
                   overlap_score_diffs={i: v for i, v in per_id.items() if v}, only_lab=sorted(set(ids_a) - set(ids_b)),
                   only_prod=sorted(set(ids_b) - set(ids_a)))
        if not pa and not pb:
            row.update(outcome="vacuous", reason="both answers are empty")
        elif pa == pb:
            row["outcome"] = "passed"
        else:
            row.update(outcome="failed", reason="ids or scores differ")
        out.append(row)
    return out


def points_of(entry):
    """The (id, score) list of a Qdrant answer; None when the answer is unparsable or has no `result`."""
    try:
        doc = json.loads(entry.get("response") or "")
    except ValueError:
        return None
    result = doc.get("result") if isinstance(doc, dict) else None
    points = result.get("points") if isinstance(result, dict) else result
    if not isinstance(points, list):
        return None
    return [(str(p.get("id")), p.get("score")) for p in points if isinstance(p, dict)]


CHUNK_SCORES = ("similarity", "vector_similarity", "term_similarity")


def gate_d(lab_response, prod_response):
    """P4: the lab API answer and the harness answer on replayed inputs. Gated: http/code, total, doc_aggs, ranked
    chunk ids, the three chunk scores, highlight; every other chunk field difference is reported."""
    def data(r):
        body = (r or {}).get("body") if isinstance((r or {}).get("body"), dict) else {}
        return (r or {}).get("http"), body.get("code"), body.get("data") if isinstance(body.get("data"), dict) else {}
    lh, lc, ld = data(lab_response)
    ph, pc, pd = data(prod_response)
    diffs = []
    if (lh, lc) != (ph, pc):
        diffs.append({"field": "http/code", "lab": [lh, lc], "prod": [ph, pc]})
    for field in ("total", "doc_aggs"):
        if ld.get(field) != pd.get(field):
            diffs.append({"field": field, "lab": ld.get(field), "prod": pd.get(field)})
    lch, pch = ld.get("chunks") or [], pd.get("chunks") or []
    lid, pid = [c.get("id") for c in lch], [c.get("id") for c in pch]
    if lid != pid:
        diffs.append({"field": "chunk ids", "lab": lid, "prod": pid})
    other = {}
    for i, (a, b) in enumerate(zip(lch, pch)):
        for field in CHUNK_SCORES + ("highlight",):
            if a.get(field) != b.get(field):
                diffs.append({"field": "chunks[%d].%s" % (i, field), "lab": a.get(field), "prod": b.get(field)})
        for field in sorted(set(a) | set(b)):
            if field not in CHUNK_SCORES + ("highlight", "id") and a.get(field) != b.get(field):
                other[field] = other.get(field, 0) + 1
    return {"exercised": bool(lch or pch), "equal": not diffs and bool(lch), "diffs": diffs[:50],
            "other_chunk_field_diffs": other, "chunks": [len(lch), len(pch)]}


def rerank_transcript(lab_entries, prod_entries):
    lab = [e["key"] for e in lab_entries if e["class"] == "rerank"]
    prod = [e["key"] for e in prod_entries if e["class"] == "rerank"]
    return {"lab": len(lab), "prod": len(prod), "equal": lab == prod}


def text_drift(lab_entries, prod_entries, ks=(10, 100)):
    """Live text fused ranks: the text points/query answers of P1 (lab) and P2 (production), in order."""
    def text(entries):
        return [e for e in entries if e["method"] == "POST" and e["path"].endswith("/points/query")
                and not e["path"].split("/")[2].endswith("_vision")]
    rows = []
    for a, b in zip(text(lab_entries), text(prod_entries)):
        pa, pb = points_of(a) or [], points_of(b) or []
        row = {"same_body": a["key"] == b["key"], "lab": len(pa), "prod": len(pb)}
        for k in ks:
            row["overlap@%d" % k] = len({p[0] for p in pa[:k]} & {p[0] for p in pb[:k]})
        row["top1_equal"] = bool(pa and pb and pa[0][0] == pb[0][0])
        rows.append(row)
    return rows


def recall_live_vs_exact(live_entries, exact_entries, stages):
    """Approximate-vs-exact recall@limit for stages whose promoted body is the full live body (one prefetch)."""
    rows = []
    exact_by_key = {}
    for e in exact_entries:
        if e["method"] == "POST":
            exact_by_key.setdefault(e["key"], e)
    live_by_body = {}
    for e in live_entries:
        if e["method"] == "POST" and e["path"].endswith("/points/query"):
            live_by_body.setdefault(json.dumps(top_with(json.loads(e["request"]),
                                                        json.loads(e["request"]).get("prefetch")),
                                               sort_keys=True), e)
    for stage in stages:
        live = live_by_body.get(json.dumps(stage["body"], sort_keys=True))
        exact = exact_by_key.get(stage_request_key(stage))
        if live is None or exact is None:
            continue
        a, b = [p[0] for p in points_of(live) or []], [p[0] for p in points_of(exact) or []]
        if b:
            rows.append({"stage": stage["stage"], "k": len(b), "recall": round(len(set(a) & set(b)) / len(b), 4)})
    return rows


EXERCISED_OUTCOMES = ("passed", "failed", "vacuous", "downstream", "recorded_drift")


def gate_counts(rows):
    """Outcome counts; `exercised` covers every answered outcome (passed, failed, vacuous, downstream, recorded_drift),
    never unexercised."""
    out = {"exercised": 0, "passed": 0, "failed": 0, "vacuous": 0, "downstream": 0, "recorded_drift": 0,
           "unexercised": 0}
    for r in rows:
        outcome = r["outcome"]
        out[outcome] = out.get(outcome, 0) + 1
        if outcome in EXERCISED_OUTCOMES:
            out["exercised"] += 1
    return out


def vector_evidence(doc, run):
    """{(case, stage, collection): {id: status}} from a gate-c-vectors document of this run (None when there is none
    or it is of another run)."""
    if not doc or doc.get("run") != run:
        return None
    out = {}
    for r in doc.get("rows") or []:
        out.setdefault((r["case"], r["stage"], r["collection"]), {}).update(r.get("per_id") or {})
    return out


def gate_c_ruling(row, vectors):
    """Operator ruling 2026-10-12: a gate (c) stage (the exact vision SPLADE leg) whose ids or scores differ is
    `recorded_drift` when the stored sparse vectors of every id of both answers were read and are equal (the scores
    differ in Qdrant's scoring/IDF statistics, not in the data); otherwise it stays failed. The per-id score
    differences stay in the row."""
    if row.get("outcome") != "failed" or row.get("reason") != "ids or scores differ":
        return row
    ids = {str(i) for i in row.get("ids") or []}
    per_id = (vectors or {}).get((row["case"], row["stage"], row["collection"]))
    if per_id is None:
        return dict(row, vector_check="not run for this stage")
    statuses = {i: per_id.get(i, "not checked") for i in sorted(ids)}
    unequal = {i: v for i, v in statuses.items() if v != "equal"}
    if not ids or unequal:
        return dict(row, vector_check={"ids": len(ids), "not_equal": unequal})
    return dict(row, outcome="recorded_drift", vector_check={"ids": len(ids), "equal": len(ids)},
                reason="ids or scores differ with equal stored sparse vectors (Qdrant scoring/IDF statistics): "
                       "recorded drift, operator ruling 2026-10-12")


def compare(rundir, cases, run, root=STORE_ROOT, vectors_doc=None):
    p1, p2, p3, p4 = (os.path.join(rundir, p) for p in ("p1", "p2", "p3", "p4"))
    stages_by_case = {}
    for c in cases:
        lab = store_entries(root, "L." + run, c["id"])
        stages_by_case[c["id"]] = extract_stages(lab)
    gates = {"a_qdrant": [], "a_qdrant_p4": [], "a_encode": [], "b": [], "c": [], "d": [], "rerank_transcript_d": []}
    vectors = vector_evidence(vectors_doc, run)
    v3, drift_text, drift_recall, deviations_index, exact_drift = {}, {}, {}, [], []
    for c in cases:
        k = c["id"]
        lab_l, prod_p = store_entries(root, "L." + run, k), store_entries(root, "P." + run, k)
        if lab_l and prod_p:
            gates["a_qdrant"].append(dict(gate_a_qdrant(lab_l, prod_p), case=k))
        else:
            gates["a_qdrant"].append({"case": k, "outcome": "unexercised", "reason": "L or P store missing"})
        t4l, t4p = store_entries(root, "T4L." + run, k), store_entries(root, "T4P." + run, k)
        if t4l and t4p:                             # P4: both sides fed L's answers, so the inputs are equal
            gates["a_qdrant_p4"].append(dict(gate_a_qdrant(t4l, t4p), case=k))
        else:
            gates["a_qdrant_p4"].append({"case": k, "outcome": "unexercised", "reason": "T4L or T4P store missing"})
        host_end = read_json(os.path.join(p2, k, "end.host.json"), {})
        if host_end:
            row = gate_a_encode(store_entries(root, "M." + run, k), host_end)
            gates["a_encode"].append(dict(row, case=k, outcome="passed" if row["equal"] else "failed"))
        else:
            gates["a_encode"].append({"case": k, "outcome": "unexercised", "reason": "P2 host end(k) missing"})
        p1_end, p2_end = read_json(os.path.join(p1, k, "end.proxy.json")), read_json(os.path.join(p2, k, "end.ro.json"))
        v3[k] = v3_flags(p1_end, p2_end) if p1_end and p2_end else [{"flag": "unavailable"}]
        xl, xp = store_entries(root, "XL." + run, k), store_entries(root, "XP." + run, k)
        p3_ran = load_store(root, "XL." + run, k) is not None or load_store(root, "XP." + run, k) is not None
        rows = gate_bc(xl, xp, stages_by_case[k]) if p3_ran else \
            [{"stage": s["stage"], "gate": s["gate"], "collection": s["collection"], "outcome": "unexercised",
              "reason": "P3 stores missing"} for s in stages_by_case[k]]
        for i, row in enumerate(rows):
            row["case"] = k
            if row["gate"] == "c":
                row = rows[i] = gate_c_ruling(row, vectors)
            if row["gate"] in ("b", "c"):
                gates[row["gate"]].append(row)
            else:                                   # text sparse alone (R4 drift) and unclassified structures
                exact_drift.append(row)
        drift_text[k] = text_drift(lab_l, prod_p)
        drift_recall[k] = {"lab": recall_live_vs_exact(lab_l, xl, stages_by_case[k]),
                           "prod": recall_live_vs_exact(prod_p, xp, stages_by_case[k])}
        lab_resp = read_json(os.path.join(p4, "lab", k, "response.json"))
        prod_resp = read_json(os.path.join(p4, "prod", k, "response.json"))
        replay = p4_replay_failures(p4, k)
        if lab_resp and prod_resp:
            row = gate_d(lab_resp, prod_resp)
            if replay:
                row["equal"] = False
                row["diffs"].insert(0, {"field": "replay", "failures": replay})
            gates["d"].append(dict(row, case=k, outcome="passed" if row["equal"] else "failed"))
        else:
            gates["d"].append({"case": k, "outcome": "unexercised", "reason": "P4 responses missing"})
        t4m, t4h = store_entries(root, "T4M." + run, k), store_entries(root, "T4H." + run, k)
        if c["rerank"]:
            row = rerank_transcript(t4m, t4h) if (t4m or t4h) else None
            gates["rerank_transcript_d"].append(dict(row, case=k, outcome="passed" if row["equal"] and row["lab"]
                                                     else "failed") if row else
                                                {"case": k, "outcome": "unexercised", "reason": "T4 stores missing"})
        canned = [e["path"] for e in prod_p if e.get("source") == "canned" and e["path"].endswith("/index")]
        lab_info = {}
        for e in lab_l:
            if e["method"] == "GET" and re.match(r"^/collections/[A-Za-z0-9_-]+$", e["path"]):
                lab_info[e["path"]] = lab_info.get(e["path"], 0) + 1
        prod_info = {}
        for e in prod_p:
            if e["method"] == "GET" and re.match(r"^/collections/[A-Za-z0-9_-]+$", e["path"]):
                prod_info[e["path"]] = prod_info.get(e["path"], 0) + 1
        deviations_index.append({"case": k, "prod_canned_index_puts": canned,
                                 "lab_collection_info_gets": lab_info, "prod_collection_info_gets": prod_info,
                                 "holds": all(lab_info.get(p[:-len("/index")], 0) >= prod_info.get(
                                     p[:-len("/index")], 0) + 1 for p in canned)})
    present = {s["stage"] for st in stages_by_case.values() for s in st}
    unexercised_kinds = sorted(k for k, g in STAGE_GATES.items() if k not in present and g in ("b", "c"))
    probe = read_json(os.path.join(rundir, "probe_rerank", "result.probe_rerank.json"), {})
    det = probe.get("determinism") or {}
    p2_result = read_json(os.path.join(p2, "result.p2.json"), {})
    usage = ((p2_result.get("harness_stats") or {}).get("logs") or {}).get("usage") or []
    p4_result = read_json(os.path.join(p4, "result.p4.json"), {})
    p3_result = read_json(os.path.join(p3, "result.p3.json"), {})
    summary = {name: gate_counts(rows) for name, rows in gates.items()}
    summary["b"]["unexercised_structures"] = [k for k in unexercised_kinds if STAGE_GATES[k] == "b"]
    summary["c"]["unexercised_structures"] = [k for k in unexercised_kinds if STAGE_GATES[k] == "c"]
    rerank_clean = bool(det) and all(v.get("scores_equal") for v in det.values())
    deviation = [
        {"row": "index exchange (production PUT .../index canned by ro; the lab gateway sends a collection-info GET)",
         "status": "asserted" if all(d["holds"] for d in deviations_index) else "violated",
         "evidence": deviations_index},
        {"row": "no query-body rewrite by the gateway",
         "status": "asserted" if gates["a_qdrant"] and all((r.get("per_route") or {}).get("query") is True
                                                         for r in gates["a_qdrant"]) else "violated or unexercised",
         "evidence": "gate (a) per route `query`: every points/query body equal (scroll bodies are built from the "
                     "preceding live answers and are reported under gate (a))"},
        {"row": "usage writes (production would write; the harness records; the lab writes none)",
         "status": "recorded", "harness_usage_sites": sorted({u.get("site") for u in usage}),
         "harness_usage_calls": len(usage), "lab": "window D_after == D_before (leave L6)"},
        {"row": "F-Q-16 (S25 answers under document_ids)", "status": "unexercised",
         "reason": "no document_ids case in the dry run (TCM document_ids block deferred to Q1-e3)"},
        {"row": "legacy rerank_id refusal row", "status": "unexercised", "reason": "not among the 4 dry-run cases"},
        {"row": "by-name refusals (Q1-d goldens)", "status": "unexercised", "reason": "not among the 4 dry-run cases"},
        {"row": "F-Q-4 (mirrored)", "status": "unexercised", "reason": "one vision model on Psychology"},
        {"row": "reranker needs_key (operator ruling 2026-10-12)", "status": "recorded",
         "reason": "row 98 placeholder key: production needs_key true, lab false; dropped from the pre-P1 check"},
        {"row": "Qdrant client timeout 10 s (production) vs 60 s (lab worker), V3",
         "status": "flagged" if any(f for f in v3.values() if f) else "no case flagged", "flags": v3},
    ]
    rulings = {"c": "operator 2026-10-12: the exact vision SPLADE leg with equal stored vectors is recorded drift "
                    "(vectors: %s)" % ("run %s, %d stage rows" % (run, len(vectors)) if vectors is not None
                                       else "no gate-c-vectors evidence for this run: (c) differences fail"),
               "a": "operator 2026-10-12 (tightened in fix round 3): a differing body is downstream only when every "
                    "value present on one side only comes from preceding answers that this side has and the other "
                    "does not, and never occurs in the other side's preceding answers (string lists: the differing "
                    "members only; a pure reordering needs unique preceding answers on both sides); otherwise it "
                    "fails. Trade-off: a shared id dropped because of a score difference fails. With equal inputs "
                    "(P4, a_qdrant_p4) bodies are gated fully"}
    return {"run": run, "summary": summary, "rulings": rulings, "gates": gates, "v3_flags": v3,
            "rerank_determinism": {"probe": det, "clean": rerank_clean,
                                   "note": "live rerank scores are drift unless the probe is clean"},
            "drift": {"text_live": drift_text, "recall_live_vs_exact": drift_recall, "exact_not_gated": exact_drift,
                      "rerank_live_R_vs_M": rerank_live(root, run, cases)},
            "deviations": deviation, "p2_ok": p2_result.get("ok"), "p3_ok": p3_result.get("ok"),
            "p4_ok": p4_result.get("ok")}


# P4's replaying servers per side (the end(k) files gate (d) reads): T4L (lab proxy), T4M (lab model), T4P (ro),
# T4H (q1e-model-host).
P4_REPLAY_ENDS = (("lab", "proxy"), ("lab", "model"), ("prod", "ro"), ("prod", "host"))


def p4_replay_failures(p4, case_id):
    """Replay misses (`unknown`, `past_count`) of every P4 server for one case; a missing end(k) file is a failure."""
    out = []
    for side, server in P4_REPLAY_ENDS:
        end = read_json(os.path.join(p4, side, case_id, "end.%s.json" % server))
        if end is None:
            out.append({"server": "%s/%s" % (side, server), "failure": "end(k) file missing"})
            continue
        out.extend(dict(f, server="%s/%s" % (side, server)) for f in ((end.get("summary") or {}).get("failures") or [])
                   if f.get("failure") in ("unknown", "past_count"))
    return out


# ------------------------------------------------------------------------------------------------ gate (c) vectors
LAB_POST_CLIENT = r'''
import json, sys, urllib.error, urllib.request
base = sys.argv[1]
for line in sys.stdin:
    d = json.loads(line)
    req = urllib.request.Request(base + d["path"], data=json.dumps(d["body"]).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            print(json.dumps({"status": r.status, "body": json.loads(r.read())}), flush=True)
    except urllib.error.HTTPError as e:
        print(json.dumps({"status": e.code, "body": None}), flush=True)
    except Exception as e:
        print(json.dumps({"status": None, "body": None, "error": type(e).__name__}), flush=True)
'''


def retrieve_body(ids, using):
    return {"ids": [int(i) if i.isdigit() else i for i in ids], "with_vector": [using], "with_payload": False}


def prod_retrieve(collection, body, base=PROD_QDRANT):
    """Production Qdrant: one read-only retrieve-by-id (POST .../points), under `timeout`."""
    r = subprocess.run(["timeout", "60", "curl", "-sS", "--max-time", "50", "-X", "POST", "-H",
                        "Content-Type: application/json", "--data-binary", "@-",
                        "%s/collections/%s/points" % (base, collection)],
                       input=json.dumps(body).encode(), capture_output=True, timeout=70)
    if r.returncode != 0:
        raise DriverAbort("production retrieve failed (%s): %s" % (r.returncode, r.stderr[-200:]))
    return json.loads(r.stdout)


def lab_retrieve(requests_, container=API_CONTAINER, image=APP_IMAGE):
    """Lab qdrant-go: read-only retrieves-by-id from a helper in the api's network namespace (no window needed)."""
    cmd = ["timeout", "300", "docker", "run", "--rm", "-i", "--pull", "never", "--network", "container:" + container,
           "--user", "1000:1000", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "--entrypoint", "/usr/bin/python3", image, "-B", "-I", "-c", LAB_POST_CLIENT, "http://qdrant-go:6333"]
    stdin = "".join(json.dumps(r) + "\n" for r in requests_)
    r = subprocess.run(cmd, input=stdin.encode(), capture_output=True, timeout=360)
    if r.returncode != 0:
        raise DriverAbort("lab retrieve helper failed (%s): %s" % (r.returncode, r.stderr[-300:]))
    return [json.loads(l) for l in r.stdout.decode("utf-8", "replace").splitlines() if l.strip()]


def sparse_vectors(answer, using):
    """{id: sorted (index, value) pairs} of a retrieve answer's named sparse vector."""
    out = {}
    for p in ((answer or {}).get("result") or []):
        vec = (p.get("vector") or {}).get(using) if isinstance(p.get("vector"), dict) else None
        out[str(p.get("id"))] = sorted(zip(vec.get("indices") or [], vec.get("values") or [])) if vec else None
    return out


def gate_c_vector_rows(run, cases, root=STORE_ROOT, prod=prod_retrieve, lab=lab_retrieve):
    """For each gate (c) stage: the ids of both exact answers (top-k), their stored sparse vectors read from production
    and from the lab collection, compared per id. Returns (rows, totals); no vector or payload is kept."""
    plan = []
    for c in cases:
        stages = [s for s in extract_stages(store_entries(root, "L." + run, c["id"])) if s["gate"] == "c"]
        xl, xp = store_entries(root, "XL." + run, c["id"]), store_entries(root, "XP." + run, c["id"])
        for s in stages:
            key = stage_request_key(s)
            a = next((e for e in xl if e.get("key") == key), None)
            b = next((e for e in xp if e.get("key") == key), None)
            ids_l = [p[0] for p in (points_of(a) or [])] if a else []
            ids_p = [p[0] for p in (points_of(b) or [])] if b else []
            ids = sorted(set(ids_l) | set(ids_p))
            plan.append({"case": c["id"], "stage": s["stage"], "collection": s["collection"],
                         "using": s["body"].get("using"), "ids": ids, "lab_top": len(ids_l), "prod_top": len(ids_p),
                         "only_lab": sorted(set(ids_l) - set(ids_p)), "only_prod": sorted(set(ids_p) - set(ids_l))})
    lab_answers = lab([{"path": "/collections/%s/points" % r["collection"], "body": retrieve_body(r["ids"], r["using"])}
                       for r in plan])
    if len(lab_answers) != len(plan):
        raise DriverAbort("lab retrieve answered %d of %d requests" % (len(lab_answers), len(plan)))
    rows, totals = [], {"ids": 0, "equal": 0, "differ": 0, "missing": 0, "empty": 0}
    for r, lab_answer in zip(plan, lab_answers):
        if lab_answer.get("status") != 200:
            raise DriverAbort("lab retrieve %s/%s answered %s" % (r["case"], r["stage"], lab_answer.get("status")))
        pv = sparse_vectors(prod(r["collection"], retrieve_body(r["ids"], r["using"])), r["using"])
        lv = sparse_vectors(lab_answer["body"], r["using"])
        per_id = {}
        for i in r["ids"]:
            if pv.get(i) is None or lv.get(i) is None:
                per_id[i] = "missing (production %s, lab %s)" % (pv.get(i) is not None, lv.get(i) is not None)
            else:
                per_id[i] = "equal" if pv[i] == lv[i] else "differ"
        counts = {"ids": len(r["ids"]), "equal": sum(v == "equal" for v in per_id.values()),
                  "differ": sum(v == "differ" for v in per_id.values()),
                  "missing": sum(v.startswith("missing") for v in per_id.values()),
                  "empty": sum(1 for i in r["ids"] if pv.get(i) == [] or lv.get(i) == [])}
        nnz = [len(pv[i]) for i in r["ids"] if pv.get(i)]
        for k in totals:
            totals[k] += counts[k]
        rows.append(dict({k: v for k, v in r.items() if k != "ids"}, **counts, per_id=per_id,
                         production_nnz_min_max=[min(nnz), max(nnz)] if nnz else None))
    return rows, totals


def cmd_gate_c_vectors(args):
    if os.path.exists(args.out):
        sys.exit("%s exists (never overwritten)" % args.out)
    idle, record = prod_idle(os.path.dirname(os.path.abspath(args.out)), "gate-c-vectors")
    if not idle:
        sys.exit("production is not idle: %s" % record["out"])
    rows, totals = gate_c_vector_rows(args.run, load_cases(args.cases))
    doc = {"run": args.run, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "idle": record,
           "method": "POST /collections/<vision collection>/points {ids, with_vector: [<sparse name>]} on production "
                     "127.0.0.1:6333 and on lab qdrant-go:6333 (helper in the api network namespace); per id the "
                     "sorted (index, value) pairs compared exactly; ids = union of both exact top-k answers (XL, XP)",
           "rows": rows, "totals": totals,
           "all_equal": totals["ids"] > 0 and totals["equal"] == totals["ids"] and not totals["empty"]}
    write_json(args.out, doc)
    print(json.dumps({"totals": totals, "all_equal": doc["all_equal"],
                      "rows": [{k: r[k] for k in ("case", "stage", "ids", "equal", "differ", "missing", "empty",
                                                  "production_nnz_min_max")} for r in rows]}))
    return 0


def rerank_live(root, run, cases):
    out = {}
    for c in cases:
        if not c["rerank"]:
            continue
        r = [e for e in store_entries(root, "R." + run, c["id"]) if e["class"] == "rerank"]
        out[c["id"]] = {"exchanges": len(r), "replayed_from_M": sum(1 for e in r if str(e.get("source")).startswith(
            "replay:")), "forwarded": sum(1 for e in r if e.get("source") == "upstream")}
    return out


USAGE_SITES = ("llm_service.py:313", "llm_service.py:332")      # the usage sites the retrieval route reaches
STORAGE_READ_OPS = ("storage.get", "storage.obj_exist", "storage.http.GET", "storage.http.HEAD")


def forwarded_writes(entries):
    """Recorded entries forwarded upstream (source `upstream`) whose method/path is not an admitted `ro` read."""
    import q1e_qdrant_proxy as qp
    return ["%s %s" % (e.get("method"), e.get("path")) for e in entries
            if e.get("source") == "upstream" and qp.classify("", e.get("method"), e.get("path"), "")[0] != "forward"]


def dry_run_layout(rundir, run=None):
    """Where a windowed run (p2, p3, p4 and the probes under one rundir) keeps the acceptance inputs."""
    j = lambda *p: os.path.join(rundir, *p)
    return {"phases": {"p2": {"result": j("p2", "result.p2.json"), "wrap": None,
                              "startup": j("p2", STARTUP_CASE, "ready.json")},
                       "p4": {"result": j("p4", "result.p4.json"), "wrap": "prod",
                              "startup": j("p4", "prod", STARTUP_CASE, "ready.json")}},
            "ro_only": {"p3": {"result": j("p3", "result.p3.json"), "wrap": "prod"}},
            "probes": j("probes", "sockets.json"),
            "stores": [("P." + run, True), ("XP." + run, False), ("T4P." + run, True)] if run else []}


def rerun_layout(rundir, run, label, phases=("p2", "p4")):
    """Where `prod-rerun <phase> --label X` (rundir/<phase>_<x>/) and `probe-sockets` (rundir/probes/) keep them."""
    out = {"phases": {}, "ro_only": {}, "probes": os.path.join(rundir, "probes", "sockets.json"), "stores": []}
    for phase in phases:
        name = "%s_%s" % (phase, label.lower())
        out["phases"][name] = {"result": os.path.join(rundir, name, "result.%s.json" % name), "wrap": None,
                               "startup": os.path.join(rundir, name, STARTUP_CASE, "ready.json")}
        out["stores"].append(("%s%s.%s" % ("P" if phase == "p2" else "T4P", label, run), True))
    return out


def ro_counts(doc):
    return (((doc.get("settle") or {}).get("ro") or {}).get("counts") or {}).get("counts")


def phase_evidence(spec):
    """One harness phase's acceptance inputs and its problems (missing, aborted, no stats, no start-up counters).
    `guard` is whether the start-up ran under the process guard (its ready frame carries `process_guard`, the admitted
    programs: fix round 2 on; the fix-1 guard wrote only the `processes` inventory)."""
    doc = read_json(spec["result"]) or {}
    body = (doc.get(spec["wrap"]) or {}) if spec.get("wrap") else doc
    ready = read_json(spec["startup"]) if spec.get("startup") else None
    stats_doc = body.get("harness_stats")
    problems = []
    if not doc:
        problems.append("result missing")
    elif doc.get("aborted") or body.get("aborted"):
        problems.append("aborted: %s" % str(doc.get("aborted") or body.get("aborted"))[:200])
    if not isinstance(stats_doc, dict) or not isinstance(stats_doc.get("stats"), dict):
        problems.append("harness stats missing")
    if not isinstance(ready, dict) or not isinstance(ready.get("counters"), dict):
        problems.append("start-up counters missing")
    stats = (stats_doc or {}).get("stats") or {} if isinstance(stats_doc, dict) else {}
    return {"problems": problems, "stats": stats,
            "usage": (((stats_doc or {}).get("logs") or {}).get("usage") or []) if isinstance(stats_doc, dict) else [],
            "startup": (ready or {}).get("counters") or {} if isinstance(ready, dict) else {},
            "guard": isinstance(ready, dict) and "process_guard" in ready, "ro": ro_counts(body) if body else None}


def field(status, **detail):
    return dict(detail, status=status, **{"pass": status == "pass"})


def acceptance_conditions(layout, root=STORE_ROOT, cases=()):
    """The plan's production acceptance conditions as explicit fields ({"pass", "status", ...}) over the phases named
    by `layout` (dry_run_layout, rerun_layout). A field whose evidence is missing, aborted or predates the guard it
    checks is `vacuous` (pass false), never pass; all_pass only when every field passed."""
    phases = {name: phase_evidence(spec) for name, spec in layout["phases"].items()}
    ro_only = {}
    for name, spec in layout.get("ro_only", {}).items():
        doc = read_json(spec["result"]) or {}
        ro_only[name] = ro_counts((doc.get(spec["wrap"]) or {}) if spec.get("wrap") else doc) if doc else None
    broken = {name: ph["problems"] for name, ph in phases.items() if ph["problems"]}
    if not phases:
        broken = {"(none)": ["no harness phase in the layout"]}
    out = {}

    def harness_field(name, evaluate):
        out[name] = field("vacuous", reason="phase evidence incomplete", phases=broken) if broken else evaluate()

    def usage():
        sites = sorted({u.get("site") for ph in phases.values() for u in ph["usage"]}, key=str)
        calls = sum(len(ph["usage"]) for ph in phases.values())
        return field("vacuous" if not calls else ("pass" if set(sites) <= set(USAGE_SITES) else "fail"),
                     sites=sites, calls=calls)
    harness_field("usage_sites_only_313_332", usage)

    writes, checked, missing = [], 0, []
    for store, with_startup in layout.get("stores", []):
        for case in [c["id"] for c in cases] + ([STARTUP_CASE] if with_startup else []):
            doc = load_store(root, store, case)
            if doc is None:
                missing.append("%s/%s" % (store, case))
                continue
            entries = doc.get("entries", [])
            checked += len(entries)
            writes += ["%s/%s: %s" % (store, case, w) for w in forwarded_writes(entries)]
    status = "vacuous" if missing or not layout.get("stores") or not cases else ("fail" if writes else "pass")
    out["zero_forwarded_writes"] = field(status, entries_checked=checked, writes=writes[:50], missing=missing,
                                         stores=[s for s, _ in layout.get("stores", [])])

    refused = {name: (c or {}).get("refused") if c is not None else None for name, c in
               list((n, ph["ro"]) for n, ph in phases.items()) + list(ro_only.items())}
    status = "vacuous" if not refused or any(v is None for v in refused.values()) else \
        ("pass" if all(v == 0 for v in refused.values()) else "fail")
    out["ro_refused_zero"] = field(status, refused=refused)

    def storage():
        ops = {n: {k: v for k, v in ph["stats"].items() if k.startswith("storage.")} for n, ph in phases.items()}
        bad = {n: sorted(k for k in o if k not in STORAGE_READ_OPS) for n, o in ops.items()}
        return field("vacuous" if not any(ops.values()) else ("pass" if not any(bad.values()) else "fail"),
                     ops=ops, other=bad)
    harness_field("storage_get_head_only", storage)

    def sql():
        counts = {n: {k: v for src in (ph["stats"], ph["startup"]) for k, v in src.items()
                      if k in ("sql.refused", "sql.read_only_check_failed") and v} for n, ph in phases.items()}
        admitted = {n: ph["stats"].get("sql.admitted", 0) for n, ph in phases.items()}
        checked_ro = {n: ph["stats"].get("sql.read_only_checked", 0) for n, ph in phases.items()}
        status = "vacuous" if not all(admitted.values()) else ("fail" if any(counts.values()) else "pass")
        return field(status, refused=counts, admitted=admitted, read_only_checked=checked_ro)
    harness_field("sql_refused_zero", sql)

    def sockets():
        harness = {n: {k: v for src in (ph["stats"], ph["startup"]) for k, v in src.items()
                       if k.startswith("socket.denied") and v} for n, ph in phases.items()}
        record = read_json(layout["probes"]) or {}
        doc = record.get("doc")
        expected = {"%d/%s" % (p, via) for p in PROBE_PORTS for via in ("resolve", "connect")} | \
            {"process/%s" % name for name in PROBE_PROCESSES}
        absent = sorted(expected - set(((doc or {}).get("probe_sockets") or {})))
        if not doc:
            return field("vacuous", reason="probe record missing", harness=harness)
        if absent:
            return field("vacuous", reason="the probe set predates the current guard", probes_missing=absent,
                         harness=harness)
        probes = probe_ok(record.get("rc"), doc)
        return field("pass" if probes and not any(harness.values()) else "fail", probes_ok=probes, harness=harness)
    harness_field("socket_refusals_only_from_probes", sockets)

    def processes():
        unguarded = sorted(n for n, ph in phases.items() if not ph["guard"])
        harness = {n: {k: v for src in (ph["stats"], ph["startup"]) for k, v in src.items()
                       if k == "process.refused" and v} for n, ph in phases.items()}
        if unguarded:
            return field("vacuous", reason="the phase predates the process guard", phases=unguarded)
        return field("fail" if any(harness.values()) else "pass", harness=harness)
    harness_field("process_refusals_zero", processes)
    out["all_pass"] = all(v["pass"] for v in out.values())
    return out


def proof_set(rundir, root=STORE_ROOT, run=None, cases=()):
    before = read_json(os.path.join(rundir, "proof_before.json"), {})
    after = read_json(os.path.join(rundir, "proof_after.json"), {})
    out = {"before_equals_after": bool(before) and bool(after) and before.get("proof") == after.get("proof"),
           "probes": (read_json(os.path.join(rundir, "probes", "sockets.json"), {}) or {}).get("ok")}
    refusals, storage, ro = {}, {}, {}
    for phase, path in (("p2", ("p2", "result.p2.json")), ("p4", ("p4", "result.p4.json"))):
        doc = read_json(os.path.join(rundir, *path), {}) or {}
        prod = doc if phase == "p2" else (doc.get("prod") or {})
        stats = ((prod.get("harness_stats") or {}).get("stats")) or {}
        refusals[phase] = {k: v for k, v in stats.items() if k in REFUSALS}
        storage[phase] = {k: v for k, v in stats.items() if k.startswith("storage.")}
        ro[phase] = ((prod.get("settle") or {}).get("ro") or {}).get("counts", {}).get("counts")
    p3 = read_json(os.path.join(rundir, "p3", "result.p3.json"), {}) or {}
    ro["p3"] = (((p3.get("prod") or {}).get("settle") or {}).get("ro") or {}).get("counts", {}).get("counts")
    out.update({"harness_refusals": refusals, "storage_ops": storage, "ro_counters": ro,
                "acceptance": acceptance_conditions(dry_run_layout(rundir, run), root, cases)})
    return out


def cmd_compare(args):
    cases = load_cases(args.cases)
    vectors = None
    if args.gate_c_vectors:
        vectors = read_json(args.gate_c_vectors)
        if vectors is None:
            sys.exit("%s is unreadable" % args.gate_c_vectors)
    doc = compare(args.rundir, cases, args.run, vectors_doc=vectors)
    doc["gate_c_vectors"] = args.gate_c_vectors
    doc["proof_set"] = proof_set(args.rundir, STORE_ROOT, args.run, cases)
    out = args.out or run_dir_part(args.rundir, "compare")
    if os.path.exists(os.path.join(out, "compare.json")):
        sys.exit("%s/compare.json exists (never overwritten)" % out)
    os.makedirs(out, exist_ok=True)
    write_json(os.path.join(out, "compare.json"), doc)
    print(json.dumps({"summary": doc["summary"], "rerank_clean": doc["rerank_determinism"]["clean"],
                      "proof_set": doc["proof_set"]}, default=str)[:6000])
    return 0


def cmd_acceptance(args):
    """The acceptance conditions over a windowed run (no --label) or a prod-rerun directory (--label, --phases)."""
    if os.path.exists(args.out):
        sys.exit("%s exists (never overwritten)" % args.out)
    layout = rerun_layout(args.rundir, args.run, args.label, args.phases.split(",")) if args.label else \
        dry_run_layout(args.rundir, args.run)
    doc = {"run": args.run, "label": args.label, "layout": layout,
           "acceptance": acceptance_conditions(layout, STORE_ROOT, load_cases(args.cases))}
    write_json(args.out, doc)
    print(json.dumps({k: v["status"] for k, v in doc["acceptance"].items() if isinstance(v, dict)}))
    return 0 if doc["acceptance"]["all_pass"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cases")
    c.add_argument("--out", required=True)
    p = sub.add_parser("p1")
    p.add_argument("--cases", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--state", default=STATE_FILE)
    s = sub.add_parser("smoke")
    s.add_argument("--run", required=True)
    s.add_argument("--out", required=True)
    ls = sub.add_parser("lab-smoke")
    ls.add_argument("--out", required=True)
    for name in ("p2", "p3", "p4", "probe-rerank"):
        q = sub.add_parser(name)
        q.add_argument("--cases", required=True)
        q.add_argument("--rundir", required=True)
        q.add_argument("--state", default=STATE_FILE)
    gv = sub.add_parser("gate-c-vectors")
    gv.add_argument("--cases", required=True)
    gv.add_argument("--run", required=True)
    gv.add_argument("--out", required=True)
    rr = sub.add_parser("prod-rerun")
    rr.add_argument("phase", choices=("p2", "p4"))
    rr.add_argument("--cases", required=True)
    rr.add_argument("--rundir", required=True)
    rr.add_argument("--run", required=True, help="the run whose stores are read")
    rr.add_argument("--label", required=True, help="store-name label of the writes, e.g. FX1")
    pr = sub.add_parser("proof")
    pr.add_argument("which", choices=("before", "after"))
    pr.add_argument("--rundir", required=True)
    ps = sub.add_parser("probe-sockets")
    ps.add_argument("--rundir", required=True)
    cp = sub.add_parser("compare")
    cp.add_argument("--cases", required=True)
    cp.add_argument("--rundir", required=True)
    cp.add_argument("--run", required=True)
    cp.add_argument("--out", help="output directory (default <rundir>/compare)")
    cp.add_argument("--gate-c-vectors", help="gate-c-vectors evidence of this run (operator ruling (c))")
    ac = sub.add_parser("acceptance")
    ac.add_argument("--cases", required=True)
    ac.add_argument("--rundir", required=True)
    ac.add_argument("--run", required=True, help="the run whose stores are read")
    ac.add_argument("--label", help="a prod-rerun label: the rundir holds <phase>_<label>/ and probes/")
    ac.add_argument("--phases", default="p2,p4", help="with --label: the rerun phases")
    ac.add_argument("--out", required=True, help="output JSON file (never overwritten)")
    args = parser.parse_args(argv)
    if args.cmd in ("smoke",) and not qc.STORE_ID.match("SMOKEL." + args.run):
        sys.exit("bad run id")
    if args.cmd in ("compare", "acceptance") and not qc.STORE_ID.match("XL." + args.run):
        sys.exit("bad run id")
    commands = {"cases": cmd_cases, "p1": cmd_p1, "smoke": cmd_smoke, "lab-smoke": cmd_lab_smoke, "p2": cmd_p2,
                "p3": cmd_p3, "p4": cmd_p4, "probe-rerank": cmd_probe_rerank, "proof": cmd_proof,
                "probe-sockets": cmd_probe_sockets, "compare": cmd_compare, "prod-rerun": cmd_prod_rerun,
                "gate-c-vectors": cmd_gate_c_vectors, "acceptance": cmd_acceptance}
    return commands[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())
