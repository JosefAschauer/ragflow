"""Gate Q1 driver (slices Q1-e2a, Q1-e2b, Q1-e3): the lab oracle window's phases, the production harness side, the
gates and the Q1-e3 matrix.

Plans: docs/develop/audits/go_query_seam_20261008/q1e2_plan_v2.md (+ _v2_1, _v2_2) for the phases and the harness;
q1e3_plan.md (+ _v2, _v2_1, _v2_2) for the matrix, labelled stores, F-Q-16, the data gates and the report inputs. The
driver contract is "Q1-e2 driver contract (revised in fix round 3, amended in fix round 4)" in
q1e1_implementation_report.md. A host process, standard library only, Python 3.10 compatible.

Contract rules as applied to every server of a phase and every case k (server = q1e-lab-proxy, q1e-model, ro, host):
  1 clean summary   end(k) answers 200 with summary.failures == [], late_failures == [] and
                    summary.inflight_at_close == 0, else case k fails
  2 counter boundary the `process` snapshot in end(k)'s answer (E_k) equals the one in begin(k+1)'s answer (B_k+1),
                    counts and late, else the run fails; after the last case the driver waits SETTLE_S
                    (>= DRAIN_S + production's 10 s client timeout), reads GET /_q1e/counts and compares it with E_last
  4 one closer      one end(k) per server, sequentially, waiting for its answer; a 409 end_busy is never retried
                    (the run aborts and the state is read); a control timeout (CONTROL_TIMEOUT, 310 s) fails the run and
                    end(k) is never re-sent; a 500 control_error aborts the run and leaves the window open for `leave`
  6 late lists      read (GET /_q1e/counts and GET /_q1e/state) after the last case, before any server is stopped;
                    any late failure fails the run
  7 V3 facts        slow calls and timeout candidates are copied per case; compare computes the flags (F2) and labels
                    each count flag from the evidence
A case also fails when the lab API answer is not HTTP 200 with code 0 and at least one chunk (acceptance). P1 also
fails on any non-2xx store entry or end(k) occurrence in any server's window.

Stores are <kind><LABEL>.<run> (LABEL ^[A-Z][A-Z0-9]{0,7}$ or empty; F is the filtered replay store); the block index
q1e3/blocks.json names, per block of cases, the run and each kind's label. Every block phase reads and writes the
stores the index names (a preflight refuses an alias, an existing write store, a missing read store), checks
production idle, refuses a block of another run than the window's, and runs inside the data gate: the re-snapshot
before and after (q1e_data_gates.py). A retried phase is relabelled (`blocks relabel`) and never overwrites.

Commands
  cases --out FILE --precheck-dir D --data-gates G   the 82-case matrix: production's gold set and dialogs
                                   (read-only), the heading rule on the lab text collection, the document subsets
                                   (music/Psychology by chunk count, TCM by cross-document visually-similar figure
                                   edges once G's graph-row gate passed) fixed by a lab API pre-check (outside a window)
  blocks add|relabel ...           the block index (add: --name --run --label --cases --case-ids --rundir;
                                   relabel: --name --phase p1|p2|p3|lf|p4|p4-prod|probe --label)
  data-gates --rundir D            G0 (the config each side selects for the three-dataset cases), the universe
                                   (literal, graph/plain and reachable counts, the has_id union), the graph-row gate,
                                   the SPLADE and rag/res files, the lab selection and recount, the run's reference
                                   snapshot; exit 3 on a failure
  criteria --out FILE              the pre-registered pass criteria (written once, before P1)
  criteria --amends C --ruling R --set key=value   an operator ruling: criteria_<n>.json next to C, linked by sha256
  estimate --cases F --step0 S --out FILE [--blocks ids]   the wall-time estimate and the one-or-two-window decision
  p1|p2|p3|derive-lf|p4|probe-rerank --cases F --block NAME [--index I]   the phases of one block:
      p1   q1e-lab-proxy qdrant record -> L, q1e-model embedding/visual/rerank record -> M
      p2   the production harness: ro record -> P (start-up in begin(startup)); host replays the encodes from M,
           rerank record-on-miss against 127.0.0.1:8002 -> R
      p3   gates (b)/(c): the v2.1 N4 stage bodies extracted from L with the universe clause (R8), exact=true; lab side
           through q1e-lab-proxy -> XL, production through ro -> XP
      derive-lf  F from L: S25 answers of document_ids cases filtered as the gateway filters them, every other entry
           copied (no window)
      p4   the lab replays L/M, production replays F/M with the GET fallback to the startup P (served logs
           T4L/T4M/T4P/T4H)
      probe-rerank  the first rerank exchange of one rerank-on case per dataset group, sent twice -> D
  prod-rerun p2|p4 --cases F --block NAME   the production side again outside the window under the index's labels
  proof before|after --rundir D [--label X]   production proof (V4 first-form digests of tenant_llm, document,
                                   knowledgebase, dialog, task, file; the ordered second form of tenant_llm,
                                   knowledgebase, dialog; Qdrant exact counts; Redis secret-key EXISTS/TYPE); `after`
                                   must equal `before` (q1e_prod_proof.sh wraps this command)
  probe-sockets --rundir D         the negative probes: one socket per named denial (6379, 6333, 8081, 8002) by resolve
                                   and by connect, one process creation per route (PROBE_PROCESSES)
  gate-c-vectors --cases F --block NAME --out FILE   read-only: the stored sparse vectors of every gate (c) answer id
                                   in production's and the lab's vision collection, compared per id
  compare --cases F --out DIR [--blocks a,b] [--gate-c-vectors FILE ...] [--criteria C ...] [--step0 S] [--label L]
                                   gates (a)-(d) (rules from the verified criteria chain; coverage of every case;
                                   an explicit --blocks subset is partial)
                                   over the authoritative blocks, F-Q-16 and fq16_drift, drift, the deviation table,
                                   V3 flags, per run the proof pair, per block the acceptance; written split per gate
                                   (compare/<gate>.json, summary.json), never overwritten
  acceptance --cases F --block NAME --out FILE [--phases p2,p3,p4]   the acceptance conditions of a block's phases
  stores-index --cases F --out FILE   every store file of every block by sha256 and size
  smoke --run RUN --out DIR | lab-smoke --out DIR   the window's smoke and the lab smoke (q1e_lab_window.py calls them)
"""
import argparse
import base64
import hashlib
from fractions import Fraction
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
import q1e_prodbug as pb  # noqa: E402

TENANT = "18ae692a25c011f0b40b0242ac140007"
DATASETS = {"music": "fb3d6b9e7c4811f1b87fb7e4956d8186", "Psychology": "119fa2d4b2a511f181271de208d4ec14",
            "TCM": "415b04a62bad11f1b4cf95d41b044d0b"}
PSYCHOLOGY = DATASETS["Psychology"]
TEXT_COLLECTION = "ragflow_" + TENANT
RERANK_PROVIDER = "VLLM"
RERANK_INSTANCE = "default"
RERANK_MODEL = "jinaai/jina-reranker-m0"
# The dialogs' verbatim rerank_id, sent on both sides of every rerank-on case (q1e3_plan_v2.md blocker 2). Production
# resolves it against kb.tenant_id (chunk_api.py:541) to tenant_model PROD_RERANK_MODEL_ID on instance
# PROD_RERANK_INSTANCE_ID (step 0 item 8); the window serves the lab's mirror of those two rows.
RERANK_REF = "%s@%s@%s" % (RERANK_MODEL, RERANK_INSTANCE, RERANK_PROVIDER)
PROD_RERANK_MODEL_ID = "2c38846ca7a111f19b903bcfa63b3c9b"
PROD_RERANK_INSTANCE_ID = "29103927604311f19fc6e1f56dd3f4e6"
API_CONTAINER = "ragflow-go-app-api-1"
APP_IMAGE = "ragflow-go-lab-app:local"
TOKEN_FILE = "/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token"
STORE_ROOT = os.path.join(REPO, ".runtime", "q1e", "stores")
ORACLE_ROOT = os.path.join(REPO, ".runtime", "q1e", "oracle")   # plan v3 §4.3: production's unmodified-fork trees
EVIDENCE_ROOT = os.path.join(REPO, "docs", "develop", "audits", "go_query_seam_20261008", "q1e3")
INDEX_FILE = os.path.join(EVIDENCE_ROOT, "blocks.json")
# Committed evidence files are kept under EVIDENCE_LIMIT in full (compare/<gate>.json under COMPARE_LIMIT); a larger
# file is retained under RETAIN_ROOT and committed as a stub {sha256, size, path} (q1e3_plan_v2_2.md R14).
RETAIN_ROOT = os.path.join(REPO, ".runtime", "q1e", "q1e3", "evidence")
EVIDENCE_LIMIT = 1 << 20
COMPARE_LIMIT = 5 << 20
MANIFEST = "/mnt/backup/ragflow-go-lab/exports/2026-10-11-prod4/manifest.json"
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
# Retrievable points only (must_not available_int < 1, as every retrieval filter): the GraphRAG and visual-graph rows
# carry available_int 0 and no doc_id (step 0 universe item).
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
         "filter": {"must": [{"key": "kb_id", "match": {"value": kb}}],
                    "must_not": [{"key": "available_int", "range": {"lt": 1.0}}]}}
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
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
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


STUB_KEY = "q1e3_evidence_stub"


def evidence_limit(path):
    """The size rule of a path under EVIDENCE_ROOT (None elsewhere): compare/<gate>.json COMPARE_LIMIT, else
    EVIDENCE_LIMIT."""
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(EVIDENCE_ROOT))
    if rel.startswith(".."):
        return None
    return COMPARE_LIMIT if os.path.basename(os.path.dirname(rel)) == "compare" else EVIDENCE_LIMIT


