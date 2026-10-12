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
"""
import argparse
import json
import os
import re
import subprocess
import sys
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
    os.makedirs(os.path.dirname(path), exist_ok=True)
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

    def run(self, cases):
        result = {"phase": self.name, "cases": {}, "run_failures": [], "aborted": None, "settle": {}}
        last = {}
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
    """Each server's occurrence list from its end(k) answer (`answers` maps server name to that answer)."""
    return {name: (answers.get(name, {}).get("summary") or {}).get("occurrences") or [] for name in ("proxy", "model")}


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
    args = parser.parse_args(argv)
    if args.cmd in ("smoke",) and not qc.STORE_ID.match("SMOKEL." + args.run):
        sys.exit("bad run id")
    return {"cases": cmd_cases, "p1": cmd_p1, "smoke": cmd_smoke, "lab-smoke": cmd_lab_smoke}[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())
