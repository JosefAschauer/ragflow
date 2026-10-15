"""Step M of PB-3 remedy B (fq21_remedy_b_plan.md Q7; production bug register PB-3): measurements on lab qdrant-go
before the index-time fix, on a scratch copy of the text collection. Prepared in the fq21b worktree; stdlib only.

Two processes. The host driver (this file, `python3 -I -B fq21b_measure.py --evidence-root ...`) holds every
decision and writes the evidence. Every Qdrant call goes through a relay (this file, `relay <url>`) that runs in a
throwaway container on ragflow-go-lab_qdrant-go-private and speaks JSON lines on stdin/stdout; each call carries its
own timeout. The host side only adds `docker stats qdrant-go` (memory), a read-only lab SQL select (N10 ingest time)
and `docker cp` of the snapshot file out of qdrant-go.

Safety:
- Refuses to start when any collection named fq21b_* exists, or when the evidence directory of the run exists.
- Every call passes `guard`: the original collection only takes reads (info, count, scroll, query, retrieve,
  snapshot list) and the snapshot create; every other write must name fq21b_{scratch,compare,upsertprobe}_<run>.
- At most one extra collection exists at a time (N9); memory and disk are checked before each one is made.
- The run's collections are dropped at the end and on any failure (also by a fresh relay if the first one died).
- The snapshot file stays in qdrant-go (/qdrant/snapshots, container overlay); a copy is taken to --backup-root.

Steps (Q7): M0 preconditions, identity (N10), selection, bodies and probes; snapshot, copy-out, recover into scratch;
M2 approximate latency (original, then scratch); M3 exact before the delete; IDF probes (pre); M4(a-c) delete checks
and verification counts; M5 tombstoned; M5 rebuilt (PATCH of scratch's optimizer config, observed through collection
info; fallback: a fresh comparison collection filled from the original with the selection's vectors deleted);
M4(d) upsert-{} probe in its own collection after M5; M6 wrap-up.

Not verified before the first run (marked in the evidence): the recover `location` form (file:// inside the snapshot
directory) on Qdrant 1.19; the lab task table and column for the N10 ingest time (query finalised in C0); whether
1.19's vacuum counts deleted vectors (D5, observed here).

--dry-run performs only M0's read-only preconditions (collection list and info, exact counts, a full payload scroll of
the original for the selection, vector reads of the selected ids for the probes, docker stats, /proc/meminfo, disk
usage, the lab SQL select), prints the planned steps and writes no file."""
import argparse
import datetime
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
OWN = re.compile(r"^fq21b_(scratch|compare|upsertprobe)_(r\d{8}t\d{6})$")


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
    """Fill `dst` from `src` by scroll and upsert inside the container (no vector data crosses the pipe), then delete
    the text vectors of `delete_ids` with the accepted delete key. Bounded per call and by `deadline_s`."""
    src, dst, timeout = req["src"], req["dst"], req.get("timeout", 300)
    delete_ids, key = list(req.get("delete_ids") or []), req["delete_key"]
    deadline = time.monotonic() + req.get("deadline_s", 7200)
    copied, offset, pages = 0, None, 0
    while True:
        if time.monotonic() > deadline:
            return {"status": None, "error": "copy deadline exceeded", "result": {"copied": copied}}
        body = {"limit": req.get("page", 256), "with_payload": True, "with_vector": True}
        if offset is not None:
            body["offset"] = offset
        page = http_call(base, "POST", "/collections/%s/points/scroll" % src, body, timeout)
        if page["status"] != 200:
            return dict(page, result={"copied": copied})
        points = page["result"]["points"]
        if points:
            up = http_call(base, "PUT", "/collections/%s/points?wait=true" % dst,
                           {"points": [{"id": p["id"], "vector": p.get("vector") or {}, "payload": p.get("payload")}
                                       for p in points]}, timeout)
            if up["status"] != 200:
                return dict(up, result={"copied": copied})
        copied += len(points)
        pages += 1
        offset = page["result"].get("next_page_offset")
        if offset is None:
            break
    deleted = 0
    for i in range(0, len(delete_ids), 256):
        batch = delete_ids[i:i + 256]
        r = http_call(base, "POST", "/collections/%s/points/vectors/delete?wait=true" % dst,
                      {"points": batch, key: list(TEXT_VECTORS)}, timeout)
        if r["status"] != 200:
            return dict(r, result={"copied": copied, "deleted": deleted})
        deleted += len(batch)
    return {"status": 200, "result": {"copied": copied, "pages": pages, "deleted": deleted}, "error": None}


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
    if p == "/collections" and method == "GET":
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