def write_json(path, doc):
    """Write a JSON document. Under EVIDENCE_ROOT a document above its size rule is written in full under RETAIN_ROOT
    (the same relative path) and the committed path gets a stub {STUB_KEY, sha256, size, path}; read_json resolves
    the stub."""
    data = (json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    limit = evidence_limit(path)
    if limit is not None and len(data) > limit:
        rel = os.path.relpath(os.path.abspath(path), os.path.abspath(EVIDENCE_ROOT))
        retained = os.path.join(RETAIN_ROOT, rel)
        os.makedirs(os.path.dirname(retained), exist_ok=True)
        with open(retained, "wb") as stream:
            stream.write(data)
        data = (json.dumps({STUB_KEY: True, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
                            "path": os.path.relpath(retained, REPO), "limit": limit}, indent=1, sort_keys=True)
                + "\n").encode("utf-8")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as stream:
        stream.write(data)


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


# ------------------------------------------------------------------------------------------------ labelled stores
# One naming scheme (q1e3_plan_v2_1.md "Store labels", v2.2 R3): <kind><LABEL>.<run>, LABEL ^[A-Z][A-Z0-9]{0,7}$ or
# empty. No kind is a prefix of another, so a name parses back to exactly one (kind, label): F (the filtered replay
# store, derived from L) starts with a letter no other kind starts with, so L labelled "F..." never equals an F name.
LABEL = re.compile(r"^[A-Z][A-Z0-9]{0,7}$")
STORE_KINDS = ("SMOKEL", "SMOKEM", "T4L", "T4M", "T4P", "T4H", "XL", "XP", "L", "M", "P", "R", "D", "F")
# The phase that writes each kind; a phase's kinds share one label (a retried phase gets a new label for all of them).
PHASE_KINDS = {"p1": ("L", "M"), "p2": ("P", "R"), "p3": ("XL", "XP"), "lf": ("F",),
               "p4": ("T4L", "T4M", "T4P", "T4H"), "probe": ("D",)}
KIND_PHASE = {kind: phase for phase, kinds in PHASE_KINDS.items() for kind in kinds}


def store_name(kind, label, run):
    if kind not in STORE_KINDS:
        raise DriverAbort("unknown store kind %r" % kind)
    if label and not LABEL.match(label):
        raise DriverAbort("bad store label %r" % label)
    name = "%s%s.%s" % (kind, label, run)
    if not qc.STORE_ID.match(name):
        raise DriverAbort("bad store name %r" % name)
    return name


def parse_store_name(name, kinds=STORE_KINDS):
    """(kind, label, run) of a store name, the longest matching kind first; None when no kind and label fit."""
    stem, _, run = name.partition(".")
    for kind in sorted(kinds, key=len, reverse=True):
        if stem.startswith(kind) and (stem == kind or LABEL.match(stem[len(kind):])):
            return kind, stem[len(kind):], run
    return None


def preflight(reads, writes, root=STORE_ROOT, kinds=STORE_KINDS):
    """Resolve every read and write (kind, label, run) of a command to its store name and refuse: a name that does not
    parse back to its own pair (two pairs naming one store, an alias: the name parses as only one of them), a write
    store that exists (never overwritten), a read store that is missing. Returns {"reads": [names], "writes": [names]}."""
    problems = []
    for (kind, label, run) in list(reads) + list(writes):
        name = "%s%s.%s" % (kind, label, run)
        if kind not in kinds or (label and not LABEL.match(label)) or not qc.STORE_ID.match(name):
            problems.append("bad store %r" % ((kind, label, run),))
        elif parse_store_name(name, kinds) != (kind, label, run):
            problems.append("alias: %s names %s, not only %s" % (name, parse_store_name(name, kinds),
                                                                (kind, label, run)))
    out = {"reads": ["%s%s.%s" % r for r in reads], "writes": ["%s%s.%s" % w for w in writes]}
    problems += ["write store %s exists (never overwritten)" % n for n in out["writes"]
                 if os.path.exists(os.path.join(root, n))]
    problems += ["read store %s is missing" % n for n in out["reads"] if not os.path.isdir(os.path.join(root, n))]
    if problems:
        raise DriverAbort("store preflight: " + "; ".join(problems))
    return out


# ------------------------------------------------------------------------------------------------ the block index
# q1e3/blocks.json (q1e3_plan_v2_1.md N3/N4, v2.2 R6): {"runs": {run: {"rundir": D, "proof": label}},
# "blocks": {name: {"run", "cases", "labels": {kind: label}}}}. Each store kind of a block is read and written under
# its own label: a retried phase gets a new label for the kinds it writes and still reads the other kinds under
# theirs (a retried P2 reads P1's M). "Pstartup" is the label of the P store whose startup case is P4's GET fallback
# (R6; it follows the P2 label).
BLOCK_KINDS = ("L", "M", "P", "R", "XL", "XP", "F", "T4L", "T4M", "T4P", "T4H", "D", "Pstartup")
# What a relabel moves: a phase's kinds; "p4-prod"/"p2" are the production sides prod-rerun writes.
RELABEL = {"p1": ("L", "M"), "p2": ("P", "R", "Pstartup"), "p3": ("XL", "XP"), "lf": ("F",),
           "p4": ("T4L", "T4M", "T4P", "T4H"), "p4-prod": ("T4P", "T4H"), "probe": ("D",)}
# The kind whose label names a phase's evidence directory (P3 and P4 lab and production sides by their own kind).
DIR_KIND = {"p1": "L", "p2": "P", "p3-lab": "XL", "p3-prod": "XP", "lf": "F", "p4-lab": "T4L", "p4-prod": "T4P",
            "probe": "D"}


def load_index(path=INDEX_FILE):
    doc = read_json(path)
    if not isinstance(doc, dict) or not isinstance(doc.get("blocks"), dict):
        raise DriverAbort("block index %s missing or malformed" % path)
    return doc


def block_of(index, name):
    block = index["blocks"].get(name)
    if block is None:
        raise DriverAbort("no block %r in the index" % name)
    if block["run"] not in index.get("runs", {}):
        raise DriverAbort("block %s: run %s has no entry in the index" % (name, block["run"]))
    if set(block["labels"]) != set(BLOCK_KINDS):
        raise DriverAbort("block %s: labels must name every kind %s" % (name, BLOCK_KINDS))
    return dict(block, name=name, rundir=resolve_rundir(index["runs"][block["run"]]["rundir"]))


def resolve_rundir(rel):
    """A run directory as the index stores it (relative to the repository, v2.3 finding 7), resolved under this
    checkout and refused unless it stays inside it."""
    if os.path.isabs(rel):
        raise DriverAbort("run directory %s is absolute; the index stores it relative to the repository" % rel)
    path = os.path.realpath(os.path.join(REPO, rel))
    if os.path.commonpath([path, os.path.realpath(REPO)]) != os.path.realpath(REPO):
        raise DriverAbort("run directory %s leaves the repository" % rel)
    return path


def block_pair(block, kind):
    """(kind, label, run) of the store a block reads or writes for `kind` (Pstartup: the P store of the fallback)."""
    return ("P" if kind == "Pstartup" else kind, block["labels"][kind], block["run"])


def block_store(block, kind):
    return store_name(*block_pair(block, kind))


def phase_dir(block, phase):
    """<rundir>/<phase> for an empty label, else <rundir>/<phase>_<label in lower case>; P3 and P4 put their sides
    under <dir of the side's kind>/lab and /prod."""
    label = block["labels"][DIR_KIND[phase]]
    stem = phase.split("-")[0]
    base = os.path.join(block["rundir"], "%s_%s" % (stem, label.lower()) if label else stem)
    return os.path.join(base, phase.split("-")[1]) if "-" in phase else base


def cases_binding(path):
    """{path (relative to the repository), sha256} of a cases file (fix round 2, finding 3)."""
    return {"path": os.path.relpath(os.path.realpath(path), os.path.realpath(REPO)), "sha256": file_sha256(path)}


def check_cases_binding(block, path):
    """Refuse a cases file other than the one the block was added with (by sha256)."""
    bound = block.get("cases_file")
    if not bound:
        raise DriverAbort("block %s records no cases file (blocks add binds it)" % block["name"])
    got = file_sha256(path)
    if got != bound["sha256"]:
        raise DriverAbort("block %s was added with %s (sha256 %s), not %s (sha256 %s)"
                          % (block["name"], bound["path"], bound["sha256"][:12], path, got[:12]))
    return bound


def block_cases(block, cases):
    """The block's cases in the cases file's order; an id the cases file lacks refuses."""
    by_id = {c["id"]: c for c in cases}
    missing = [k for k in block["cases"] if k not in by_id]
    if missing:
        raise DriverAbort("block %s names cases absent from the cases file: %s" % (block["name"], missing))
    wanted = set(block["cases"])
    return [c for c in cases if c["id"] in wanted]


def authoritative_blocks(index, names=None):
    """The blocks compared together: each case in exactly one block (a duplicate refuses), every block's run with an
    index entry. Returns [block] in the given (default: index) order."""
    names = list(index["blocks"]) if names is None else list(names)
    blocks, owner = [], {}
    for name in names:
        block = block_of(index, name)
        for k in block["cases"]:
            if k in owner:
                raise DriverAbort("case %s is in blocks %s and %s (one authoritative block per case)"
                                  % (k, owner[k], name))
            owner[k] = name
        blocks.append(block)
    if not blocks:
        raise DriverAbort("no block to compare")
    return blocks


def index_add_block(index, name, run, case_ids, label, rundir, proof_label=None, cases_file=None):
    if not re.match(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$", name) or name in index["blocks"]:
        raise DriverAbort("block name %r is invalid or taken" % name)
    if not LABEL.match(label):
        raise DriverAbort("bad label %r" % label)
    store_name("T4H", label, run)
    taken = {k for blk in index["blocks"].values() for k in blk["cases"]}
    dup = sorted(k for k in case_ids if k in taken)
    if dup or len(set(case_ids)) != len(case_ids) or not case_ids:
        raise DriverAbort("cases already in a block, repeated or empty: %s" % (dup or case_ids))
    rundir = os.path.relpath(os.path.realpath(rundir), os.path.realpath(REPO)) if os.path.isabs(rundir) else rundir
    resolve_rundir(rundir)
    proof = proof_label or label
    run_entry = index.setdefault("runs", {}).setdefault(run, {"rundir": rundir, "proof": proof})
    if run_entry["rundir"] != rundir:
        raise DriverAbort("run %s already has rundir %s" % (run, run_entry["rundir"]))
    if proof_label is not None and run_entry["proof"] != proof_label:
        raise DriverAbort("run %s already has proof label %s, not %s (v2.3 finding 14)"
                          % (run, run_entry["proof"], proof_label))
    if not cases_file or not cases_file.get("sha256"):
        raise DriverAbort("a block needs its cases file binding {path, sha256}")
    index["blocks"][name] = {"run": run, "cases": list(case_ids), "labels": {k: label for k in BLOCK_KINDS},
                             "cases_file": dict(cases_file)}
    return index


def index_relabel(index, name, phase, label):
    """A retried phase: the kinds it writes get a new label (the earlier stores are kept, never overwritten)."""
    block = index["blocks"].get(name)
    if block is None or phase not in RELABEL or not LABEL.match(label) or \
            any(block["labels"][k] == label for k in RELABEL[phase]):
        raise DriverAbort("relabel %s %s %s refused" % (name, phase, label))
    for kind in RELABEL[phase]:
        block["labels"][kind] = label
    return index


def p1_store_acceptance(root, lab_store, model_store, case_id, rerank_on):
    """<L>/<k> holds points/query; <M>/<k> holds /embed and /pooling, plus rerank on rerank-on cases. Returns
    (problems, non-2xx entries); p1_acceptance fails P1 on either."""
    problems = []
    lab = load_store(root, lab_store, case_id)
    model = load_store(root, model_store, case_id)
    if lab is None:
        problems.append("%s/%s missing" % (lab_store, case_id))
    elif not any(e["method"] == "POST" and e["path"].endswith("/points/query") for e in lab["entries"]):
        problems.append("%s/%s has no points/query" % (lab_store, case_id))
    if model is None:
        problems.append("%s/%s missing" % (model_store, case_id))
    else:
        paths = [(e["endpoint"], e["path"], e["class"]) for e in model["entries"]]
        if ("embed", "/embed", "embedding") not in paths:
            problems.append("%s/%s has no /embed" % (model_store, case_id))
        if ("embed", "/pooling", "visual") not in paths:
            problems.append("%s/%s has no /pooling" % (model_store, case_id))
        has_rerank = any(p[2] == "rerank" for p in paths)
        if rerank_on and not has_rerank:
            problems.append("%s/%s has no rerank exchange" % (model_store, case_id))
        if not rerank_on and has_rerank:
            problems.append("%s/%s has a rerank exchange on a rerank-off case" % (model_store, case_id))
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


def p1_acceptance(root, block, out_dir, cases, result):
    """Per case: the store acceptance, the non-2xx store entries and the non-2xx end(k) occurrences; P1 passes only
    when the phase passed and every case has none of the three."""
    acceptance = {}
    for c in cases:
        problems, non2xx = p1_store_acceptance(root, block_store(block, "L"), block_store(block, "M"), c["id"],
                                               c["rerank"])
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


def p1_modes(block):
    return {"proxy": {"qdrant": {"mode": "record", "write": block_store(block, "L")}},
            "model": {c: {"mode": "record", "write": block_store(block, "M")} for c in MODEL_CLASSES}}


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
    text has at least two words is that document's question; the first `count` documents that have one. A point
    without a doc_id belongs to no document and is skipped."""
    def first(v):
        return v[0] if isinstance(v, list) and v else (v if isinstance(v, int) else 0)
    by_doc = {}
    for p in points:
        if isinstance(p.get("doc_id"), str) and p["doc_id"]:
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


# ------------------------------------------------------------------------------------------------ the Q1-e3 matrix
# q1e3_plan.md "Matrix" with q1e3_plan_v2.md blocker 2 / majors 4, 5, 10 and v2.1 partial 16, v2.2 R12. Settings come
# from each dataset's single-dataset status-1 dialog; TCM from 7e44 (the request user's tenant; a free choice, v2.1
# N8), its 3f2b dialog only for the page_size-8 override block.
DIALOGS = {"music": "9f3f7f847c6711f1b87fb7e4956d8186", "Psychology": "eae1f4a2b2af11f181271de208d4ec14",
           "TCM": "7e44d1a33d9411f1b9f73b0066ccd637"}
TCM_PS8_DIALOG = "3f2b4d627bae11f1b7217bd525589675"
GROUPS = {"music": "mus", "Psychology": "psy", "TCM": "tcm"}
QUESTIONS_PER_DATASET = 8
DOC_SUBSET_SIZE = 2
MATRIX_SIZE = 82
DIALOG_COLUMNS = ("id", "kb_ids", "similarity_threshold", "vector_similarity_weight", "top_n", "top_k", "rerank_id",
                  "rerank_candidates_count", "meta_data_filter", "status", "tenant_id")


def parse_dialog(row):
    """A dialog row (q1e_prod_ro.sh TSV) as typed values; refuses a meta_data_filter other than absent/disabled."""
    mdf = row.get("meta_data_filter") or "{}"
    parsed = json.loads(mdf) if mdf not in ("NULL", "") else {}
    if parsed != {} and (parsed or {}).get("method") != "disabled":
        raise DriverAbort("dialog %s meta_data_filter %s: only absent/disabled is admitted (v2.2)" % (row["id"], mdf))
    return {"id": row["id"], "kb_ids": json.loads(row["kb_ids"]), "status": row["status"],
            "similarity_threshold": float(row["similarity_threshold"]),
            "vector_similarity_weight": float(row["vector_similarity_weight"]), "top_n": int(row["top_n"]),
            "top_k": int(row["top_k"]), "rerank_id": row["rerank_id"] if row["rerank_id"] not in ("", "NULL") else None,
            "rerank_candidates_count": int(row["rerank_candidates_count"]), "meta_data_filter": parsed,
            "tenant_id": row.get("tenant_id")}


def from_dialog(dialog, column, value=None, note=None):
    out = {"value": dialog[column] if value is None else value, "source": {"dialog": dialog["id"], "column": column}}
    if note:
        out["note"] = note
    return out


def override(value, reason):
    return {"value": value, "source": "override", "note": reason}


def matrix_case(case_id, group, q_index, question, dialog, rerank, page=1, highlight=False, page_size=None,
                dataset_ids=None, document_ids=None, block=None, document_rule=None):
    """One case with its field table: every endpoint field with its value and source ({dialog, column} or override)."""
    fields = {"question": {"value": question["question"], "source": question["source"]},
              "dataset_ids": dataset_ids or from_dialog(dialog, "kb_ids"),
              "similarity_threshold": from_dialog(dialog, "similarity_threshold"),
              "vector_similarity_weight": from_dialog(dialog, "vector_similarity_weight"),
              "top_k": from_dialog(dialog, "top_k", note="the endpoint's top_k sets knn_top_k (v2.1 N5 label)"),
              "page_size": page_size or from_dialog(dialog, "top_n",
                                                    note="override label: the dialog path's page size"),
              "page": override(page, "endpoint page %d" % page),
              "highlight": override(highlight, "highlight %s" % ("on" if highlight else "off"))}
    window = page * fields["page_size"]["value"]
    if window > dialog["rerank_candidates_count"]:
        fields["rerank_candidates_count"] = override(
            window, "dialog %s rerank_candidates_count %d < page x page_size %d (route.go:469-485)"
            % (dialog["id"], dialog["rerank_candidates_count"], window))
    else:
        fields["rerank_candidates_count"] = from_dialog(dialog, "rerank_candidates_count")
    if rerank:
        if dialog.get("rerank_id"):
            if dialog["rerank_id"] != RERANK_REF:
                raise DriverAbort("dialog %s rerank_id %r is not %s" % (dialog["id"], dialog["rerank_id"], RERANK_REF))
            fields["rerank_id"] = from_dialog(dialog, "rerank_id")
        else:
            fields["rerank_id"] = override(RERANK_REF, "dialog %s has no reranker; the mapped instance ref"
                                           % dialog["id"])
    if document_ids is not None:
        fields["document_ids"] = override(list(document_ids), document_rule or
                                          "the dataset's document subset (document_ids rule)")
    payload = {k: v["value"] for k, v in fields.items()}
    return {"id": case_id, "group": group, "block": block, "q": q_index, "question": question["question"],
            "rerank": rerank, "fields": fields, "lab": dict(payload), "prod": dict(payload)}


def build_matrix(questions, dialogs, ps8_dialog, subsets, subset_rules=None):
    """The 82 cases (q1e3_plan.md Matrix as amended): base 48, highlight 6, page 2 6, TCM page_size 8 2, three
    datasets 12, document_ids music/Psychology 4 and TCM 4. `questions` {dataset: [{question, source}] * 8},
    `dialogs` {dataset: parsed dialog}, `subsets` {dataset: [doc ids]}."""
    cases = []
    order = ("Psychology", "music", "TCM")
    for ds in order:
        g, dlg = GROUPS[ds], dialogs[ds]
        for i, q in enumerate(questions[ds][:QUESTIONS_PER_DATASET], 1):
            for rerank in (False, True):
                cases.append(matrix_case("%s-q%d-r%d" % (g, i, int(rerank)), ds, i, q, dlg, rerank, block="base"))
    for ds in order:
        g, dlg = GROUPS[ds], dialogs[ds]
        for i, q in enumerate(questions[ds][:2], 1):
            cases.append(matrix_case("%s-q%d-hl" % (g, i), ds, i, q, dlg, False, highlight=True, block="highlight"))
    for ds in order:
        g, dlg = GROUPS[ds], dialogs[ds]
        for i, q in enumerate(questions[ds][:2], 1):
            cases.append(matrix_case("%s-q%d-pg2" % (g, i), ds, i, q, dlg, False, page=2, block="page2"))
    for i, q in enumerate(questions["TCM"][:2], 1):
        cases.append(matrix_case("tcm-q%d-ps8" % i, "TCM", i, q, dialogs["TCM"], True, block="tcm_page_size_8",
                                 page_size=override(ps8_dialog["top_n"], "dialog %s top_n (the other TCM dialog)"
                                                    % ps8_dialog["id"])))
    all3 = override(sorted(DATASETS.values()), "the three datasets together (music's dialog values)")
    for ds in order:
        for i, q in enumerate(questions[ds][:2], 1):
            for rerank in (False, True):
                cases.append(matrix_case("all-%sq%d-r%d" % (GROUPS[ds], i, int(rerank)), "all", i, q,
                                         dialogs["music"], rerank, dataset_ids=all3, block="all3"))
    for ds in order:
        g, dlg = GROUPS[ds], dialogs[ds]
        for i, q in enumerate(questions[ds][:2], 1):
            for rerank in ((False, True) if ds == "TCM" else (False,)):
                cases.append(matrix_case("%s-q%d-doc-r%d" % (g, i, int(rerank)), ds, i, q, dlg, rerank,
                                         document_ids=subsets[ds], block="document_ids",
                                         document_rule=(subset_rules or {}).get(ds)))
    for c in cases:
        if not qc.CASE_ID.match(c["id"]) or c["lab"] != c["prod"]:
            raise DriverAbort("case %s: bad id or unequal payloads" % c["id"])
    ids = [c["id"] for c in cases]
    if len(ids) != MATRIX_SIZE or len(set(ids)) != MATRIX_SIZE:
        raise DriverAbort("the matrix has %d cases (%d distinct), want %d" % (len(ids), len(set(ids)), MATRIX_SIZE))
    return cases


def doc_subsets(chunk_counts, doc_ids, size=DOC_SUBSET_SIZE):
    """The candidate document subsets of a dataset in order: the `size` manifest documents with the most chunks, then
    the next `size`, and so on (ties by doc id); each a strict subset of the dataset's documents."""
    ranked = [d for _, d in sorted((-int(chunk_counts.get(d, 0)), d) for d in doc_ids)]
    return [ranked[i:i + size] for i in range(0, len(ranked), size)
            if len(ranked[i:i + size]) == size and size < len(ranked)]


def figure_doc(name):
    """The document of a figure entity `fig:<doc>:<page>:<id>`; None for any other entity."""
    parts = str(name or "").split(":")
    return parts[1] if len(parts) >= 3 and parts[0] == "fig" else None


def figure_population(entities):
    """{doc: {figure entity names}} from the visual-graph entity rows (entity_type_kwd figure, entity_kwd
    fig:<doc>:<page>:<id>): every figure of a document, with or without an edge (fix round 2, finding 6)."""
    out = {}
    for row in entities:
        name = row.get("entity_kwd")
        d = figure_doc(name)
        if d:
            out.setdefault(d, set()).add(name)
    return out


def pair_ranking(relations, doc_ids, population):
    """q1e3_plan_v2_4.md: every unordered pair (a, b) of the documents, scored by the visually-similar edges, either
    direction, between a figure of a or b and a figure of a document outside the pair (edges between a and b, and
    within one document, do not count): deg(a) + deg(b) - 2 w(a, b) over the cross-document figure edges. Tie-break:
    the share of the pair's figure population (entity rows) with at least one such edge, then the doc ids. Returns
    every pair in ranking order."""
    deg, w, partners = {}, {}, {}
    for rel in relations:
        a, b = rel.get("from_entity_kwd"), rel.get("to_entity_kwd")
        da, db = figure_doc(a), figure_doc(b)
        if not (da and db) or da == db:
            continue
        deg[da] = deg.get(da, 0) + 1
        deg[db] = deg.get(db, 0) + 1
        key = tuple(sorted((da, db)))
        w[key] = w.get(key, 0) + 1
        partners.setdefault(a, set()).add(db)
        partners.setdefault(b, set()).add(da)

    def leaving_figures(d, other):
        """d's figures (in its population) with an edge to a document other than d and `other`."""
        return sum(1 for f in population.get(d, ()) if partners.get(f, set()) - {other})
    docs = sorted(doc_ids)
    rows = []
    for i, a in enumerate(docs):
        for b in docs[i + 1:]:
            score = deg.get(a, 0) + deg.get(b, 0) - 2 * w.get((a, b), 0)
            pop = len(population.get(a, ())) + len(population.get(b, ()))
            leaving = leaving_figures(a, b) + leaving_figures(b, a)
            share = Fraction(leaving, pop) if pop else Fraction(0)       # exact for the order (fix round 3, finding 4)
            rows.append((share, {"pair": [a, b], "score": score, "share": round(float(share), 6),
                                 "leaving_figures": leaving, "figures": pop, "intra_pair_edges": w.get((a, b), 0)}))
    return [r for _, r in sorted(rows, key=lambda sr: (-sr[1]["score"], -sr[0], sr[1]["pair"]))]


def figure_entity_filter(kb):
    """The visual-graph figure entity rows of a dataset (the figure population of ruling 4)."""
    return {"must": [{"key": "kb_id", "match": {"value": kb}},
                     {"key": "knowledge_graph_kwd", "match": {"any": ["entity"]}},
                     {"key": "visual_graph_kwd", "match": {"any": ["vg1"]}},
                     {"key": "entity_type_kwd", "match": {"any": ["figure"]}}]}


TCM_SUBSET_RULE = ("the pair scored as a pair (q1e3_plan_v2_4.md): the visually-similar edges, either direction, "
                   "between a figure of either pair document and a figure of a document outside the pair (edges between "
                   "the two do not count); tie-break the share of the pair's figure population (visual-graph figure "
                   "entity rows) with such an edge, then the doc ids; the top pair passing the >= 1-chunk pre-check")
PAIR_RANKING_RECORDED = 10
CHUNK_SUBSET_RULE = ("the dataset's %d manifest documents with the most chunks (manifest chunk_counts), then the next "
                     "%d" % (DOC_SUBSET_SIZE, DOC_SUBSET_SIZE))
SUBSET_RULES = {"TCM": TCM_SUBSET_RULE, "music": CHUNK_SUBSET_RULE, "Psychology": CHUNK_SUBSET_RULE}
PRECHECK_RULE = ("candidates tried in the dataset's rule order until both page-1 document_ids cases answer at least "
                 "one chunk at the dialog's threshold (lab API, rerank off, before the window)")


def precheck_record(attempts, subsets):
    """The document_ids pre-check evidence (fix round 3, finding 6): the rule per dataset, never one text for all."""
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "attempts": attempts, "subsets": subsets,
            "rule": {ds: "%s; %s" % (SUBSET_RULES[ds], PRECHECK_RULE) for ds in subsets}}


def choose_subset(candidates, check):
    """The first candidate subset for which `check(subset)` (every page-1 document_ids case of the dataset answers at
    least one chunk) holds; returns (subset, attempts). R12: the check is a lab API call before the window."""
    attempts = []
    for subset in candidates:
        ok, detail = check(subset)
        attempts.append({"subset": subset, "ok": ok, "detail": detail})
        if ok:
            return subset, attempts
    raise DriverAbort("no document subset answers a chunk on every document_ids case: %s" % attempts)


def pick_questions(gold, headings, need=QUESTIONS_PER_DATASET):
    """Gold questions first, then heading-rule questions not already among them; never invented. Fewer than `need`
    refuses (the recorded fallback is the next headings, which `headings` already lists in the rule's order)."""
    out = [{"question": q, "source": "gold_set"} for q in gold[:need]]
    seen = {q["question"] for q in out}
    for h in headings:
        if len(out) == need:
            break
        if h["question"] not in seen:
            out.append({"question": h["question"], "source": "heading_rule", "doc_id": h["doc_id"],
                        "point_id": h["point_id"]})
            seen.add(h["question"])
    if len(out) < need:
        raise DriverAbort("only %d questions (gold %d + headings %d), need %d" % (len(out), len(gold), len(headings),
                                                                                  need))
    return out


def parse_tsv(text):
    lines = [l for l in text.splitlines() if l != ""]
    if not lines:
        return []
    head = lines[0].split("\t")
    return [dict(zip(head, l.split("\t"))) for l in lines[1:]]


def prod_dialogs(select=None):
    """The matrix dialogs from production (read-only SELECT), checked: status 1, on their one dataset."""
    select = select or prod_select
    ids = sorted(set(DIALOGS.values()) | {TCM_PS8_DIALOG})
    rows = select("SELECT %s FROM dialog WHERE id IN (%s) ORDER BY id"
                  % (", ".join(DIALOG_COLUMNS), ", ".join("'%s'" % i for i in ids)))
    by_id = {r["id"]: parse_dialog(r) for r in rows}
    out = {}
    for ds, dialog_id in list(DIALOGS.items()) + [("TCM_ps8", TCM_PS8_DIALOG)]:
        d = by_id.get(dialog_id)
        kb = DATASETS["TCM" if ds == "TCM_ps8" else ds]
        if d is None or d["kb_ids"] != [kb] or d["status"] != "1":
            raise DriverAbort("dialog %s is not a status-1 dialog on %s alone: %s" % (dialog_id, ds, d))
        out[ds] = d
    return out


def lab_headings(kb, timeout=1800):
    cmd = ["timeout", str(timeout), "docker", "run", "--rm", "-i", "--pull", "never", "--network",
           "container:" + API_CONTAINER, "--user", "1000:1000", "--read-only", "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges", "--entrypoint", "/usr/bin/python3", APP_IMAGE, "-B", "-I", "-c",
           HEADS_CLIENT, TEXT_COLLECTION, kb]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 60)
    if r.returncode != 0:
        raise DriverAbort("heading read failed: %s" % r.stderr[-500:])
    points = [json.loads(l) for l in r.stdout.splitlines() if l.strip()]
    return heading_questions(points, count=10 ** 6), len(points)


