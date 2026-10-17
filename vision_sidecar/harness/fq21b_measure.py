"""Step M of PB-3 remedy B (fq21_remedy_b_plan.md Q7; production bug register PB-3): measurements on lab qdrant-go
before the index-time fix, on a scratch copy of the text collection. Prepared in the fq21b worktree; stdlib only.

Two processes. The host driver (this file, `python3 -I -B fq21b_measure.py --evidence-root ...`) holds every
decision and writes the evidence. Every Qdrant call goes through a relay (this file, `relay <url>`) that runs in a
throwaway container named fq21b-relay-<run>-<n> on ragflow-go-lab_qdrant-go-private and speaks JSON lines on
stdin/stdout. Each call carries its own timeout and is also bounded by its phase budget (BUDGET). The host side adds
`docker stats qdrant-go` (memory), a read-only lab SQL select (N10 ingest time; both approved by the main session as
read-only lab infrastructure probes) and `docker cp` of the snapshot file out of qdrant-go.

Safety:
- One invocation at a time (an exclusive flock on --lock-file); refuses when any collection named fq21b_* exists or
  when the evidence directory of the run exists; refuses before the snapshot when a precondition fails (disk, memory,
  selection size, points without dense, the N10 SQL).
- Every call passes `guard`: the original collection only takes reads (info, count, scroll, query, retrieve,
  snapshot list) and the snapshot create; every other write must name fq21b_{scratch,compare,upsertprobe}_<run>.
- At most one extra collection exists at a time (N9); memory is checked and absence of other fq21b_* collections is
  confirmed before each one is made.
- A journal lists the collections this invocation created or attempted to create/recover; cleanup drops only those.
  Cleanup ignores SIGTERM/SIGINT/SIGHUP, always goes through a fresh relay (the old relay container is removed with
  `docker rm -f` first, as it is whenever communication with it is interrupted), then watches the collection list for
  a bounded time and drops and records any journaled name that reappears (an in-flight create or recover).
- The delete is verified (M4) before M5 runs, on scratch and on the fallback collection.
- The snapshot file stays in qdrant-go (/qdrant/snapshots, container overlay); a copy is taken to --backup-root.

Steps (Q7): M0 preconditions, identity (N10), selection, bodies and probes; snapshot, copy-out, recover into scratch;
M2 approximate latency (original, then scratch); M3 exact before the delete; IDF probes (pre); M4(a-c) delete checks
and verification; M5 tombstoned; M5 rebuilt (PATCH of scratch's optimizer config; a rebuild counts only when
segments_count or indexed_vectors_count changes and the no-shared-term probe's scores change; otherwise a fresh
comparison collection filled from the original with the selection written as `"vector": {}`); M4(d) upsert-{} probe
in its own collection after M5; M6 wrap-up.

Time budget (seconds, per phase; the relay container's `timeout` is the sum for the fallback path plus a margin):
see BUDGET and budgets(). With the default --rebuild-wait 3600: normal path 32,700 s (9.1 h), fallback path
47,700 s (13.25 h), relay timeout 49,500 s (13.75 h).

Not verified before the first run (marked in the evidence): the recover `location` form (file:// inside the snapshot
directory) on Qdrant 1.19; the lab task table and column for the N10 ingest time (query finalised in C0); whether
1.19's vacuum counts deleted vectors (D5, observed here); whether 1.19 accepts the fallback's create body built from
the info config and an upsert with `"vector": {}` (the fallback fill writes the selection that way; M4(d) records it).

--mode legs (follow-up after run r20261015t125812): where a text query's time goes. On a fresh scratch recover
(the snapshot of --reuse-snapshot-from is reused under the N10 criterion: equal exact total, task time and selection,
host copy sha256 unchanged, still listed by Qdrant with that checksum and size, and recovered with that checksum so
Qdrant verifies the file; otherwise a new snapshot), per case: the hybrid with and without payload, the dense and
sparse leaves alone, with and without the clause before the delete and without it after the delete (tombstoned;
rebuilt when an effective rebuild is observed), the dense leaf with the hybrid's with_payload, and the dense leaf
with its filter reduced to kb_id. Per state: a warm-up pass (recorded, excluded); per case telemetry and /cluster,
5 rounds in alternating order (every reply: Qdrant's `time` and the relay's wall time; /proc/loadavg and docker
stats of --watch-container once per round), telemetry and /cluster again with the counter differences; after all
cases, each body once with params.exact on every leaf. Also per state: collection info, hnsw/optimizer/quantization
config, the full_scan_threshold settings, payload_schema (and which base-filter fields are indexed), the exact count
each leaf's filter matches, whole telemetry segment objects, docker stats of qdrant-go and --watch-container.
Evidence: legs_m0.json, legs_states.json, legs_timings.json, legs_summary.json (medians with and without round 0,
exact), end.json, calls.json. Run as below with `--mode legs` added.

--mode indexes (after legs run r20261015t182836 found the base filter unindexed): the legs machinery with payload
indexes created on the scratch collection only (the guard refuses PUT /collections/<original>/index). States:
  pre                           unindexed baseline (as legs), 10 variants with and without the clause;
  indexed                       payload index only: kb_id, artifact_group_kind, navigation_kind_kwd, doc_id keyword,
                                available_int integer (kb_id as a tenant index only with --kb-tenant; only a 400/422
                                refusal falls back to plain, recorded); no HNSW rebuild;
  indexed_plus_clause_fields    payload index only: + question_kwd, artifact_label keyword;
  indexed_hnsw_rebuilt          ef_construct PATCHed to +1 (equivalent for search) so the segments' HNSW graphs are
                                rebuilt with the filter-aware links of the indexed fields; observed, then measured;
  post_unindexed                every created payload index dropped (DELETE .../index/<field>), measured (A-B-A
                                control; the graph from the forced rebuild stays);
  tombstoned, rebuilt           the Q6 delete without payload indexes (legs names: they hold no index), no-clause
                                variants; rebuilt only after an effective vacuum rebuild;
  deleted_indexed_hnsw_rebuilt  after the delete: the base-filter indexes again and a forced HNSW rebuild.
Each index build checks qdrant-go's memory plus a 1 GiB allowance against MEM_LIMIT_BUDGET first (rc 4 if not),
waits for green, and records payload_schema with Qdrant's point counts, the count of points where each field is not
empty, and whether segments_count/indexed_vectors_count changed. Every state after pre records its exact and round-1
approximate dense answers against pre; summary.equality_ok uses the exact checks only (equal before the delete, pre
minus the selection as a prefix after it) and lists failures. The summary table puts the exact timings first.
Note: content_with_weight has only a text index, which is not expected to serve match value "": the clause's content
leaf stays (at least partly) unindexed even in indexed_plus_clause_fields. Whether 1.19 uses a keyword index for
is_empty is not exposed by the API: it is read from the timings of the is_empty-bearing filters and from the
telemetry search-path counters. Evidence: indexes_m0.json, indexes_states.json, indexes_timings.json,
indexes_summary.json, end.json, calls.json.

Run (review F5: detached from the terminal; stdout and stderr to a file in the evidence directory's parent):

  RUN=r$(date -u +%Y%m%dt%H%M%S)
  OUT=/home/jo/rf/ragflow_go/docs/develop/audits/go_query_seam_20261008/q1e3/fq21b_measure
  mkdir -p "$OUT"
  nohup python3 -I -B /home/jo/rf/ragflow_go-fq21b/vision_sidecar/harness/fq21b_measure.py \
      --evidence-root /home/jo/rf/ragflow_go --run "$RUN" > "$OUT/$RUN.log" 2>&1 < /dev/null &

  (or the same python3 command inside tmux, with the same redirection). The run cannot be resumed: after any
  interruption, clean up as below and start again from M0 with a new run id.

Crash cleanup (operator):
1. SIGTERM/SIGINT/SIGHUP: let the script finish its cleanup (up to 900 s, plus what was left of the recover budget
   when a recover was pending, plus 60 s of settle). Read end.json: rc, errors, reappeared, recover_pending,
   old_relay_removed. rc 5 or any error names what is left: do steps 2-4 for those names.
2. SIGKILL of the driver or a host reboot: `docker ps -a --filter name=fq21b-relay-<run>` and `docker rm -f` every
   match; confirm `docker ps -a -q -f name=^<container>$` prints nothing. A relay without stdin exits after its
   current request, but an in-flight fill can run for up to 7200 s.
3. A recover may still be running when end.json has recover_pending, or an error "recover may still be running", or
   (no end.json) calls.json ends in phase "recover" and m0_scratch.json is missing: poll GET /collections until
   fq21b_scratch_<run> appears, or until qdrant-go shows no recovery in progress (its log; no col-*-recovery-* temp
   dir under /qdrant/storage). Allow tens of minutes.
4. Drop only the collections of the abandoned run: the end.json journal, or (no end.json) every
   fq21b_{scratch,compare,upsertprobe}_<run>. One DELETE per name through the relay, e.g.
     echo '{"method": "DELETE", "path": "/collections/fq21b_scratch_<run>", "timeout": 600}' | timeout 700 \
       docker run --rm -i --pull never --read-only --user 0:1000 --network ragflow-go-lab_qdrant-go-private \
       --cap-drop ALL --entrypoint /lab-python/bin/python \
       -v /home/jo/rf/ragflow_go-fq21b/vision_sidecar/harness:/x:ro \
       -v /home/jo/rf/ragflow_go/.runtime/vision/python:/lab-python:ro \
       ragflow-go-lab-app:local -I -B /x/fq21b_measure.py relay http://qdrant-go:6333
   then GET /collections again after a few minutes.
5. qdrant-go restarted mid-recover (compose restart "no"): start it as the ledger says, then steps 3-4. Remove an
   abandoned col-<name>-recovery-* temp dir only while no recovery runs.
6. Keep the evidence directory and the backup copy /home/jo/rf/ragflow-go-lab/backups/fq21b/<run>/. A copy cut
   short by a crash during copy-out is partial: check its sha256 against m0_snapshot.json, or delete it.
7. The snapshot under /qdrant/snapshots/<original>/ remains; removing it is a DELETE on the original's snapshot
   endpoint and an operator decision. It does not block the next run.
8. The lock file is released by the kernel when the process dies; do not unlink it while a driver may be running.

--dry-run performs only M0's read-only preconditions (collection list and info, exact counts, a full payload scroll of
the original for the selection, vector reads of the selected ids for the probes, docker stats, /proc/meminfo, disk
usage, the lab SQL select), prints the planned steps and writes no file; exit 3 when a precondition fails."""
import argparse
import datetime
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SIDECAR = os.path.dirname(HERE)
ORIGINAL = "ragflow_18ae692a25c011f0b40b0242ac140007"
TEXT_VECTORS = ("dense", "sparse", "text_lexical")
CASES = ("tcm-q7-r0", "tcm-q1-r0", "tcm-q8-r0")
MAIN_TREE = "/home/jo/rf/ragflow_go"
DEFAULT_STORES = MAIN_TREE + "/.runtime/q1e/stores/LFIX.r20261014t201529"
DEFAULT_MAIN_HARNESS = MAIN_TREE + "/vision_sidecar/harness"
DEFAULT_LAB_PYTHON = MAIN_TREE + "/.runtime/vision/python"
DEFAULT_BACKUP_ROOT = "/home/jo/rf/ragflow-go-lab/backups/fq21b"
# A fixed host path, so every session and checkout contends for the same lock. Nothing at import time may touch the
# filesystem: the relay imports this file in a read-only container without a writable temporary directory.
DEFAULT_LOCK = "/home/jo/rf/ragflow-go-lab/fq21b_measure.lock"
EVIDENCE_REL = "docs/develop/audits/go_query_seam_20261008/q1e3/fq21b_measure"
NETWORK = "ragflow-go-lab_qdrant-go-private"
IMAGE = "ragflow-go-lab-app:local"
QDRANT_CONTAINER = "qdrant-go"
LAB_MYSQL = "ragflow-go-stack-mysql-go-1"
# N10 ingest time: provisional statement, finalised in C0.
TASK_TIME_SQL = "SELECT MAX(update_time) FROM task;"
SELECTION_FIELDS = ["id", "kb_id", "doc_id", "question_kwd", "content_with_weight", "artifact_label", "content_ltks"]
GIB = 1024 ** 3
GB = 1000 ** 3
MIN_DISK_FREE = 50 * GB
MEM_LIMIT_BUDGET = 10 * GIB          # qdrant-go usage + 2 x 3.5 GB stays below this (12 GiB limit)
EXTRA_COLLECTION = int(3.5 * GB)
MIN_HOST_AVAILABLE = 8 * GB
POLL_S = 5
SETTLE_S = 60                        # cleanup watches the collection list this long for a reappearing collection
READ_MARGIN_S = 60                   # host read timeout = call timeout + this
OWN = re.compile(r"^fq21b_(scratch|compare|upsertprobe)_(r\d{8}t\d{6})$")
SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
# Phase budgets in seconds. Every relay call in a phase is bounded by what is left of it.
#   m0: collection info and counts, a 1,000-point payload scroll of ~375k points (~376 pages), the probes' reads.
#   snapshot: a 4.1 GB snapshot; copy_out: docker cp of it (host side, the relay is idle meanwhile).
#   recover: recover plus wait green plus the equality counts. The measure phases: 30-60 queries of <= 300 s each in
#   practice 1-8 s (fq21_clause_latency_ab.json), exact runs and 21 exact counts.
#   rebuild: --rebuild-wait (default 3600: an HNSW/sparse rebuild of the vacuumed segments of 375k x 2048-d points on
#   2 CPUs; Qdrant's initial build of this collection is not recorded, so 3600 s is a cap, not an estimate), plus
#   wait green. fallback: create and indexes, the fill (scroll+upsert of 375k points inside the relay), wait green.
BUDGET = {"m0": 1800, "snapshot": 3600, "copy_out": 3600, "m2_original": 1800, "recover": 7200,
          "pre_delete": 3600, "m4": 1800, "tombstoned": 1800, "rebuild_extra": 3600, "rebuilt": 1800,
          "fallback": 15000, "m4d": 600, "cleanup": 900}
FILL_DEADLINE_S = 7200


def budgets(rebuild_wait):
    # the rebuild phase is --rebuild-wait plus 600 s for the PATCH, the cross-check probe and the last info reads
    normal = sum(v for k, v in BUDGET.items() if k != "fallback") - BUDGET["rebuild_extra"] + rebuild_wait + 600
    return {"normal_s": normal, "fallback_s": normal + BUDGET["fallback"], "relay_timeout_s": normal +
            BUDGET["fallback"] + 1800}