def relay_argv(qdrant_url, lab_python, total_timeout):
    return ["timeout", str(total_timeout), "docker", "run", "--rm", "-i", "--pull", "never", "--read-only",
            "--user", "0:1000", "--network", NETWORK, "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--entrypoint", "/lab-python/bin/python", "-v", "%s:/x:ro" % HERE, "-v", "%s:/lab-python:ro" % lab_python,
            IMAGE, "-I", "-B", "/x/" + os.path.basename(__file__), "relay", qdrant_url]


class Relay:
    def __init__(self, argv, original, run, log=None):
        self.argv, self.original, self.run, self.log = argv, original, run, log
        self.err = open(os.devnull, "wb")
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err)
        self.buf = b""

    def alive(self):
        return self.proc.poll() is None

    def _readline(self, timeout):
        deadline = time.monotonic() + timeout
        sel = selectors.DefaultSelector()
        sel.register(self.proc.stdout, selectors.EVENT_READ)
        try:
            while b"\n" not in self.buf:
                left = deadline - time.monotonic()
                if left <= 0 or not sel.select(left):
                    raise TimeoutError("relay answer not received within %ss" % timeout)
                chunk = os.read(self.proc.stdout.fileno(), 1 << 20)
                if not chunk:
                    raise EOFError("relay exited (rc=%s)" % self.proc.poll())
                self.buf += chunk
        finally:
            sel.close()
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def send(self, req, timeout):
        self.proc.stdin.write((json.dumps(req) + "\n").encode())
        self.proc.stdin.flush()
        return self._readline(timeout + 60)

    def call(self, method, path, body=None, timeout=120, ok=(200,)):
        guard(method, path, self.original, self.run)
        out = self.send({"method": method, "path": path, "body": body, "timeout": timeout}, timeout)
        if self.log is not None:
            raw = json.dumps(body, sort_keys=True).encode() if body is not None else b""
            self.log.append({"method": method, "path": path, "status": out.get("status"),
                             "elapsed_ms": out.get("elapsed_ms"), "qdrant_time": out.get("time"),
                             "body_sha256": hashlib.sha256(raw).hexdigest() if raw else None, "body_bytes": len(raw),
                             "error": out.get("error")})
        if ok is not None and out.get("status") not in ok:
            raise RuntimeError("%s %s answered %s: %s" % (method, path, out.get("status"), out.get("error")))
        return out

    def copy(self, src, dst, delete_ids, delete_key, timeout=300, deadline_s=7200):
        guard("POST", "/collections/%s/points/scroll" % src, self.original, self.run)
        guard("PUT", "/collections/%s/points" % dst, self.original, self.run)
        out = self.send({"op": "copy", "src": src, "dst": dst, "delete_ids": delete_ids, "delete_key": delete_key,
                         "timeout": timeout, "deadline_s": deadline_s}, deadline_s)
        if out.get("status") != 200:
            raise RuntimeError("copy %s -> %s failed: %s" % (src, dst, out.get("error")))
        return out["result"]

    def close(self):
        try:
            if self.proc.stdin and not self.proc.stdin.closed:
                self.proc.stdin.close()
            self.proc.wait(timeout=30)
        except Exception:  # noqa: BLE001
            self.proc.kill()
            self.proc.wait(timeout=30)
        self.proc.stdout.close()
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
        r = subprocess.run(["timeout", "3600", "docker", "cp", src, dest_dir + "/"], capture_output=True, text=True,
                           timeout=3700)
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
    sha = hashlib.sha256(canonical({"collection": collection, "predicate_source": source, "rows": rows}).encode())
    by_kb = {}
    for r in rows:
        by_kb[r["kb_id"]] = by_kb.get(r["kb_id"], 0) + 1
    return {"collection": collection, "generated_at": utcnow(), "predicate_source": source, "rows": rows,
            "sha256": sha.hexdigest(), "scanned": scanned, "non_chunk_rows": non_chunk, "by_kb": by_kb}


# ================================================================================================ host: bodies, probes
def leaves(body):
    prefetch = body.get("prefetch")
    if isinstance(prefetch, dict):
        prefetch = [prefetch]
    return prefetch if isinstance(prefetch, list) and prefetch else []