def cmd_cases(args):
    """The 82-case matrix from production (gold set, dialogs; read-only), the lab text collection (the heading rule)
    and the manifest (document subsets), with the document_ids subsets fixed by a lab API pre-check outside any
    window (R12)."""
    if os.path.exists(args.out):
        sys.exit("%s exists (never overwritten)" % args.out)
    if os.path.exists(STATE_FILE):
        sys.exit("a lab window is open (%s): the document_ids pre-check runs outside the window" % STATE_FILE)
    os.makedirs(args.precheck_dir, exist_ok=True)
    idle, record = prod_idle(args.precheck_dir, "cases")      # the pre-check encodes on production's shared runtime
    if not idle:
        sys.exit("production is not idle: %s" % record["out"])

    def ro_exec(argv, timeout=60):
        r = subprocess.run(["timeout", str(timeout), "docker", "exec", "ragflow_test"] + argv, capture_output=True,
                           text=True, timeout=timeout + 10)
        return r.returncode, r.stdout
    gold_dir = ro_exec(["printenv", "GOLD_SET_DIR"], 20)[1].strip()
    feedback = ro_exec(["printenv", "EVAL_CITATION_FEEDBACK_PATH"], 20)[1].strip()
    if not gold_dir or not feedback:
        sys.exit("production gold-set paths not set")
    rc_f, feedback_raw = ro_exec(["cat", feedback])
    with open(MANIFEST, "rb") as stream:
        raw = stream.read()
    manifest = json.loads(raw)
    selection = {d["name"]: d for d in manifest["selection"]["datasets"]}
    questions, provenance = {}, {"gold_set_dir": gold_dir, "feedback_path": feedback, "feedback_read": rc_f == 0,
                                 "heading_rule": heading_questions.__doc__.strip(),
                                 "manifest": {"path": MANIFEST, "sha256": hashlib.sha256(raw).hexdigest()}}
    for ds, kb in DATASETS.items():
        rc_m, managed_raw = ro_exec(["cat", "%s/%s.json" % (gold_dir, kb)])
        try:
            managed = json.loads(managed_raw) if rc_m == 0 and managed_raw.strip() else []
        except ValueError:
            managed = []
        gold = gold_questions(feedback_raw.splitlines() if rc_f == 0 else [], managed, kb)
        headings, points = lab_headings(kb) if len(gold) < QUESTIONS_PER_DATASET else ([], 0)
        questions[ds] = pick_questions(gold, headings)
        provenance[ds] = {"gold": len(gold), "managed_file": rc_m == 0, "heading_points_read": points,
                          "headings": len(headings),
                          "rule": "gold set (captured then managed) first, then the heading rule, de-duplicated"}
    dialogs = prod_dialogs()
    api = LabAPI()
    gates_doc = read_json(args.data_gates)
    tcm = DATASETS["TCM"]
    tcm_graph = ((gates_doc or {}).get("graph_gate") or {}).get("values", {}).get(tcm)
    if not tcm_graph or tcm_graph["prod"] != tcm_graph["lab"] or (gates_doc or {}).get("stop"):
        sys.exit("the graph-row gate has not passed for TCM in %s (v2.3: the ranking needs equal graph rows)"
                 % args.data_gates)
    import q1e_data_gates as gates
    relations = [pl for _, pl in gates.lab_qdrant([
        {"scroll_payload": True, "path": "/collections/%s/points/scroll" % TEXT_COLLECTION,
         "body": {"limit": 1024, "with_payload": ["from_entity_kwd", "to_entity_kwd"], "with_vector": False,
                  "filter": gates.graph_filter(tcm)}}])[0]["points"]]
    entities = [pl for _, pl in gates.lab_qdrant([
        {"scroll_payload": True, "path": "/collections/%s/points/scroll" % TEXT_COLLECTION,
         "body": {"limit": 1024, "with_payload": ["entity_kwd"], "with_vector": False,
                  "filter": figure_entity_filter(tcm)}}])[0]["points"]]
    ranking = pair_ranking(relations, selection["TCM"]["doc_ids"], figure_population(entities))
    subsets, precheck = {}, {}
    for ds in ("Psychology", "music", "TCM"):
        candidates = [r["pair"] for r in ranking] if ds == "TCM" else \
            doc_subsets(manifest["chunk_counts"], selection[ds]["doc_ids"])

        def check(subset, ds=ds):
            detail = {}
            for i, q in enumerate(questions[ds][:2], 1):
                payload = matrix_case("pre", ds, i, q, dialogs[ds], False, document_ids=subset)["lab"]
                response = api.retrieve(payload)
                problems = api_answer_check(response)
                body = response.get("body") if isinstance(response.get("body"), dict) else {}
                data = body.get("data") if isinstance(body.get("data"), dict) else {}
                detail["q%d" % i] = {"http": response.get("http"), "code": body.get("code"),
                                     "chunks": len(data.get("chunks") or []), "problems": problems,
                                     "seconds": response.get("seconds")}
            return all(not d["problems"] for d in detail.values()), detail
        subsets[ds], precheck[ds] = choose_subset(candidates, check)
    write_json(os.path.join(args.precheck_dir, "document_ids_precheck.json"), precheck_record(precheck, subsets))
    cases = build_matrix(questions, {k: v for k, v in dialogs.items() if k != "TCM_ps8"}, dialogs["TCM_ps8"], subsets,
                         subset_rules={"TCM": TCM_SUBSET_RULE})
    write_json(args.out, {"questions": questions, "provenance": provenance, "dialogs": dialogs,
                          "document_subsets": subsets, "rerank_ref": RERANK_REF, "cases": cases,
                          "document_subset_rules": SUBSET_RULES,
                          "tcm_pair_ranking": {"rule": TCM_SUBSET_RULE, "relations_read": len(relations),
                                               "figure_entities_read": len(entities), "pairs": len(ranking),
                                               "graph_gate": {"record": args.data_gates, "values": tcm_graph},
                                               "top": ranking[:PAIR_RANKING_RECORDED]}})
    print(json.dumps({"cases": len(cases), "questions": {k: len(v) for k, v in questions.items()},
                      "subsets": subsets}, ensure_ascii=False))
    return 0


# ------------------------------------------------------------------------------------------------ phases
def open_phase(args, phase, window=True):
    """A block phase's preconditions: the index entry, the block's cases, the window entered for the block's run (a
    block of another run refuses), a fresh phase directory (phase: a DIR_KIND key, or p3/p4 for both sides), production
    idle. Returns (block, cases, out)."""
    index = load_index(args.index)
    block = block_of(index, args.block)
    check_cases_binding(block, args.cases)
    cases = block_cases(block, load_cases(args.cases))
    import q1e_data_gates as gates
    gates.gates_record(block["rundir"])          # fix round 2 (finding 2): a missing or failed data gate stops here
    if window:
        run = require_window(args)
        if block["run"] != run:
            raise DriverAbort("block %s belongs to run %s; the window is run %s" % (block["name"], block["run"], run))
    # p3 and p4 (both sides) write under the lab side's phase directory; their sides use <dir>/lab and <dir>/prod
    out = phase_dir(block, phase) if phase in DIR_KIND else os.path.dirname(phase_dir(block, phase + "-lab"))
    if os.path.isdir(out) and os.listdir(out):
        raise DriverAbort("%s exists (never overwritten)" % out)
    os.makedirs(out, exist_ok=True)
    idle, record = prod_idle(out, phase)
    if not idle:
        raise DriverAbort("production is not idle: %s" % record["out"])
    return block, cases, out


def snapshotted(out, body, snapshot=None, rundir=None):
    """The data gate around a phase (q1e3_plan_v2_2.md R2, amended by v2.3): the re-snapshot before it, compared with
    every fixed reference of the run (the data-gates snapshot and its latest clean `after`) and production with the
    manifest;
    and after it, compared with the before. The after is taken whatever the body did (try/finally), and the body's
    own error is recorded. A difference stops the run: the phase is not started, or its result is marked failed with
    `data_gate`."""
    snapshot = snapshot or default_snapshot
    refs = {"references": [], "gated": None, "selection": None}
    if rundir is not None:
        import q1e_data_gates as gates
        refs = gates.run_references(rundir)
    before = snapshot(out, "before", None, refs)
    if before["problems"]:
        return {"ok": False, "aborted": "data gate before the phase: %s" % before["problems"], "data_gate":
                {"before": before["problems"]}, "cases": {}, "run_failures": []}
    result, error = None, None
    try:
        result = body()
    except Exception as err:            # recorded below; the after snapshot still runs
        error = "%s: %s" % (type(err).__name__, err)
    finally:
        after = snapshot(out, "after", before, dict(refs, references=[]))
    if result is None:
        result = {"ok": False, "aborted": "phase body raised: %s" % error, "cases": {}, "run_failures": []}
    result["data_gate"] = {"before": [], "after": after["problems"]}
    if after["problems"]:
        result["ok"] = False
    return result


def default_snapshot(out, tag, before, context):
    import q1e_data_gates as gates
    return gates.phase_snapshot(out, tag, before, references=context["references"], gated=context["gated"],
                                selection=context.get("selection"))


def cmd_p1(args):
    block, cases, out = open_phase(args, "p1")
    preflight([], [block_pair(block, "L"), block_pair(block, "M")])
    api = LabAPI()

    def body():
        phase = Phase("p1", docker_servers(os.path.join(out, "control_calls.jsonl")), p1_modes(block), api.retrieve,
                      out)
        result = phase.run([(c["id"], c["lab"]) for c in cases])
        acceptance, ok = p1_acceptance(STORE_ROOT, block, out, cases, result)
        result.update(acceptance=acceptance, run=block["run"], block=block["name"], ok=ok)
        return result
    result = snapshotted(out, body, rundir=block["rundir"])
    write_json(os.path.join(out, "result.p1.json"), result)
    print(json.dumps({"ok": result["ok"], "aborted": result["aborted"], "run_failures": result["run_failures"],
                      "data_gate": result.get("data_gate"),
                      "cases": {k: {"api": v.get("api"), "failures": v["failures"]} for k, v in result["cases"].items()},
                      "acceptance": result.get("acceptance")}, ensure_ascii=False)[:6000])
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
    "RAGFLOW_SYMBOL_MAP_PATHS": "operator symbol maps; the retrieval route never reads the symbol lexicon (no "
                                "symbol_domains reach search.py:1374), so they do not change a retrieval",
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
    """A JSON document, or default when it is missing or unparsable. An evidence stub (write_json) resolves to its
    retained file, whose sha256 must match the stub (else DriverAbort)."""
    try:
        with open(path, encoding="utf-8") as stream:
            doc = json.load(stream)
    except (OSError, ValueError):
        return default
    if isinstance(doc, dict) and doc.get(STUB_KEY):
        try:
            with open(os.path.join(REPO, doc["path"]), "rb") as stream:
                data = stream.read()
        except OSError:
            return default
        if hashlib.sha256(data).hexdigest() != doc["sha256"]:
            raise DriverAbort("retained evidence %s does not match its stub %s" % (doc["path"], path))
        return json.loads(data.decode("utf-8"))
    return doc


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


def ro_server(log_dir, root=STORE_ROOT, upstream=PROD_QDRANT, ports=RO_PORTS, pb3_selection=None):
    """`pb3_selection` = (path, sha256): the production proxy of P3 loads the PB-3 selection (and only it may)."""
    pb3 = ["--pb3-selection", pb3_selection[0], "--pb3-sha256", pb3_selection[1]] if pb3_selection else []
    return HostServer("ro", [os.path.join(HERE, "q1e_qdrant_proxy.py"), "serve", "--listen",
                             "127.0.0.1:%d" % ports["listen"], "--upstream", upstream, "--control",
                             str(ports["control"]), "--stores", root] + pb3,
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

    # The tree mounted at /sidecar (plan v3 §4.3): the production oracle tree (q1e_prodbug.materialise_oracle) when
    # set, so production's side keeps running the unmodified fork; the hash seed (F-Q-20) when set.
    sidecar = None
    hash_seed = None

    def command(self):
        tree = self.sidecar or SIDECAR_DIR
        mounts = [(tree, "/sidecar"), (os.path.join(RUNTIME, "python"), "/lab-python"),
                  (os.path.join(RUNTIME, "site-packages"), "/lab-python/lib/python3.13/site-packages"),
                  (os.path.join(RUNTIME, "assets"), "/lab-assets"),
                  (os.path.join(tree, "vendor", "rag", "prompts"), "/lab-assets/rag/prompts"),
                  (os.path.join(RUNTIME, "rag-res"), "/lab-assets/rag/res"),
                  (os.path.join(tree, "vendor", "conf"), "/lab-assets/conf"),
                  (os.path.join(RUNTIME, "nltk-data"), "/lab-assets/ragflow_deps/nltk_data"),
                  (os.path.join(RUNTIME, "hf-cache"), "/lab-hf")]
        cmd = ["timeout", str(self.start_timeout + 4 * 3600), "docker", "run", "--rm", "-i", "--name", self.name,
               "--pull", "never", "--network", "host", "--user", "0:1000", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--tmpfs", "/tmp", "-w", "/sidecar",
               "--entrypoint", "/lab-python/bin/python"]
        if self.hash_seed is not None:
            cmd += ["-e", "PYTHONHASHSEED=%d" % int(self.hash_seed)]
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
            "occurrence_non2xx": occurrence_non2xx({"ro": answer}), "seed_probe": (ready or {}).get("seed_probe")}


def load_cases(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)["cases"]


def require_window(args):
    run = entered_run(read_state(args.state))
    if not run:
        sys.exit("the window is not fully entered (%s)" % args.state)
    return run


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
                       harness_cls=None, servers=None, settle_s=SETTLE_S, exempt=None, oracle=None):
    """One production-side phase: ro and q1e-model-host up, the harness started in ro's start-up window, the cases,
    the settle read, the harness stats, everything stopped. Returns the result dict."""
    harness_cls = harness_cls or Harness
    ro = servers["ro"] if servers else ro_server(out, root)
    host = servers["host"] if servers else model_host_server(out, root)
    harness = harness_cls("q1e-prod-harness-%s-%s" % (run, name), out, harness_boot(conf_text, env), secrets)
    result = {"phase": name, "aborted": None}
    # F-Q-20 (plan v3 §2.3, V2-8): an explicit hash seed per production phase, recorded with the ready frame's probe
    harness.hash_seed = int.from_bytes(os.urandom(4), "big") % (2 ** 32 - 1) + 1
    result["hash_seed"] = harness.hash_seed
    if oracle is None and harness_cls is Harness:
        oracle = pb.materialise_oracle(REPO, ORACLE_ROOT)
    if oracle is not None:
        # plan v3 §4.3: production's side runs the unmodified fork
        harness.sidecar, result["oracle"] = oracle[0], oracle[1]
    try:
        ro.start()
        host.start()
        # Rule 2 across the start-up: q1e-model-host has no start-up window, so its counters are read before the
        # harness starts and must be unchanged at begin(k1) (any request in between, start-up included, fails).
        host_prior = host.server.counts()
        startup = run_startup(ro.server, ro_mode_startup, harness, out)
        result["startup"] = startup
        result["seed_probe"] = startup.get("seed_probe")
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
    if exempt is not None and acceptance:
        # F-Q-19: P2's exemption of the Qwen2-VL 400, judged on R alone (apply_fq19_exemption)
        result["fq19_exempt"] = exempt(acceptance)
        ok = bool(result.get("ok")) and all(not a["occurrence_non2xx"] for a in acceptance.values())
    result["acceptance"] = acceptance
    result["refusals"] = stats_refusals(result.get("harness_stats"))
    startup_bad = bool((result.get("startup") or {}).get("failures") or
                       (result.get("startup") or {}).get("occurrence_non2xx"))
    result["harness_stdout_secret_hits"] = getattr(harness, "stdout_secret_hits", 0)
    result["ok"] = bool(ok and not result["refusals"] and not startup_bad and result["aborted"] is None
                        and not result["harness_stdout_secret_hits"])
    return result


def p2_modes(block):
    """P2's modes: the encodes replay from the block's M (P1's label); writes the block's P and R."""
    m = block_store(block, "M")
    return {"ro": {"qdrant": {"mode": "record", "write": block_store(block, "P")}},
            "host": {"embedding": {"mode": "replay", "read": m},
                     "visual": {"mode": "replay", "read": m},
                     "rerank": {"mode": "record-on-miss", "read": m, "write": block_store(block, "R")}}}


def p4_modes(block):
    """P4's modes: the lab replays L and M; production replays F (the filtered replay store, a full copy of L with
    the S25 answers filtered as the gateway filters them, q1e3_plan_v2_2.md) with the GET fallback to the startup P
    store, and M; the served logs T4L/T4M/T4P/T4H."""
    p_startup, t4p, t4h = block_store(block, "Pstartup"), block_store(block, "T4P"), block_store(block, "T4H")
    m = block_store(block, "M")
    fallback = {"store": p_startup, "case": STARTUP_CASE, "routes": ["GET /", "GET /collections"]}
    return {"lab": {"proxy": {"qdrant": {"mode": "replay", "read": block_store(block, "L"),
                                         "write": block_store(block, "T4L")}},
                    "model": {c: {"mode": "replay", "read": m, "write": block_store(block, "T4M")}
                              for c in MODEL_CLASSES}},
            "prod": {"ro": {"qdrant": {"mode": "replay", "read": block_store(block, "F"), "write": t4p,
                                       "fallback": fallback}},
                     # F-Q-19 (plan v3 §1.4): production's /score requests are keyed after removing the images
                     # over the Qwen2-VL bound, which the lab never sends; T4H keeps the audit.
                     "host": {c: dict({"mode": "replay", "read": m, "write": t4h}, **({"fq19": True}
                                                                                       if c == "rerank" else {}))
                              for c in MODEL_CLASSES}},
            "prod_startup": {"qdrant": {"mode": "replay", "read": p_startup, "write": t4p}}}


P2_READS, P2_WRITES = ("M",), ("P", "R")
P4_PROD_READS, P4_PROD_WRITES = ("F", "M", "Pstartup"), ("T4P", "T4H")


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


def apply_fq19_exemption(block, cases, acceptance, root=STORE_ROOT):
    """P2's one F-Q-19 rule (plan v3 §1.4), judged on R alone: a q1e-model-host `POST /score answered 400` occurrence
    is discounted only against an R entry of the same case that q1e_prodbug.fq19_exempt admits (the 400 names
    Qwen2VLProcessor and R's own request holds an image over the bound), one occurrence per entry. Updates the
    acceptance in place; returns {case: exemptions}."""
    exempted = {}
    for c in cases:
        acc = acceptance.get(c["id"])
        if not acc or not acc.get("occurrence_non2xx"):
            continue
        doc = load_store(root, block_store(block, "R"), c["id"])
        allowed = pb.fq19_exemptions((doc or {}).get("entries", []))
        left, used = [], []
        for item in acc["occurrence_non2xx"]:
            hit = next((a for a in allowed if a not in used and item == "host occurrence %s %s answered %s"
                        % (a["method"], a["path"], a["status"])), None)
            if hit is None:
                left.append(item)
            else:
                used.append(hit)
        if used:
            acc["occurrence_non2xx"], acc["fq19_exempt"] = left, used
            exempted[c["id"]] = used
    return exempted


def p2_store_problems(block, cases, root=STORE_ROOT):
    problems = ["%s/%s missing" % (block_store(block, "P"), k) for k in [c["id"] for c in cases] + [STARTUP_CASE]
                if load_store(root, block_store(block, "P"), k) is None]
    return problems


def cmd_p2(args):
    block, cases, out = open_phase(args, "p2")
    stores = preflight([block_pair(block, k) for k in P2_READS], [block_pair(block, k) for k in P2_WRITES])

    def body():
        conf_text, env = prepare_prod(out)
        secrets = prod_secrets()
        modes = p2_modes(block)
        result = prod_harness_phase("p2", block["run"], out, cases, modes["ro"], modes, secrets, conf_text, env,
                                    exempt=lambda acceptance: apply_fq19_exemption(block, cases, acceptance))
        del secrets
        result.update(run=block["run"], block=block["name"], stores=stores)
        result["store_problems"] = p2_store_problems(block, cases)
        result["ok"] = result["ok"] and not result["store_problems"]
        return result
    return finish(out, "p2", snapshotted(out, body, rundir=block["rundir"]))