# --mode legs (see legs()): per state 3 cases x (5 alternating rounds of up to 7 bodies, approximate, 1-8 s each
# in step M) plus one exact send per body (up to tens of seconds for an exact hybrid over 375k points): 3600 s.
LEGS_BUDGET = {"m0": 1800, "snapshot": 3600, "copy_out": 3600, "recover": 7200, "pre": 3600, "m4": 1800,
               "tombstoned": 3600, "rebuilt": 3600, "cleanup": 900}
WATCH_CONTAINER = "mempalace-mine"
BASE_FILTER_FIELDS = ("kb_id", "available_int", "artifact_group_kind", "navigation_kind_kwd")
REUSE_FROM = "r20261015t125812"


# --mode indexes: payload indexes the base filter (and the document_ids filters) use, created on scratch only.
INDEX_FIELDS = (("kb_id", "keyword"), ("available_int", "integer"), ("artifact_group_kind", "keyword"),
                ("navigation_kind_kwd", "keyword"), ("doc_id", "keyword"))
CLAUSE_INDEX_FIELDS = (("question_kwd", "keyword"), ("artifact_label", "keyword"))
INDEX_BUDGET = {"index_build": 3600}
INDEX_MEM_ALLOWANCE = GIB            # stated allowance for the payload indexes of one build
CLAUSE_CONTENT_NOTE = ("content_with_weight has only a text index (payload_schema data_type text); a text index is "
                       "not expected to serve match value \"\", so the clause's content leaf stays (at least partly) "
                       "unindexed even in indexed_plus_clause_fields")
STATE_LABELS = {"pre": "unindexed baseline",
                "indexed": "payload index only (base filter fields; no HNSW rebuild)",
                "indexed_plus_clause_fields": "payload index only (+ question_kwd, artifact_label; no HNSW rebuild)",
                "indexed_hnsw_rebuilt": "payload indexes + forced HNSW rebuild (filter-aware links)",
                "post_unindexed": "payload indexes dropped (control; the graph from the forced rebuild stays)",
                "tombstoned": "after the delete, no payload index",
                "rebuilt": "after the delete and the vacuum rebuild, no payload index",
                "deleted_indexed_hnsw_rebuilt": "after the delete: base-filter indexes + forced HNSW rebuild"}
DENSE_VARIANTS = ("dense_with", "dense_without", "dense_without_payload_on", "dense_kb_only")


def budgets_legs(rebuild_wait, mode="legs"):
    total = sum(LEGS_BUDGET.values()) + rebuild_wait + 600
    if mode == "indexes":
        # three index builds and one index drop; two forced HNSW rebuilds; five more measured states (indexed,
        # indexed_plus_clause_fields, indexed_hnsw_rebuilt, post_unindexed, deleted_indexed_hnsw_rebuilt)
        total += 4 * INDEX_BUDGET["index_build"] + 2 * (rebuild_wait + 600) + 5 * LEGS_BUDGET["pre"]
    return {"with_new_snapshot_s": total, "with_reused_snapshot_s": total - LEGS_BUDGET["snapshot"]
            - LEGS_BUDGET["copy_out"], "relay_timeout_s": total + 1800}


class Refused(Exception):
    pass


# ================================================================================================ relay (container)
def http_call(base, method, path, body=None, timeout=120):
    """One Qdrant call: {"status", "result", "time", "elapsed_ms", "error"}."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    except Exception as e:  # noqa: BLE001 - reported to the host as a failed call
        return {"status": None, "result": None, "time": None, "elapsed_ms": round((time.monotonic() - start) * 1000, 1),
                "error": "%s: %s" % (type(e).__name__, e)}
    elapsed = round((time.monotonic() - start) * 1000, 1)
    try:
        parsed = json.loads(raw) if raw else {}
    except ValueError:
        parsed = {"raw": raw[:2000].decode("utf-8", "replace")}
    ok = 200 <= status < 300
    return {"status": status, "result": parsed.get("result") if ok else None, "time": parsed.get("time"),
            "elapsed_ms": elapsed, "error": None if ok else json.dumps(parsed.get("status", parsed))[:2000]}


def relay_copy(base, req):
    """Fill `dst` from `src` by scroll and upsert inside the container (no vector data crosses the pipe). Points in
    `empty_ids` are written with their payload and `"vector": {}` (plan Q7 D5). Every call is bounded by `timeout`
    and by what is left of `deadline_s`."""
    src, dst, timeout = req["src"], req["dst"], req.get("timeout", 300)
    empty = set(req.get("empty_ids") or [])
    deadline = time.monotonic() + req.get("deadline_s", FILL_DEADLINE_S)
    copied, emptied, offset, pages = 0, 0, None, 0
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            return {"status": None, "error": "copy deadline exceeded", "result": {"copied": copied}}
        body = {"limit": req.get("page", 256), "with_payload": True, "with_vector": True}
        if offset is not None:
            body["offset"] = offset
        page = http_call(base, "POST", "/collections/%s/points/scroll" % src, body, min(timeout, left))
        if page["status"] != 200:
            return dict(page, result={"copied": copied})
        points = page["result"]["points"]
        if points:
            out = []
            for p in points:
                vector = {} if str(p["id"]) in empty else (p.get("vector") or {})
                emptied += str(p["id"]) in empty
                out.append({"id": p["id"], "vector": vector, "payload": p.get("payload")})
            left = deadline - time.monotonic()
            if left <= 0:
                return {"status": None, "error": "copy deadline exceeded", "result": {"copied": copied}}
            up = http_call(base, "PUT", "/collections/%s/points?wait=true" % dst, {"points": out}, min(timeout, left))
            if up["status"] != 200:
                return dict(up, result={"copied": copied})
        copied += len(points)
        pages += 1
        offset = page["result"].get("next_page_offset")
        if offset is None:
            break
    return {"status": 200, "result": {"copied": copied, "pages": pages, "emptied": emptied}, "error": None}


def relay_main(base):
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
            if req.get("op") == "copy":
                out = relay_copy(base, req)
            else:
                out = http_call(base, req["method"], req["path"], req.get("body"), req.get("timeout", 120))
        except Exception as e:  # noqa: BLE001
            out = {"status": None, "result": None, "error": "relay: %s: %s" % (type(e).__name__, e)}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()


# ================================================================================================ host: access
def guard(method, path, original, run):
    """Refuses any call that could write to a collection this run does not own (the original takes only reads and
    the snapshot create)."""
    p = path.split("?", 1)[0]
    if p in ("/collections", "/telemetry") and method == "GET":
        return
    m = re.match(r"^/collections/([A-Za-z0-9_-]+)(/.*)?$", p)
    if not m:
        raise Refused("%s %s: not a collection path" % (method, path))
    name, rest = m.group(1), m.group(2) or ""
    if name == original:
        allowed = {("GET", ""), ("GET", "/snapshots"), ("POST", "/snapshots"), ("POST", "/points/scroll"),
                   ("POST", "/points/count"), ("POST", "/points/query"), ("POST", "/points")}
        if (method, rest) not in allowed:
            raise Refused("%s %s: the original collection takes only reads and the snapshot create" % (method, path))
        return
    own = OWN.match(name)
    if not own or own.group(2) != run:
        raise Refused("%s %s: not a collection of run %s" % (method, path, run))


def relay_argv(qdrant_url, lab_python, total_timeout, name):
    return ["timeout", str(total_timeout), "docker", "run", "--rm", "-i", "--name", name, "--pull", "never",
            "--read-only", "--user", "0:1000", "--network", NETWORK, "--cap-drop", "ALL", "--security-opt",
            "no-new-privileges", "--entrypoint", "/lab-python/bin/python", "-v", "%s:/x:ro" % HERE,
            "-v", "%s:/lab-python:ro" % lab_python, IMAGE, "-I", "-B", "/x/" + os.path.basename(__file__), "relay",
            qdrant_url]


def docker_rm(name):
    r = subprocess.run(["timeout", "60", "docker", "rm", "-f", name], capture_output=True, text=True, timeout=90)
    return {"name": name, "rc": r.returncode, "stderr": r.stderr[-300:]}


def docker_present(name):
    """True when a container of exactly this name exists (running or not)."""
    r = subprocess.run(["timeout", "60", "docker", "ps", "-a", "-q", "-f", "name=^%s$" % name], capture_output=True,
                       text=True, timeout=90)
    if r.returncode != 0:
        raise RuntimeError("docker ps failed rc=%d: %s" % (r.returncode, r.stderr[-300:]))
    return bool(r.stdout.strip())


class Relay:
    def __init__(self, argv, original, run, log=None, name=None, remove=docker_rm, present=docker_present):
        self.argv, self.original, self.run, self.log, self.name, self.remove = argv, original, run, log, name, remove
        self.present = present
        self.err = tempfile.TemporaryFile()      # host side only; the relay's stderr, quoted when it exits
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err)
        self.buf = b""
        self.broken = False
        self.removed = None
        self.phase_name, self.deadline = None, None

    def phase(self, name, seconds):
        self.phase_name, self.deadline = name, time.monotonic() + seconds

    def remaining(self):
        return None if self.deadline is None else self.deadline - time.monotonic()

    def alive(self):
        return self.proc.poll() is None and not self.broken

    def _readline(self, timeout):
        deadline = time.monotonic() + timeout
        sel = selectors.DefaultSelector()
        sel.register(self.proc.stdout, selectors.EVENT_READ)
        try:
            while b"\n" not in self.buf:
                left = deadline - time.monotonic()
                if left <= 0 or not sel.select(left):
                    raise TimeoutError("relay answer not received within %ss" % round(timeout, 1))
                chunk = os.read(self.proc.stdout.fileno(), 1 << 20)
                if not chunk:
                    raise EOFError("relay exited (rc=%s): %s" % (self.proc.poll(), self.stderr_tail()))
                self.buf += chunk
        finally:
            sel.close()
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def stderr_tail(self):
        try:
            self.proc.wait(timeout=5)
            self.err.seek(0)
            return self.err.read()[-600:].decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return ""

    def send(self, req, timeout):
        if self.broken:
            raise RuntimeError("relay is broken; a fresh relay is required")
        try:
            self.proc.stdin.write((json.dumps(req) + "\n").encode())
            self.proc.stdin.flush()
            return self._readline(timeout + READ_MARGIN_S)
        except BaseException:
            # A request may still be in flight: never reuse this relay, and stop its container.
            self.abort()
            raise

    def bounded(self, timeout):
        left = self.remaining()
        if left is not None:
            if left <= 0:
                raise TimeoutError("phase %s exceeded its budget" % self.phase_name)
            timeout = min(timeout, max(1.0, left))
        return timeout

    def call(self, method, path, body=None, timeout=120, ok=(200,)):
        guard(method, path, self.original, self.run)
        timeout = self.bounded(timeout)
        out = self.send({"method": method, "path": path, "body": body, "timeout": timeout}, timeout)
        if self.log is not None:
            raw = json.dumps(body, sort_keys=True).encode() if body is not None else b""
            self.log.append({"phase": self.phase_name, "method": method, "path": path, "status": out.get("status"),
                             "elapsed_ms": out.get("elapsed_ms"), "qdrant_time": out.get("time"),
                             "body_sha256": hashlib.sha256(raw).hexdigest() if raw else None, "body_bytes": len(raw),
                             "error": out.get("error")})
        if ok is not None and out.get("status") not in ok:
            raise RuntimeError("%s %s answered %s: %s" % (method, path, out.get("status"), out.get("error")))
        return out

    def copy(self, src, dst, empty_ids, timeout=300, deadline_s=FILL_DEADLINE_S):
        guard("POST", "/collections/%s/points/scroll" % src, self.original, self.run)
        guard("PUT", "/collections/%s/points" % dst, self.original, self.run)
        deadline_s = self.bounded(deadline_s)
        out = self.send({"op": "copy", "src": src, "dst": dst, "empty_ids": empty_ids, "timeout": timeout,
                         "deadline_s": deadline_s}, deadline_s)
        if out.get("status") != 200:
            raise RuntimeError("copy %s -> %s failed: %s" % (src, dst, out.get("error")))
        return out["result"]

    def abort(self, retry_removal=True):
        """Stops the relay for good: removes its container (killing `timeout`/`docker run` does not stop it). A
        failed `docker rm -f` (non-zero rc or an exception) is retried once and the container's absence is checked
        with `docker ps`; `removed["ok"]` is False when it may still exist (review F2). A later abort retries unless
        `retry_removal` is False (close)."""
        self.broken = True
        if self.name and self.remove and not (self.removed or {}).get("ok") and (retry_removal or self.removed is None):
            attempts = []
            for _ in range(2):
                try:
                    r = self.remove(self.name) or {}
                    attempts.append(r)
                    if r.get("rc", 0) == 0 and not r.get("error"):
                        break
                except Exception as e:  # noqa: BLE001
                    attempts.append({"error": "%s: %s" % (type(e).__name__, e)})
            try:
                still = self.present(self.name)
            except Exception as e:  # noqa: BLE001
                still = None
                attempts.append({"present_error": "%s: %s" % (type(e).__name__, e)})
            self.removed = {"name": self.name, "attempts": attempts, "present_after": still, "ok": still is False}
        if self.proc.poll() is None:
            self.proc.kill()
        try:
            self.proc.wait(timeout=30)
        except Exception:  # noqa: BLE001
            pass

    def close(self):
        if not self.broken:
            try:
                if self.proc.stdin and not self.proc.stdin.closed:
                    self.proc.stdin.close()
                self.proc.wait(timeout=30)
            except Exception:  # noqa: BLE001
                self.abort()
        else:
            self.abort(retry_removal=False)
        for stream in (self.proc.stdin, self.proc.stdout):
            try:
                if stream and not stream.closed:
                    stream.close()
            except Exception:  # noqa: BLE001
                pass
        self.err.close()


class Host:
    """Host-side reads outside Qdrant; replaced by fakes in tests."""

    def docker_mem(self):
        r = subprocess.run(["timeout", "60", "docker", "stats", "--no-stream", "--format", "{{.MemUsage}}",
                            QDRANT_CONTAINER], capture_output=True, text=True, timeout=90)
        if r.returncode != 0:
            raise RuntimeError("docker stats failed: %s" % r.stderr[-300:])
        used, limit = [parse_size(x) for x in r.stdout.strip().split("/")]
        return {"raw": r.stdout.strip(), "used": used, "limit": limit}

    def docker_stats(self, name):
        """One `docker stats` sample of a container (read-only), or the error."""
        r = subprocess.run(["timeout", "60", "docker", "stats", "--no-stream", "--format", "{{json .}}", name],
                           capture_output=True, text=True, timeout=90)
        if r.returncode != 0:
            return {"name": name, "at": utcnow(), "error": r.stderr[-300:]}
        try:
            return dict(json.loads(r.stdout.strip().splitlines()[-1]), at=utcnow())
        except (ValueError, IndexError):
            return {"name": name, "at": utcnow(), "raw": r.stdout[-300:]}

    def mem_available(self):
        with open("/proc/meminfo") as stream:
            for line in stream:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
        raise RuntimeError("MemAvailable not in /proc/meminfo")

    def disk_free(self, path):
        return shutil.disk_usage(path).free

    def task_time(self):
        r = subprocess.run(["timeout", "60", "docker", "exec", "-i", LAB_MYSQL, "sh", "-c",
                            'MYSQL_PWD="$(cat /run/secrets/mysql-password)" exec mysql -ugolab ragflow_go --batch -N'],
                           input=TASK_TIME_SQL, capture_output=True, text=True, timeout=90)
        if r.returncode != 0:
            return {"sql": TASK_TIME_SQL, "value": None, "error": r.stderr[-300:], "verified": False}
        return {"sql": TASK_TIME_SQL, "value": r.stdout.strip(), "error": None, "verified": False}

    def copy_snapshot(self, collection, name, dest_dir):
        os.makedirs(dest_dir, exist_ok=False)
        src = "%s:/qdrant/snapshots/%s/%s" % (QDRANT_CONTAINER, collection, name)
        r = subprocess.run(["timeout", str(BUDGET["copy_out"]), "docker", "cp", src, dest_dir + "/"],
                           capture_output=True, text=True, timeout=BUDGET["copy_out"] + 60)
        if r.returncode != 0:
            raise RuntimeError("docker cp failed: %s" % r.stderr[-300:])
        return os.path.join(dest_dir, name)


def parse_size(text):
    m = re.fullmatch(r"\s*([0-9.]+)\s*([KMGT]?i?B)\s*", text)
    if not m:
        raise ValueError("unparsed size %r" % text)
    unit = m.group(2)
    mult = {"B": 1, "KB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3, "TB": 1000 ** 4,
            "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "TiB": 1024 ** 4}[unit]
    return int(float(m.group(1)) * mult)


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def load_string_utils(path):
    spec = importlib.util.spec_from_file_location("fq21b_worktree_string_utils", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "has_evidence_text"):
        raise Refused("%s has no has_evidence_text (not the C1 string_utils)" % path)
    return module


def load_main_harness(path):
    if path not in sys.path:
        sys.path.insert(0, path)
    import q1e_prodbug  # noqa: E402
    import q1e_qdrant_proxy  # noqa: E402
    return q1e_prodbug, q1e_qdrant_proxy


# ================================================================================================ host: selection
def questions_of(payload):
    q = payload.get("question_kwd")
    return q if isinstance(q, list) else ([q] if q else [])


def is_chunk_row(payload):
    """The chunk_row precondition (Q1, `_make_point` admission): a tokenized chunk."""
    return isinstance(payload.get("content_with_weight"), str) and isinstance(payload.get("content_ltks"), str)


def evidence_sha256(payload):
    return hashlib.sha256(canonical([payload.get("question_kwd"), payload.get("content_with_weight"),
                                     payload.get("artifact_label"), payload.get("content_ltks")]).encode()).hexdigest()


def selection_sha256(rows, predicate_sha256):
    """N10: over the rows and the predicate file's digest only (no path, no time)."""
    return hashlib.sha256(canonical({"predicate_sha256": predicate_sha256, "rows": rows}).encode()).hexdigest()