def with_has_id(body, ids):
    """`must_not has_id [ids]` inside each dense leaf's own filter (M3)."""
    out = json.loads(json.dumps(body))
    for leaf in leaves(out):
        if leaf.get("using") == "dense":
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
        normalised, record = pb.fq21_normalise(entries, "lab")
        with_clause = json.loads(entries[0]["request"])
        if record["missing"] or record["unexpected"] or record["stripped"] != len(leaves(with_clause)) \
                or not normalised[0].get("fq21_stripped"):
            raise Refused("%s: fq21_normalise did not strip one clause per leaf: %s" % (case, record))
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


def derive_probes(relay, collection, selection, bodies):
    """The IDF probes (M1): a sparse probe on the title terms of an affected document, a sparse probe whose tokens
    occur in no selected row (checked against the selection's sparse and text_lexical indices), and a keyword-only
    text_lexical probe from a row with evidence text in the same document; plus the S14 dense-only leaves."""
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
    doc = sorted(per_doc, key=lambda d: (-len(per_doc[d]), d))[0]
    title_row = per_doc[doc][0]
    title_vec = (vecs[title_row["storage_id"]].get("vector") or {}).get("sparse")
    if not title_vec or not title_vec.get("indices"):
        raise Refused("selected row %s has no sparse vector" % title_row["storage_id"])
    not_selected = {"must_not": [{"has_id": ids}]}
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
    flt.setdefault("must_not", []).extend(not_selected["must_not"])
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
        "sparse_title": {"source_id": title_row["storage_id"], "body": probe("sparse", title_vec)},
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
    """`sends` alternating rounds over the named bodies: {name: {"ms": [...], "qdrant_time": [...], "answers": ...}}."""
    out = {name: {"ms": [], "qdrant_time": [], "answer": None} for name in variants}
    for _ in range(sends):
        for name, body in variants.items():
            r = query(relay, collection, body)
            out[name]["ms"].append(r["elapsed_ms"])
            out[name]["qdrant_time"].append(r["qdrant_time"])
            out[name]["answer"] = r["answer"]
    for v in out.values():
        v["median_ms"] = sorted(v["ms"])[len(v["ms"]) // 2] if v["ms"] else None
    return out


def info(relay, collection):
    r = relay.call("GET", "/collections/" + collection)["result"]
    out = {k: r.get(k) for k in ("status", "optimizer_status", "points_count", "indexed_vectors_count",
                                 "segments_count", "vectors_count")}
    out.update({"config": r.get("config"), "payload_schema": r.get("payload_schema")})
    return out


def brief(i):
    return {k: v for k, v in i.items() if k not in ("config", "payload_schema")}


def count(relay, collection, flt):
    return relay.call("POST", "/collections/%s/points/count" % collection, {"filter": flt, "exact": True},
                      timeout=600)["result"]["count"]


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


def observe_rebuild(relay, collection, before, timeout_s, poll_s=None):
    """Polls collection info after the optimizer PATCH: a rebuild is observed when status, optimizer_status,
    segments_count or indexed_vectors_count differ from `before` (the info read before the PATCH, so a rebuild that
    finishes before the first poll still counts); it ends when green again."""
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
        if snap != base:
            changed = True
        if changed and i["status"] == "green" and i["optimizer_status"] == "ok":
            return {"observed": True, "states": seen}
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
    checks = {
        "disk_ok": all(v >= MIN_DISK_FREE for v in disk.values()),
        "memory_ok": mem["used"] + 2 * EXTRA_COLLECTION < MEM_LIMIT_BUDGET and available >= MIN_HOST_AVAILABLE,
    }
    return {"at": utcnow(), "collections": names,
            "info": {k: v for k, v in i.items() if k not in ("config", "payload_schema")},
            "config": i.get("config"), "payload_schema": i.get("payload_schema"), "vector_counts": vector_counts(relay, args.collection),
            "without_dense": count(relay, args.collection, {"must_not": [{"has_vector": "dense"}]}),
            "disk_free": disk, "docker_mem": mem, "host_mem_available": available, "checks": checks,
            "task_time": host.task_time()}


def memory_gate(relay, host, step):
    others = [n for n in collections(relay) if n.startswith("fq21b_")]
    if others:
        raise Refused("%s: another fq21b collection exists: %s" % (step, others))
    mem, available = host.docker_mem(), host.mem_available()
    if not (mem["used"] + 2 * EXTRA_COLLECTION < MEM_LIMIT_BUDGET and available >= MIN_HOST_AVAILABLE):
        raise Refused("%s: memory precondition fails: qdrant %s, host available %d" % (step, mem["raw"], available))
    return {"step": step, "docker_mem": mem, "host_mem_available": available}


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
            "hybrid_without": px.exact_body(b["without"]),
            "dense_with_clause": px.exact_body(dense_only(b["with"])),
            "dense_without_has_id": px.exact_body(with_has_id({"prefetch": [dense_only(b["without"])]},
                                                              selection_ids)["prefetch"][0]),
            "dense_without": px.exact_body(dense_only(b["without"])),
        }
    return out