def cmd_prod_rerun(args):
    """The production side of P2 or P4 again, outside the lab window, on the block's stores under the labels the
    index holds (relabel the phase first: `blocks relabel --phase p2|p4-prod`): P2 replays the encodes from the
    block's M and records its P/R; P4 replays from its F, M and startup P and logs its T4P/T4H. Neither touches the
    lab (ro, q1e-model-host and the harness are host and production processes), so no window is needed; production
    must read idle, and the read stores are only read."""
    block, cases, out = open_phase(args, "p2" if args.phase == "p2" else "p4-prod", window=False)
    if args.phase == "p2":
        modes = p2_modes(block)
        reads, writes, ro_startup = P2_READS, P2_WRITES, modes["ro"]
    else:
        all_modes = p4_modes(block)
        modes = all_modes["prod"]
        reads, writes, ro_startup = P4_PROD_READS, P4_PROD_WRITES, all_modes["prod_startup"]
    stores = preflight([block_pair(block, k) for k in reads], [block_pair(block, k) for k in writes])
    name = "%s_%s" % (args.phase, block["labels"][writes[0]].lower())

    def body():
        conf_text, env = prepare_prod(out)
        secrets = prod_secrets()
        result = prod_harness_phase(name, block["run"], out, cases, ro_startup, modes, secrets, conf_text, env,
                                    exempt=(lambda acceptance: apply_fq19_exemption(block, cases, acceptance))
                                    if args.phase == "p2" else None)
        del secrets
        result.update({"run": block["run"], "block": block["name"], "stores": stores})
        if args.phase == "p2":
            result["store_problems"] = p2_store_problems(block, cases)
            result["ok"] = result["ok"] and not result["store_problems"]
        return result
    return finish(out, "p%s" % args.phase[1:], snapshotted(out, body, rundir=block["rundir"]))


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


def add_has_id(body, ids):
    """R8: the universe exclusion `must_not: [{has_id: ids}]` (Qdrant point ids) appended to the existing must_not of
    every filter-bearing node at any depth (a filter without must_not gets one; existing clauses are kept), on a copy.
    A body without a filter-bearing node is left unclaused. Returns (body, [node paths])."""
    import copy
    out, nodes = copy.deepcopy(body), []
    if not ids:
        return out, nodes

    def walk(node, path):
        if isinstance(node, list):
            for i, item in enumerate(node):
                walk(item, "%s[%d]" % (path, i))
            return
        if not isinstance(node, dict):
            return
        if isinstance(node.get("filter"), dict):
            filt = node["filter"]
            filt["must_not"] = list(filt.get("must_not") or []) + [{"has_id": list(ids)}]
            nodes.append(path + ".filter" if path else "filter")
        if "prefetch" in node:
            walk(node["prefetch"], path + ".prefetch" if path else "prefetch")
    walk(out, "")
    return out, nodes


def universe_ids(doc):
    """{collection: [point ids]} of a data-gates record (the union of both sides' reachable out-of-universe points);
    {} when the record carries none."""
    return {c: list(v) for c, v in ((doc or {}).get("has_id") or {}).items() if v}


def case_stages(entries, has_id):
    """extract_stages with the universe clause of each stage's collection added before the stage is keyed (R8), so
    both proxies and gate_bc key the same body."""
    out = []
    for stage in extract_stages(entries):
        body, nodes = add_has_id(stage["body"], has_id.get(stage["collection"]) or [])
        out.append(dict(stage, body=body, has_id_nodes=nodes,
                        has_id_ids=len(has_id.get(stage["collection"]) or [])))
    return out


def read_universe(path):
    doc = read_json(path)
    if not isinstance(doc, dict) or "has_id" not in doc:
        raise DriverAbort("no data-gates record with the universe clause at %s (run data-gates before P1)" % path)
    return doc


def p3_modes(block):
    """P3's two mode configurations: the lab proxy records XL exact; production's `ro` records XP exact with the PB-3
    exclusion (fq21_remedy_b_h_design.md §2.2), which only the production side ever carries."""
    return ({"proxy": {"qdrant": {"mode": "record", "write": block_store(block, "XL"), "exact": True}}},
            {"ro": {"qdrant": {"mode": "record", "write": block_store(block, "XP"), "exact": True, "pb3": True}}})


def cmd_p3(args):
    block, cases, out = open_phase(args, "p3")
    stores = preflight([block_pair(block, "L")], [block_pair(block, "XL"), block_pair(block, "XP")])
    gates_path = os.path.join(block["rundir"], "data_gates.json")
    import q1e_data_gates as gates
    record = gates.gates_record(block["rundir"])  # a failed data gate stops P3's has_id read too (fix round 2)
    has_id = universe_ids(read_universe(gates_path))
    # PB-3 (fq21_remedy_b_h_design.md §2.2): the production proxy excludes the recorded selection after keying
    sel_rec = (record.get("pb3") or {}).get("selection")
    if not sel_rec:
        raise DriverAbort("the data-gates record carries no PB-3 selection (data-gates --pb3-selection)")
    try:
        pb.pb3_selection_load(os.path.join(REPO, sel_rec["path"]), sel_rec["sha256"])
    except pb.SelectionError as err:
        raise DriverAbort("the PB-3 selection of the data-gates record: %s" % err)
    plan = []
    for c in cases:
        lab = load_store(STORE_ROOT, block_store(block, "L"), c["id"])
        if lab is None:
            raise DriverAbort("%s/%s missing" % (block_store(block, "L"), c["id"]))
        plan.append((c["id"], case_stages(lab["entries"], has_id)))
    write_json(os.path.join(out, "stages.json"), {k: [{f: s[f] for f in ("stage", "gate", "collection", "path",
                                                                          "has_id_nodes", "has_id_ids")}
                                                      for s in stages] for k, stages in plan})

    def body():
        servers = docker_servers(os.path.join(out, "control_calls.jsonl"))
        lab_modes, prod_modes = p3_modes(block)
        lab = Phase("p3-lab", {"proxy": servers["proxy"]}, lab_modes,
                    stage_request(send_stages_lab), phase_dir(block, "p3-lab"), case_check=stage_check).run(plan)
        ro = ro_server(out, pb3_selection=(os.path.join(REPO, sel_rec["path"]), sel_rec["sha256"]))
        try:
            ro.start()
            prod = Phase("p3-prod", {"ro": ro.server}, prod_modes,
                         stage_request(lambda st: send_stages_local("http://127.0.0.1:%d" % RO_PORTS["listen"], st)),
                         phase_dir(block, "p3-prod"), case_check=stage_check).run(plan)
        finally:
            ro.stop()
        return {"run": block["run"], "block": block["name"], "lab": lab, "prod": prod, "ok": lab["ok"] and prod["ok"],
                "stages": sum(len(st) for _, st in plan), "stores": stores, "cases": {},
                "universe": {"record": os.path.relpath(gates_path, REPO),
                             "sha256": file_sha256(gates_path), "collections": {k: len(v) for k, v in has_id.items()}},
                "pb3_selection": sel_rec,
                "run_failures": lab["run_failures"] + prod["run_failures"], "aborted": lab["aborted"] or prod["aborted"]}
    return finish(out, "p3", snapshotted(out, body, rundir=block["rundir"]))