def scroll_all(relay, collection, body, timeout=120, max_pages=100000):
    offset, pages = None, 0
    while True:
        b = dict(body)
        if offset is not None:
            b["offset"] = offset
        result = relay.call("POST", "/collections/%s/points/scroll" % collection, b, timeout)["result"]
        for p in result["points"]:
            yield p
        offset = result.get("next_page_offset")
        pages += 1
        if offset is None:
            return
        if pages >= max_pages:
            raise RuntimeError("scroll exceeded %d pages" % max_pages)


def select(relay, collection, su, su_path):
    rows, scanned, non_chunk = [], 0, 0
    for p in scroll_all(relay, collection, {"limit": 1000, "with_payload": SELECTION_FIELDS, "with_vector": False}):
        scanned += 1
        payload = p.get("payload") or {}
        if not is_chunk_row(payload):
            non_chunk += 1
            continue
        if su.has_evidence_text(questions_of(payload), payload.get("content_with_weight"),
                                payload.get("artifact_label")):
            continue
        rows.append({"kb_id": payload.get("kb_id"), "doc_id": payload.get("doc_id"), "id": payload.get("id"),
                     "storage_id": str(p["id"]), "evidence_sha256": evidence_sha256(payload)})
    rows.sort(key=lambda r: r["storage_id"])
    source = {"path": su_path, "sha256": file_sha256(su_path)}
    by_kb = {}
    for r in rows:
        by_kb[r["kb_id"]] = by_kb.get(r["kb_id"], 0) + 1
    return {"collection": collection, "generated_at": utcnow(), "predicate_source": source, "rows": rows,
            "sha256": selection_sha256(rows, source["sha256"]), "scanned": scanned, "non_chunk_rows": non_chunk,
            "by_kb": by_kb}


# ======================================================================================== host: the retired clause
# The M1 bodies come from stores recorded before remedy B, whose lab text bodies carry the retired query-time clause
# (testdata/fq21_unembedded_clause.json). The harness no longer knows it (step H); this private copy of the retired
# normaliser serves only these historical bodies and goes with this script at step B.
RETIRED_CLAUSE_FILE = os.path.join(SIDECAR, "testdata", "fq21_unembedded_clause.json")
QUERY_PATH = re.compile(r"^/collections/([A-Za-z0-9_-]+)/points/query$")


def _retired_clause():
    with open(RETIRED_CLAUSE_FILE, encoding="utf-8") as stream:     # read on use: the relay imports this file
        text = stream.read()
    return text, json.loads(text)


def _text_collection(name):
    return not name.endswith("_vision") and not name.startswith("ragflow_doc_meta_")


def _similarity_leaves(body):
    prefetch = body.get("prefetch")
    if isinstance(prefetch, dict):
        prefetch = [prefetch]
    if isinstance(prefetch, list) and prefetch:
        return prefetch
    return [body] if body.get("using") is not None and "filter" in body else []


def strip_retired_clause(entries):
    """(entries, record): the lab's text-collection points/query entries with exactly one retired clause stripped per
    leaf by textual removal, checked structurally (the retired q1e_prodbug.fq21_normalise, lab side).
    record = {"stripped", "bodies", "missing": [seq], "unexpected": [seq]}; a stripped entry carries fq21_stripped."""
    clause_text, clause = _retired_clause()

    def clauses(node):
        flt = node.get("filter") if isinstance(node, dict) else None
        return sum(1 for c in (flt or {}).get("must_not") or [] if c == clause)
    record = {"stripped": 0, "bodies": 0, "missing": [], "unexpected": []}
    out = []
    for e in entries:
        request = e.get("request") or ""
        m = QUERY_PATH.match(e.get("path", "")) if e.get("method") == "POST" else None
        mentions = request.count(clause_text)
        loose = '"content_with_weight","match":{"value":""}' in request or '"key":"question_kwd"' in request
        if not m or not _text_collection(m.group(1)):
            if mentions or loose:
                record["unexpected"].append(e.get("seq"))
            out.append(e)
            continue
        try:
            body = json.loads(request)
        except ValueError:
            out.append(e)
            continue
        found = _similarity_leaves(body) if isinstance(body, dict) else []
        counts = [clauses(leaf) for leaf in found]
        if not found or all(c == 0 for c in counts):
            if mentions or loose:
                record["unexpected"].append(e.get("seq"))
            elif found:
                record["missing"].append(e.get("seq"))
            out.append(e)
            continue
        if any(c != 1 for c in counts) or mentions != len(found) or request.count("," + clause_text) != len(found):
            record["unexpected" if any(c > 1 for c in counts) or mentions != sum(counts) else "missing"].append(
                e.get("seq"))
            out.append(e)
            continue
        stripped = request.replace("," + clause_text, "")
        expected = json.loads(request)
        for leaf in _similarity_leaves(expected):
            leaf["filter"]["must_not"] = [c for c in leaf["filter"]["must_not"] if c != clause]
        try:
            ok = json.loads(stripped) == expected and '"key":"question_kwd"' not in stripped and \
                '"content_with_weight","match":{"value":""}' not in stripped
        except ValueError:
            ok = False
        if not ok:
            record["unexpected"].append(e.get("seq"))
            out.append(e)
            continue
        new = dict(e, request=stripped)
        new["fq21_stripped"] = len(found)
        record["stripped"] += len(found)
        record["bodies"] += 1
        out.append(new)
    return out, record


# ================================================================================================ host: bodies, probes
def leaves(body):
    prefetch = body.get("prefetch")
    if isinstance(prefetch, dict):
        prefetch = [prefetch]
    return prefetch if isinstance(prefetch, list) and prefetch else []


def with_has_id(body, ids, usings=("dense",)):
    """`must_not has_id [ids]` inside the own filter of each leaf using one of `usings` (M3: dense leaves)."""
    out = json.loads(json.dumps(body))
    for leaf in leaves(out):
        if leaf.get("using") in usings:
            leaf.setdefault("filter", {}).setdefault("must_not", []).append({"has_id": list(ids)})
    return out


def dense_only(body):
    """The S14 dense-only form of a hybrid body's dense leaf."""
    leaf = next(x for x in leaves(body) if x.get("using") == "dense")
    out = {k: json.loads(json.dumps(v)) for k, v in leaf.items() if k != "params"}
    out.update({"with_payload": False, "with_vector": False})
    return out


def load_bodies(stores, cases, collection, pb):
    out = {}
    for case in cases:
        path = os.path.join(stores, case + ".json")
        with open(path, "rb") as stream:
            raw = stream.read()
        store = json.loads(raw)
        entries = [e for e in store["entries"] if e.get("method") == "POST"
                   and e.get("path") == "/collections/%s/points/query" % collection]
        if len(entries) != 1:
            raise Refused("%s: %d text points/query entries, expected 1" % (case, len(entries)))
        normalised, record = strip_retired_clause(entries)
        with_clause = json.loads(entries[0]["request"])
        if record["missing"] or record["unexpected"] or record["stripped"] != len(leaves(with_clause)) \
                or not normalised[0].get("fq21_stripped"):
            raise Refused("%s: the retired clause is not exactly once per leaf: %s" % (case, record))
        out[case] = {"store": path, "store_sha256": hashlib.sha256(raw).hexdigest(), "seq": entries[0].get("seq"),
                     "with": with_clause, "without": json.loads(normalised[0]["request"]), "record": record}
    return out


def leaf_filter(body):
    """The dense leaf's filter without the clause (the scope of every probe)."""
    return json.loads(json.dumps(next(x for x in leaves(body) if x.get("using") == "dense")["filter"]))


def retrieve(relay, collection, ids, vectors, timeout=120):
    out = {}
    for i in range(0, len(ids), 256):
        res = relay.call("POST", "/collections/%s/points" % collection,
                         {"ids": ids[i:i + 256], "with_vector": list(vectors), "with_payload": ["doc_id", "kb_id"]},
                         timeout)["result"]
        for p in res:
            out[str(p["id"])] = p
    return out


def title_terms(row, rows, vecs):
    """The sparse entries of `row` that occur in no selected row of another document (review #7: the shared
    embedding-text tokens of every selected row would otherwise dominate the df effect)."""
    other = set()
    for r in rows:
        if r["doc_id"] != row["doc_id"]:
            other.update(((vecs[r["storage_id"]].get("vector") or {}).get("sparse") or {}).get("indices") or [])
    sv = (vecs[row["storage_id"]].get("vector") or {}).get("sparse") or {}
    keep = [(i, v) for i, v in zip(sv.get("indices") or [], sv.get("values") or []) if i not in other]
    return {"indices": [i for i, _ in keep], "values": [v for _, v in keep], "dropped": len(sv.get("indices") or [])
            - len(keep)}


def derive_probes(relay, collection, selection, bodies):
    """The IDF probes (M1): a sparse probe on the title terms of an affected document (only its indices that no
    selected row of another document has), a sparse probe whose tokens occur in no selected row (checked against the
    selection's sparse and text_lexical indices), and a keyword-only text_lexical probe from a row with evidence text
    in the same document; plus the S14 dense-only leaves."""
    ids = [r["storage_id"] for r in selection["rows"]]
    vecs = retrieve(relay, collection, ids, ("sparse", "text_lexical"))
    if len(vecs) != len(ids):
        raise Refused("retrieve returned %d of %d selected points" % (len(vecs), len(ids)))
    used = set()
    for p in vecs.values():
        for name in ("sparse", "text_lexical"):
            used.update(((p.get("vector") or {}).get(name) or {}).get("indices") or [])
    first = bodies[CASES[0]]["without"]
    scope = leaf_filter(first)
    kbs = set()
    for cond in scope.get("must") or []:
        if cond.get("key") == "kb_id":
            match = cond.get("match") or {}
            kbs.update(match.get("any") or ([match["value"]] if "value" in match else []))
    in_scope = [r for r in selection["rows"] if r["kb_id"] in kbs]
    if not in_scope:
        raise Refused("no selected row in the recorded bodies' datasets %s" % sorted(kbs))
    per_doc = {}
    for r in in_scope:
        per_doc.setdefault(r["doc_id"], []).append(r)
    title = None
    for doc in sorted(per_doc, key=lambda d: (-len(per_doc[d]), d)):
        terms = title_terms(per_doc[doc][0], selection["rows"], vecs)
        if terms["indices"]:
            title = (doc, per_doc[doc][0], terms)
            break
    if title is None:
        raise Refused("no affected document has a sparse index outside the other documents' selected rows")
    doc, title_row, title_vec = title
    same_doc = json.loads(json.dumps(scope))
    same_doc.setdefault("must", []).append({"key": "doc_id", "match": {"value": doc}})
    same_doc.setdefault("must_not", []).append({"has_id": ids})
    lex = relay.call("POST", "/collections/%s/points/scroll" % collection,
                     {"limit": 1, "filter": same_doc, "with_payload": False, "with_vector": ["text_lexical"]})
    lex_points = lex["result"]["points"]
    if not lex_points:
        raise Refused("document %s has no row with evidence text" % doc)
    lex_vec = lex_points[0]["vector"]["text_lexical"]
    noshare = None
    flt = json.loads(json.dumps(scope))
    flt.setdefault("must_not", []).append({"has_id": ids})
    for n, p in enumerate(scroll_all(relay, collection, {"limit": 256, "filter": flt, "with_payload": False,
                                                          "with_vector": ["sparse"]})):
        sv = (p.get("vector") or {}).get("sparse") or {}
        keep = [(i, v) for i, v in zip(sv.get("indices") or [], sv.get("values") or []) if i not in used]
        if len(keep) >= 3:
            noshare = {"source_id": str(p["id"]), "indices": [i for i, _ in keep], "values": [v for _, v in keep]}
            break
        if n >= 20000:
            break
    if noshare is None:
        raise Refused("no row with three sparse indices outside the selection's indices")

    def probe(using, vec):
        return {"query": {"indices": list(vec["indices"]), "values": list(vec["values"])}, "using": using,
                "filter": json.loads(json.dumps(scope)), "limit": 1024, "with_payload": False, "with_vector": False}

    return {
        "doc_id": doc, "selected_in_doc": len(per_doc[doc]), "selection_indices": len(used),
        "sparse_title": {"source_id": title_row["storage_id"], "indices_dropped": title_vec["dropped"],
                         "body": probe("sparse", title_vec)},
        "sparse_noshare": {"source_id": noshare["source_id"],
                           "body": probe("sparse", {"indices": noshare["indices"], "values": noshare["values"]})},
        "keyword_text_lexical": {"source_id": str(lex_points[0]["id"]), "body": probe("text_lexical", lex_vec)},
    }