def run_exact(relay, collection, sets, names):
    return {case: {n: query(relay, collection, s[n]) for n in names} for case, s in sets.items()}


def run_probes(relay, collection, probes, px):
    out = {}
    for name in ("sparse_title", "sparse_noshare", "keyword_text_lexical"):
        out[name] = query(relay, collection, px.exact_body(probes[name]["body"]))
    return out


def idf_compare(before, after):
    out = {}
    for name in before:
        a = {pid: s for pid, s in before[name]["answer"]}
        b = {pid: s for pid, s in after[name]["answer"]}
        common = sorted(set(a) & set(b))
        ratios = [b[p] / a[p] for p in common if a[p]]
        out[name] = {"common": len(common), "only_before": len(set(a) - set(b)), "only_after": len(set(b) - set(a)),
                     "score_ratio_min": min(ratios) if ratios else None,
                     "score_ratio_max": max(ratios) if ratios else None,
                     "equal_scores": all(a[p] == b[p] for p in common)}
    return out


def planned_steps(args, names):
    return [
        "M0 snapshot %s (POST /collections/%s/snapshots), copy out to %s, record sha256" % (
            args.collection, args.collection, os.path.join(args.backup_root, args.run)),
        "M2 approximate latency on %s: 5 alternating sends with/without the clause per case" % args.collection,
        "memory gate; recover the snapshot into %s (file:// location); wait green; equal counts" % names["scratch"],
        "M2 approximate latency on scratch; M3 exact (with clause; without + has_id in dense leaves); IDF probes",
        "M4(a) vectors/delete on scratch: 'vectors' tried on one id, then the selection with 'vector'; (b) repeat one "
        "batch; (c) by-id read and scroll with vectors; verification counts",
        "M5 tombstoned: exact dense-only leaves vs M3 has_id; approximate latency and overlap; IDF probes",
        "M5 rebuilt: PATCH %s optimizers_config {deleted_threshold: 0.001, vacuum_min_vector_number: 100}; observe "
        "info; else drop scratch and fill %s from the original with the selection's vectors deleted" % (
            names["scratch"], names["compare"]),
        "drop scratch/compare; M4(d) upsert-{} probe in %s; drop it" % names["probe"],
        "M6 evidence under %s" % args.evidence_dir,
    ]