def file_sha256(path):
    with open(path, "rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()


# ------------------------------------------------------------------------------------------------ F (filtered replay)
# The S25 by-id fetch (get_points_payloads, qdrant_conn.py:1297-1326): POST /collections/<name>_vision/points. The
# text collection's by-id fetch (S17) has the same route on a collection without the suffix; the gateway tells them
# apart by collection kind (gateway.go:195-218), and so does this pattern.
S25_PATH = re.compile(r"^/collections/[A-Za-z0-9_-]+_vision/points$")


def entry_response(entry):
    return entry["response"] if "response" in entry else base64.b64decode(entry.get("response_b64", "")).decode(
        "utf-8")


def case_document_ids(case):
    docs = (case.get("lab") or {}).get("document_ids")
    return list(docs) if docs else None


def derive_filtered(entries, case):
    """The F entries of one case from its L entries (q1e3_plan_v2_1.md "Filtered replay store", v2.2 R5): on a
    document_ids case every 200 S25 answer keeps only the points whose payload doc_id is in the case's document_ids,
    as the gateway does (gateway.go:355-371); a point without a string doc_id, or without a string kb_id among the
    case's datasets (shapes.go:843-849), fails the derivation. Every other entry (non-200 S25, S17, scrolls, GETs)
    and every entry of a case without document_ids is copied unchanged (seq, occurrence, status, content type and
    order are always kept, and so is the key: lab and production send byte-equal bodies). Returns (entries,
    record): the dropped set X (point ids and their doc_ids)."""
    docs = case_document_ids(case)
    kbs = set((case.get("lab") or {}).get("dataset_ids") or [])
    record = {"document_ids": docs is not None, "changed": [], "x": [], "x_doc_ids": [], "problems": []}
    if docs is None:
        return [dict(e) for e in entries], record
    keep = set(docs)
    out = []
    for e in entries:
        if not (e.get("method") == "POST" and S25_PATH.match(e.get("path", "")) and int(e.get("status") or 0) == 200):
            out.append(dict(e))
            continue
        try:
            answer = json.loads(entry_response(e))
            points = answer["result"]
            if not isinstance(points, list):
                raise ValueError("result is not a list")
        except (ValueError, KeyError, TypeError) as err:
            record["problems"].append("seq %s: unparsable S25 answer (%s)" % (e.get("seq"), err))
            out.append(dict(e))
            continue
        kept, dropped = [], []
        for point in points:
            payload = point.get("payload") if isinstance(point, dict) else None
            doc, kb = (payload or {}).get("doc_id"), (payload or {}).get("kb_id")
            if not isinstance(doc, str):
                record["problems"].append("seq %s: point %s without a string doc_id" % (e.get("seq"), point))
                continue
            if not isinstance(kb, str) or kb not in kbs:
                record["problems"].append("seq %s: point %s with kb_id %r outside the case's datasets"
                                          % (e.get("seq"), (point or {}).get("id"), kb))
                continue
            (kept if doc in keep else dropped).append(point)
        answer["result"] = kept
        new = {k: v for k, v in e.items() if k not in ("response", "response_b64")}
        new["response"] = json.dumps(answer, separators=(",", ":"), ensure_ascii=False)
        out.append(new)
        record["changed"].append({"seq": e.get("seq"), "path": e["path"], "kept": len(kept),
                                  "dropped": [str(p.get("id")) for p in dropped]})
        record["x"] += [str(p.get("id")) for p in dropped]
        record["x_doc_ids"] += sorted({p["payload"]["doc_id"] for p in dropped})
    record["x_doc_ids"] = sorted(set(record["x_doc_ids"]))
    return out, record


def lab_case_refusal_free(p1_result, case_id):
    """F is valid only for a lab case without a gateway refusal: the route answers a refusal as a failed request
    (route.go:645-649), so the P1 case must be clean with code 0."""
    case = ((p1_result or {}).get("cases") or {}).get(case_id) or {}
    return bool(case) and not case.get("failures") and (case.get("api") or {}).get("code") == 0


def cmd_derive_lf(args):
    """F<label>.<run> for every case of the block (R6): document_ids cases filtered, the others copied unchanged.
    No window is needed (host files only); every case must derive, else nothing is written and the command fails."""
    block, cases, out = open_phase(args, "lf", window=False)
    stores = preflight([block_pair(block, "L")], [block_pair(block, "F")])
    p1 = read_json(os.path.join(phase_dir(block, "p1"), "result.p1.json"), {})
    derived, records, problems = {}, {}, []
    for c in cases:
        lab = load_store(STORE_ROOT, block_store(block, "L"), c["id"])
        if lab is None:
            problems.append("%s/%s missing" % (block_store(block, "L"), c["id"]))
            continue
        entries, record = derive_filtered(lab["entries"], c)
        record["lab_case_refusal_free"] = lab_case_refusal_free(p1, c["id"])
        if record["document_ids"] and not record["lab_case_refusal_free"]:
            record["problems"].append("the P1 lab case had a failure or a gateway refusal; F is not valid")
        problems += ["%s: %s" % (c["id"], p) for p in record["problems"]]
        derived[c["id"]], records[c["id"]] = (lab, entries), record
    result = {"run": block["run"], "block": block["name"], "stores": stores, "derivation": records,
              "problems": problems, "ok": not problems}
    if not problems:
        for case_id, (lab, entries) in derived.items():
            qc.write_json_exclusive(qc.store_path(STORE_ROOT, block_store(block, "F"), case_id),
                                    {"case": case_id, "store": block_store(block, "F"), "server": "q1e-derive-lf",
                                     "derived_from": lab["store"], "entries": entries, "summary": lab.get("summary"),
                                     "derivation": records[case_id]})
    write_json(os.path.join(out, "result.lf.json"), result)
    print(json.dumps({"ok": result["ok"], "problems": problems[:20],
                      "x": {k: len(r["x"]) for k, r in records.items() if r["document_ids"]}}))
    return 0 if result["ok"] else 1


# ------------------------------------------------------------------------------------------------ P4 (gate d)
def cmd_p4(args):
    block, cases, out = open_phase(args, "p4")
    stores = preflight([block_pair(block, k) for k in ("L", "M", "F", "Pstartup")],
                       [block_pair(block, k) for k in ("T4L", "T4M") + P4_PROD_WRITES])
    stale = f_provenance(block, [c["id"] for c in cases])
    if stale:
        raise DriverAbort("F is not derived from the block's current L: %s" % stale)
    modes = p4_modes(block)

    def body():
        lab_out, prod_out = phase_dir(block, "p4-lab"), phase_dir(block, "p4-prod")
        os.makedirs(lab_out, exist_ok=True)          # the control log, the harness conf and ro's log go here first
        os.makedirs(prod_out, exist_ok=True)
        lab = Phase("p4-lab", docker_servers(os.path.join(lab_out, "control_calls.jsonl")), modes["lab"],
                    LabAPI().retrieve, lab_out).run([(c["id"], c["lab"]) for c in cases])
        lab_acceptance, lab_ok = phase_acceptance(lab_out, cases, lab, ("proxy", "model"))
        lab["acceptance"], lab["ok"] = lab_acceptance, lab_ok
        conf_text, env = prepare_prod(prod_out)
        secrets = prod_secrets()
        prod = prod_harness_phase("p4", block["run"], prod_out, cases, modes["prod_startup"], modes["prod"], secrets,
                                  conf_text, env)
        del secrets
        return {"run": block["run"], "block": block["name"], "lab": lab, "prod": prod, "stores": stores,
                "ok": lab["ok"] and prod["ok"], "cases": {},
                "run_failures": lab["run_failures"] + prod.get("run_failures", []),
                "aborted": lab["aborted"] or prod["aborted"]}
    return finish(out, "p4", snapshotted(out, body, rundir=block["rundir"]))


# ------------------------------------------------------------------------------------------------ F-Q-20 recompute
def p4_prod_result(block):
    """(path, result) of the production P4 run whose responses compare reads, chosen as block_phase_results chooses
    (fix round 1, R4): the windowed `p4_<T4L>/result.p4.json` `prod` section when T4P's label equals T4L's, else the
    prod-rerun `p4_<T4P>/prod/result.p4.json` at its top level."""
    paths = block_paths(block)
    if block["labels"]["T4P"] == block["labels"]["T4L"]:
        path = os.path.join(os.path.dirname(paths["p4_lab"]), "result.p4.json")
        return path, (read_json(path, {}) or {}).get("prod") or {}
    path = os.path.join(paths["p4_prod"], "result.p4.json")
    return path, read_json(path, {}) or {}


def fq20_job(block, cases, root=STORE_ROOT):
    """The recomputation job of one block (q1e_fq20_recompute.py): every highlight case's question and the chunks
    whose P4 highlight differs, with the P4 production phase's hash seed, seed_probe and oracle tree."""
    paths = block_paths(block)
    source, prod = p4_prod_result(block)
    job = {"seed": prod.get("hash_seed"), "seed_probe": prod.get("seed_probe"), "p4_result": source,
           "prod_tree_host": (prod.get("oracle") or {}).get("path"), "cases": {}}
    for c in cases:
        if not (c.get("lab") or {}).get("highlight"):
            continue
        lab = read_json(os.path.join(paths["p4_lab"], c["id"], "response.json"))
        prd = read_json(os.path.join(paths["p4_prod"], c["id"], "response.json"))
        if not lab or not prd:
            continue
        chunks = lambda r: (((r or {}).get("body") or {}).get("data") or {}).get("chunks") or []  # noqa: E731
        listed = []
        for d in gate_d(lab, prd)["diffs"]:
            m = re.fullmatch(r"chunks\[(\d+)\]\.highlight", d.get("field", ""))
            if m:
                a, b = chunks(lab)[int(m.group(1))], chunks(prd)[int(m.group(1))]
                listed.append({"id": a.get("id"), "content": a.get("content_with_weight", a.get("content")),
                               "lab": a.get("highlight"), "prod": b.get("highlight")})
        if listed:
            job["cases"][c["id"]] = {"question": (c.get("lab") or {}).get("question"), "chunks": listed}
    return job


def cmd_fq20_recompute(args):
    """F-Q-20 (plan v3 §2.3): recompute both sides' P4 highlights in the lab image (the production harness's
    interpreter), the lab from the live tree and production from the P4 oracle tree under the P4 hash seed; writes
    <p4-prod>/fq20_recompute.json for compare. Read-only on production (no production process is involved)."""
    index = load_index(args.index)
    block = block_of(index, args.block)
    check_cases_binding(block, args.cases)
    cases = block_cases(block, load_cases(args.cases))
    job = fq20_job(block, cases)
    out_path = os.path.join(block_paths(block)["p4_prod"], "fq20_recompute.json")
    if os.path.exists(out_path):
        raise DriverAbort("%s exists (never overwritten)" % out_path)
    if not job["cases"]:
        write_json(out_path, {"cases": {}, "note": "no highlight difference to recompute"})
        return 0
    if job["seed"] is None or job["seed_probe"] is None or not job["prod_tree_host"]:
        raise DriverAbort("the P4 production result lacks hash_seed, seed_probe or the oracle tree")
    job.update(lab_tree="/sidecar", prod_tree="/oracle")
    mounts = [(SIDECAR_DIR, "/sidecar"), (job.pop("prod_tree_host"), "/oracle"),
              (os.path.join(RUNTIME, "python"), "/lab-python"),
              (os.path.join(RUNTIME, "site-packages"), "/lab-python/lib/python3.13/site-packages"),
              (os.path.join(RUNTIME, "assets"), "/lab-assets"), (os.path.join(RUNTIME, "rag-res"), "/lab-assets/rag/res"),
              (os.path.join(SIDECAR_DIR, "vendor", "rag", "prompts"), "/lab-assets/rag/prompts"),
              (os.path.join(SIDECAR_DIR, "vendor", "conf"), "/lab-assets/conf"),
              (os.path.join(RUNTIME, "nltk-data"), "/lab-assets/ragflow_deps/nltk_data")]
    cmd = ["timeout", "3600", "docker", "run", "--rm", "-i", "--pull", "never", "--network", "none", "--read-only",
           "--tmpfs", "/tmp", "-w", "/sidecar", "--entrypoint", "/lab-python/bin/python"]
    for src, dst in mounts:
        cmd += ["-v", "%s:%s:ro" % (src, dst)]
    done = subprocess.run(cmd + [APP_IMAGE, "-B", "harness/q1e_fq20_recompute.py"], input=json.dumps(job).encode(),
                          capture_output=True)
    if done.returncode != 0:
        raise DriverAbort("fq20 recompute failed: %s" % done.stderr.decode(errors="replace")[-2000:])
    write_json(out_path, json.loads(done.stdout.decode()))
    return 0


# ------------------------------------------------------------------------------------------------ rerank determinism
def case_group(case):
    """The dataset group of a case (music, Psychology, TCM, or all for the three-dataset block)."""
    if case.get("group"):
        return case["group"]
    ids = (case.get("lab") or {}).get("dataset_ids") or []
    names = [n for n, kb in DATASETS.items() if kb in ids]
    return names[0] if len(names) == 1 else "all"


def probe_picks(root, model_store, cases):
    """q1e3_plan_v2.md minor 13: the first recorded rerank exchange of the first rerank-on case of each dataset group
    (music, Psychology, TCM, and the three-dataset block), in the cases' order."""
    picks, seen = [], set()
    for c in cases:
        group = case_group(c)
        if not c["rerank"] or group in seen:
            continue
        doc = load_store(root, model_store, c["id"])
        entry = next((e for e in (doc or {}).get("entries", []) if e["class"] == "rerank"), None)
        if entry is not None:
            picks.append((c["id"], entry))
            seen.add(group)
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
    block, cases, out = open_phase(args, "probe")
    stores = preflight([block_pair(block, "M")], [block_pair(block, "D")])
    picks = probe_picks(STORE_ROOT, block_store(block, "M"), cases)
    if not picks:
        raise DriverAbort("no recorded rerank request in %s for the block's rerank-on cases" % block_store(block, "M"))

    def body():
        host = model_host_server(out)
        try:
            host.start()
            result = Phase("probe-rerank", {"host": host.server},
                           {"host": {"rerank": {"mode": "record", "write": block_store(block, "D")}}},
                           send_twice(HOST_PORTS["rerank"]), out,
                           case_check=lambda r: [] if r.get("http") == 200 else ["probe sends failed %s"
                                                                                % r.get("statuses")]).run(picks)
        finally:
            host.stop()
        result["determinism"] = rerank_determinism(STORE_ROOT, block_store(block, "D"), block_store(block, "M"),
                                                   [k for k, _ in picks])
        result["ok"] = result["ok"] and all(v.get("sent_twice") for v in result["determinism"].values())
        result.update(run=block["run"], block=block["name"], stores=stores,
                      picks={k: case_group(next(c for c in cases if c["id"] == k)) for k, _ in picks})
        return result
    return finish(out, "probe_rerank", snapshotted(out, body, rundir=block["rundir"]))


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


def rerank_determinism(root, probe_store, model_store, case_ids):
    """Per probe case: the two answers of <D>/<k> compared (bytes and scores), and each against M's answer."""
    out = {}
    for k in case_ids:
        d = load_store(root, probe_store, k) or {"entries": []}
        m = load_store(root, model_store, k) or {"entries": []}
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


def proof_path(rundir, which, label=None):
    """proof_<label>_<which>.json (labelled proof files, q1e3_plan_v2.md major 9), or proof_<which>.json."""
    return os.path.join(rundir, "proof_%s_%s.json" % (label, which) if label else "proof_%s.json" % which)


def cmd_proof(args, proof=proof_doc, idle_check=None):
    label = getattr(args, "label", None)
    if label and not LABEL.match(label):
        sys.exit("bad proof label %r" % label)
    out = proof_path(args.rundir, args.which, label)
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
        before = read_json(proof_path(args.rundir, "before", label))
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
    tightened in fix round 3: downstream of a (b)/(c) difference); `failed` otherwise, and always with equal inputs.
    Bodies compare as recorded (PB-3 remedy B: the lab sends production's bodies byte for byte)."""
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
    elif pairs and all(p["attribution"] in ("downstream", "downstream_pb3_s16") for p in pairs):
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
    # PB-3 (v3 V2-3, V2-6): the lab-only zero-hit document scrolls leave the multiset first.
    s16_rows, lab_idx = pb.pb3_s16(lab_seq, prod_seq, lab_idx)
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
    return pairs + s16_rows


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
            flags.append({"flag": "count", "call": paths.get(key), "p1": counts["p1"][key], "p2": counts["p2"][key],
                          "key": key})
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


def tie_runs(points):
    """Maximal runs of equal score (parsed float equality): [(score, start, [ids])]."""
    runs = []
    for i, (pid, score) in enumerate(points):
        if runs and runs[-1][0] == score:
            runs[-1][2].append(pid)
        else:
            runs.append((score, i, [pid]))
    return runs


def tie_order_equal(pa, pb):
    """The criteria's set rule for exact ties (operator ruling 2026-10-13, q1e3_plan_v2_3.md ruling 2): the runs of
    equal score have the same score sequence and the same position ranges, and each run the same id set; the order
    inside a run is free. Returns the number of reordered runs, or None when the answers differ otherwise."""
    ra, rb = tie_runs(pa), tie_runs(pb)
    if len(ra) != len(rb):
        return None
    reordered = 0
    for (sa, ia, ida), (sb, ib, idb) in zip(ra, rb):
        if sa != sb or ia != ib or len(ida) != len(idb) or sorted(ida, key=str) != sorted(idb, key=str):
            return None
        reordered += ida != idb
    return reordered


def boundary_tie(pa, pb, limit):
    """The boundary rule (operator ruling 2026-10-17, criteria gate_b.boundary_tie = last_run_at_limit): both answers
    hold exactly `limit` points, every run of equal score before the last compares as under the set rule
    (tie_order_equal), the last runs have the same score, start and length, and only ids inside that last run differ.
    Returns {score, only_lab, only_prod} or None."""
    if not isinstance(limit, int) or isinstance(limit, bool) or len(pa) != limit or len(pb) != limit or not pa:
        return None
    ra, rb = tie_runs(pa), tie_runs(pb)
    if len(ra) != len(rb) or tie_order_equal(pa[:ra[-1][1]], pb[:rb[-1][1]]) is None:
        return None
    (sa, ia, ida), (sb, ib, idb) = ra[-1], rb[-1]
    if sa != sb or ia != ib or len(ida) != len(idb) or sorted(ida, key=str) == sorted(idb, key=str):
        return None
    return {"score": sa, "only_lab": sorted(set(ida) - set(idb), key=str),
            "only_prod": sorted(set(idb) - set(ida), key=str)}


def gate_bc(xl_entries, xp_entries, stages, tie_order="exact", boundary=None):
    """Per stage (in send order): the exact answers of both sides, paired by request key (the n-th send of a key with
    the n-th recorded entry of that key on each side), compared by ids and scores. A stage without a 2xx answer on a
    side is failed; an unparsable or result-less answer is failed; two empty answers are vacuous. `tie_order` comes
    from the criteria (`gate_b.exact_tie_order`): "set" passes answers that differ only in the order inside runs of
    bit-identical scores (tie_order_equal), recording `tie_groups_reordered`. With `boundary` = "last_run_at_limit"
    (criteria gate_b.boundary_tie; set rule only) a different membership of the last tie run at the stage's limit
    passes (boundary_tie), recording `boundary_tie_members`. A text_dense row carries production's PB-3 audit note."""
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
        if stage["stage"] == "text_dense" and b is not None:
            row["pb3_exclusion"] = b.get("pb3_exclusion")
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
        elif tie_order == "set" and tie_order_equal(pa, pb) is not None:
            row.update(outcome="passed", tie_groups_reordered=tie_order_equal(pa, pb),
                       reason="order differs only inside runs of bit-identical scores (criteria "
                              "gate_b.exact_tie_order = set)")
        elif tie_order == "set" and boundary == "last_run_at_limit" and stage["gate"] == "b" and \
                boundary_tie(pa, pb, stage["body"].get("limit")) is not None:
            row.update(outcome="passed", boundary_tie_members=boundary_tie(pa, pb, stage["body"].get("limit")),
                       reason="tie membership at the limit (operator ruling 2026-10-17, criteria "
                              "gate_b.boundary_tie = last_run_at_limit)")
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


EXERCISED_OUTCOMES = ("passed", "failed", "vacuous", "downstream", "recorded_drift", "asserted_deviation")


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


def vector_evidence(doc):
    """{(case, stage, collection): {id: status}} from a gate-c-vectors document (compare keys it by the document's
    run and gives a block only its own run's evidence)."""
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


def block_paths(block):
    """Where a block's phases keep the files compare reads (block_layout gives the acceptance inputs)."""
    p4_lab, p4_prod = phase_dir(block, "p4-lab"), phase_dir(block, "p4-prod")
    return {"p1": phase_dir(block, "p1"), "p2": phase_dir(block, "p2"),
            "p3": os.path.dirname(phase_dir(block, "p3-lab")), "p4_lab": p4_lab, "p4_prod": p4_prod,
            "probe": phase_dir(block, "probe"), "lf": phase_dir(block, "lf")}


def split_at_s25(entries):
    """(through, after): the entries up to and including the last S25 by-id fetch, and the ones after it. Without
    an S25 fetch everything is `through`."""
    last = max((i for i, e in enumerate(entries) if e.get("method") == "POST" and S25_PATH.match(e.get("path", ""))),
               default=None)
    return (entries, []) if last is None else (entries[:last + 1], entries[last + 1:])


def fq16_drift_rows(lab_after, prod_after, x):
    """q1e3_plan_v2_2.md: every gated body difference after the S25 fetch of a document_ids case, listed with the
    dropped set X and the differing values. A drift row is never a gate outcome: never passed, never failed."""
    lab, prod = qdrant_bodies(lab_after), qdrant_bodies(prod_after)
    only_lab, only_prod = lab - prod, prod - lab
    rows = []
    seq_l, seq_p = gated_sequence(lab_after), gated_sequence(prod_after)
    left_l, left_p = dict(only_lab), dict(only_prod)
    pick_l, pick_p = [], []
    for seq, left, picked in ((seq_l, left_l, pick_l), (seq_p, left_p, pick_p)):
        for e in seq:
            key = (e["method"], e["path"], e["request"])
            if left.get(key, 0) > 0:
                left[key] -= 1
                picked.append(e)
    by_path = {}
    for side, picked in (("lab", pick_l), ("prod", pick_p)):
        for e in picked:
            by_path.setdefault(e["path"], {"lab": [], "prod": []})[side].append(e)
    for path, sides in sorted(by_path.items()):
        for n in range(max(len(sides["lab"]), len(sides["prod"]))):
            a = sides["lab"][n] if n < len(sides["lab"]) else None
            b = sides["prod"][n] if n < len(sides["prod"]) else None
            diff = body_difference(json.loads(a["request"]), json.loads(b["request"])) if a and b else None
            rows.append({"path": path, "lab": a is not None, "prod": b is not None, "x": list(x),
                         "differing_values": {"lab": sorted(diff["a"]), "prod": sorted(diff["b"]),
                                              "reordered": diff["reordered"]} if diff else None})
    return rows


def response_doc_ids(response):
    """Every doc id an API response names: chunks[].document_id and doc_aggs[].doc_id."""
    body = (response or {}).get("body") if isinstance((response or {}).get("body"), dict) else {}
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    ids = {c.get("document_id") for c in data.get("chunks") or [] if isinstance(c, dict)}
    ids |= {a.get("doc_id") for a in data.get("doc_aggs") or [] if isinstance(a, dict)}
    return {i for i in ids if i}


def fq16_row(case, x, lab_responses, lf_gate):
    """The F-Q-16 deviation row of one document_ids case (q1e3_plan_v2_2.md): failed when a lab API response names a
    document outside the case's document_ids or the P4 F gate did not pass in full; unexercised when X (the S25
    points F removed) is empty; asserted_deviation otherwise."""
    docs = set(case_document_ids(case) or [])
    leaked = sorted({i for r in lab_responses for i in response_doc_ids(r)} - docs)
    row = {"case": case["id"], "x": list(x), "lab_out_of_subset": leaked, "lf_gate": lf_gate}
    if leaked:
        return dict(row, outcome="failed", reason="the lab API response names documents outside document_ids")
    if not lf_gate.get("passed"):
        return dict(row, outcome="failed", reason="the P4 F gate did not pass in full: %s" % lf_gate.get("failed"))
    if not x:
        return dict(row, outcome="unexercised", reason="X is empty: no S25 neighbour outside the subset was recorded")
    return dict(row, outcome="asserted_deviation",
                reason="the lab dropped %d out-of-subset S25 neighbour(s); production replaying F matched in full"
                       % len(x))


def f_provenance(block, case_ids, root=STORE_ROOT):
    """v2.3 (finding 10): {case: problem} where the block's F store was not derived from its current L store."""
    out = {}
    for k in case_ids:
        doc = load_store(root, block_store(block, "F"), k)
        if doc is not None and doc.get("derived_from") != block_store(block, "L"):
            out[k] = "F %s/%s was derived from %s, not %s" % (block_store(block, "F"), k, doc.get("derived_from"),
                                                              block_store(block, "L"))
    return out


def compare_block(block, cases, root=STORE_ROOT, vectors=None, tie_order="exact", graph_datasets=None,
                  boundary=None):
    """Every gate row of one block's cases, read from the block's own stores and phase directories."""
    paths = block_paths(block)
    s = {k: block_store(block, k) for k in ("L", "P", "M", "R", "XL", "XP", "F", "T4L", "T4M", "T4P", "T4H")}
    p3_result = read_json(os.path.join(paths["p3"], "result.p3.json"), {}) or {}
    universe_rec = (p3_result.get("universe") or {}).get("record")
    has_id = universe_ids(read_json(os.path.join(REPO, universe_rec))) if universe_rec else {}
    # PB-3: the selection P3's production proxy excluded (R4 recomputes every forwarded body from it)
    selection, selection_problem = None, None
    sel_rec = p3_result.get("pb3_selection")
    if sel_rec:
        try:
            selection = pb.pb3_selection_load(os.path.join(REPO, sel_rec["path"]), sel_rec["sha256"])
        except (pb.SelectionError, KeyError, TypeError) as err:
            selection_problem = "the P3 selection record does not load: %s" % err
    sel_ids = selection["ids"] if selection else None
    gates = {"a_qdrant": [], "a_qdrant_p4": [], "a_encode": [], "b": [], "c": [], "d": [], "rerank_transcript_d": [],
             "s24_scope": []}
    out = {"gates": gates, "v3": {}, "drift_text": {}, "drift_recall": {}, "deviations_index": [], "exact_drift": [],
           "fq16": [], "fq16_drift": {}, "stages": {}, "x": {}, "fq19": [], "fq20": [], "fq21": []}
    provenance = f_provenance(block, [c["id"] for c in cases], root)
    # F-Q-20: the seed-pinned recomputation of the P4 highlights (fq20-recompute, lab image), one document per block
    recompute = read_json(os.path.join(paths["p4_prod"], "fq20_recompute.json"), {}) or {}
    for c in cases:
        k = c["id"]
        lab_l, prod_p = store_entries(root, s["L"], k), store_entries(root, s["P"], k)
        stages = case_stages(lab_l, has_id)
        out["stages"][k] = stages
        gates["s24_scope"].append(s24_scope_row(k, lab_l, prod_p, graph_datasets))
        docs = case_document_ids(c)
        x = derive_filtered(lab_l, c)[1]["x"] if docs else []
        if docs:
            out["x"][k] = x
        gated_l, gated_p = (split_at_s25(lab_l)[0], split_at_s25(prod_p)[0]) if docs else (lab_l, prod_p)
        if lab_l and prod_p:
            gates["a_qdrant"].append(dict(gate_a_qdrant(gated_l, gated_p), case=k))
            if docs:
                out["fq16_drift"][k] = fq16_drift_rows(split_at_s25(lab_l)[1], split_at_s25(prod_p)[1], x)
        else:
            gates["a_qdrant"].append({"case": k, "outcome": "unexercised", "reason": "L or P store missing"})
        t4l, t4p = store_entries(root, s["T4L"], k), store_entries(root, s["T4P"], k)
        p4_row = dict(gate_a_qdrant(t4l, t4p), case=k) if t4l and t4p else \
            {"case": k, "outcome": "unexercised", "reason": "T4L or T4P store missing"}
        gates["a_qdrant_p4"].append(p4_row)      # P4: both sides fed L's (production: F's) answers: gated fully
        a_row = gates["a_qdrant"][-1]
        if a_row.get("outcome") == "downstream" and p4_row.get("outcome") != "passed":
            # q1e3_plan_v2.md major 12: a downstream body without a P4 a_qdrant_p4 pass is a failure
            a_row.update(outcome="failed", reason="downstream in P2, but the P4 a_qdrant_p4 row is %s"
                         % p4_row.get("outcome"))
        host_end = read_json(os.path.join(paths["p2"], k, "end.host.json"), {})
        if host_end:
            row = gate_a_encode(store_entries(root, s["M"], k), host_end)
            gates["a_encode"].append(dict(row, case=k, outcome="passed" if row["equal"] else "failed"))
        else:
            gates["a_encode"].append({"case": k, "outcome": "unexercised", "reason": "P2 host end(k) missing"})
        p1_end = read_json(os.path.join(paths["p1"], k, "end.proxy.json"))
        p2_end = read_json(os.path.join(paths["p2"], k, "end.ro.json"))
        out["v3"][k] = v3_flags(p1_end, p2_end) if p1_end and p2_end else \
            [{"flag": "unavailable"}]
        xl, xp = store_entries(root, s["XL"], k), store_entries(root, s["XP"], k)
        p3_ran = load_store(root, s["XL"], k) is not None or load_store(root, s["XP"], k) is not None
        rows = gate_bc(xl, xp, stages, tie_order, boundary) if p3_ran else \
            [{"stage": st["stage"], "gate": st["gate"], "collection": st["collection"], "outcome": "unexercised",
              "reason": "P3 stores missing"} for st in stages]
        for i, row in enumerate(rows):
            row["case"] = k
            if row["gate"] == "c":
                row = rows[i] = gate_c_ruling(row, vectors)
            if row["gate"] in ("b", "c"):
                gates[row["gate"]].append(row)
            else:                                   # text sparse alone (R4 drift) and unclassified structures
                out["exact_drift"].append(row)
        out["drift_text"][k] = text_drift(lab_l, prod_p)
        out["drift_recall"][k] = {"lab": recall_live_vs_exact(lab_l, xl, stages),
                                  "prod": recall_live_vs_exact(prod_p, xp, stages)}
        lab_resp = read_json(os.path.join(paths["p4_lab"], k, "response.json"))
        prod_resp = read_json(os.path.join(paths["p4_prod"], k, "response.json"))
        replay = p4_replay_failures(paths["p4_lab"], paths["p4_prod"], k)
        if lab_resp and prod_resp:
            row = gate_d(lab_resp, prod_resp)
            if replay:
                row["equal"] = False
                row["diffs"].insert(0, {"field": "replay", "failures": replay})
            if k in provenance:
                row["equal"] = False
                row["diffs"].insert(0, {"field": "F.derived_from", "problem": provenance[k]})
            gates["d"].append(dict(row, case=k, outcome="passed" if row["equal"] else "failed"))
        else:
            gates["d"].append({"case": k, "outcome": "unexercised", "reason": "P4 responses missing"})
        t4m, t4h = store_entries(root, s["T4M"], k), store_entries(root, s["T4H"], k)
        transcript = None
        if c["rerank"]:
            row = rerank_transcript(t4m, t4h) if (t4m or t4h) else None
            transcript = dict(row, case=k, outcome="passed" if row["equal"] and row["lab"] else "failed") if row else \
                {"case": k, "outcome": "unexercised", "reason": "T4 stores missing"}
            gates["rerank_transcript_d"].append(transcript)
            out["fq19"].append(pb.fq19_row(k, t4h or [], t4m or [], gates["d"][-1], transcript))
        r4 = pb.pb3_r4(xl, xp, sel_ids) if p3_ran else None
        if r4 is not None and selection_problem:
            r4["problems"].insert(0, selection_problem)
        out["fq21"].append(pb.fq21_row(k, pb.pb3_answers(lab_l, prod_p, sel_ids) if lab_l and prod_p else None,
                                       pb.pb3_answers(t4l, t4p, sel_ids) if t4l and t4p else None, r4,
                                       [r for r in rows if r["stage"] == "text_dense"]))
        if (c.get("lab") or {}).get("highlight") and gates["d"][-1].get("outcome") != "unexercised":
            fq20 = pb.fq20_row(k, gates["d"][-1], lab_resp, prod_resp, (recompute.get("cases") or {}).get(k))
            out["fq20"].append(fq20)
            if fq20["outcome"] == "asserted_deviation":
                gates["d"][-1].update(outcome="asserted_deviation", deviation="F-Q-20")
        if docs:
            parts = {"d": gates["d"][-1]["outcome"], "a_qdrant_p4": p4_row["outcome"]}
            if transcript is not None:
                parts["rerank_transcript"] = transcript["outcome"]
            lf_gate = {"passed": all(v == "passed" for v in parts.values()),
                       "failed": sorted(n for n, v in parts.items() if v != "passed"), "parts": parts}
            p1_resp = read_json(os.path.join(paths["p1"], k, "response.json"))
            out["fq16"].append(fq16_row(c, x, [r for r in (p1_resp, lab_resp) if r], lf_gate))
        canned = [e["path"] for e in prod_p if e.get("source") == "canned" and e["path"].endswith("/index")]
        lab_info, prod_info = {}, {}
        for entries, info in ((lab_l, lab_info), (prod_p, prod_info)):
            for e in entries:
                if e["method"] == "GET" and re.match(r"^/collections/[A-Za-z0-9_-]+$", e["path"]):
                    info[e["path"]] = info.get(e["path"], 0) + 1
        out["deviations_index"].append({"case": k, "prod_canned_index_puts": canned,
                                        "lab_collection_info_gets": lab_info, "prod_collection_info_gets": prod_info,
                                        "holds": all(lab_info.get(p[:-len("/index")], 0) >= prod_info.get(
                                            p[:-len("/index")], 0) + 1 for p in canned)})
    return out


def v3_explained(case, flags, x, a_row, drift_rows):
    """Labels each V3 count flag of a case: `fq16_consequence` (the lab-only legacy vision `exists` GET a dropped S25
    id causes, R10), `pb3_s16` (the lab-only zero-hit document scroll gate (a) attributed to PB-3, downstream_pb3_s16),
    `body_difference` (the key of a gated body that differs between the sides: gate (a) downstream or fq16_drift), or
    `unexplained`. Every non-count flag is `unexplained`."""
    legacy = "GET /collections/%s_vision/exists" % TEXT_COLLECTION
    # the attributed S16 scrolls are labelled by key below, never by path (re-review F2)
    differing = {"%s %s" % ("POST", p["path"]) for p in (a_row or {}).get("differing_pairs") or []
                 if p.get("attribution") != "downstream_pb3_s16"} | \
        {"POST %s" % r["path"] for r in drift_rows or []}
    # fix round 1 (R6): only the request keys of the attributed scrolls, and no more extra calls than scrolls
    from collections import Counter
    s16 = Counter(p.get("lab_key") for p in (a_row or {}).get("differing_pairs") or []
                  if p.get("attribution") == "downstream_pb3_s16")
    out = []
    for f in flags:
        if f.get("flag") == "count" and f.get("call") == legacy and x and f.get("p1", 0) > f.get("p2", 0):
            out.append(dict(f, label="fq16_consequence"))
        elif f.get("flag") == "count" and f.get("key") in s16 and \
                0 < f.get("p1", 0) - f.get("p2", 0) <= s16[f.get("key")]:
            # PB-3 (v3 V2-3): the lab's zero-hit document scroll, attributed by gate (a)
            out.append(dict(f, label="pb3_s16"))
        elif f.get("flag") == "count" and f.get("call") in differing:
            out.append(dict(f, label="body_difference"))
        elif f.get("flag") == "unavailable":
            out.append(dict(f, label="unavailable"))
        else:
            out.append(dict(f, label="unexplained"))
    return out


def prodbug_deviation_row(name, case_rows):
    """One lab-fix deviation row (plan v3): failed if any case failed, incomparable if any case is (F-Q-19 V2-2),
    asserted_deviation if any case asserted it, else passed (all cases equal) or unexercised."""
    counts = {}
    for r in case_rows:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    for outcome in ("failed", "incomparable", "asserted_deviation", "passed"):
        if counts.get(outcome):
            break
    else:
        outcome = "unexercised"
    return {"row": name, "outcome": outcome, "per_outcome": counts,
            "cases": [r for r in case_rows if r["outcome"] not in ("unexercised", "passed")],
            "reason": None if case_rows else "no case compared"}


def deviation_rows(cases, merged, usage, lab_digest, pre_p1, env_record, step0):
    """Every deviation row computed from evidence (q1e3_plan_v2.md blocker 3, v2.1 N10): asserted_deviation, passed,
    failed, unexercised (with the missing condition) or vacuous."""
    rows = []
    idx = merged["deviations_index"]
    rows.append({"row": "index exchange (production PUT .../index canned by ro; the lab gateway sends a "
                        "collection-info GET)",
                 "outcome": ("asserted_deviation" if all(d["holds"] for d in idx) else "failed") if idx
                 else "unexercised", "evidence": idx if idx else "no case compared"})
    a_rows = [r for r in merged["gates"]["a_qdrant"] if r.get("outcome") != "unexercised"]
    rows.append({"row": "no query-body rewrite by the gateway",
                 "outcome": ("passed" if all((r.get("per_route") or {}).get("query") is True for r in a_rows)
                             else "failed") if a_rows else "unexercised",
                 "reason": None if a_rows else "no P2 gate (a) row",
                 "evidence": "gate (a) per route `query` (bodies up to the S25 fetch on document_ids cases)"})
    if usage is None:
        rows.append({"row": "usage writes", "outcome": "vacuous", "reason": "harness usage evidence incomplete"})
    else:
        lab_ok = lab_digest.get("equal") if lab_digest else None
        rows.append({"row": "usage writes (provider-instance path: production 0, lab 0)",
                     "outcome": "passed" if usage["calls"] == 0 and lab_ok else ("vacuous" if lab_ok is None
                                                                               else "failed"),
                     "harness_usage_calls": usage["calls"], "harness_usage_sites": usage["sites"],
                     "lab_d_after_equals_d_before": lab_ok,
                     "reason": "the provider-instance config carries no id (tenant_model_service.py:580-607), so "
                               "llm_service.py:313 never writes"})
    fq = merged["fq16"]
    counts = {}
    for r in fq:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    outcome = "unexercised" if not fq else ("failed" if counts.get("failed") else
                                            ("asserted_deviation" if counts.get("asserted_deviation")
                                             else "unexercised"))
    rows.append({"row": "F-Q-16 (S25 answers under document_ids)", "outcome": outcome, "per_outcome": counts,
                 "cases": fq, "reason": None if fq else "no document_ids case compared"})
    for key, name in (("fq19", "F-Q-19 image refusal (PB-1)"), ("fq20", "F-Q-20 synonym order (PB-2)"),
                      ("fq21", "F-Q-21 PB-3 index-time (remedy B)")):
        rows.append(prodbug_deviation_row(name, merged.get(key) or []))
    legacy = sorted(c["id"] for c in cases if is_legacy_ref((c.get("lab") or {}).get("rerank_id"))
                    or is_legacy_ref((c.get("prod") or {}).get("rerank_id")))
    rows.append({"row": "legacy rerank_id refusal", "outcome": "failed" if legacy else "unexercised",
                 "reason": "no case carries a legacy (integer tenant_llm) rerank_id: no dialog uses one"
                 if not legacy else "a legacy ref is in the cases: %s" % legacy})
    by_name = sorted(c["id"] for c in cases if (c.get("lab") or {}).get("rerank_id")
                     and "@" not in str(c["lab"]["rerank_id"]) and not is_legacy_ref(c["lab"]["rerank_id"]))
    rows.append({"row": "by-name refusals (Q1-d goldens)", "outcome": "unexercised" if not by_name else "failed",
                 "reason": "no case carries a by-name model ref; the Q1-d goldens cover the refusals"
                 if not by_name else "by-name refs in the cases: %s" % by_name})
    models = sorted({str((v.get("prod") or {}).get("vision_retrieval_id")) for v in
                     ((step0 or {}).get("structures") or {}).get("per_dataset", {}).values()})
    multi = [c["id"] for c in cases if len((c.get("lab") or {}).get("dataset_ids") or []) > 1]
    rows.append({"row": "F-Q-4 (mirrored)",
                 "outcome": "unexercised" if len(models) <= 1 or not multi else "vacuous",
                 "reason": "one vision model on every dataset (%s)" % models if len(models) <= 1 else
                 ("no multi-dataset case" if not multi else "evaluated by the gate rows of %s" % multi)})
    keyed = (pre_p1 or {}).get("deviation_needs_key")
    rows.append({"row": "reranker needs_key (operator ruling 2026-10-12; instance %s)" % PROD_RERANK_INSTANCE_ID,
                 "outcome": ("asserted_deviation" if keyed.get("production") and not keyed.get("lab") else "passed")
                 if keyed else "unexercised", "values": keyed,
                 "reason": None if keyed else "no pre_p1_check.json for the run"})
    v3 = merged["v3_labelled"]
    unexplained = {k: [f for f in fl if f["label"] == "unexplained"] for k, fl in v3.items()}
    flagged = {k: fl for k, fl in v3.items() if fl}
    rows.append({"row": "Qdrant client timeout 10 s (production) vs 60 s (lab worker), V3",
                 "outcome": "vacuous" if not v3 else ("failed" if any(unexplained.values()) else
                                                      ("asserted_deviation" if flagged else "passed")),
                 "flags": flagged})
    mirror = (env_record or {}).get("names_read_by_vendor_and_set_in_production") or {}
    rows.append({"row": "RAGFLOW_SYMBOL_MAP_PATHS not mirrored",
                 "outcome": ("asserted_deviation" if "RAGFLOW_SYMBOL_MAP_PATHS" in mirror else "passed")
                 if env_record else "unexercised", "decision": mirror.get("RAGFLOW_SYMBOL_MAP_PATHS")})
    return rows


def is_legacy_ref(ref):
    return ref is not None and re.match(r"^\d+$", str(ref)) is not None


def criteria_value(rules, key, default):
    """A dotted key of the effective criteria (nested dicts, or a flat dotted key written by an amendment)."""
    if key in (rules or {}):
        return rules[key]
    node = rules or {}
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


PHASE_RESULT_FILES = {"p1": "result.p1.json", "p2": "result.p2.json", "p3": "result.p3.json", "lf": "result.lf.json",
                      "probe": "result.probe_rerank.json"}


def phase_result_row(path, side=None, gated=True):
    """One phase result as the row the verdict and the acceptance read (fix round 3, review_q1e3_fix2.md findings 1
    and 2): `ok`, `aborted`, the data gate's `before` and `after` problems and `pass` (ok true, not aborted, both gate
    lists empty; `gated` False for derive-lf, which runs under no snapshot). `side` reads the lab or prod side of a
    windowed P4 result for ok/aborted and keeps the result's own data gate; a result that aborted before its sides ran
    has none, and its own ok/aborted are read."""
    doc = read_json(path) or {}
    body = (doc.get(side) or {}) if side else doc
    gate = doc.get("data_gate") if isinstance(doc.get("data_gate"), dict) else {}
    row = {"result": os.path.relpath(path, REPO), "ok": None, "aborted": "result missing",
           "data_gate_before": None, "data_gate_after": None}
    if doc:
        row.update({"ok": body.get("ok") if body else doc.get("ok"),
                    "aborted": body.get("aborted") if body else doc.get("aborted"),
                    "data_gate_before": gate.get("before"), "data_gate_after": gate.get("after")})
    gate_clean = (row["data_gate_before"] == [] and row["data_gate_after"] == []) if gated else \
        not row["data_gate_before"] and not row["data_gate_after"]
    row["pass"] = row["ok"] is True and not row["aborted"] and gate_clean
    return row


def block_phase_results(block, cases=None):
    """Every phase result the block's compared stores depend on (fix round 3): P1, P2, P3, derive-lf, P4 and the
    probe, each a phase_result_row. When T4P's label differs from T4L's (`blocks relabel --phase p4-prod` and a
    prod-rerun) the windowed P4 `p4_<T4L>/result.p4.json` is read as `p4_lab` (its lab side, with its own data gate)
    and the rerun `p4_<T4P>/prod/result.p4.json` as `p4_prod`; otherwise the windowed result is `p4`. The probe
    refuses a block without a rerank-on case (no pick): with the block's `cases` known, a missing probe result
    passes vacuously for such a block only (`unexercised`)."""
    paths = block_paths(block)
    rows = {phase: phase_result_row(os.path.join(paths[phase], name), gated=phase != "lf")
            for phase, name in PHASE_RESULT_FILES.items()}
    if cases is not None and rows["probe"]["aborted"] == "result missing" and rows["probe"]["ok"] is None \
            and not any(c.get("rerank") for c in cases):
        rows["probe"] = dict(rows["probe"], aborted=None, unexercised="no rerank-on case in the block: no probe",
                             **{"pass": True})
    windowed = os.path.join(os.path.dirname(paths["p4_lab"]), "result.p4.json")
    if block["labels"]["T4P"] == block["labels"]["T4L"]:
        rows["p4"] = phase_result_row(windowed)
    else:
        rows["p4_lab"] = phase_result_row(windowed, side="lab")
        rows["p4_prod"] = phase_result_row(os.path.join(paths["p4_prod"], "result.p4.json"))
    return rows


def phases_pass(rows):
    return bool(rows) and all(r["pass"] for r in rows.values())


RELATION_SCROLL = re.compile(r"^/collections/[A-Za-z0-9_-]+/points/scroll$")


def relation_scroll_kbs(entries):
    """The kb_ids of every S24 relation scroll (knowledge_graph_kwd relation) in a store's entries."""
    out = []
    for e in entries:
        if e.get("method") != "POST" or not RELATION_SCROLL.match(e.get("path", "")) or \
                e["path"].split("/")[2].endswith("_vision"):
            continue
        try:
            must = (json.loads(e["request"]).get("filter") or {}).get("must") or []
        except (ValueError, AttributeError):
            continue
        if not any(c.get("key") == "knowledge_graph_kwd" and "relation" in ((c.get("match") or {}).get("any") or
                                                                           [(c.get("match") or {}).get("value")])
                   for c in must if isinstance(c, dict)):
            continue
        kbs = set()
        for c in must:
            if isinstance(c, dict) and c.get("key") == "kb_id":
                m = c.get("match") or {}
                kbs |= set(m.get("any") or ([m["value"]] if "value" in m else []))
        out.append(sorted(kbs))
    return out


def s24_scope_row(case_id, lab_entries, prod_entries, datasets):
    """Fix round 2 (finding 7): every L/P relation scroll must stay inside the run's graph-row gate datasets (the
    rows S24 reads were gated equal only there); a case without one is unexercised. `datasets` None: the run's data
    gates predate the graph-row gate, so a relation scroll cannot be judged and fails."""
    scrolls = {"lab": relation_scroll_kbs(lab_entries), "prod": relation_scroll_kbs(prod_entries)}
    row = {"case": case_id, "relation_scrolls": scrolls, "datasets": datasets}
    if not scrolls["lab"] and not scrolls["prod"]:
        return dict(row, outcome="unexercised", reason="no S24 relation scroll")
    if datasets is None:
        return dict(row, outcome="failed", reason="the run's data gates carry no graph-row gate")
    outside = sorted({kb for side in scrolls.values() for kbs in side for kb in kbs if kb not in datasets})
    if outside:
        return dict(row, outcome="failed", outside=outside,
                    reason="a relation scroll reads graph rows of datasets the graph-row gate did not cover")
    return dict(row, outcome="passed")


def coverage_rows(case):
    """The rows of a cases.json case no compared block holds (v2.3 finding 2)."""
    row = {"case": case["id"], "outcome": "unexercised", "reason": "no block", "block": None}
    names = ["a_qdrant", "a_qdrant_p4", "a_encode", "d", "b", "c", "s24_scope"] + (["rerank_transcript_d"]
                                                                                   if case.get("rerank")
                                                                       else [])
    return {name: dict(row) for name in names}


def compare(index, cases, root=STORE_ROOT, vectors_doc=None, names=None, step0=None, rules=None):
    """Gates (a)-(d) over the authoritative blocks (each case read from its own block's stores and directories),
    F-Q-16 and its post-S25 drift, drift, the V3 flags, the deviation table, and per run the proof pair and the
    acceptance conditions of every block."""
    blocks = authoritative_blocks(index, names)
    by_id = {c["id"]: c for c in cases}
    tie_order = criteria_value(rules, "gate_b.exact_tie_order", "exact")
    boundary = criteria_value(rules, "gate_b.boundary_tie", None)
    vectors = {}
    for doc in (vectors_doc if isinstance(vectors_doc, list) else [vectors_doc] if vectors_doc else []):
        for key, value in vector_evidence(doc).items():
            vectors[(doc.get("run"),) + key] = value
    merged = {"gates": {}, "v3": {}, "v3_labelled": {}, "drift_text": {}, "drift_recall": {}, "deviations_index": [],
              "exact_drift": [], "fq16": [], "fq16_drift": {}, "x": {}, "fq19": [], "fq20": [], "fq21": []}
    present, per_block, det, usage_parts, runs = set(), {}, {}, [], {}
    for block in blocks:
        bcases = block_cases(block, cases)
        own = {k[1:]: v for k, v in vectors.items() if k[0] == block["run"]}   # only this run's vector evidence
        run_gates = read_json(os.path.join(block["rundir"], "data_gates.json")) or {}
        graph = (run_gates.get("graph_gate") or {}).get("datasets")
        part = compare_block(block, bcases, root, own or None, tie_order, graph, boundary)
        for name, rows in part["gates"].items():
            merged["gates"].setdefault(name, []).extend(dict(r, block=block["name"]) for r in rows)
        for key in ("v3", "drift_text", "drift_recall", "fq16_drift", "x"):
            merged[key].update(part[key])
        merged["deviations_index"] += part["deviations_index"]
        merged["exact_drift"] += part["exact_drift"]
        merged["fq16"] += part["fq16"]
        for key in ("fq19", "fq20", "fq21"):
            merged[key] += [dict(r, block=block["name"]) for r in part[key]]
        for k, flags in part["v3"].items():
            a_row = next((r for r in part["gates"]["a_qdrant"] if r["case"] == k), None)
            merged["v3_labelled"][k] = v3_explained(by_id[k], flags, part["x"].get(k), a_row,
                                                    part["fq16_drift"].get(k))
        present |= {st["stage"] for sts in part["stages"].values() for st in sts}
        probe = read_json(os.path.join(block_paths(block)["probe"], "result.probe_rerank.json"), {}) or {}
        det.update(probe.get("determinism") or {})
        layout = block_layout(block)
        acceptance = acceptance_conditions(layout, root, bcases)
        phases = block_phase_results(block, bcases)
        per_block[block["name"]] = {"run": block["run"], "cases": len(bcases), "acceptance": acceptance,
                                    "phases": phases, "phases_ok": phases_pass(phases),
                                    "rerank_live_R_vs_M": rerank_live(root, block_store(block, "R"), bcases)}
        usage_parts.append(acceptance.get("usage_calls_zero"))
        runs.setdefault(block["run"], block["rundir"])
    compared = {k for b in blocks for k in b["cases"]}
    missing = [c["id"] for c in cases if c["id"] not in compared]
    for k in missing:
        for name, row in coverage_rows(by_id[k]).items():
            merged["gates"].setdefault(name, []).append(row)
    unexercised_kinds = sorted(k for k, g in STAGE_GATES.items() if k not in present and g in ("b", "c"))
    summary = {name: gate_counts(rows) for name, rows in merged["gates"].items()}
    summary["b"]["unexercised_structures"] = [k for k in unexercised_kinds if STAGE_GATES[k] == "b"]
    summary["c"]["unexercised_structures"] = [k for k in unexercised_kinds if STAGE_GATES[k] == "c"]
    summary["fq16_drift"] = {"cases": len(merged["fq16_drift"]),
                             "rows": sum(len(v) for v in merged["fq16_drift"].values())}
    rerank_clean = bool(det) and all(v.get("scores_equal") for v in det.values())
    usage = None
    if usage_parts and all(u and u.get("status") in ("pass", "fail") for u in usage_parts):
        usage = {"calls": sum(u["calls"] for u in usage_parts),
                 "sites": sorted({s for u in usage_parts for s in u.get("sites") or []}, key=str)}
    proofs = {run: run_proof(rundir, index["runs"][run].get("proof")) for run, rundir in runs.items()}
    lab_digest = {run: lab_window_digest(run) for run in runs}
    pre_p1 = {run: read_json(os.path.join(WINDOW_EVIDENCE, run, "window", "pre_p1_check.json")) for run in runs}
    env_record = next((read_json(os.path.join(block_paths(b)["p2"], "env_mirror.json")) for b in blocks
                       if read_json(os.path.join(block_paths(b)["p2"], "env_mirror.json"))), None)
    lab_all = {"equal": all((v or {}).get("equal") for v in lab_digest.values())} \
        if all(v is not None for v in lab_digest.values()) else None
    pre = next((v for v in pre_p1.values() if v), None)
    deviations = deviation_rows(cases, merged, usage, lab_all, pre, env_record, step0)
    rulings = {"c": "operator 2026-10-12: the exact vision SPLADE leg with equal stored vectors is recorded drift "
                    "(vector evidence for runs %s)" % sorted({k[0] for k in vectors}),
               "a": "operator 2026-10-12 (tightened in fix round 3): a differing body is downstream only when every "
                    "value present on one side only comes from preceding answers that this side has and the other "
                    "does not, and never occurs in the other side's preceding answers (string lists: the differing "
                    "members only; a pure reordering needs unique preceding answers on both sides); otherwise it "
                    "fails. Trade-off: a shared id dropped because of a score difference fails. With equal inputs "
                    "(P4, a_qdrant_p4) bodies are gated fully. On document_ids cases only the exchanges up to and "
                    "including the S25 fetch are gated; every later difference is fq16_drift (q1e3_plan_v2_2.md)"}
    gates_rows = {run: run_gates_row(rundir) for run, rundir in runs.items()}
    # fix round 3: every phase result of every block (P1, P2, P3, derive-lf, both P4 results, the probe) must pass
    phases_all = all(b["phases_ok"] for b in per_block.values())
    # F-Q-19 (plan v3 V2-2): a case the P4 replay cannot equalise counts against the verdict unless a ruling says
    # otherwise
    incomparable = sorted(r["case"] for r in merged["fq19"] if r["outcome"] == "incomparable")
    coverage = {"cases": len(cases), "compared": len(compared & set(by_id)), "missing": missing,
                "partial": names is not None, "data_gates_pass": all(r["pass"] for r in gates_rows.values()),
                "phases_pass": phases_all, "fq19_incomparable": incomparable,
                "full_matrix_verdict": names is None and not missing and all(r["pass"] for r in gates_rows.values())
                and phases_all and not incomparable}
    return {"coverage": coverage, "gate_b_tie_order": tie_order, "gate_b_boundary_tie": boundary, "blocks": per_block,
            "runs": {run: {"rundir": os.path.relpath(rd, REPO), "proof": proofs[run], "data_gates": gates_rows[run],
                           "lab_window_digest": lab_digest[run]} for run, rd in runs.items()},
            "summary": summary, "rulings": rulings, "gates": merged["gates"], "v3_flags": merged["v3_labelled"],
            "fq16": merged["fq16"], "fq16_drift": merged["fq16_drift"],
            "fq19": merged["fq19"], "fq20": merged["fq20"], "fq21": merged["fq21"],
            "rerank_determinism": {"probe": det, "clean": rerank_clean,
                                   "note": "live rerank scores are drift unless the probe is clean"},
            "drift": {"text_live": merged["drift_text"], "recall_live_vs_exact": merged["drift_recall"],
                      "exact_not_gated": merged["exact_drift"]},
            "deviations": deviations}


def run_gates_row(rundir):
    """The per-run data-gates row the full-matrix verdict requires (fix round 2, finding 2): the record is present,
    its `stop` is empty, and it carries the graph-row gate and the reference snapshot (v2.3)."""
    doc = read_json(os.path.join(rundir, "data_gates.json"))
    row = {"present": isinstance(doc, dict), "stop": (doc or {}).get("stop"),
           "graph_gate": bool((doc or {}).get("graph_gate")), "snapshot": bool((doc or {}).get("snapshot"))}
    row["pass"] = row["present"] and row["stop"] == [] and row["graph_gate"] and row["snapshot"]
    return row


def run_proof(rundir, label):
    """A run's production proof pair (proof_<label>_before|after.json): equal, or why not."""
    before = read_json(os.path.join(rundir, "proof_%s_before.json" % label)) if label else None
    after = read_json(os.path.join(rundir, "proof_%s_after.json" % label)) if label else None
    return {"label": label, "before": before is not None, "after": after is not None,
            "equal": bool(before) and bool(after) and before.get("proof") == after.get("proof")}


WINDOW_EVIDENCE = os.path.join(EVIDENCE_ROOT, "window")


def lab_window_digest(run):
    """The window's leave L6 evidence for a run: D_after equals D_before (None when either file is missing)."""
    base = os.path.join(WINDOW_EVIDENCE, run, "window")
    before, after = read_json(os.path.join(base, "d_before.json")), read_json(os.path.join(base, "d_after.json"))
    if before is None or after is None:
        return None
    return {"equal": before == after}


# P4's replaying servers per side (the end(k) files gate (d) reads): T4L (lab proxy), T4M (lab model), T4P (ro),
# T4H (q1e-model-host).
P4_REPLAY_ENDS = (("lab", "proxy"), ("lab", "model"), ("prod", "ro"), ("prod", "host"))


def p4_replay_failures(lab_dir, prod_dir, case_id):
    """Replay misses (`unknown`, `past_count`) of every P4 server for one case; a missing end(k) file is a failure."""
    out = []
    for side, server in P4_REPLAY_ENDS:
        end = read_json(os.path.join(lab_dir if side == "lab" else prod_dir, case_id, "end.%s.json" % server))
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


def gate_c_vector_rows(block, cases, root=STORE_ROOT, prod=prod_retrieve, lab=lab_retrieve):
    """For each gate (c) stage of the block's cases: the ids of both exact answers (top-k), their stored sparse vectors
    read from production and from the lab collection, compared per id. Returns (rows, totals); no vector or payload
    is kept."""
    plan = []
    p3_result = read_json(os.path.join(block_paths(block)["p3"], "result.p3.json"), {}) or {}
    universe_rec = (p3_result.get("universe") or {}).get("record")
    has_id = universe_ids(read_json(os.path.join(REPO, universe_rec))) if universe_rec else {}
    for c in cases:
        stages = [st for st in case_stages(store_entries(root, block_store(block, "L"), c["id"]), has_id)
                  if st["gate"] == "c"]
        xl = store_entries(root, block_store(block, "XL"), c["id"])
        xp = store_entries(root, block_store(block, "XP"), c["id"])
        for st in stages:
            key = stage_request_key(st)
            a = next((e for e in xl if e.get("key") == key), None)
            b = next((e for e in xp if e.get("key") == key), None)
            ids_l = [p[0] for p in (points_of(a) or [])] if a else []
            ids_p = [p[0] for p in (points_of(b) or [])] if b else []
            ids = sorted(set(ids_l) | set(ids_p))
            plan.append({"case": c["id"], "stage": st["stage"], "collection": st["collection"],
                         "using": st["body"].get("using"), "ids": ids, "lab_top": len(ids_l), "prod_top": len(ids_p),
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
    index = load_index(args.index)
    block = block_of(index, args.block)
    check_cases_binding(block, args.cases)
    rows, totals = gate_c_vector_rows(block, block_cases(block, load_cases(args.cases)))
    doc = {"run": block["run"], "block": block["name"], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "idle": record,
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


def rerank_live(root, rerank_store, cases):
    out = {}
    for c in cases:
        if not c["rerank"]:
            continue
        r = [e for e in store_entries(root, rerank_store, c["id"]) if e["class"] == "rerank"]
        out[c["id"]] = {"exchanges": len(r), "replayed_from_M": sum(1 for e in r if str(e.get("source")).startswith(
            "replay:")), "forwarded": sum(1 for e in r if e.get("source") == "upstream")}
    return out


STORAGE_READ_OPS = ("storage.get", "storage.obj_exist", "storage.http.GET", "storage.http.HEAD")


def forwarded_writes(entries):
    """Recorded entries forwarded upstream (source `upstream`) whose method/path is not an admitted `ro` read."""
    import q1e_qdrant_proxy as qp
    return ["%s %s" % (e.get("method"), e.get("path")) for e in entries
            if e.get("source") == "upstream" and qp.classify("", e.get("method"), e.get("path"), "")[0] != "forward"]


def block_layout(block, phases=("p2", "p3", "p4")):
    """Where a block's production phases keep the acceptance inputs: P2 (rundir/p2_<P label>), P4's production side
    (inside the windowed p4 result when T4P shares T4L's label, else the prod-rerun result in p4_<T4P label>/prod),
    P3's ro side, the run's probes, and the production-written stores of the named phases (P, XP, T4P)."""
    paths = block_paths(block)
    windowed_p4 = block["labels"]["T4P"] == block["labels"]["T4L"]
    layout = {"phases": {}, "ro_only": {}, "probes": os.path.join(block["rundir"], "probes", "sockets.json"),
              "stores": []}
    if "p2" in phases:
        layout["phases"]["p2"] = {"result": os.path.join(paths["p2"], "result.p2.json"), "wrap": None,
                                  "startup": os.path.join(paths["p2"], STARTUP_CASE, "ready.json")}
        layout["stores"].append((block_store(block, "P"), True))
    if "p3" in phases:
        layout["ro_only"]["p3"] = {"result": os.path.join(paths["p3"], "result.p3.json"), "wrap": "prod"}
        layout["stores"].append((block_store(block, "XP"), False))
    if "p4" in phases:
        layout["phases"]["p4"] = {"result": os.path.join(os.path.dirname(paths["p4_prod"]) if windowed_p4
                                                         else paths["p4_prod"], "result.p4.json"),
                                  "wrap": "prod" if windowed_p4 else None,
                                  "startup": os.path.join(paths["p4_prod"], STARTUP_CASE, "ready.json")}
        if not windowed_p4:     # fix round 3 (finding 1): the windowed P4's lab side and data gate are read too
            layout["phases"]["p4"]["windowed"] = os.path.join(os.path.dirname(paths["p4_lab"]), "result.p4.json")
        layout["stores"].append((block_store(block, "T4P"), True))
    return layout


def ro_counts(doc):
    return (((doc.get("settle") or {}).get("ro") or {}).get("counts") or {}).get("counts")


def phase_result_problems(row, what):
    """The problems of a phase_result_row that is not a pass (fix round 3, finding 2): the result missing or aborted,
    `ok` not true, a data gate failed before or after the phase."""
    if row["aborted"]:
        return ["%s aborted: %s" % (what, str(row["aborted"])[:200])]
    problems = []
    if row["ok"] is not True:
        problems.append("%s ok is %r" % (what, row["ok"]))
    for tag in ("before", "after"):
        if row["data_gate_%s" % tag] != []:
            problems.append("%s data gate %s the phase: %s" % (what, tag, str(row["data_gate_%s" % tag])[:300]))
    return problems


def phase_evidence(spec):
    """One harness phase's acceptance inputs and its problems (missing, aborted, `ok` not true, a failed data gate,
    no stats, no start-up counters; for a prod-rerun P4 also the windowed P4's lab side and data gate, `windowed`).
    `guard` is whether the start-up ran under the process guard (its ready frame carries `process_guard`, the admitted
    programs: fix round 2 on; the fix-1 guard wrote only the `processes` inventory)."""
    doc = read_json(spec["result"]) or {}
    body = (doc.get(spec["wrap"]) or {}) if spec.get("wrap") else doc
    ready = read_json(spec["startup"]) if spec.get("startup") else None
    stats_doc = body.get("harness_stats")
    problems = []
    if not doc:
        problems.append("result missing")
    else:       # the whole result: a P4's ok and aborted carry both sides' (cmd_p4), and the data gate is its own
        problems += phase_result_problems(phase_result_row(spec["result"]), "phase")
    if spec.get("windowed"):
        problems += phase_result_problems(phase_result_row(spec["windowed"], side="lab"), "windowed P4 (lab side)")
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
    """The plan's production acceptance conditions (q1e3_plan.md "all_pass for every production phase") as explicit
    fields ({"pass", "status", ...}) over the phases named by `layout` (block_layout: P2, the ro-only P3, P4, both P4
    results when the labels split). Production-scoped: P1, derive-lf and the probe are lab-side and are judged by
    `block_phase_results`/`phases_ok` alone, so a block passes only when both `phases_ok` and `all_pass` are true, and
    the full-matrix verdict is `coverage.full_matrix_verdict`. A field whose evidence is missing, aborted or predates
    the guard it checks is `vacuous` (pass false), never pass; all_pass only when every field passed."""
    phases = {name: phase_evidence(spec) for name, spec in layout["phases"].items()}
    ro_only = {}
    broken = {name: ph["problems"] for name, ph in phases.items() if ph["problems"]}
    for name, spec in layout.get("ro_only", {}).items():
        doc = read_json(spec["result"]) or {}
        ro_only[name] = ro_counts((doc.get(spec["wrap"]) or {}) if spec.get("wrap") else doc) if doc else None
        problems = phase_result_problems(phase_result_row(spec["result"]), "phase") if doc else []
        if problems:        # fix round 3: a ro-only phase that failed (ok false, data gate) breaks the evidence too
            broken[name] = problems
    if not phases:
        broken = {"(none)": ["no harness phase in the layout"]}
    out = {}

    def harness_field(name, evaluate):
        out[name] = field("vacuous", reason="phase evidence incomplete", phases=broken) if broken else evaluate()

    def usage():
        # The provider-instance rerank config carries no id, so production writes no usage on this path (step 0
        # item 8, v2.1 N10): every recorded usage call fails the field.
        sites = sorted({u.get("site") for ph in phases.values() for u in ph["usage"]}, key=str)
        calls = sum(len(ph["usage"]) for ph in phases.values())
        return field("pass" if not calls else "fail", sites=sites, calls=calls)
    harness_field("usage_calls_zero", usage)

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


def split_compare(doc, out):
    """compare.json committed split per gate (q1e3_plan_v2_1.md partial 14): compare/<gate>.json per gate row list, the
    F-Q-16 rows, the drift and the deviations, plus compare/summary.json; write_json keeps each under COMPARE_LIMIT
    or stubs it. cmd_compare refuses an existing summary.json before it computes anything."""
    parts = {"gate_%s" % name: rows for name, rows in doc["gates"].items()}
    parts.update({"fq16": doc["fq16"], "fq16_drift": doc["fq16_drift"], "drift": doc["drift"],
                  "fq19": doc.get("fq19", []), "fq20": doc.get("fq20", []), "fq21": doc.get("fq21", []),
                  "v3_flags": doc["v3_flags"], "deviations": doc["deviations"], "blocks": doc["blocks"]})
    for name, part in parts.items():
        write_json(os.path.join(out, "%s.json" % name), part)
    summary = {k: doc[k] for k in ("summary", "rulings", "runs", "rerank_determinism", "coverage", "gate_b_tie_order",
                                   "label") if k in doc}
    summary.update({"criteria": doc.get("criteria"), "gate_c_vectors": doc.get("gate_c_vectors"),
                    "cases_file": doc.get("cases_file"),
                    "files": sorted("%s.json" % n for n in parts),
                    "deviation_outcomes": {r["row"]: r["outcome"] for r in doc["deviations"]},
                    "acceptance_all_pass": {b: v["acceptance"]["all_pass"] for b, v in doc["blocks"].items()},
                    "phases": {b: v["phases"] for b, v in doc["blocks"].items()},
                    "phases_ok": {b: v["phases_ok"] for b, v in doc["blocks"].items()}})
    write_json(os.path.join(out, "summary.json"), summary)
    return summary


def p1_directories(rundir):
    """Every P1 directory of a run (`p1` and `p1_<label>`), the current label's and every earlier, relabelled one."""
    try:
        names = os.listdir(rundir)
    except OSError:
        return []
    return sorted(os.path.join(rundir, n) for n in names if n == "p1" or n.startswith("p1_"))


def first_phase_start(block):
    """When the block's run's first phase began: the earliest idle-check time over every P1 directory of the run
    (fix round 3, finding 3: a relabelled and retried P1 keeps the original start; None before any P1)."""
    times = []
    for directory in p1_directories(block["rundir"]):
        try:
            with open(os.path.join(directory, "prod_idle.jsonl"), encoding="utf-8") as stream:
                for line in stream:
                    try:
                        times.append(json.loads(json.loads(line)["out"])["at"])
                    except (ValueError, KeyError, TypeError):
                        continue
        except OSError:
            continue
    return min(times) if times else None


def criteria_chain(paths, blocks=()):
    """The criteria chain (v2.3 finding 9): the registered criteria.json, then each criteria_<n>.json whose `amends`
    is the sha256 of the file before it. An amendment registered after a block's first phase began must carry a
    ruling. Returns (effective rules, [{path, sha256, registered, ruling, changed}])."""
    rules, record, prev_sha = {}, [], None
    starts = [t for t in (first_phase_start(b) for b in blocks) if t]
    for i, path in enumerate(paths):
        with open(path, "rb") as stream:
            raw = stream.read()
        doc = json.loads(raw.decode("utf-8"))
        sha = hashlib.sha256(raw).hexdigest()
        if i == 0:
            if doc.get("amends"):
                raise DriverAbort("%s amends another file; the chain starts with the registered criteria" % path)
            late = [t for t in starts if not doc.get("registered") or doc["registered"] >= t]
            if late:      # fix round 2 (finding 4): the base precedes every block's first phase
                raise DriverAbort("%s (registered %s) is not registered before the first phase of every block (%s)"
                                  % (path, doc.get("registered"), late))
            rules = {k: v for k, v in doc.items() if k != "registered"}
        else:
            if doc.get("amends") != prev_sha:
                raise DriverAbort("%s amends %s, not the sha256 of %s (%s)" % (path, doc.get("amends"), paths[i - 1],
                                                                               prev_sha))
            if not doc.get("ruling") and any(doc.get("registered", "") > t for t in starts):
                raise DriverAbort("%s was registered after a block's first phase began and carries no ruling" % path)
            for key, (_, new) in (doc.get("changed") or {}).items():
                rules[key] = new
        record.append({"path": path, "sha256": sha, "registered": doc.get("registered"), "ruling": doc.get("ruling"),
                       "changed": doc.get("changed")})
        prev_sha = sha
    return rules, record


def cmd_compare(args):
    cases = load_cases(args.cases)
    index = load_index(args.index)
    vectors = []
    for path in args.gate_c_vectors or []:
        doc = read_json(path)
        if doc is None:
            sys.exit("%s is unreadable" % path)
        vectors.append(doc)
    if os.path.exists(os.path.join(args.out, "summary.json")):
        sys.exit("%s/summary.json exists (never overwritten)" % args.out)
    names = args.blocks.split(",") if args.blocks else None
    blocks = authoritative_blocks(index, names)
    for block in blocks:
        check_cases_binding(block, args.cases)
    if names is None and not args.criteria:
        sys.exit("a full (non-partial) compare needs --criteria (the registered chain)")
    rules, chain = criteria_chain(args.criteria or [], blocks)
    doc = compare(index, cases, vectors_doc=vectors, names=names,
                  step0=read_json(args.step0) if args.step0 else None, rules=rules)
    doc["gate_c_vectors"] = args.gate_c_vectors
    doc["criteria"] = chain
    doc["cases_file"] = cases_binding(args.cases)
    if args.label:
        doc["label"] = args.label
    summary = split_compare(doc, args.out)
    print(json.dumps({"summary": summary["summary"], "deviations": summary["deviation_outcomes"],
                      "acceptance_all_pass": summary["acceptance_all_pass"], "coverage": doc["coverage"],
                      "gate_b_tie_order": doc["gate_b_tie_order"],
                      "proofs": {r: v["proof"] for r, v in doc["runs"].items()},
                      "rerank_clean": doc["rerank_determinism"]["clean"]}, default=str)[:8000])
    return 0


def cmd_acceptance(args):
    """The acceptance conditions over a block's production phases (block_layout: P2, ro-only P3, P4), never
    overwriting FILE. Production-scoped: the exit code says nothing about P1, derive-lf or the probe; a block passes
    only with `phases_ok` too (compare's `full_matrix_verdict`)."""
    if os.path.exists(args.out):
        sys.exit("%s exists (never overwritten)" % args.out)
    index = load_index(args.index)
    block = block_of(index, args.block)
    check_cases_binding(block, args.cases)
    layout = block_layout(block, args.phases.split(","))
    doc = {"run": block["run"], "block": block["name"], "layout": layout,
           "acceptance": acceptance_conditions(layout, STORE_ROOT, block_cases(block, load_cases(args.cases)))}
    write_json(args.out, doc)
    print(json.dumps({k: v["status"] for k, v in doc["acceptance"].items() if isinstance(v, dict)}))
    return 0 if doc["acceptance"]["all_pass"] else 1


def cmd_data_gates(args):
    """The data gates before P1 (q1e3_plan.md "Data gates"): <rundir>/data_gates.json, never overwritten; exit 3 when
    a gate fails (the run stops)."""
    import q1e_data_gates as gates
    out = os.path.join(args.rundir, "data_gates.json")
    if os.path.exists(out):
        sys.exit("%s exists (never overwritten)" % out)
    idle, record = prod_idle(args.rundir, "data-gates")
    if not idle:
        sys.exit("production is not idle: %s" % record["out"])
    try:
        doc = gates.data_gates(args.rundir, pb3_path=args.pb3_selection, derive=args.pb3_derive_selection)
    except gates.GateFailure as err:
        doc = {"stop": ["data gates failed: %s" % err]}
    doc["idle"] = record
    write_json(out, doc)
    print(json.dumps({"stop": doc["stop"], "has_id_counts": doc.get("has_id_counts"),
                      "g0": {k: (v.get("dataset"), v.get("visual_graph")) for k, v in
                             ((doc.get("g0") or {}).get("sides") or {}).items()},
                      "graph_gate": (doc.get("graph_gate") or {}).get("values"),
                      "universe": {k: {s: v[s] for s in ("prod", "lab")} for k, v in (doc.get("universe") or {}).items()},
                      "files_equal": (doc.get("files") or {}).get("equal"),
                      "pb3": {k: (doc.get("pb3") or {}).get(k) for k in ("selection", "predicate", "n3_problems")}}))
    return 3 if doc["stop"] else 0


# The pre-registered pass criteria (q1e3_plan_v2.md major 12, v2.1 partial 12, v2.2 F-Q-16), written before P1.
CRITERIA = {
    "plan": ["q1e3_plan.md", "q1e3_plan_v2.md", "q1e3_plan_v2_1.md", "q1e3_plan_v2_2.md"],
    "a_qdrant": "every gated body passes, or is downstream under the operator's tighter rule (2026-10-12, fix round "
                "3); on document_ids cases only the exchanges up to and including the S25 fetch are gated",
    "a_qdrant_p4": "every case passes (P4 inputs equal; production replays F)",
    "a_downstream_needs_p4": "a P2 case with a downstream body passes gate (a) only when its P4 a_qdrant_p4 row passed",
    "a_encode": "every case passes (embedding and visual requests replayed from M)",
    "b": "every exercised stage passes exactly (ids and scores)",
    "gate_b": {"exact_tie_order": "exact", "boundary_tie": None},
    "c": "every exercised stage passes exactly, or is recorded_drift with equal stored sparse vectors (operator "
         "2026-10-12)",
    "d": "every case passes (http/code, total, doc_aggs, ranked chunk ids, similarity, vector_similarity, "
         "term_similarity, highlight), with no P4 replay miss",
    "rerank_transcript_d": "every rerank-on case's P4 rerank transcript (T4M vs T4H keys) is equal",
    "rerank_determinism": "the probe is clean (two sends of each picked request score equal) before live rerank "
                          "scores are compared; otherwise live rerank scores are drift",
    "fq16": {"asserted_deviation": "X (the S25 points F removed) is non-empty, no lab API response names a "
                                   "document outside document_ids, and the P4 F gate (d, a_qdrant_p4, rerank "
                                   "transcript) passed in full",
             "unexercised": "X is empty",
             "failed": "a lab API response names a document outside document_ids, or the P4 F gate failed",
             "fq16_drift": "every P2 body difference after the S25 fetch of a document_ids case is listed with X; "
                           "never passed, never excused, never a gate outcome"},
    "acceptance": "every production phase's acceptance all_pass (usage calls 0, zero forwarded writes, ro refused 0, "
                  "storage GET/HEAD only, refused statements 0, socket refusals only from the probes, process "
                  "refusals 0)",
    "proof": "each run's production proof after equals its proof before",
    "data_gates": "SPLADE and rag/res files equal; the reachable universe and the re-snapshot unchanged before and "
                  "after every phase; the lab's counters equal the import's recomputation",
    "fq19": "F-Q-19 (PB-1): production's P4 /score request with its images over the Qwen2-VL bound removed (keyed on "
            "the transformed body) replays the lab's 2xx answer, the lab's missing images are exactly those, and "
            "gate (d) and the rerank transcript pass; a refused candidate without OCR text is incomparable; P2's "
            "400 is exempt only when R's own entry names Qwen2VLProcessor and holds an image over the bound",
    "fq20": "F-Q-20 (PB-2): a highlight case's gate (d) difference passes as asserted_deviation only when every diff is "
            "a highlight of a chunk with equal id and content and the seed-pinned recomputation reproduces both "
            "sides' recorded highlights",
    "fq21": "F-Q-21 (PB-3, remedy B, index time): chunk rows without evidence text carry no text similarity vectors "
            "in the lab; production keeps them. Bodies compare as recorded. Gate (b) sends production every "
            "text_dense stage with the whole recorded selection excluded by id inside each dense leaf's own filter, "
            "added by the read-only proxy after request keying; the PB-3 row recomputes every P3 forwarded body "
            "from the stored bytes and fails on a lab answer holding such a row. S14 bodies receive the same "
            "exclusion and stay recorded drift; text_dense must be exactly equal; text_sparse stays recorded drift. "
            "A lab-only zero-hit document scroll is downstream_pb3_s16 only when bound to its query and production "
            "answered only chunk rows without evidence text",
    "otherwise": "anything else fails and gets an F-Q-n entry or a production bug register entry",
}


def amendment(prev_path, ruling, sets, now=None):
    """criteria_<n>.json for an operator ruling (v2.3): {amends: sha256(previous file), amends_path, ruling,
    registered, changed: {dotted key: [old, new]}, n}. The previous file is never rewritten."""
    if not ruling:
        raise DriverAbort("an amendment needs --ruling")
    with open(prev_path, "rb") as stream:
        raw = stream.read()
    prev = json.loads(raw.decode("utf-8"))
    n = int(prev.get("n", 1)) + 1
    chain = [prev_path]
    while read_json(chain[0], {}).get("amends_path"):
        chain.insert(0, os.path.join(os.path.dirname(prev_path), read_json(chain[0])["amends_path"]))
    rules, _ = criteria_chain(chain)
    changed = {}
    for item in sets:
        key, _, value = item.partition("=")
        try:
            value = json.loads(value)
        except ValueError:
            pass
        changed[key] = [criteria_value(rules, key, None), value]
    if not changed:
        raise DriverAbort("an amendment needs at least one --set key=value")
    return n, {"amends": hashlib.sha256(raw).hexdigest(), "amends_path": os.path.basename(prev_path), "n": n,
               "ruling": ruling, "changed": changed,
               "registered": now or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def cmd_criteria(args):
    if args.amends:
        n, doc = amendment(args.amends, args.ruling, args.set or [])
        out = os.path.join(os.path.dirname(args.amends) or ".", "criteria_%d.json" % n)
        if os.path.exists(out):
            sys.exit("%s exists (never overwritten)" % out)
        write_json(out, doc)
        print(json.dumps({"criteria": out, "sha256": file_sha256(out), "amends": doc["amends"]}))
        return 0
    if not args.out:
        sys.exit("criteria needs --out (registration) or --amends (a ruling)")
    if os.path.exists(args.out):
        sys.exit("%s exists (never overwritten): criteria are registered once, before P1" % args.out)
    write_json(args.out, dict(CRITERIA, registered=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
    print(json.dumps({"criteria": args.out, "sha256": file_sha256(args.out)}))
    return 0


# Per-request seconds by dataset group, rerank off (step 0 item 7 and the smoke run r20261013t101454: Psychology 3.3-3.5,
# TCM document_ids 11.0, music pre-check 3.8-4.1; the three-dataset block is not measured: TCM's ledger cold value),
# the rerank-on extra (smoke: Psychology 3.4 -> 7.7-9.1), and the per-boundary re-snapshot (smoke: 11 boundaries,
# mean 96.0 s), the window's enter and leave (smoke: 162 s, 106 s).
REQUEST_S = {"Psychology": 3.5, "music": 4.2, "TCM": 11.0, "all": 13.0}
RERANK_EXTRA_S = 5.0
RESNAPSHOT_S = 96.0
WINDOW_ENTER_S, WINDOW_LEAVE_S = 170.0, 110.0
SNAPSHOT_PHASES = ("p1", "p2", "p3", "p4", "probe")
WINDOW_LIMIT_S = 4 * 3600


def estimate(cases, step0):
    """The wall time of a run of `cases` (q1e3_plan_v2.md major 11) from measured components: per case P1 (the lab API,
    rerank-on adds RERANK_EXTRA_S), P2 (production, about P1), P3 (the exact stage sends of both sides, a helper per
    case), P4 (both sides replayed), the probe; the control calls; per phase the settle wait and the re-snapshot before
    and after; the harness start-ups; the window's enter and leave; the proofs, probes and data gates. Returns the
    estimate and the one-or-two-window decision (over WINDOW_LIMIT_S: two windows)."""
    per_case = {}
    for c in cases:
        r = REQUEST_S.get(case_group(c), REQUEST_S["TCM"]) + (RERANK_EXTRA_S if c["rerank"] else 0.0)
        per_case[c["id"]] = {"p1": r, "p2": r * 0.95, "p3": 10.0 if case_group(c) in ("TCM", "all") else 8.5,
                             "p4": 3.0, "probe": 0.0}
    phases = ("p1", "p2", "p3", "p4", "probe")
    sums = {p: round(sum(v[p] for v in per_case.values()), 1) for p in phases}
    sums["probe"] = 8.0 * len({case_group(c) for c in cases if c["rerank"]})   # one pick per group, sent twice
    control = 6.0 * len(cases) * 4                      # begin/end control calls per case and phase (docker exec)
    fixed = {"harness_startups": 3 * 50.0, "settle": len(SNAPSHOT_PHASES) * SETTLE_S,
             "resnapshots": len(SNAPSHOT_PHASES) * 2 * RESNAPSHOT_S, "lf_derive": 10.0, "enter": WINDOW_ENTER_S,
             "leave": WINDOW_LEAVE_S, "proofs_probes_gates": 300.0}
    total = sum(sums.values()) + control + sum(fixed.values())
    plan_rule = len(cases) * 10.0 * 2 * 4               # q1e3_plan.md: ~10 s per request warm x 2 sides x 4 phases
    return {"cases": len(cases), "per_phase_requests_s": sums, "control_s": control, "fixed_s": fixed,
            "total_s": round(total), "total_h": round(total / 3600, 2), "plan_rule_s": plan_rule,
            "windows": 1 if total <= WINDOW_LIMIT_S else 2,
            "decision": "one window" if total <= WINDOW_LIMIT_S else
            "two windows (Psychology + music, then TCM + all three), each with its own production proof pair",
            "basis": {"request_s": REQUEST_S, "rerank_extra_s": RERANK_EXTRA_S, "resnapshot_s": RESNAPSHOT_S,
                      "enter_s": WINDOW_ENTER_S, "leave_s": WINDOW_LEAVE_S,
                      "step0_resnapshot_prod_s": ((step0 or {}).get("summary", {}).get("timings", {})
                                                  .get("resnapshot_prod_s"))}}


def cmd_estimate(args):
    if os.path.exists(args.out):
        sys.exit("%s exists (never overwritten)" % args.out)
    cases = load_cases(args.cases)
    if args.blocks:
        wanted = set(args.blocks.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    doc = estimate(cases, read_json(args.step0))
    write_json(args.out, doc)
    print(json.dumps(doc))
    return 0


def cmd_stores_index(args):
    """q1e3/stores_index.json: every store file of every block (the evidence of record, retained under .runtime),
    by sha256 and size."""
    if os.path.exists(args.out):
        sys.exit("%s exists (never overwritten)" % args.out)
    index = load_index(args.index)
    cases = load_cases(args.cases)
    rows = {}
    for name in index["blocks"]:
        block = block_of(index, name)
        for kind in BLOCK_KINDS:
            store = block_store(block, kind)
            for c in block_cases(block, cases) + [{"id": STARTUP_CASE}]:
                path = qc.store_path(STORE_ROOT, store, c["id"])
                if os.path.exists(path) and path not in rows:
                    rows[path] = {"store": store, "case": c["id"], "sha256": file_sha256(path),
                                  "size": os.path.getsize(path)}
    doc = {"root": os.path.relpath(STORE_ROOT, REPO), "files": sorted(
        (dict(v, path=os.path.relpath(k, STORE_ROOT)) for k, v in rows.items()), key=lambda r: r["path"])}
    write_json(args.out, doc)
    print(json.dumps({"files": len(doc["files"]), "bytes": sum(r["size"] for r in doc["files"])}))
    return 0


def cmd_blocks(args):
    """blocks add | relabel on the index (written in place; the index is small and committed)."""
    path = args.index
    index = read_json(path) if os.path.exists(path) else {"runs": {}, "blocks": {}}
    if index is None:
        sys.exit("%s is unreadable" % path)
    if args.action == "add":
        cases = load_cases(args.cases)
        known = {c["id"] for c in cases}
        ids = [k for k in args.case_ids.split(",") if k]
        unknown = [k for k in ids if k not in known]
        if unknown:
            sys.exit("cases absent from %s: %s" % (args.cases, unknown))
        index_add_block(index, args.name, args.run, ids, args.label, os.path.abspath(args.rundir), args.proof_label,
                        cases_binding(args.cases))
    else:
        index_relabel(index, args.name, args.phase, args.label)
    write_json(path, index)
    print(json.dumps(index["blocks"][args.name], sort_keys=True))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cases")
    c.add_argument("--out", required=True)
    c.add_argument("--precheck-dir", required=True, help="evidence directory of the document_ids lab API pre-check")
    c.add_argument("--data-gates", required=True, help="a data-gates record whose graph-row gate passed (v2.3)")
    s = sub.add_parser("smoke")
    s.add_argument("--run", required=True)
    s.add_argument("--out", required=True)
    ls = sub.add_parser("lab-smoke")
    ls.add_argument("--out", required=True)
    bl = sub.add_parser("blocks")
    bl.add_argument("action", choices=("add", "relabel"))
    bl.add_argument("--index", default=INDEX_FILE)
    bl.add_argument("--name", required=True)
    bl.add_argument("--label", required=True)
    bl.add_argument("--cases", help="add: the cases file")
    bl.add_argument("--case-ids", help="add: comma-separated case ids")
    bl.add_argument("--run", help="add: the run id")
    bl.add_argument("--rundir", help="add: the run's evidence directory")
    bl.add_argument("--proof-label", help="add: the label of the run's proof pair (default the block label)")
    bl.add_argument("--phase", choices=sorted(RELABEL), help="relabel: the retried phase")
    for name in ("p1", "p2", "p3", "derive-lf", "p4", "probe-rerank"):
        q = sub.add_parser(name)
        q.add_argument("--cases", required=True)
        q.add_argument("--index", default=INDEX_FILE)
        q.add_argument("--block", required=True)
        q.add_argument("--state", default=STATE_FILE)
    rr = sub.add_parser("prod-rerun")
    rr.add_argument("phase", choices=("p2", "p4"))
    rr.add_argument("--cases", required=True)
    rr.add_argument("--index", default=INDEX_FILE)
    rr.add_argument("--block", required=True)
    gv = sub.add_parser("gate-c-vectors")
    gv.add_argument("--cases", required=True)
    gv.add_argument("--index", default=INDEX_FILE)
    gv.add_argument("--block", required=True)
    gv.add_argument("--out", required=True)
    pr = sub.add_parser("proof")
    pr.add_argument("which", choices=("before", "after"))
    pr.add_argument("--rundir", required=True)
    pr.add_argument("--label", help="labelled proof files proof_<label>_<which>.json")
    ps = sub.add_parser("probe-sockets")
    ps.add_argument("--rundir", required=True)
    dg = sub.add_parser("data-gates")
    dg.add_argument("--rundir", required=True)
    dg.add_argument("--pb3-selection", required=True,
                    help="the PB-3 selection file (repo-relative; fq21_remedy_b_plan.md Q6 schema)")
    dg.add_argument("--pb3-derive-selection", default=None,
                    help="write a selection derived from the lab's payload scan to this path (the run still stops)")
    cr = sub.add_parser("criteria")
    cr.add_argument("--out", help="the registered criteria (written once, before P1)")
    cr.add_argument("--amends", help="the criteria file this ruling amends (writes criteria_<n>.json next to it)")
    cr.add_argument("--ruling", help="with --amends: '<date> <who>: <text>'")
    cr.add_argument("--set", action="append", help="with --amends: a changed key, dotted=value (JSON or text)")
    es = sub.add_parser("estimate")
    es.add_argument("--cases", required=True)
    es.add_argument("--step0", required=True)
    es.add_argument("--blocks", default="", help="comma-separated case-id lists per block, or empty for the matrix")
    es.add_argument("--out", required=True)
    si = sub.add_parser("stores-index")
    si.add_argument("--index", default=INDEX_FILE)
    si.add_argument("--cases", required=True)
    si.add_argument("--out", required=True)
    cp = sub.add_parser("compare")
    cp.add_argument("--cases", required=True)
    cp.add_argument("--index", default=INDEX_FILE)
    cp.add_argument("--blocks", help="comma-separated block names (default: every block of the index)")
    cp.add_argument("--out", required=True, help="output directory (compare/<gate>.json + summary.json)")
    cp.add_argument("--gate-c-vectors", action="append", help="gate-c-vectors evidence (one per run or block)")
    cp.add_argument("--criteria", action="append",
                    help="the criteria chain in order: criteria.json, then each criteria_<n>.json")
    cp.add_argument("--label", help="a label for this evaluation (e.g. a re-evaluation under an amendment)")
    cp.add_argument("--step0", help="step0.json (structures for the F-Q-4 row)")
    fr = sub.add_parser("fq20-recompute")
    fr.add_argument("--cases", required=True)
    fr.add_argument("--index", default=INDEX_FILE)
    fr.add_argument("--block", required=True)
    ac = sub.add_parser("acceptance")
    ac.add_argument("--cases", required=True)
    ac.add_argument("--index", default=INDEX_FILE)
    ac.add_argument("--block", required=True)
    ac.add_argument("--phases", default="p2,p3,p4", help="the block's production phases to evaluate")
    ac.add_argument("--out", required=True, help="output JSON file (never overwritten)")
    args = parser.parse_args(argv)
    if args.cmd in ("smoke",) and not qc.STORE_ID.match("SMOKEL." + args.run):
        sys.exit("bad run id")
    commands = {"cases": cmd_cases, "p1": cmd_p1, "smoke": cmd_smoke, "lab-smoke": cmd_lab_smoke, "p2": cmd_p2,
                "p3": cmd_p3, "derive-lf": cmd_derive_lf, "p4": cmd_p4, "probe-rerank": cmd_probe_rerank,
                "proof": cmd_proof, "probe-sockets": cmd_probe_sockets, "compare": cmd_compare,
                "prod-rerun": cmd_prod_rerun, "gate-c-vectors": cmd_gate_c_vectors, "acceptance": cmd_acceptance,
                "blocks": cmd_blocks, "data-gates": cmd_data_gates, "criteria": cmd_criteria,
                "estimate": cmd_estimate, "stores-index": cmd_stores_index, "fq20-recompute": cmd_fq20_recompute}
    try:
        return commands[args.cmd](args) or 0
    except DriverAbort as err:
        print(json.dumps({"cmd": args.cmd, "aborted": "%s: %s" % (type(err).__name__, err)})[:4000])
        return 2


if __name__ == "__main__":
    sys.exit(main())