# ================================================================================================ host: measurement
def answer(result):
    points = result.get("points", result) if isinstance(result, dict) else result
    return [[str(p["id"]), p.get("score")] for p in points or []]


def query(relay, collection, body, timeout=300):
    out = relay.call("POST", "/collections/%s/points/query" % collection, body, timeout)
    return {"answer": answer(out["result"]), "elapsed_ms": out["elapsed_ms"], "qdrant_time": out["time"]}


def compare(a, b):
    ids_a, ids_b = [x[0] for x in a], [x[0] for x in b]
    return {"equal_ids": ids_a == ids_b, "equal_ids_and_scores": a == b, "n": [len(a), len(b)],
            "overlap": len(set(ids_a) & set(ids_b))}


def selected_in(ans, selected):
    return sorted({pid for pid, _ in ans if pid in selected})


def latency_run(relay, collection, variants, sends=5):
    """`sends` alternating rounds over the named bodies. Every reply is kept (review #8):
    {name: {"sends": [{"ms", "qdrant_time", "answer"}], "median_ms"}}."""
    out = {name: {"sends": []} for name in variants}
    for _ in range(sends):
        for name, body in variants.items():
            r = query(relay, collection, body)
            out[name]["sends"].append({"ms": r["elapsed_ms"], "qdrant_time": r["qdrant_time"], "answer": r["answer"]})
    for v in out.values():
        ms = sorted(s["ms"] for s in v["sends"])
        v["median_ms"] = ms[len(ms) // 2] if ms else None
    return out


def latency_checks(run, reference, selected):
    """Per send: the selected ids in the reply and the overlap with the exact reference answer."""
    per_send = [{"selected": selected_in(s["answer"], selected), "vs_reference": compare(reference, s["answer"])}
                for s in run["sends"]]
    return {"per_send": per_send, "selected_any_send": sorted({i for p in per_send for i in p["selected"]}),
            "min_overlap": min((p["vs_reference"]["overlap"] for p in per_send), default=None)}


def info(relay, collection):
    r = relay.call("GET", "/collections/" + collection)["result"]
    out = {k: r.get(k) for k in ("status", "optimizer_status", "points_count", "indexed_vectors_count",
                                 "segments_count", "vectors_count")}
    out.update({"config": r.get("config"), "payload_schema": r.get("payload_schema")})
    return out


def brief(i):
    return {k: v for k, v in i.items() if k not in ("config", "payload_schema")}


def count(relay, collection, flt):
    body = {"exact": True} if flt is None else {"filter": flt, "exact": True}
    return relay.call("POST", "/collections/%s/points/count" % collection, body, timeout=600)["result"]["count"]


def exact_total(relay, collection):
    """The exact point count (info's points_count is approximate; review F7)."""
    return count(relay, collection, None)


def vector_counts(relay, collection):
    return {name: count(relay, collection, {"must": [{"has_vector": name}]}) for name in TEXT_VECTORS}


def collections(relay):
    return sorted(c["name"] for c in relay.call("GET", "/collections")["result"]["collections"])


def wait_green(relay, collection, timeout_s, poll_s=None):
    poll_s = POLL_S if poll_s is None else poll_s
    deadline, seen = time.monotonic() + timeout_s, []
    while True:
        i = info(relay, collection)
        snap = {k: i[k] for k in ("status", "optimizer_status", "segments_count", "indexed_vectors_count")}
        if not seen or seen[-1]["state"] != snap:
            seen.append({"at": utcnow(), "state": snap})
        if i["status"] == "green" and i["optimizer_status"] == "ok":
            return seen
        if time.monotonic() > deadline:
            raise TimeoutError("%s not green within %ss: %s" % (collection, timeout_s, snap))
        time.sleep(poll_s)


STATE_KEYS = ("status", "optimizer_status", "segments_count", "indexed_vectors_count")
REBUILD_KEYS = ("segments_count", "indexed_vectors_count")


def observe_rebuild(relay, collection, before, timeout_s, poll_s=None):
    """Polls collection info after the optimizer PATCH. A rebuild is observed only when segments_count or
    indexed_vectors_count differ from `before` (the info read before the PATCH, so a rebuild that finishes before the
    first poll still counts); a status flip alone is not one (review #5). It ends when green again."""
    poll_s = POLL_S if poll_s is None else poll_s
    base = {k: before[k] for k in STATE_KEYS}
    seen, changed = [{"at": utcnow(), "state": base}], False
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        time.sleep(poll_s)
        i = info(relay, collection)
        snap = {k: i[k] for k in STATE_KEYS}
        if snap != seen[-1]["state"]:
            seen.append({"at": utcnow(), "state": snap})
        if any(snap[k] != base[k] for k in REBUILD_KEYS):
            changed = True
        if changed and i["status"] == "green" and i["optimizer_status"] == "ok":
            indexed = [base["indexed_vectors_count"], snap["indexed_vectors_count"]]
            return {"observed": True, "states": seen, "indexed_vectors_count": indexed,
                    "indexed_drop": (indexed[0] - indexed[1]) if None not in indexed else None}
    return {"observed": False, "states": seen}


def utcnow():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Evidence:
    def __init__(self, path):
        self.path = path
        os.makedirs(path, exist_ok=False)

    def write(self, name, value):
        tmp = os.path.join(self.path, name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=1, sort_keys=True, ensure_ascii=False)
            stream.write("\n")
        os.replace(tmp, os.path.join(self.path, name))


# ================================================================================================ host: steps
def preconditions(relay, host, args):
    names = collections(relay)
    own = [n for n in names if n.startswith("fq21b_")]
    if own:
        raise Refused("fq21b_* collections exist: %s" % own)
    if args.collection not in names:
        raise Refused("%s does not exist" % args.collection)
    i = info(relay, args.collection)
    if i["status"] != "green":
        raise Refused("%s is %s" % (args.collection, i["status"]))
    params = (i.get("config") or {}).get("params") or {}
    sparse_names = set((params.get("sparse_vectors") or {}))
    dense_names = set(params.get("vectors") or {}) if isinstance(params.get("vectors"), dict) else set()
    if not {"dense"} <= dense_names or not {"sparse", "text_lexical"} <= sparse_names:
        raise Refused("unexpected vector config: dense %s sparse %s" % (sorted(dense_names), sorted(sparse_names)))
    disk = {p: host.disk_free(p) for p in sorted({"/", args.backup_root_parent, args.evidence_root})}
    mem = host.docker_mem()
    available = host.mem_available()
    task_time = host.task_time()
    checks = {
        "disk_ok": all(v >= MIN_DISK_FREE for v in disk.values()),
        "memory_ok": mem["used"] + 2 * EXTRA_COLLECTION < MEM_LIMIT_BUDGET and available >= MIN_HOST_AVAILABLE,
        # review #10: no identity record without the N10 ingest time
        "task_time_ok": not task_time.get("error") and task_time.get("value") not in (None, "", "NULL"),
    }
    return {"at": utcnow(), "collections": names, "info": brief(i), "config": i.get("config"),
            "payload_schema": i.get("payload_schema"), "vector_counts": vector_counts(relay, args.collection),
            "without_dense": count(relay, args.collection, {"must_not": [{"has_vector": "dense"}]}),
            "exact_total": exact_total(relay, args.collection),
            "disk_free": disk, "docker_mem": mem, "host_mem_available": available, "checks": checks,
            "task_time": task_time}


def memory_gate(relay, host, step):
    others = [n for n in collections(relay) if n.startswith("fq21b_")]
    if others:
        raise Refused("%s: another fq21b collection exists: %s" % (step, others))
    mem, available = host.docker_mem(), host.mem_available()
    if not (mem["used"] + 2 * EXTRA_COLLECTION < MEM_LIMIT_BUDGET and available >= MIN_HOST_AVAILABLE):
        raise Refused("%s: memory precondition fails: qdrant %s, host available %d" % (step, mem["raw"], available))
    return {"step": step, "docker_mem": mem, "host_mem_available": available}


def journal(args, name):
    """Records a collection this invocation is about to create or recover (cleanup drops only these)."""
    own = OWN.match(name)
    if not own or own.group(2) != args.run:
        raise Refused("not a collection of this run: " + name)
    if name not in args.journal:
        args.journal.append(name)


def drop(relay, name, run, original):
    own = OWN.match(name)
    if name == original or not own or own.group(2) != run:
        raise Refused("drop refused for " + name)
    relay.call("DELETE", "/collections/%s?timeout=600" % name, timeout=660, ok=(200, 404))


def exact_set(bodies, selection_ids, px):
    out = {}
    for case, b in bodies.items():
        out[case] = {
            "hybrid_with_clause": px.exact_body(b["with"]),
            "hybrid_without_has_id": px.exact_body(with_has_id(b["without"], selection_ids)),
            "hybrid_without_has_id_both": px.exact_body(with_has_id(b["without"], selection_ids,
                                                                    ("dense", "sparse"))),
            "hybrid_without": px.exact_body(b["without"]),
            "dense_with_clause": px.exact_body(dense_only(b["with"])),
            "dense_without_has_id": px.exact_body(with_has_id({"prefetch": [dense_only(b["without"])]},
                                                              selection_ids)["prefetch"][0]),
            "dense_without": px.exact_body(dense_only(b["without"])),
        }
    return out


def run_exact(relay, collection, sets, names):
    return {case: {n: query(relay, collection, s[n]) for n in names} for case, s in sets.items()}


PROBES = ("sparse_title", "sparse_noshare", "keyword_text_lexical")


def run_probes(relay, collection, probes, px, names=PROBES):
    return {name: query(relay, collection, px.exact_body(probes[name]["body"])) for name in names}


def idf_compare(before, after):
    out = {}
    for name in after:
        a = {pid: s for pid, s in before[name]["answer"]}
        b = {pid: s for pid, s in after[name]["answer"]}
        common = sorted(set(a) & set(b))
        ratios = [b[p] / a[p] for p in common if a[p]]
        out[name] = {"common": len(common), "only_before": len(set(a) - set(b)), "only_after": len(set(b) - set(a)),
                     "score_ratio_min": min(ratios) if ratios else None,
                     "score_ratio_max": max(ratios) if ratios else None,
                     "equal_scores": all(a[p] == b[p] for p in common),
                     "identical": before[name]["answer"] == after[name]["answer"]}
    return out


def rebuild_effective(cross):
    """Review F3: a sparse-index rebuild changes N and so every common score of the no-shared-term probe; the order
    or membership of tied answers alone (a segment merge without vacuum) is not a rebuild."""
    return cross["common"] > 0 and not cross["equal_scores"]


def identity_now(relay, host, collection):
    """Review F6: the N10 values that must not change while the run reads the live original."""
    return {"at": utcnow(), "task_time": host.task_time().get("value"), "exact_total": exact_total(relay, collection)}


def identity_changed(m0, now):
    return now["task_time"] != m0["task_time"].get("value") or now["exact_total"] != m0["exact_total"]


def verify_delete(relay, collection, sel_ids, original_total):
    """Review #2: the selection carries no text vector, exactly it lacks dense, and no point was lost."""
    v = {"selected_with_vector": {n: count(relay, collection, {"must": [{"has_id": sel_ids}, {"has_vector": n}]})
                                  for n in TEXT_VECTORS},
         "without_dense": count(relay, collection, {"must_not": [{"has_vector": "dense"}]}),
         "total": exact_total(relay, collection), "selection": len(sel_ids),
         "original_total": original_total}
    v["ok"] = all(c == 0 for c in v["selected_with_vector"].values()) and v["without_dense"] == len(sel_ids) \
        and v["total"] == original_total
    return v


def planned_steps(args, names):
    b = budgets(args.rebuild_wait)
    return [
        "lock %s; journal of created collections; relay containers fq21b-relay-%s-<n>" % (args.lock_file, args.run),
        "M0 snapshot %s (POST /collections/%s/snapshots), copy out to %s, record sha256" % (
            args.collection, args.collection, os.path.join(args.backup_root, args.run)),
        "M2 approximate latency on %s: 5 alternating sends with/without the clause per case, every reply kept"
        % args.collection,
        "memory gate; recover the snapshot into %s (file:// location); wait green; equal counts" % names["scratch"],
        "M2 approximate latency on scratch; M3 exact (with clause; without + has_id in dense leaves; without + has_id "
        "in both leaves); IDF probes",
        "M4(a) vectors/delete on scratch: 'vectors' tried on one id, then the selection with 'vector'; (b) repeat one "
        "batch; (c) by-id read and scroll with vectors; verification refuses M5 unless the delete is complete",
        "M5 tombstoned: exact dense-only leaves vs M3 has_id; approximate latency and overlap per send; IDF probes",
        "M5 rebuilt: PATCH %s optimizers_config {deleted_threshold: 0.001, vacuum_min_vector_number: 100}; observe "
        "segments_count/indexed_vectors_count for up to %ss and cross-check with the no-shared-term probe; else drop "
        "scratch and fill %s from the original with the selection written as vector {} (verified, wait green)" % (
            names["scratch"], args.rebuild_wait, names["compare"]),
        "drop scratch/compare; M4(d) upsert-{} probe in %s; drop it" % names["probe"],
        "M6 evidence under %s" % args.evidence_dir,
        "budgets: normal %ss, fallback %ss, relay timeout %ss" % (b["normal_s"], b["fallback_s"],
                                                                  args.total_timeout),
    ]


def take_snapshot(relay, host, args):
    """The snapshot of the original (its only write) and the host copy, checked against Qdrant's checksum."""
    snap = relay.call("POST", "/collections/%s/snapshots?wait=true" % args.collection, timeout=3600)["result"]
    local = host.copy_snapshot(args.collection, snap["name"], os.path.join(args.backup_root, args.run))
    snapshot = {"name": snap["name"], "size": snap.get("size"), "qdrant_checksum": snap.get("checksum"),
                "copy": local, "copy_sha256": file_sha256(local), "copy_bytes": os.path.getsize(local)}
    if snapshot["qdrant_checksum"] and snapshot["qdrant_checksum"] != snapshot["copy_sha256"]:
        raise RuntimeError("snapshot copy sha256 differs from Qdrant's checksum")
    return snapshot


def recover_scratch(relay, host, args, m0, scratch, snapshot_name, checksum=None):
    """Memory gate, journal, recover of the original's snapshot into `scratch`, wait green, equality with M0. With
    `checksum` (a reused snapshot; legs review #5) Qdrant verifies the file before recovering; a refusal of the field
    itself (an unknown-field error) is retried once without it and recorded."""
    gates = [memory_gate(relay, host, "recover scratch")]
    location = "file:///qdrant/snapshots/%s/%s" % (args.collection, snapshot_name)
    journal(args, scratch)
    # Review F1: a recover whose answer never arrives keeps running server-side and creates scratch at its end.
    # Until the relay answers, cleanup must wait for scratch to appear (bounded by the recover phase) and drop it.
    body = {"location": location, "priority": "snapshot"}
    sent = {"checksum_sent": checksum is not None, "retried_without_checksum": False}
    if checksum is not None:
        body["checksum"] = checksum
    args.recover_pending = {"name": scratch, "deadline": relay.deadline}
    rec = relay.call("PUT", "/collections/%s/snapshots/recover?wait=true" % scratch, body, timeout=3600, ok=None)
    if rec["status"] is not None:     # an HTTP answer: the recover is over (a relay-side timeout is not one)
        args.recover_pending = None
    if checksum is not None and rec["status"] in (400, 422) and "unknown field" in str(rec["error"]):
        sent.update(retried_without_checksum=True, first_status=rec["status"], first_error=rec["error"])
        body.pop("checksum")
        args.recover_pending = {"name": scratch, "deadline": relay.deadline}
        rec = relay.call("PUT", "/collections/%s/snapshots/recover?wait=true" % scratch, body, timeout=3600,
                         ok=None)
        if rec["status"] is not None:
            args.recover_pending = None
    if rec["status"] != 200:
        raise RuntimeError("recover answered %s: %s" % (rec["status"], rec["error"]))
    green = wait_green(relay, scratch, 3600)
    sinfo = info(relay, scratch)
    sinfo["exact_total"] = exact_total(relay, scratch)
    scounts = vector_counts(relay, scratch)
    if sinfo["exact_total"] != m0["exact_total"] or scounts != m0["vector_counts"]:
        raise RuntimeError("scratch differs from the original: %s %s" % (sinfo["exact_total"], scounts))
    return {"recover": dict(sent, location=location, status=rec["status"], verified_form=True), "green": green,
            "info": brief(sinfo), "vector_counts": scounts, "memory_gates": gates}


def delete_batches(rows):
    """The plan's Q6 delete bodies: per (kb, doc), up to 256 ids, the three text vectors under the `vector` key."""
    groups = {}
    for r in rows:
        groups.setdefault((r["kb_id"], r["doc_id"]), []).append(r["storage_id"])
    batches = []
    for (kb, doc), ids in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        for i in range(0, len(ids), 256):
            batches.append({"filter": {"must": [{"key": "kb_id", "match": {"value": kb}},
                                                {"key": "doc_id", "match": {"value": doc}},
                                                {"has_id": ids[i:i + 256]}]}, "vector": list(TEXT_VECTORS)})
    return batches


def delete_selection(relay, collection, batches):
    statuses = []
    for b in batches:
        r = relay.call("POST", "/collections/%s/points/vectors/delete?wait=true" % collection, b, timeout=600,
                       ok=None)
        statuses.append(r["status"])
        if r["status"] != 200:
            raise RuntimeError("vectors/delete with 'vector' answered %s: %s" % (r["status"], r["error"]))
    return statuses


def measure(relay, host, args, su, pb, px):
    names = {k: "fq21b_%s_%s" % (k if k != "probe" else "upsertprobe", args.run) for k in ("scratch", "compare",
                                                                                          "probe")}
    relay.phase("m0", BUDGET["m0"])
    m0 = preconditions(relay, host, args)
    selection = select(relay, args.collection, su, args.string_utils)
    sel_ids = [r["storage_id"] for r in selection["rows"]]
    sel_set = set(sel_ids)
    bodies = load_bodies(args.stores, CASES, args.collection, pb)
    probes = derive_probes(relay, args.collection, selection, bodies)
    summary = {"run": args.run, "collection": args.collection, "names": names, "selection_rows": len(sel_ids),
               "selection_sha256": selection["sha256"], "by_kb": selection["by_kb"],
               "expect_total": args.expect_total, "checks": m0["checks"], "budgets": budgets(args.rebuild_wait),
               "relay_timeout_s": args.total_timeout}
    problems = [k for k, v in m0["checks"].items() if not v]
    if args.expect_total is not None and len(sel_ids) != args.expect_total:
        problems.append("selection %d != expected %d" % (len(sel_ids), args.expect_total))
    if m0["without_dense"]:
        problems.append("%d points already lack a dense vector" % m0["without_dense"])
    if args.dry_run:
        print(json.dumps({"dry_run": True, "summary": summary, "problems": problems,
                          "m0": {k: v for k, v in m0.items() if k not in ("config", "payload_schema")},
                          "probes": {k: (v if not isinstance(v, dict) else
                                         {f: v.get(f) for f in ("source_id", "indices_dropped") if f in v})
                                     for k, v in probes.items()},
                          "bodies": {c: {"seq": b["seq"], "record": b["record"]} for c, b in bodies.items()},
                          "planned_steps": planned_steps(args, names)}, indent=1, sort_keys=True))
        return 0 if not problems else 3
    if problems:
        raise Refused("preconditions fail: %s" % problems)
    ev = args.evidence
    ev.write("m0_preconditions.json", m0)
    ev.write("fq21b_selection.json", {k: selection[k] for k in ("collection", "generated_at", "predicate_source",
                                                                 "rows", "sha256")})
    ev.write("m1_bodies.json", {c: {"store": b["store"], "store_sha256": b["store_sha256"], "seq": b["seq"],
                                    "record": b["record"],
                                    "with_sha256": hashlib.sha256(canonical(b["with"]).encode()).hexdigest(),
                                    "without_sha256": hashlib.sha256(canonical(b["without"]).encode()).hexdigest()}
                                for c, b in bodies.items()})
    ev.write("m1_probes.json", probes)
    # Snapshot and copy-out (the only write to the original).
    relay.phase("snapshot", BUDGET["snapshot"])
    snapshot = take_snapshot(relay, host, args)
    summary["identity"] = {"points_count": m0["exact_total"], "selection_sha256": selection["sha256"],
                           "task_time": m0["task_time"], "snapshot_sha256": snapshot["copy_sha256"]}
    ev.write("m0_snapshot.json", dict(snapshot, identity=summary["identity"]))
    # M2 on the original (reads only).
    relay.phase("m2_original", BUDGET["m2_original"])
    latency = {"original": {c: latency_run(relay, args.collection, {"with": b["with"], "without": b["without"]})
                            for c, b in bodies.items()}}
    ev.write("m2_latency.json", latency)
    # Scratch.
    relay.phase("recover", BUDGET["recover"])
    scratch = names["scratch"]
    recovered = recover_scratch(relay, host, args, m0, scratch, snapshot["name"])
    gates = recovered["memory_gates"]
    ev.write("m0_scratch.json", recovered)
    relay.phase("pre_delete", BUDGET["pre_delete"])
    latency["scratch_pre"] = {c: latency_run(relay, scratch, {"with": b["with"], "without": b["without"]})
                              for c, b in bodies.items()}
    ev.write("m2_latency.json", latency)
    sets = exact_set(bodies, sel_ids, px)
    m3 = run_exact(relay, scratch, sets, ("hybrid_with_clause", "hybrid_without_has_id", "hybrid_without_has_id_both",
                                          "dense_with_clause", "dense_without_has_id"))
    for case in m3:
        m3[case]["selected_in_answers"] = {n: selected_in(r["answer"], sel_set) for n, r in m3[case].items()}
    ev.write("m3_exact_pre.json", m3)
    idf = {"pre": run_probes(relay, scratch, probes, px)}
    ev.write("m5_idf.json", idf)
    # M4 (a-c).
    relay.phase("m4", BUDGET["m4"])
    m4 = {}
    one = sel_ids[0]
    tried = relay.call("POST", "/collections/%s/points/vectors/delete?wait=true" % scratch,
                       {"points": [one], "vectors": list(TEXT_VECTORS)}, ok=None)
    m4["vectors_key"] = {"status": tried["status"], "error": tried["error"],
                         "has_vector_after": {n: count(relay, scratch, {"must": [{"has_id": [one]}, {"has_vector": n}]})
                                              for n in TEXT_VECTORS}}
    batches = delete_batches(selection["rows"])
    statuses = delete_selection(relay, scratch, batches)
    m4["vector_key"] = {"batches": len(batches), "statuses": sorted(set(statuses))}
    again = relay.call("POST", "/collections/%s/points/vectors/delete?wait=true" % scratch, batches[0], timeout=600,
                       ok=None)
    m4["idempotence"] = {"status": again["status"], "error": again["error"]}
    by_id = relay.call("POST", "/collections/%s/points" % scratch,
                       {"ids": [one], "with_vector": ["dense"], "with_payload": True}, ok=None)
    sc = relay.call("POST", "/collections/%s/points/scroll" % scratch,
                    {"limit": 1, "filter": {"must": [{"has_id": [one]}]}, "with_vector": True, "with_payload": True},
                    ok=None)
    m4["reads"] = {"by_id": {"status": by_id["status"], "error": by_id["error"],
                             "vector": [p.get("vector") for p in (by_id["result"] or [])]},
                   "scroll": {"status": sc["status"], "error": sc["error"],
                              "vector": [p.get("vector") for p in ((sc["result"] or {}).get("points") or [])]}}
    m4["verification"] = verify_delete(relay, scratch, sel_ids, m0["exact_total"])
    ev.write("m4_delete.json", m4)
    if not m4["verification"]["ok"]:
        raise Refused("the delete is incomplete; M5 not run: %s" % m4["verification"])
    # M5 tombstoned.
    relay.phase("tombstoned", BUDGET["tombstoned"])
    post_names = ("hybrid_without", "dense_without")
    m5 = {"tombstoned": {"info": brief(info(relay, scratch)), "exact": run_exact(relay, scratch, sets, post_names)}}
    m5["tombstoned"]["latency"] = {c: latency_run(relay, scratch, {"without": b["without"]})
                                   for c, b in bodies.items()}
    idf["tombstoned"] = run_probes(relay, scratch, probes, px)
    ev.write("m5_idf.json", idf)
    ev.write("m5_after_delete.json", m5)
    # M5 rebuilt.
    relay.phase("rebuild", args.rebuild_wait + 600)
    pre_patch = info(relay, scratch)
    patch = relay.call("PATCH", "/collections/%s" % scratch,
                       {"optimizers_config": {"deleted_threshold": 0.001, "vacuum_min_vector_number": 100}},
                       timeout=600)
    obs = observe_rebuild(relay, scratch, pre_patch, args.rebuild_wait)
    rebuilt = {"patch_status": patch["status"], "observation": obs, "collection": scratch,
               "selection": len(sel_ids)}
    if obs["observed"]:
        # Cross-check (review #5): a sparse-index rebuild changes N, so the no-shared-term probe's scores move.
        probe_after = run_probes(relay, scratch, probes, px, ("sparse_noshare",))
        cross = idf_compare(idf["tombstoned"], probe_after)["sparse_noshare"]
        rebuilt["noshare_cross_check"] = cross
        obs["effective"] = rebuild_effective(cross)
    target = scratch
    rebuilt["noshare_ratio_range"] = [(rebuilt.get("noshare_cross_check") or {}).get("score_ratio_min"),
                                      (rebuilt.get("noshare_cross_check") or {}).get("score_ratio_max")]
    if not obs.get("effective"):
        relay.phase("fallback", BUDGET["fallback"])
        ident = identity_now(relay, host, args.collection)
        rebuilt["identity_before_fallback"] = ident
        if identity_changed(m0, ident):
            summary["original_changed"] = True
            ev.write("m5_after_delete.json", dict(m5, rebuilt=rebuilt))
            raise Refused("the original changed since M0 (task time or exact total): %s; no fallback fill" % ident)
        drop(relay, scratch, args.run, args.collection)
        gates.append(memory_gate(relay, host, "create compare"))
        target = names["compare"]
        journal(args, target)
        relay.call("PUT", "/collections/%s" % target, create_body(m0["config"]), timeout=600)
        for field, schema in sorted((m0["payload_schema"] or {}).items()):
            relay.call("PUT", "/collections/%s/index?wait=true" % target,
                       {"field_name": field, "field_schema": schema.get("params") or schema["data_type"]}, timeout=600)
        filled = relay.copy(args.collection, target, sel_ids)
        green = wait_green(relay, target, 7200)
        check = verify_delete(relay, target, sel_ids, m0["exact_total"])
        rebuilt.update({"collection": target, "fallback": "fresh comparison collection", "filled": filled,
                        "green": green, "verification": check, "vector_counts": vector_counts(relay, target),
                        "memory_gate": gates[-1]})
        if not check["ok"]:
            ev.write("m5_after_delete.json", dict(m5, rebuilt=rebuilt))
            raise Refused("the comparison collection is not the deleted state: %s" % check)
    relay.phase("rebuilt", BUDGET["rebuilt"])
    rebuilt["info"] = brief(info(relay, target))
    rebuilt["exact"] = run_exact(relay, target, sets, post_names)
    rebuilt["latency"] = {c: latency_run(relay, target, {"without": b["without"]}) for c, b in bodies.items()}
    idf["rebuilt"] = run_probes(relay, target, probes, px)
    m5["rebuilt"] = rebuilt
    for state in ("tombstoned", "rebuilt"):
        st = m5[state]
        st["checks"] = {}
        for case in bodies:
            lat = latency_checks(st["latency"][case]["without"], m3[case]["hybrid_without_has_id_both"]["answer"],
                                 sel_set)
            st["checks"][case] = {
                "dense_vs_m3_has_id": compare(m3[case]["dense_without_has_id"]["answer"],
                                              st["exact"][case]["dense_without"]["answer"]),
                "hybrid_vs_m3_has_id_both": compare(m3[case]["hybrid_without_has_id_both"]["answer"],
                                                    st["exact"][case]["hybrid_without"]["answer"]),
                "approx": lat,
                "selected_in_answers": sorted(set(selected_in(st["exact"][case]["dense_without"]["answer"], sel_set))
                                              | set(selected_in(st["exact"][case]["hybrid_without"]["answer"],
                                                                sel_set))
                                              | set(lat["selected_any_send"])),
                "approx_median_ms": st["latency"][case]["without"]["median_ms"],
                "baseline_without_median_ms": latency["original"][case]["without"]["median_ms"],
                "baseline_with_median_ms": latency["original"][case]["with"]["median_ms"],
                "scratch_pre_without_median_ms": latency["scratch_pre"][case]["without"]["median_ms"],
                "scratch_pre_with_median_ms": latency["scratch_pre"][case]["with"]["median_ms"],
                # The dense-only has_id hybrid keeps the selection in its sparse leaf (plan M3), so it differs from
                # the post-delete hybrid by construction: informational only (review #6).
                "informational": {"hybrid_vs_m3_has_id_dense_only": compare(
                    m3[case]["hybrid_without_has_id"]["answer"], st["exact"][case]["hybrid_without"]["answer"])},
            }
    idf["compare"] = {"tombstoned_vs_pre": idf_compare(idf["pre"], idf["tombstoned"]),
                      "rebuilt_vs_pre": idf_compare(idf["pre"], idf["rebuilt"]),
                      "rebuilt_vs_tombstoned": idf_compare(idf["tombstoned"], idf["rebuilt"]), "gate_input": False}
    ev.write("m5_idf.json", idf)
    ev.write("m5_after_delete.json", m5)
    drop(relay, target, args.run, args.collection)    # scratch, or compare (scratch was dropped before it)
    # M4(d): its own collection, after M5, with scratch gone.
    relay.phase("m4d", BUDGET["m4d"])
    gates.append(memory_gate(relay, host, "upsert probe"))
    m4d = upsert_probe(relay, names["probe"], m0["config"]["params"], args)
    ev.write("m4d_upsert_probe.json", m4d)
    ident = identity_now(relay, host, args.collection)
    summary["identity_at_end"] = ident
    summary["original_changed"] = summary.get("original_changed", False) or identity_changed(m0, ident)
    summary.update({"snapshot": snapshot, "memory_gates": gates, "rebuild_observed": obs["observed"],
                    "rebuild_effective": bool(obs.get("effective")), "m4_vectors_key": m4["vectors_key"],
                    "m4d_vector_empty_upsert": m4d["upsert_empty"],
                    "acceptance_inputs": {s: m5[s]["checks"] for s in ("tombstoned", "rebuilt")},
                    "finished_at": utcnow()})
    ev.write("summary.json", summary)
    return 0


# ================================================================================================ --mode legs
def leaf_only(body, using):
    """The `using` leaf of a hybrid body as a top-level query (approximate, as P1; no payload)."""
    leaf = next(x for x in leaves(body) if x.get("using") == using)
    out = {k: json.loads(json.dumps(v)) for k, v in leaf.items() if k != "params"}
    out.update({"with_payload": False, "with_vector": False})
    return out


def kb_only(body):
    """The same leaf body with its filter reduced to the kb_id condition (filter cost vs vector search cost)."""
    out = json.loads(json.dumps(body))
    must = [c for c in (out.get("filter") or {}).get("must") or [] if c.get("key") == "kb_id"]
    if len(must) != 1:
        raise Refused("expected exactly one kb_id condition in %s" % out.get("filter"))
    out["filter"] = {"must": must}
    return out


def leg_bodies(b, before_delete):
    """{variant: body} for one case. Before the delete with and without the clause; after it without only. Every
    state also has the hybrid without payload (`*_nopayload`, review #1: the recorded hybrid fetches 1,024 full
    payloads, the legs none), the dense leaf with the hybrid's with_payload (`dense_without_payload_on`) and the dense
    leaf with its filter reduced to kb_id (`dense_kb_only`)."""
    out = {}
    for form in (("with", "without") if before_delete else ("without",)):
        out["hybrid_" + form] = json.loads(json.dumps(b[form]))
        out["hybrid_%s_nopayload" % form] = dict(json.loads(json.dumps(b[form])), with_payload=False)
        out["dense_" + form] = leaf_only(b[form], "dense")
        out["sparse_" + form] = leaf_only(b[form], "sparse")
    out["dense_without_payload_on"] = dict(leaf_only(b["without"], "dense"),
                                           with_payload=b["without"].get("with_payload", True))
    out["dense_kb_only"] = kb_only(leaf_only(b["without"], "dense"))
    return out


def median(values):
    vals = sorted(v for v in values if v is not None)
    return vals[len(vals) // 2] if vals else None


def leg_filters(body):
    """{using: filter} of a body's similarity leaves (the prefetch leaves, or the top level)."""
    nodes = leaves(body) or [body]
    return {n.get("using"): n.get("filter") for n in nodes}


def filter_counts(relay, collection, variants_by_case):
    """Review #2: per case and variant, the exact count of points each leaf's filter matches (the planner compares
    its cardinality estimate with full_scan_threshold). Equal filters are counted once."""
    cache, out = {}, {}
    for case, variants in variants_by_case.items():
        out[case] = {}
        for name, body in variants.items():
            out[case][name] = {}
            for using, flt in leg_filters(body).items():
                key = canonical(flt)
                if key not in cache:
                    cache[key] = count(relay, collection, flt)
                out[case][name][using] = cache[key]
    return out


def numeric_delta(before, after):
    """after - before for every number at the same path (dicts by key, lists by position); other values dropped."""
    if isinstance(before, bool) or isinstance(after, bool):
        return None
    if isinstance(before, (int, float)) and isinstance(after, (int, float)):
        return after - before
    if isinstance(before, dict) and isinstance(after, dict):
        out = {k: numeric_delta(before[k], after[k]) for k in before if k in after}
        out = {k: v for k, v in out.items() if v not in (None, {}, [])}
        return out
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [numeric_delta(x, y) for x, y in zip(before, after)]
    return None


def round_sample(host, args):
    """Review #6: the background load once per round."""
    try:
        with open("/proc/loadavg", encoding="utf-8") as stream:
            load = stream.read().strip()
    except OSError as e:
        load = "error: %s" % e
    return {"at": utcnow(), "loadavg": load, "watch": host.docker_stats(args.watch_container)}


def measure_state(relay, host, args, collection, variants_by_case, px, sends=5):
    """One state (review #3, #4, #6, #2):
    1. a warm-up pass over every variant of every case, recorded and excluded from the medians;
    2. per case: telemetry and /cluster read, then `sends` approximate rounds in alternating order (every reply,
       the load sampled once per round), then telemetry and /cluster read again, with the counter differences;
    3. after all cases' approximate rounds, every variant once with params.exact on every leaf."""
    out = {"warmup": {}, "cases": {}, "detail": {}}
    for case, variants in variants_by_case.items():
        out["warmup"][case] = {}
        for n, body in variants.items():
            r = query(relay, collection, body)
            out["warmup"][case][n] = {"ms": r["elapsed_ms"], "qdrant_time": r["qdrant_time"], "answer": r["answer"]}
    for case, variants in variants_by_case.items():
        names = list(variants)
        res = {n: {"sends": []} for n in names}
        before = telemetry_of(relay, collection)
        samples = []
        for i in range(sends):
            samples.append(dict(round_sample(host, args), round=i))
            for n in (names if i % 2 == 0 else list(reversed(names))):
                r = query(relay, collection, variants[n])
                res[n]["sends"].append({"round": i, "ms": r["elapsed_ms"], "qdrant_time": r["qdrant_time"],
                                        "answer": r["answer"]})
        after = telemetry_of(relay, collection)
        for n in names:
            sends_ = res[n]["sends"]
            res[n]["median_ms"] = median(x["ms"] for x in sends_)
            res[n]["median_qdrant_s"] = median(x["qdrant_time"] for x in sends_)
            res[n]["median_ms_r1"] = median(x["ms"] for x in sends_ if x["round"] > 0)
            res[n]["median_qdrant_s_r1"] = median(x["qdrant_time"] for x in sends_ if x["round"] > 0)
        out["cases"][case] = res
        out["detail"][case] = {"before": before, "after": after, "load": samples,
                               "telemetry_delta": numeric_delta(before.get("telemetry"), after.get("telemetry")),
                               "cluster_delta": numeric_delta(before.get("cluster"), after.get("cluster"))}
    for case, variants in variants_by_case.items():
        for n, body in variants.items():
            r = query(relay, collection, px.exact_body(body), timeout=900)
            out["cases"][case][n]["exact"] = {"ms": r["elapsed_ms"], "qdrant_time": r["qdrant_time"],
                                              "answer": r["answer"]}
    return out


def telemetry_of(relay, collection):
    """What Qdrant exposes about `collection` beyond collection info: GET /collections/<c>/cluster and the
    collection's entry of GET /telemetry, with whole segment objects (info plus whatever counters 1.19 carries,
    e.g. vector_index_searches; review #2)."""
    out = {}
    cl = relay.call("GET", "/collections/%s/cluster" % collection, ok=None)
    out["cluster"] = cl["result"] if cl["status"] == 200 else {"status": cl["status"], "error": cl["error"]}
    tel = relay.call("GET", "/telemetry?details_level=10", timeout=120, ok=None)
    if tel["status"] != 200:
        out["telemetry"] = {"status": tel["status"], "error": tel["error"]}
        return out
    cols = ((tel["result"] or {}).get("collections") or {}).get("collections") or []
    mine = [c for c in cols if isinstance(c, dict) and c.get("id") == collection]
    out["telemetry"] = mine[0] if mine else {"missing": True, "top_keys": sorted((tel["result"] or {}).keys())}
    segments = []
    for shard in (mine[0].get("shards") or []) if mine else []:
        segments.extend((shard.get("local") or {}).get("segments") or [])
    out["segments"] = segments
    return out


def thresholds(i):
    """The full_scan_threshold settings the planner uses: collection HNSW, the dense vector's own HNSW override and
    each sparse vector's index config."""
    cfg = i.get("config") or {}
    params = cfg.get("params") or {}
    vectors = params.get("vectors") if isinstance(params.get("vectors"), dict) else {}
    return {"collection_hnsw": (cfg.get("hnsw_config") or {}).get("full_scan_threshold"),
            "dense_vector_hnsw": ((vectors.get("dense") or {}).get("hnsw_config") or {}).get("full_scan_threshold"),
            "sparse_index": {n: (v or {}).get("index") for n, v in (params.get("sparse_vectors") or {}).items()}}


def state_record(relay, host, args, collection, variants_by_case):
    i = info(relay, collection)
    schema = i.get("payload_schema") or {}
    return {"at": utcnow(), "info": brief(i), "exact_total": exact_total(relay, collection),
            "config": {k: (i.get("config") or {}).get(k) for k in ("hnsw_config", "optimizer_config",
                                                                   "quantization_config", "wal_config")},
            "params": {k: v for k, v in ((i.get("config") or {}).get("params") or {}).items()},
            "full_scan_threshold": thresholds(i),
            "payload_schema": schema,
            "base_filter_indexes": {f: schema.get(f) for f in BASE_FILTER_FIELDS},
            "filter_counts": filter_counts(relay, collection, variants_by_case),
            "detail": telemetry_of(relay, collection),
            "docker_stats": {n: host.docker_stats(n) for n in (QDRANT_CONTAINER, args.watch_container)}}


TABLE_COLUMNS = ["exact_ms", "exact_qdrant_s", "median_ms_r1", "median_qdrant_s_r1", "median_ms", "median_qdrant_s"]


def legs_table(timings):
    """{state: {case: {variant: TABLE_COLUMNS}}}; exact timings first (the low-noise signal), the warm-up pass is
    excluded from every median."""
    return {st: {case: {v: [r["exact"]["ms"], r["exact"]["qdrant_time"], r["median_ms_r1"], r["median_qdrant_s_r1"],
                            r["median_ms"], r["median_qdrant_s"]] for v, r in vs.items()}
                 for case, vs in rec["cases"].items()} for st, rec in timings.items()}


def reuse_decision(relay, args, m0, selection):
    """N10: reuse the snapshot of --reuse-snapshot-from only when the original's exact total, the task time and the
    selection are unchanged, the host copy's sha256 still matches, and Qdrant still lists the snapshot with that
    checksum. Reads only."""
    if not args.reuse_snapshot_from:
        return {"reuse": False, "reason": "not requested"}
    path = os.path.join(args.evidence_root, EVIDENCE_REL, args.reuse_snapshot_from, "m0_snapshot.json")
    if not os.path.isfile(path):
        return {"reuse": False, "reason": "no " + path}
    with open(path, encoding="utf-8") as stream:
        rec = json.load(stream)
    ident = rec.get("identity") or {}
    copy_ok = os.path.isfile(rec.get("copy") or "") and file_sha256(rec["copy"]) == rec.get("copy_sha256")
    listed = relay.call("GET", "/collections/%s/snapshots" % args.collection)["result"] or []
    entry = next((x for x in listed if x.get("name") == rec.get("name")), None) or {}
    in_qdrant = entry.get("checksum") == rec.get("qdrant_checksum") and entry.get("checksum") is not None
    size_ok = entry.get("size") is not None and entry.get("size") == rec.get("size")
    checks = {"points_count": ident.get("points_count") == m0["exact_total"],
              "task_time": (ident.get("task_time") or {}).get("value") == m0["task_time"].get("value"),
              "selection_sha256": ident.get("selection_sha256") == selection["sha256"],
              "copy_sha256": copy_ok, "listed_in_qdrant": in_qdrant, "listed_size": size_ok}
    return {"reuse": all(checks.values()), "from": args.reuse_snapshot_from, "record": path, "checks": checks,
            "snapshot": rec}


def legs(relay, host, args, su, pb, px):
    """--mode legs: where the time of a text query goes. On a scratch recover, per case: the dense leaf alone, the
    sparse leaf alone and the hybrid, with and without the clause before the delete and without it after the delete
    (tombstoned, then rebuilt when a rebuild is observed and effective), plus the dense leaf with the filter reduced
    to kb_id; approximate (5 alternating rounds, every reply) and once exact; collection info, config, payload
    indexes, cluster/telemetry detail and docker stats at each state."""
    scratch = "fq21b_scratch_%s" % args.run
    indexes = args.mode == "indexes"
    prefix = "indexes_" if indexes else "legs_"
    relay.phase("m0", LEGS_BUDGET["m0"])
    m0 = preconditions(relay, host, args)
    selection = select(relay, args.collection, su, args.string_utils)
    sel_ids = [r["storage_id"] for r in selection["rows"]]
    sel_set = set(sel_ids)
    bodies = load_bodies(args.stores, CASES, args.collection, pb)
    probes = derive_probes(relay, args.collection, selection, bodies)
    reuse = reuse_decision(relay, args, m0, selection)
    start_stats = {n: host.docker_stats(n) for n in (QDRANT_CONTAINER, args.watch_container)}
    problems = [k for k, v in m0["checks"].items() if not v]
    if args.expect_total is not None and len(sel_ids) != args.expect_total:
        problems.append("selection %d != expected %d" % (len(sel_ids), args.expect_total))
    if m0["without_dense"]:
        problems.append("%d points already lack a dense vector" % m0["without_dense"])
    summary = {"run": args.run, "mode": args.mode, "collection": args.collection, "scratch": scratch,
               "selection_rows": len(sel_ids), "selection_sha256": selection["sha256"],
               "reuse": {k: v for k, v in reuse.items() if k != "snapshot"},
               "budgets": budgets_legs(args.rebuild_wait, args.mode),
               "relay_timeout_s": args.total_timeout, "docker_stats_start": start_stats}
    if args.dry_run:
        print(json.dumps({"dry_run": True, "summary": summary, "problems": problems,
                          "m0": {k: v for k, v in m0.items() if k not in ("config", "payload_schema")},
                          "variants": {c: {"pre": sorted(leg_bodies(b, True)), "post": sorted(leg_bodies(b, False))}
                                       for c, b in bodies.items()},
                          "planned_steps": (planned_steps_indexes if indexes else planned_steps_legs)(
                              args, scratch, reuse)}, indent=1, sort_keys=True))
        return 0 if not problems else 3
    if problems:
        raise Refused("preconditions fail: %s" % problems)
    ev = args.evidence
    ev.write(prefix + "m0.json", dict(m0, selection_sha256=selection["sha256"], reuse=reuse,
                                  docker_stats_start=start_stats))
    checksum = None
    if reuse["reuse"]:
        snapshot_name = reuse["snapshot"]["name"]
        checksum = reuse["snapshot"]["qdrant_checksum"]
    else:
        relay.phase("snapshot", LEGS_BUDGET["snapshot"])
        snapshot = take_snapshot(relay, host, args)
        snapshot_name = snapshot["name"]
        summary["new_snapshot"] = snapshot
    relay.phase("recover", LEGS_BUDGET["recover"])
    summary["recover"] = recover_scratch(relay, host, args, m0, scratch, snapshot_name, checksum=checksum)
    states, timings = {}, {}
    pre_variants = {c: leg_bodies(b, True) for c, b in bodies.items()}
    post_variants = {c: leg_bodies(b, False) for c, b in bodies.items()}
    relay.phase("pre", LEGS_BUDGET["pre"])
    states["pre"] = state_record(relay, host, args, scratch, pre_variants)
    timings["pre"] = measure_state(relay, host, args, scratch, pre_variants, px)

    def save():
        ev.write(prefix + "states.json", states)
        ev.write(prefix + "timings.json", timings)
    save()

    def measured(state, variants, after_delete, **extra):
        relay.phase(state, LEGS_BUDGET["pre"])
        states[state] = dict(state_record(relay, host, args, scratch, variants), **extra)
        timings[state] = measure_state(relay, host, args, scratch, variants, px)
        states[state]["equality_vs_pre"] = equality_vs_pre(timings["pre"], timings[state], sel_set, after_delete)
        save()

    if indexes:
        created = []
        for state, fields in (("indexed", INDEX_FIELDS), ("indexed_plus_clause_fields", CLAUSE_INDEX_FIELDS)):
            relay.phase("build_" + state, INDEX_BUDGET["index_build"])
            built = create_indexes(relay, host, scratch, fields, args.kb_tenant)
            created += [f for f, _ in fields]
            measured(state, pre_variants, False, indexes_built=built)
        relay.phase("hnsw_indexed", args.rebuild_wait + 600)
        measured("indexed_hnsw_rebuilt", pre_variants, False,
                 hnsw_rebuild=force_hnsw_rebuild(relay, scratch, args.rebuild_wait))
        relay.phase("unindex", INDEX_BUDGET["index_build"])
        measured("post_unindexed", pre_variants, False, indexes_dropped=drop_indexes(relay, scratch, created))
    relay.phase("m4", LEGS_BUDGET["m4"])
    statuses = delete_selection(relay, scratch, delete_batches(selection["rows"]))
    verification = verify_delete(relay, scratch, sel_ids, m0["exact_total"])
    summary["delete"] = {"statuses": sorted(set(statuses)), "verification": verification}
    if not verification["ok"]:
        raise Refused("the delete is incomplete: %s" % verification)
    # In --mode indexes the payload indexes were dropped (post_unindexed) before the delete: these states hold no
    # payload index, so they keep the legs names.
    measured("tombstoned", post_variants, True)
    tomb_probe = run_probes(relay, scratch, probes, px, ("sparse_noshare",))
    relay.phase("rebuild", args.rebuild_wait + 600)
    pre_patch = info(relay, scratch)
    relay.call("PATCH", "/collections/%s" % scratch,
               {"optimizers_config": {"deleted_threshold": 0.001, "vacuum_min_vector_number": 100}}, timeout=600)
    obs = observe_rebuild(relay, scratch, pre_patch, args.rebuild_wait)
    if obs["observed"]:
        cross = idf_compare(tomb_probe, run_probes(relay, scratch, probes, px, ("sparse_noshare",)))["sparse_noshare"]
        obs["noshare_cross_check"] = cross
        obs["effective"] = rebuild_effective(cross)
    summary["rebuild"] = obs
    if obs.get("effective"):
        measured("rebuilt", post_variants, True)
    else:
        summary["rebuilt_skipped"] = "no effective rebuild observed within --rebuild-wait; no rebuilt state measured"
    if indexes:
        # The post-delete question with indexes: the base-filter indexes again, then a forced HNSW rebuild.
        relay.phase("build_deleted_indexed", INDEX_BUDGET["index_build"])
        built = create_indexes(relay, host, scratch, INDEX_FIELDS, args.kb_tenant)
        relay.phase("hnsw_deleted", args.rebuild_wait + 600)
        hnsw = force_hnsw_rebuild(relay, scratch, args.rebuild_wait)
        measured("deleted_indexed_hnsw_rebuilt", post_variants, True, indexes_built=built, hnsw_rebuild=hnsw)
        summary["state_labels"] = STATE_LABELS
        summary["note_clause_content"] = CLAUSE_CONTENT_NOTE
        summary["indexes_rebuild_seen"] = {st: rec["indexes_built"]["rebuild_seen"] for st, rec in states.items()
                                           if rec.get("indexes_built")}
        summary["hnsw_rebuild_observed"] = {st: rec["hnsw_rebuild"]["observation"]["observed"]
                                            for st, rec in states.items() if rec.get("hnsw_rebuild")}
    save()
    drop(relay, scratch, args.run, args.collection)
    summary.update({"table": legs_table(timings), "table_columns": TABLE_COLUMNS,
                    "docker_stats_end": {n: host.docker_stats(n) for n in (QDRANT_CONTAINER, args.watch_container)},
                    "identity_at_end": identity_now(relay, host, args.collection), "finished_at": utcnow()})
    summary["original_changed"] = identity_changed(m0, summary["identity_at_end"])
    summary["equality_vs_pre"] = {st: rec.get("equality_vs_pre") for st, rec in states.items()
                                  if rec.get("equality_vs_pre") is not None}
    summary["equality_ok"], summary["equality_failures"] = equality_ok(summary["equality_vs_pre"])
    ev.write(prefix + "summary.json", summary)
    return 0


def create_indexes(relay, host, collection, fields, kb_tenant=False):
    """Payload indexes on `collection` (guard: an own scratch collection only; the original refuses PUT .../index).

    Before the build: qdrant-go's memory plus INDEX_MEM_ALLOWANCE must stay below MEM_LIMIT_BUDGET, else Refused.
    With `kb_tenant`, kb_id is first tried as {"type": "keyword", "is_tenant": true}; only a 400/422 refusal falls back
    to a plain keyword index (recorded); any other failure raises. Then wait green and record payload_schema (with
    Qdrant's per-field point counts), per field the count of points where the field is not empty, and whether
    segments_count/indexed_vectors_count changed during the build (a payload index alone does not rebuild HNSW)."""
    mem = host.docker_mem()
    memory = {"docker_mem": mem, "allowance": INDEX_MEM_ALLOWANCE, "budget": MEM_LIMIT_BUDGET,
              "ok": mem["used"] + INDEX_MEM_ALLOWANCE < MEM_LIMIT_BUDGET}
    if not memory["ok"]:
        raise Refused("memory before the index build: qdrant %s + %d allowance >= %d" % (
            mem["raw"], INDEX_MEM_ALLOWANCE, MEM_LIMIT_BUDGET))
    before = info(relay, collection)
    created = []
    for field, kind in fields:
        schema = {"type": "keyword", "is_tenant": True} if (field == "kb_id" and kb_tenant) else kind
        r = relay.call("PUT", "/collections/%s/index?wait=true" % collection,
                       {"field_name": field, "field_schema": schema}, timeout=3600, ok=None)
        rec = {"field": field, "schema": schema, "status": r["status"], "error": r["error"],
               "elapsed_ms": r["elapsed_ms"], "qdrant_time": r["time"]}
        if isinstance(schema, dict) and r["status"] in (400, 422):
            r = relay.call("PUT", "/collections/%s/index?wait=true" % collection,
                           {"field_name": field, "field_schema": kind}, timeout=3600, ok=None)
            rec.update(tenant_refused=True, schema=kind, status=r["status"], error=r["error"],
                       elapsed_ms=r["elapsed_ms"], qdrant_time=r["time"])
        if r["status"] != 200:
            raise RuntimeError("payload index %s answered %s: %s" % (field, r["status"], r["error"]))
        created.append(rec)
    green = wait_green(relay, collection, 3600)
    after = info(relay, collection)
    schema = after.get("payload_schema") or {}
    coverage = {f: {"payload_schema_points": (schema.get(f) or {}).get("points"),
                    "non_empty_count": count(relay, collection, {"must_not": [{"is_empty": {"key": f}}]})}
                for f, _ in fields}
    seen = any(before.get(k) != after.get(k) for k in REBUILD_KEYS) or any(
        any(st["state"].get(k) != before.get(k) for k in REBUILD_KEYS) for st in green)
    return {"created": created, "green": green, "payload_schema": schema, "coverage": coverage, "memory": memory,
            "before": {k: before.get(k) for k in STATE_KEYS}, "after": {k: after.get(k) for k in STATE_KEYS},
            "rebuild_seen": seen}


def drop_indexes(relay, collection, fields):
    """DELETE /collections/<scratch>/index/<field> for every field this run created; wait green (post_unindexed)."""
    dropped = []
    for field in fields:
        r = relay.call("DELETE", "/collections/%s/index/%s?wait=true" % (collection, field), timeout=600, ok=None)
        if r["status"] != 200:
            raise RuntimeError("dropping payload index %s answered %s: %s" % (field, r["status"], r["error"]))
        dropped.append({"field": field, "status": r["status"], "qdrant_time": r["time"]})
    green = wait_green(relay, collection, 3600)
    return {"dropped": dropped, "green": green, "payload_schema": info(relay, collection).get("payload_schema")}


def force_hnsw_rebuild(relay, collection, wait_s):
    """Review fix 1: a payload index gets its filter-aware HNSW links only when a segment's graph is built. PATCH
    ef_construct to its value + 1 (equivalent for search) on the level that configures the dense vector (its own
    hnsw_config when it sets ef_construct, else the collection's), then observe the rebuild."""
    before = info(relay, collection)
    cfg = before.get("config") or {}
    vectors = (cfg.get("params") or {}).get("vectors")
    dense = vectors.get("dense") if isinstance(vectors, dict) else None
    own = ((dense or {}).get("hnsw_config") or {}).get("ef_construct")
    if own is not None:
        body, level = {"vectors": {"dense": {"hnsw_config": {"ef_construct": own + 1}}}}, "dense vector"
    else:
        ef = (cfg.get("hnsw_config") or {}).get("ef_construct") or 100
        body, level = {"hnsw_config": {"ef_construct": ef + 1}}, "collection"
    r = relay.call("PATCH", "/collections/%s" % collection, body, timeout=600, ok=None)
    if r["status"] != 200:
        raise RuntimeError("HNSW PATCH %s answered %s: %s" % (body, r["status"], r["error"]))
    obs = observe_rebuild(relay, collection, before, wait_s)
    if not obs["observed"]:
        obs["wait"] = wait_green(relay, collection, 600)
    return {"patch": body, "level": level, "status": r["status"], "observation": obs}


def equality_ok(equality):
    """Exact checks only (approximate answers may differ once the planner changes): pre-delete states need equal ids
    and scores, post-delete states the prefix rule. Returns (ok, ["state/case/variant", ...])."""
    failures = []
    for state, cases in sorted(equality.items()):
        for case, rows in sorted(cases.items()):
            for variant, row in sorted(rows.items()):
                ex = row["exact"]
                good = ex["prefix_equal"] if "prefix_equal" in ex else ex["equal_ids_and_scores"]
                if not good:
                    failures.append("%s/%s/%s" % (state, case, variant))
    return not failures, failures


def equality_vs_pre(pre, state, selected, after_delete):
    """Per case and dense variant: the state's exact answer (deterministic) and its round-1 approximate answer
    against pre's. Before the delete the answers must be equal; after it, the state's answer must start with pre's
    answer minus the selected ids (the deleted rows leave; later rows move up into the limit)."""
    out = {}
    for case, variants in state["cases"].items():
        out[case] = {}
        for v in DENSE_VARIANTS:
            if v not in variants or v not in pre["cases"][case]:
                continue
            row = {}
            for kind, get in (("exact", lambda r: r["exact"]["answer"]),
                              ("approx_round1", lambda r: r["sends"][1]["answer"] if len(r["sends"]) > 1 else [])):
                a, b = get(pre["cases"][case][v]), get(variants[v])
                if after_delete:
                    a = [x for x in a if x[0] not in selected]
                    row[kind] = {"prefix_equal": b[:len(a)] == a, "n": [len(a), len(b)],
                                 "overlap": len({x[0] for x in a} & {x[0] for x in b})}
                else:
                    row[kind] = compare(a, b)
            out[case][v] = row
    return out


def planned_steps_indexes(args, scratch, reuse):
    b = budgets_legs(args.rebuild_wait, "indexes")
    return [
        "snapshot: %s" % ("reuse %s (%s)" % (reuse["snapshot"]["name"], reuse["from"]) if reuse["reuse"] else
                          "new snapshot and copy-out (reuse refused: %s)" % reuse.get("checks", reuse.get("reason"))),
        "memory gate; recover into %s; wait green; equal exact counts" % scratch,
        "pre: as --mode legs pre (unindexed baseline)",
        "indexed (payload index only): memory check; %s%s; wait green; coverage; measure with/without the clause"
        % (", ".join("%s %s" % f for f in INDEX_FIELDS), " (kb_id is_tenant tried)" if args.kb_tenant else ""),
        "indexed_plus_clause_fields (payload index only): + %s; measure again" % ", ".join(
            "%s %s" % f for f in CLAUSE_INDEX_FIELDS),
        "indexed_hnsw_rebuilt: PATCH ef_construct + 1, observe the HNSW rebuild (up to %ss), measure"
        % args.rebuild_wait,
        "post_unindexed: DELETE every created payload index, wait green, measure (control)",
        "delete the selection (Q6), verify; tombstoned and (effective rebuild) rebuilt, no payload index",
        "deleted_indexed_hnsw_rebuilt: base-filter indexes again, PATCH ef_construct + 1, observe, measure",
        "per state: exact and round-1 approximate dense answers vs pre; summary equality_ok from the exact checks",
        "drop %s; budgets %s; relay timeout %ss" % (scratch, b, args.total_timeout),
    ]


def planned_steps_legs(args, scratch, reuse):
    b = budgets_legs(args.rebuild_wait)
    return [
        "snapshot: %s" % ("reuse %s (%s)" % (reuse["snapshot"]["name"], reuse["from"]) if reuse["reuse"] else
                          "new snapshot and copy-out (reuse refused: %s)" % reuse.get("checks", reuse.get("reason"))),
        "memory gate; recover into %s; wait green; equal exact counts" % scratch,
        "pre: info/config/full_scan_threshold/payload indexes/leaf filter counts/cluster/telemetry/docker stats; "
        "a warm-up pass (excluded); per case telemetry, 5 alternating rounds (load sampled per round) of hybrid, "
        "hybrid without payload, dense and sparse (with and without the clause), dense with payload and dense "
        "kb_id-only, telemetry again with counter deltas; then every body once exact",
        "delete the selection (vector key, Q6 batches); verify",
        "tombstoned: the same without the clause, plus dense kb_id-only",
        "PATCH optimizers_config; observe up to %ss; rebuilt state measured only when effective" % args.rebuild_wait,
        "drop %s; docker stats of %s and %s at start and end" % (scratch, QDRANT_CONTAINER, args.watch_container),
        "budgets: %s; relay timeout %ss" % (b, args.total_timeout),
    ]


def create_body(config):
    """A collection with the original's vector, HNSW, optimizer and quantization config."""
    params = config["params"]
    body = {k: params[k] for k in ("vectors", "sparse_vectors", "shard_number", "on_disk_payload") if k in params}
    for src, dst in (("hnsw_config", "hnsw_config"), ("optimizer_config", "optimizers_config"),
                     ("quantization_config", "quantization_config")):
        if config.get(src) is not None:
            body[dst] = config[src]
    return body


def upsert_probe(relay, name, params, args):
    dim = params["vectors"]["dense"]["size"]
    journal(args, name)
    relay.call("PUT", "/collections/%s" % name, {"vectors": params["vectors"],
                                                 "sparse_vectors": params["sparse_vectors"]}, timeout=600)
    points = []
    for pid in (1, 2, 3):
        points.append({"id": pid, "payload": {"probe": pid, "text_lexical_generation_kwd": "probe"},
                       "vector": {"dense": [((pid * 7 + j) % 13 + 1) / 13.0 for j in range(dim)],
                                  "sparse": {"indices": [1, 2, 3], "values": [1.0, 1.0, 1.0]},
                                  "text_lexical": {"indices": [4, 5], "values": [1.0, 1.0]}}})
    relay.call("PUT", "/collections/%s/points?wait=true" % name, {"points": points}, timeout=600)

    def has():
        return {str(pid): {n: count(relay, name, {"must": [{"has_id": [pid]}, {"has_vector": n}]})
                           for n in TEXT_VECTORS} for pid in (1, 2, 3)}

    before = has()
    empty = relay.call("PUT", "/collections/%s/points?wait=true" % name,
                       {"points": [{"id": 1, "payload": points[0]["payload"], "vector": {}}]}, timeout=600, ok=None)
    after = has()
    drop(relay, name, args.run, args.collection)
    return {"before": before, "upsert_empty": {"status": empty["status"], "error": empty["error"]}, "after": after}


def cleanup(relay_factory, relay, args):
    """Drops the journaled collections of this invocation through a fresh relay (the old one is stopped first, since
    a request may still be in flight), then watches the collection list for SETTLE_S and drops and records any
    journaled name that reappears. Collections this invocation did not journal are never dropped.

    Review F1: when a recover was sent but never answered, the watch continues until that collection appears (and is
    dropped), bounded by what was left of the recover phase; if it never appears, "recover may still be running" is a
    cleanup error. Review F2: a relay container whose removal is not confirmed is a cleanup error."""
    out = {"journal": list(args.journal), "dropped": [], "reappeared": [], "foreign_present": [], "errors": [],
           "old_relay_removed": None, "recover_pending": None}
    pending = getattr(args, "recover_pending", None)
    if pending:
        out["recover_pending"] = {"name": pending["name"],
                                  "budget_left_s": round(max(0.0, (pending["deadline"] or 0) - time.monotonic()), 1)}

    def check_removed(r):
        if r is not None and r.name and not (r.removed or {}).get("ok"):
            out["errors"].append("relay container %s may still exist: %s" % (r.name, r.removed))

    if relay is not None:
        relay.abort()
        out["old_relay_removed"] = relay.removed
        check_removed(relay)
        relay.close()
    relay = None
    if not args.journal:
        return relay, out
    for attempt in range(2):
        try:
            if relay is not None:
                relay.abort()
                check_removed(relay)
                relay.close()
            relay = relay_factory()
            wait_for = None
            if pending:
                wait_for = pending["name"]
                left = max(0.0, (pending["deadline"] or 0) - time.monotonic())
                relay.phase("cleanup", BUDGET["cleanup"] + left)
                recover_deadline = time.monotonic() + left
            else:
                relay.phase("cleanup", BUDGET["cleanup"])
                recover_deadline = 0.0
            for name in args.journal:
                drop(relay, name, args.run, args.collection)
                if name not in out["dropped"]:
                    out["dropped"].append(name)
            settle = time.monotonic() + SETTLE_S
            while True:
                present = collections(relay)
                for name in present:
                    own = OWN.match(name)
                    if name in args.journal:
                        out["reappeared"].append({"at": utcnow(), "name": name})
                        drop(relay, name, args.run, args.collection)
                        if name == wait_for:
                            wait_for = None
                    elif own and own.group(2) == args.run and name not in out["foreign_present"]:
                        out["foreign_present"].append(name)
                now = time.monotonic()
                if now >= settle and (wait_for is None or now >= recover_deadline):
                    break
                stop = settle if wait_for is None else max(settle, recover_deadline)
                time.sleep(min(POLL_S, max(0.0, stop - now)))
            if wait_for is not None:
                out["errors"].append("recover may still be running: %s did not appear within the recover budget; "
                                     "watch GET /collections and drop it when it appears" % wait_for)
            return relay, out
        except Exception as e:  # noqa: BLE001
            out["errors"].append("%s: %s" % (type(e).__name__, e))
    return relay, out


def existing_ancestor(path):
    """The nearest existing directory at or above `path` (the backup root is created at copy-out)."""
    while not os.path.isdir(path):
        path = os.path.dirname(path)
    return path


def parse_args(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--evidence-root", required=True,
                   help="the MAIN tree (e.g. %s); evidence goes to <root>/%s/<run>/" % (MAIN_TREE, EVIDENCE_REL))
    p.add_argument("--run", default=None, help="run id rYYYYMMDDtHHMMSS (default: now, UTC)")
    p.add_argument("--collection", default=ORIGINAL)
    p.add_argument("--stores", default=DEFAULT_STORES)
    p.add_argument("--main-harness", default=DEFAULT_MAIN_HARNESS)
    p.add_argument("--string-utils", default=os.path.join(SIDECAR, "vendor", "common", "string_utils.py"))
    p.add_argument("--backup-root", default=DEFAULT_BACKUP_ROOT)
    p.add_argument("--lab-python", default=DEFAULT_LAB_PYTHON)
    p.add_argument("--qdrant-url", default="http://qdrant-go:6333")
    p.add_argument("--lock-file", default=DEFAULT_LOCK)
    p.add_argument("--expect-total", type=int, default=5009)
    p.add_argument("--rebuild-wait", type=int, default=3600,
                   help="seconds to observe a rebuild after the PATCH (see BUDGET for the reasoning)")
    p.add_argument("--total-timeout", type=int, default=None,
                   help="the relay container's overall timeout (default: budgets(rebuild_wait)['relay_timeout_s'])")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--mode", choices=("measure", "legs", "indexes"), default="measure",
                   help="measure: step M (Q7); legs: per-leg timing follow-up; indexes: legs with payload indexes "
                        "created on scratch (see legs())")
    p.add_argument("--kb-tenant", action="store_true",
                   help="indexes: try kb_id as a tenant keyword index (is_tenant: true); default a plain keyword")
    p.add_argument("--reuse-snapshot-from", default=REUSE_FROM,
                   help="legs: the run whose snapshot to reuse under the N10 criterion ('' for a new snapshot)")
    p.add_argument("--watch-container", default=WATCH_CONTAINER,
                   help="legs: another container whose docker stats are recorded at every state")
    args = p.parse_args(argv)
    args.run = args.run or datetime.datetime.now(datetime.timezone.utc).strftime("r%Y%m%dt%H%M%S")
    if not re.fullmatch(r"r\d{8}t\d{6}", args.run):
        p.error("--run must look like r20261015t120000")
    if args.total_timeout is None:
        args.total_timeout = (budgets_legs(args.rebuild_wait, args.mode) if args.mode in ("legs", "indexes") else
                              budgets(args.rebuild_wait))["relay_timeout_s"]
    args.evidence_root = os.path.abspath(args.evidence_root)
    args.evidence_dir = os.path.join(args.evidence_root, EVIDENCE_REL, args.run)
    args.backup_root_parent = existing_ancestor(os.path.abspath(args.backup_root))
    return args


def say(text):
    """stderr, tolerating a closed terminal (SIGHUP; review F5): the evidence has the same information."""
    try:
        print(text, file=sys.stderr)
    except OSError:
        pass


def take_lock(path, run):
    stream = open(path, "a+")
    try:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stream.seek(0)
        holder = stream.read().strip()
        stream.close()
        raise Refused("another fq21b_measure holds %s (%s)" % (path, holder or "unknown"))
    stream.seek(0)
    stream.truncate()
    stream.write("%s pid %d\n" % (run, os.getpid()))
    stream.flush()
    return stream


def main(argv=None, host=None, relay_factory=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["relay"]:
        relay_main(argv[1])
        return 0
    args = parse_args(argv)
    try:
        lock = take_lock(args.lock_file, args.run)
    except Refused as e:
        print("fq21b_measure refused: %s" % e, file=sys.stderr)
        return 4
    previous = {s: signal.getsignal(s) for s in SIGNALS}
    try:
        if os.path.exists(args.evidence_dir):
            print("fq21b_measure refused: evidence directory exists: " + args.evidence_dir, file=sys.stderr)
            return 4
        host = host or Host()
        su = load_string_utils(args.string_utils)
        pb, px = load_main_harness(args.main_harness)
        log = []
        serial = [0]

        def default_factory():
            serial[0] += 1
            name = "fq21b-relay-%s-%d" % (args.run, serial[0])
            return Relay(relay_argv(args.qdrant_url, args.lab_python, args.total_timeout, name), args.collection,
                         args.run, log, name=name)

        factory = relay_factory or default_factory
        for s in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, lambda n, _f: sys.exit(128 + n))
        relay, failure, rc = None, None, 2
        args.evidence, args.journal, args.recover_pending = None, [], None
        try:
            relay = factory()
            if relay.log is None:
                relay.log = log
            if not args.dry_run:
                args.evidence = Evidence(args.evidence_dir)
            rc = (legs if args.mode in ("legs", "indexes") else measure)(relay, host, args, su, pb, px)
        except BaseException as e:  # noqa: BLE001 - recorded, journaled collections dropped, exit code
            failure = "%s: %s" % (type(e).__name__, e)
            rc = 2 if not isinstance(e, Refused) else 4
            say("fq21b_measure failed: " + failure)
        finally:
            # Review #11: nothing interrupts the cleanup.
            for s in SIGNALS:
                signal.signal(s, signal.SIG_IGN)
            if args.dry_run:
                end = {"journal": args.journal, "dropped": [], "errors": []}
                if relay is not None:
                    relay.close()
            else:
                relay, end = cleanup(factory, relay, args)
                if relay is not None:
                    relay.close()
            # Review F4: the final rc (a cleanup problem makes a clean run 5) is what end.json records.
            if end.get("errors") or end.get("reappeared"):
                rc = rc or 5
            if args.evidence is not None:
                args.evidence.write("calls.json", log)
                args.evidence.write("end.json", dict(end, at=utcnow(), rc=rc, failure=failure))
                shutil.copyfile(os.path.abspath(__file__), os.path.join(args.evidence_dir, os.path.basename(__file__)))
                args.evidence.write("script.json", {"path": os.path.abspath(__file__),
                                                    "sha256": file_sha256(os.path.abspath(__file__))})
            if end.get("errors") or end.get("reappeared"):
                say("cleanup: %s (drop %s by hand if still present)" % (
                    {k: end[k] for k in ("errors", "reappeared")}, args.journal))
        return rc
    finally:
        for s, h in previous.items():
            signal.signal(s, h)
        lock.close()


if __name__ == "__main__":
    sys.exit(main())