def measure(relay, host, args, su, pb, px):
    names = {k: "fq21b_%s_%s" % (k if k != "probe" else "upsertprobe", args.run) for k in ("scratch", "compare",
                                                                                          "probe")}
    m0 = preconditions(relay, host, args)
    selection = select(relay, args.collection, su, args.string_utils)
    sel_ids = [r["storage_id"] for r in selection["rows"]]
    sel_set = set(sel_ids)
    bodies = load_bodies(args.stores, CASES, args.collection, pb)
    probes = derive_probes(relay, args.collection, selection, bodies)
    summary = {"run": args.run, "collection": args.collection, "names": names, "selection_rows": len(sel_ids),
               "selection_sha256": selection["sha256"], "by_kb": selection["by_kb"],
               "expect_total": args.expect_total, "checks": m0["checks"]}
    problems = [k for k, v in m0["checks"].items() if not v]
    if args.expect_total is not None and len(sel_ids) != args.expect_total:
        problems.append("selection %d != expected %d" % (len(sel_ids), args.expect_total))
    if m0["without_dense"]:
        problems.append("%d points already lack a dense vector" % m0["without_dense"])
    if args.dry_run:
        print(json.dumps({"dry_run": True, "summary": summary, "problems": problems,
                          "m0": {k: v for k, v in m0.items() if k not in ("config", "payload_schema")},
                          "probes": {k: (v if not isinstance(v, dict) else {"source_id": v.get("source_id")})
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
    snap = relay.call("POST", "/collections/%s/snapshots?wait=true" % args.collection, timeout=3600)["result"]
    local = host.copy_snapshot(args.collection, snap["name"], os.path.join(args.backup_root, args.run))
    snapshot = {"name": snap["name"], "size": snap.get("size"), "qdrant_checksum": snap.get("checksum"),
                "copy": local, "copy_sha256": file_sha256(local), "copy_bytes": os.path.getsize(local)}
    if snapshot["qdrant_checksum"] and snapshot["qdrant_checksum"] != snapshot["copy_sha256"]:
        raise RuntimeError("snapshot copy sha256 differs from Qdrant's checksum")
    summary["identity"] = {"points_count": m0["info"]["points_count"], "selection_sha256": selection["sha256"],
                           "task_time": m0["task_time"], "snapshot_sha256": snapshot["copy_sha256"]}
    ev.write("m0_snapshot.json", dict(snapshot, identity=summary["identity"]))
    # M2 on the original (reads only).
    latency = {"original": {c: latency_run(relay, args.collection, {"with": b["with"], "without": b["without"]})
                            for c, b in bodies.items()}}
    ev.write("m2_latency.json", latency)
    # Scratch.
    gates = [memory_gate(relay, host, "recover scratch")]
    scratch = names["scratch"]
    location = "file:///qdrant/snapshots/%s/%s" % (args.collection, snap["name"])
    rec = relay.call("PUT", "/collections/%s/snapshots/recover?wait=true" % scratch,
                     {"location": location, "priority": "snapshot"}, timeout=3600)
    green = wait_green(relay, scratch, 3600)
    sinfo = info(relay, scratch)
    scounts = vector_counts(relay, scratch)
    if sinfo["points_count"] != m0["info"]["points_count"] or scounts != m0["vector_counts"]:
        raise RuntimeError("scratch differs from the original: %s %s" % (sinfo["points_count"], scounts))
    ev.write("m0_scratch.json", {"recover": {"location": location, "status": rec["status"], "verified_form": True},
                                 "green": green, "info": brief(sinfo),
                                 "vector_counts": scounts, "memory_gates": gates})
    latency["scratch_pre"] = {c: latency_run(relay, scratch, {"with": b["with"], "without": b["without"]})
                              for c, b in bodies.items()}
    ev.write("m2_latency.json", latency)
    sets = exact_set(bodies, sel_ids, px)
    m3 = run_exact(relay, scratch, sets, ("hybrid_with_clause", "hybrid_without_has_id", "dense_with_clause",
                                          "dense_without_has_id"))
    for case in m3:
        m3[case]["selected_in_answers"] = {n: selected_in(r["answer"], sel_set) for n, r in m3[case].items()}
    ev.write("m3_exact_pre.json", m3)
    idf = {"pre": run_probes(relay, scratch, probes, px)}
    ev.write("m5_idf.json", idf)
    # M4 (a-c).
    m4 = {}
    one = sel_ids[0]
    tried = relay.call("POST", "/collections/%s/points/vectors/delete?wait=true" % scratch,
                       {"points": [one], "vectors": list(TEXT_VECTORS)}, ok=None)
    m4["vectors_key"] = {"status": tried["status"], "error": tried["error"],
                         "has_vector_after": {n: count(relay, scratch, {"must": [{"has_id": [one]}, {"has_vector": n}]})
                                              for n in TEXT_VECTORS}}
    groups = {}
    for r in selection["rows"]:
        groups.setdefault((r["kb_id"], r["doc_id"]), []).append(r["storage_id"])
    batches = []
    for (kb, doc), ids in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        for i in range(0, len(ids), 256):
            batches.append({"filter": {"must": [{"key": "kb_id", "match": {"value": kb}},
                                                {"key": "doc_id", "match": {"value": doc}},
                                                {"has_id": ids[i:i + 256]}]}, "vector": list(TEXT_VECTORS)})
    statuses = []
    for b in batches:
        r = relay.call("POST", "/collections/%s/points/vectors/delete?wait=true" % scratch, b, timeout=600, ok=None)
        statuses.append(r["status"])
        if r["status"] != 200:
            raise RuntimeError("vectors/delete with 'vector' answered %s: %s" % (r["status"], r["error"]))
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
    m4["verification"] = {
        "selected_with_vector": {n: count(relay, scratch, {"must": [{"has_id": sel_ids}, {"has_vector": n}]})
                                 for n in TEXT_VECTORS},
        "without_dense": count(relay, scratch, {"must_not": [{"has_vector": "dense"}]}),
        "total": info(relay, scratch)["points_count"], "selection": len(sel_ids),
        "original_total": m0["info"]["points_count"]}
    ev.write("m4_delete.json", m4)
    # M5 tombstoned.
    post_names = ("hybrid_without", "dense_without")
    m5 = {"tombstoned": {"info": brief(info(relay, scratch)),
                         "exact": run_exact(relay, scratch, sets, post_names)}}
    m5["tombstoned"]["latency"] = {c: latency_run(relay, scratch, {"without": b["without"]})
                                   for c, b in bodies.items()}
    idf["tombstoned"] = run_probes(relay, scratch, probes, px)
    ev.write("m5_idf.json", idf)
    ev.write("m5_after_delete.json", m5)
    # M5 rebuilt.
    pre_patch = info(relay, scratch)
    patch = relay.call("PATCH", "/collections/%s" % scratch,
                       {"optimizers_config": {"deleted_threshold": 0.001, "vacuum_min_vector_number": 100}},
                       timeout=600)
    obs = observe_rebuild(relay, scratch, pre_patch, args.rebuild_wait)
    rebuilt = {"patch_status": patch["status"], "observation": obs, "collection": scratch}
    target = scratch
    if not obs["observed"]:
        drop(relay, scratch, args.run, args.collection)
        gates.append(memory_gate(relay, host, "create compare"))
        target = names["compare"]
        relay.call("PUT", "/collections/%s" % target, create_body(m0["config"]), timeout=600)
        for field, schema in sorted((m0["payload_schema"] or {}).items()):
            relay.call("PUT", "/collections/%s/index?wait=true" % target,
                       {"field_name": field, "field_schema": schema.get("params") or schema["data_type"]}, timeout=600)
        filled = relay.copy(args.collection, target, sel_ids, "vector")
        rebuilt.update({"collection": target, "fallback": "fresh comparison collection", "filled": filled,
                        "green": wait_green(relay, target, 7200), "vector_counts": vector_counts(relay, target),
                        "memory_gate": gates[-1]})
    rebuilt["info"] = brief(info(relay, target))
    rebuilt["exact"] = run_exact(relay, target, sets, post_names)
    rebuilt["latency"] = {c: latency_run(relay, target, {"without": b["without"]}) for c, b in bodies.items()}
    idf["rebuilt"] = run_probes(relay, target, probes, px)
    m5["rebuilt"] = rebuilt
    for state in ("tombstoned", "rebuilt"):
        st = m5[state]
        st["checks"] = {case: {
            "dense_vs_m3_has_id": compare(m3[case]["dense_without_has_id"]["answer"],
                                          st["exact"][case]["dense_without"]["answer"]),
            "hybrid_vs_m3_has_id": compare(m3[case]["hybrid_without_has_id"]["answer"],
                                           st["exact"][case]["hybrid_without"]["answer"]),
            "approx_vs_m3_has_id": compare(m3[case]["hybrid_without_has_id"]["answer"],
                                           st["latency"][case]["without"]["answer"]),
            "selected_in_answers": sorted(set(selected_in(st["exact"][case]["dense_without"]["answer"], sel_set))
                                          | set(selected_in(st["exact"][case]["hybrid_without"]["answer"], sel_set))
                                          | set(selected_in(st["latency"][case]["without"]["answer"], sel_set))),
            "approx_median_ms": st["latency"][case]["without"]["median_ms"],
            "baseline_without_median_ms": latency["original"][case]["without"]["median_ms"],
            "baseline_with_median_ms": latency["original"][case]["with"]["median_ms"]} for case in bodies}
    idf["compare"] = {"tombstoned_vs_pre": idf_compare(idf["pre"], idf["tombstoned"]),
                      "rebuilt_vs_pre": idf_compare(idf["pre"], idf["rebuilt"]), "gate_input": False}
    ev.write("m5_idf.json", idf)
    ev.write("m5_after_delete.json", m5)
    drop(relay, target, args.run, args.collection)    # scratch, or compare (scratch was dropped before it)
    # M4(d): its own collection, after M5, with scratch gone.
    gates.append(memory_gate(relay, host, "upsert probe"))
    m4d = upsert_probe(relay, names["probe"], m0["config"]["params"], args)
    ev.write("m4d_upsert_probe.json", m4d)
    summary.update({"snapshot": snapshot, "memory_gates": gates, "rebuild_observed": obs["observed"],
                    "m4_vectors_key": m4["vectors_key"], "m4d_vector_empty_upsert": m4d["upsert_empty"],
                    "acceptance_inputs": {s: m5[s]["checks"] for s in ("tombstoned", "rebuilt")},
                    "finished_at": utcnow()})
    ev.write("summary.json", summary)
    return 0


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
    """Drops this run's collections; a fresh relay is started when the first one is gone."""
    dropped, errors = [], []
    for attempt in range(2):
        try:
            if relay is None or not relay.alive():
                relay = relay_factory()
            for name in collections(relay):
                own = OWN.match(name)
                if own and own.group(2) == args.run:
                    drop(relay, name, args.run, args.collection)
                    dropped.append(name)
            return relay, dropped, errors
        except Exception as e:  # noqa: BLE001
            errors.append("%s: %s" % (type(e).__name__, e))
            relay = None
    return relay, dropped, errors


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
    p.add_argument("--expect-total", type=int, default=5009)
    p.add_argument("--rebuild-wait", type=int, default=1800, help="seconds to observe a rebuild after the PATCH")
    p.add_argument("--total-timeout", type=int, default=6 * 3600)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    args.run = args.run or datetime.datetime.now(datetime.timezone.utc).strftime("r%Y%m%dt%H%M%S")
    if not re.fullmatch(r"r\d{8}t\d{6}", args.run):
        p.error("--run must look like r20261015t120000")
    args.evidence_root = os.path.abspath(args.evidence_root)
    args.evidence_dir = os.path.join(args.evidence_root, EVIDENCE_REL, args.run)
    args.backup_root_parent = existing_ancestor(os.path.abspath(args.backup_root))
    return args


def main(argv=None, host=None, relay_factory=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["relay"]:
        relay_main(argv[1])
        return 0
    args = parse_args(argv)
    if os.path.exists(args.evidence_dir):
        print("fq21b_measure refused: evidence directory exists: " + args.evidence_dir, file=sys.stderr)
        return 4
    host = host or Host()
    su = load_string_utils(args.string_utils)
    pb, px = load_main_harness(args.main_harness)
    log = []
    factory = relay_factory or (lambda: Relay(relay_argv(args.qdrant_url, args.lab_python, args.total_timeout),
                                              args.collection, args.run, log))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    relay, failure, rc = None, None, 2
    args.evidence = None
    try:
        relay = factory()
        if relay.log is None:
            relay.log = log
        if not args.dry_run:
            args.evidence = Evidence(args.evidence_dir)
        rc = measure(relay, host, args, su, pb, px)
    except BaseException as e:  # noqa: BLE001 - recorded, collections dropped, re-raised as exit code
        failure = "%s: %s" % (type(e).__name__, e)
        rc = 2 if not isinstance(e, Refused) else 4
        print("fq21b_measure failed: " + failure, file=sys.stderr)
    finally:
        # A dry run creates nothing; every other run drops what it made, also after a failure.
        dropped, errors = [], []
        if not args.dry_run:
            relay, dropped, errors = cleanup(factory, relay, args)
        if args.evidence is not None:
            args.evidence.write("calls.json", log)
            args.evidence.write("end.json", {"at": utcnow(), "rc": rc, "failure": failure, "dropped": dropped,
                                             "cleanup_errors": errors})
            shutil.copyfile(os.path.abspath(__file__), os.path.join(args.evidence_dir, os.path.basename(__file__)))
            args.evidence.write("script.json", {"path": os.path.abspath(__file__),
                                                "sha256": file_sha256(os.path.abspath(__file__))})
        if relay is not None:
            relay.close()
        if errors:
            print("cleanup errors (drop fq21b_*_%s by hand): %s" % (args.run, errors), file=sys.stderr)
            rc = rc or 5
    return rc


if __name__ == "__main__":
    sys.exit(main())
