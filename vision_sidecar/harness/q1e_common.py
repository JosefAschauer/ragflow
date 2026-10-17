"""Shared record/replay core of the Gate Q1 slice Q1-e oracle servers (q1e_qdrant_proxy.py, q1e_model_server.py).

Plan: docs/develop/audits/go_query_seam_20261008/q1e_plan_v2.md as amended by q1e_plan_v2_1.md and q1e_plan_v2_2.md.
Standard library only and Python 3.10 compatible: the same file runs in the lab runtime (/lab-python, 3.13) and as a
host process on the system interpreter (3.10).

Keying (v2 "Keying")
  key = sha256(endpoint, method, path, raw query string, canonical body). The canonical body is the parsed JSON with
  sorted keys and no whitespace; an empty body is the empty string; a body that is not JSON is keyed by the sha256
  of its bytes. `endpoint` is the listener name of the model server (two upstreams serve `/score`) and empty for the
  Qdrant proxy. Headers never enter the key.

Modes, per endpoint class (switched at runtime through the control listener; no restart)
  off             every request is refused (the start state unless --initial says otherwise)
  pass            forward; no window needed; nothing stored
  record          forward, store the exchange in the write store
  replay          answer from the read store; an unknown request or one past its recorded count fails
  record-on-miss  answer from the read store while it has an answer for this key, else forward; every exchange is
                  stored in the write store (source "replay:<store>" or "upstream")
  Identical keys replay in recorded order: the nth identical request in window k gets the nth recorded answer.
  A failure is never an empty answer: it is HTTP 500 with header X-Q1e-Failure and a counter.

Case windows (v2.2 V2)
  Control `begin {"case": k}` opens window k, `end {"case": k}` closes it and persists the write stores as
  <root>/<store>/<k>.json. In record, replay and record-on-miss, a request outside a window fails (counter
  `outside_window`). A write store file that already exists is never overwritten: begin refuses it, and end writes
  with os.link, which fails if the file appeared meanwhile.
  end(k) is closed by design and has one owner: the first end(k) turns the window `closing` (every data request is
  refused, counter `closing`, recorded as a late failure of k), waits up to DRAIN_S for k's answers still being
  written, then freezes one snapshot (entries per store, summary computed once). Another end(k) while that one
  drains answers 409 (counter `end_busy`). A failed write answers 500 (`control_error`) with the window still
  closing; a retried end(k) writes exactly the snapshot's stores not yet published and answers the same summary;
  begin is refused until end(k) succeeds.
  Each window carries a generation token (gen, case); begin increments gen, so a case id may be reused (pass mode,
  replay without a write store, later phases). A request captures the token of the window it arrived in, and every
  failure and answer release is matched on that token: into that window while it has not frozen, else into the
  process's late list for that token, keyed "<case>#<gen>" ("-" outside any window), never into another window or
  another generation's late list, even one with the same case id. end(k) answers only its own generation's late
  failures. The late lists live in process memory only.
  `client_gone` (a write of the answer failed because the client hung up) is best effort: after a client-side
  timeout the first small write usually still succeeds. Per call, the server lists timeout candidates (a call at or
  above MARGIN_MS, an upstream exception). It does not judge retries: every keyed answer in a window (forwarded,
  replayed or canned, success or failure) is an occurrence record {key, occurrence n, status, latency_ms, source},
  and the Q1-e2 driver flags retries by comparing these per key between phases (v2.2 V3).

Control listener (127.0.0.1 only; in a container reached with `docker exec ... ctl`)
  GET  /_q1e/state                 -> config, window, closing, counters, late failures
  GET  /_q1e/counts                -> {"counts", "late"}: process counters and late-failure counts, under the lock
  PUT  /_q1e/mode   {class: cfg}   -> only while no window is open
  POST /_q1e/begin  {"case": k}    -> {"ack", "config", "process": counts snapshot}
  POST /_q1e/end    {"case": k}    -> {"summary" (entries, failures, slow, timeout candidates, occurrences,
                                       unconsumed, inflight at close), "late_failures" of k, "process": counts
                                       snapshot}; 409 `end_busy` while another end(k) drains
  cfg = {"mode": m, "read": store, "write": store, "exact": bool, "fallback": {"store": s, "case": c,
         "routes": ["GET /", ...]}, "pb3": bool}   (exact, fallback and pb3: Qdrant proxy only; pb3 = the PB-3
         production-side exclusion, record mode with exact, on a proxy started with a selection)
"""
import base64
import hashlib
import http.client
import json
import os
import re
import sys
import threading
import time
import uuid
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

MODES = ("off", "pass", "record", "replay", "record-on-miss")
WINDOWED = ("record", "replay", "record-on-miss")
CASE_ID = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")
STORE_ID = CASE_ID
MAX_BODY = 512 * 1024 * 1024
UPSTREAM_TIMEOUT = 300
FAILURE_HEADER = "X-Q1e-Failure"
COUNTERS = ("forwarded", "replayed", "canned", "refused", "unknown", "past_count", "outside_window", "upstream_error",
            "no_upstream", "slow", "control_refused", "control_error", "internal", "client_gone", "closing",
            "timeout_candidate", "end_busy")
DRAIN_S = 5.0          # end(k) waits at most this long for case k's answers still being written
MARGIN_MS = 8000       # V3 timeout candidate: a Qdrant call at or above this (production's client timeout is 10 s)
CONTROL_TIMEOUT = UPSTREAM_TIMEOUT + DRAIN_S + 5   # a control call waits behind a forward holding the core lock


class Failure(Exception):
    """A loud failure answered to the client: HTTP 500 (or the given status), X-Q1e-Failure, a counter."""

    def __init__(self, counter, message, status=500):
        super().__init__(message)
        self.counter, self.message, self.status = counter, message, status


def canonical_body(raw):
    """The canonical form of a request body (keying and gate (a) comparisons)."""
    if not raw:
        return ""
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return "sha256:" + hashlib.sha256(raw).hexdigest()
    return json.dumps(parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def request_key(endpoint, method, path, query, canonical):
    material = "\n".join((endpoint, method, path, query, canonical))
    return hashlib.sha256(material.encode("utf-8", "surrogatepass")).hexdigest()


def _bytes_field(name, data):
    """{name: text} when the bytes are UTF-8, else {name_b64: base64}."""
    try:
        return {name: data.decode("utf-8")}
    except UnicodeDecodeError:
        return {name + "_b64": base64.b64encode(data).decode("ascii")}


def _field_bytes(entry, name):
    if name in entry:
        return entry[name].encode("utf-8")
    return base64.b64decode(entry.get(name + "_b64", ""))


# F-Q-19 (production bug register PB-1): the one refusal of the Qwen2-VL image processor vLLM applies to
# jina-reranker-m0 inputs (transformers image_processing_qwen2_vl.smart_resize: max(h, w) / min(h, w) > 200),
# the bound the lab's vendored rag/llm/rerank_model.py names QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO.
FQ19_BOUND = 200


def image_size(blob):
    """(width, height) of a JPEG or PNG image read from its header (standard library only); None otherwise."""
    if blob[:8] == b"\x89PNG\r\n\x1a\n" and len(blob) >= 24:
        return int.from_bytes(blob[16:20], "big"), int.from_bytes(blob[20:24], "big")
    if blob[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 4 <= len(blob):
        if blob[i] != 0xFF:
            return None
        marker = blob[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        length = int.from_bytes(blob[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if i + 9 > len(blob):
                return None
            return int.from_bytes(blob[i + 7:i + 9], "big"), int.from_bytes(blob[i + 5:i + 7], "big")
        i += 2 + length
    return None


def _data_url_bytes(url):
    if not isinstance(url, str) or not url.startswith("data:") or ";base64," not in url:
        return None
    try:
        return base64.b64decode(url.split(";base64,", 1)[1], validate=False)
    except (ValueError, TypeError):
        return None


def fq19_strip(raw):
    """The F-Q-19 replay transform of one vLLM /score request: every image part whose decoded size exceeds the
    Qwen2-VL aspect bound is removed (the lab's vendored code never sends those images). A document left with only
    empty text is the lab's no-payload case: it is removed too and marked `dropped_by_lab` (v3 V2-2: such a case is
    not equalisable in P4). Returns (transformed raw bytes, record {"removed": [{index, width, height, ratio}],
    "dropped_by_lab": [index], "index_map": [new index or None per original document], "unmeasured": [index]})."""
    record = {"removed": [], "dropped_by_lab": [], "index_map": [], "unmeasured": []}
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return raw, record
    docs = body.get("text_2") if isinstance(body, dict) else None
    if not isinstance(docs, list):
        return raw, record
    kept = []
    for index, doc in enumerate(docs):
        parts = doc.get("content") if isinstance(doc, dict) else None
        if not isinstance(parts, list):
            record["index_map"].append(len(kept))
            kept.append(doc)
            continue
        new_parts = []
        for part in parts:
            url = (part.get("image_url") or {}).get("url") if isinstance(part, dict) and part.get("type") == "image_url" \
                else None
            if url is None:
                new_parts.append(part)
                continue
            blob = _data_url_bytes(url)
            size = image_size(blob) if blob else None
            if not size or min(size) <= 0:
                record["unmeasured"].append(index)
                new_parts.append(part)
                continue
            ratio = max(size) / min(size)
            if ratio > FQ19_BOUND:
                record["removed"].append({"index": index, "width": size[0], "height": size[1],
                                          "ratio": round(ratio, 3)})
            else:
                new_parts.append(part)
        if len(new_parts) != len(parts) and all(isinstance(p, dict) and p.get("type") == "text" and not p.get("text")
                                                for p in new_parts):
            record["dropped_by_lab"].append(index)
            record["index_map"].append(None)
            continue
        record["index_map"].append(len(kept))
        kept.append(dict(doc, content=new_parts) if len(new_parts) != len(parts) else doc)
    if not record["removed"]:
        return raw, record
    body = dict(body, text_2=kept)
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), record


def late_key(token):
    """The late-list key of a window token (gen, case): "<case>#<gen>", or "-" for a request outside any window."""
    return "%s#%d" % (token[1], token[0]) if token else "-"


def validate_config(config, classes, pb3_loaded=False):
    """Check a {class: cfg} mode configuration; returns a normalised copy or raises ValueError. `pb3` (PB-3 remedy B,
    the production-side gate (b) exclusion) is admitted only for the qdrant class in record mode with exact on, and
    only on a core started with a selection (`pb3_loaded`): the lab deployment never has one."""
    if not isinstance(config, dict) or set(config) - set(classes):
        raise ValueError("classes must be a subset of %s" % (list(classes),))
    out = {}
    for name, cfg in config.items():
        if not isinstance(cfg, dict) or cfg.get("mode") not in MODES:
            raise ValueError("%s: mode must be one of %s" % (name, MODES))
        extra = set(cfg) - {"mode", "read", "write", "exact", "fallback", "fq19", "pb3"}
        if extra:
            raise ValueError("%s: unknown keys %s" % (name, sorted(extra)))
        mode = cfg["mode"]
        for field in ("read", "write"):
            if cfg.get(field) is not None and not STORE_ID.match(str(cfg[field])):
                raise ValueError("%s: bad %s store id" % (name, field))
        if mode in ("replay", "record-on-miss") and not cfg.get("read"):
            raise ValueError("%s: %s needs a read store" % (name, mode))
        if mode in ("record", "record-on-miss") and not cfg.get("write"):
            raise ValueError("%s: %s needs a write store" % (name, mode))
        if mode in ("off", "pass") and (cfg.get("read") or cfg.get("write")):
            raise ValueError("%s: %s takes no store" % (name, mode))
        fallback = cfg.get("fallback")
        if fallback is not None:
            if mode != "replay" or not isinstance(fallback, dict) or set(fallback) != {"store", "case", "routes"} \
                    or not STORE_ID.match(str(fallback["store"])) or not CASE_ID.match(str(fallback["case"])) \
                    or not isinstance(fallback["routes"], list) or not fallback["routes"]:
                raise ValueError("%s: fallback is {store, case, routes} and only for replay" % name)
        if cfg.get("fq19") and (mode != "replay" or name != "rerank"):
            raise ValueError("%s: fq19 is only for the rerank class in replay" % name)
        if cfg.get("pb3") and (name != "qdrant" or mode != "record" or not cfg.get("exact")):
            raise ValueError("%s: pb3 is only for the qdrant class in record mode with exact" % name)
        if cfg.get("pb3") and not pb3_loaded:
            raise ValueError("%s: pb3 needs a server started with a PB-3 selection" % name)
        out[name] = {"mode": mode, "read": cfg.get("read"), "write": cfg.get("write"),
                     "exact": bool(cfg.get("exact", False)), "fallback": fallback, "fq19": bool(cfg.get("fq19")),
                     "pb3": bool(cfg.get("pb3"))}
    return out


class Window:
    """One case window: the read stores' answers by key with a cursor per key, the new entries per write store."""

    def __init__(self, case, config, root, gen):
        self.case, self.started = case, time.time()
        self.token = (gen, case)   # generation token: requests, failures and releases match on it, never on the case
        self.entries = {}          # write store -> [entry]
        self.answers = {}          # (read store) -> {key: [entry]}
        self.cursors = {}          # (read store, key) -> next index
        self.fallbacks = {}        # (store, case) -> {key: entry}
        self.occurrence = {}       # key -> how many times seen in this window
        self.occurrences = []      # one record per keyed answer (the driver's V3 retry flags)
        self.failures, self.slow, self.timeout_candidates = [], [], []
        self.closing = False       # set by end(k): no data request is accepted any more
        self.closer = False        # an end(k) is draining this window; another end(k) answers 409
        self.snapshot = None       # frozen by end(k) after the drain: {"summary", "entries": {store: [entry]}}
        self.published = set()     # stores of the snapshot already written (an end() retry skips them)
        self.inflight = 0          # requests of this case whose answer is still being written
        self.counts = dict.fromkeys(COUNTERS, 0)
        writes = {cfg["write"] for cfg in config.values() if cfg["write"]}
        for store in writes:
            if os.path.exists(store_path(root, store, case)):
                raise ValueError("write store %s/%s exists; never overwritten" % (store, case))
            self.entries[store] = []
        for cfg in config.values():
            read = cfg["read"]
            if read and read not in self.answers:
                self.answers[read] = self._load(root, read, case, "read store")
            fb = cfg["fallback"]
            if fb and (fb["store"], fb["case"]) not in self.fallbacks:
                grouped = self._load(root, fb["store"], fb["case"], "fallback store")
                self.fallbacks[(fb["store"], fb["case"])] = {key: items[-1] for key, items in grouped.items()}

    @staticmethod
    def _load(root, store, case, what):
        path = store_path(root, store, case)
        try:
            with open(path, encoding="utf-8") as stream:
                doc = json.load(stream)
        except OSError as err:
            raise ValueError("%s %s/%s missing: %s" % (what, store, case, err))
        grouped = {}
        for entry in doc.get("entries", []):
            grouped.setdefault(entry["key"], []).append(entry)
        return grouped

    def next_answer(self, store, key):
        """The next recorded answer for key, or None (counter unknown/past_count set by the caller)."""
        items = self.answers[store].get(key)
        if not items:
            return None, "unknown"
        index = self.cursors.get((store, key), 0)
        if index >= len(items):
            return None, "past_count"
        self.cursors[(store, key)] = index + 1
        return items[index], None

    def unconsumed(self):
        out = []
        for store, grouped in self.answers.items():
            for key, items in grouped.items():
                left = len(items) - self.cursors.get((store, key), 0)
                if left > 0:
                    out.append({"store": store, "key": key, "method": items[0]["method"], "path": items[0]["path"],
                                "left": left})
        return out


def store_path(root, store, case):
    return os.path.join(root, store, case + ".json")


def write_json_exclusive(path, doc, log=None):
    """Write doc to path, which must not exist: a unique temp file, then os.link (FileExistsError if path exists,
    so two writers never clobber each other). ASCII JSON, so lone surrogates in a canonical body are written.
    Once os.link succeeded the store is published: a failure to remove the temp file is logged, never raised."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp.%s.%d" % (path, uuid.uuid4().hex, os.getpid())
    try:
        with open(tmp, "x", encoding="ascii") as stream:
            json.dump(doc, stream, ensure_ascii=True, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError as err:
            (log or (lambda r: sys.stderr.write(json.dumps(r) + "\n")))(
                {"warning": "temp file not removed", "path": tmp, "error": "%s: %s" % (type(err).__name__, err)})


class Core:
    """The state machine both servers share. `classify(endpoint, method, path, query)` returns
    ("forward", class) | ("canned", class, status, content_type, body) | ("refuse", reason).
    `upstreams` maps an endpoint (listener) name to a base URL or None."""

    def __init__(self, name, root, classes, classify, upstreams, initial=None, transform=None, slow_ms=10000,
                 log=None, pb3_loaded=False):
        self.name, self.root, self.classes = name, root, tuple(classes)
        self.classify, self.upstreams, self.transform = classify, dict(upstreams), transform
        self.pb3_loaded = bool(pb3_loaded)   # transform(method, path, raw, cfg) -> (bytes or None, record or None)
        self.slow_ms, self.margin_ms, self.drain_s = slow_ms, min(MARGIN_MS, slow_ms), DRAIN_S
        self.lock = threading.RLock()
        self.drained = threading.Condition(self.lock)
        self.drain_wait = self.drained.wait   # end(k)'s wait point (tests inject a hook that still calls it)
        self.gen = 0               # generation of the last window begun
        self.late = {}             # late_key(token) -> failures that arrived after that window froze
        self.config = validate_config(initial or {c: {"mode": "off"} for c in classes}, classes, self.pb3_loaded)
        for c in classes:
            self.config.setdefault(c, validate_config({c: {"mode": "off"}}, classes)[c])
        self.window = None
        self.counts = dict.fromkeys(COUNTERS, 0)
        self.seq = 0
        self.log = log or (lambda record: sys.stderr.write(json.dumps(record, sort_keys=True) + "\n"))

    # ------------------------------------------------------------------ control
    def control(self, method, path, body):
        with self.lock:
            try:
                if method == "GET" and path == "/_q1e/state":
                    return 200, self.state()
                if method == "GET" and path == "/_q1e/counts":
                    return 200, self.counter_snapshot()
                payload = json.loads(body.decode("utf-8")) if body else {}
                if method == "PUT" and path == "/_q1e/mode":
                    if self.window is not None:
                        raise ValueError("window %s is open" % self.window.case)
                    merged = dict(self.config)
                    merged.update(validate_config(payload, self.classes, self.pb3_loaded))
                    self.config = merged
                    return 200, self.state()
                if method == "POST" and path == "/_q1e/begin":
                    case = str(payload.get("case", ""))
                    if not CASE_ID.match(case):
                        raise ValueError("bad case id")
                    if self.window is not None:
                        raise ValueError("window %s is open or closing" % self.window.case)
                    self.window = Window(case, self.config, self.root, self.gen + 1)
                    self.gen += 1
                    return 200, {"ack": case, "config": self.config, "process": self.counter_snapshot()}
                if method == "POST" and path == "/_q1e/end":
                    case = str(payload.get("case", ""))
                    if self.window is None or self.window.case != case:
                        raise ValueError("no open window %s" % case)
                    token = self.window.token
                    summary = self.close_window()
                    return 200, {"summary": summary, "late_failures": list(self.late.get(late_key(token), [])),
                                 "process": self.counter_snapshot()}
                return 404, {"error": "unknown control route"}
            except Failure as failure:
                self.counts[failure.counter] += 1
                return failure.status, {"error": failure.message, "window": self.window.case if self.window else None}
            except ValueError as err:   # request validation only; any other error is a 500 control_error
                self.counts["control_refused"] += 1
                return 409, {"error": str(err)}
            except Exception as err:  # never a dropped control connection; the window stays open for a retry
                self.counts["control_error"] += 1
                self.log({"control_error": "%s: %s" % (type(err).__name__, err), "path": path,
                          "window": self.window.case if self.window else None})
                return 500, {"error": "%s: %s" % (type(err).__name__, err),
                             "window": self.window.case if self.window else None}

    def state(self):
        """A copy taken under the lock: the control handler serialises it after the lock is released."""
        return json.loads(json.dumps(
            {"name": self.name, "config": self.config, "counts": self.counts, "late": self.late,
             "window": self.window.case if self.window else None,
             "closing": bool(self.window and self.window.closing), "upstreams": self.upstreams}))

    def counter_snapshot(self):
        """Process counters and late failures, read under the lock (end(k), begin(k+1) and GET /_q1e/counts)."""
        return {"counts": dict(self.counts), "late": {key: len(items) for key, items in self.late.items()}}

    def close_window(self):
        """end(k), with one closing owner. The first call marks the window closing (requests refused) and owns the
        drain: it waits up to drain_s for case k's answers still being written (so a client_gone of k lands in k),
        then freezes one snapshot (entries per store, summary computed once). Another end(k) during that drain is
        refused 409. Every call then publishes the snapshot's stores not yet published and answers the same summary.
        A failed write raises; the window stays closing (requests refused, begin refused) and end(k) is retried.
        The lock is released only inside drain_wait, so after each wait the closer rechecks that it still holds this
        window, sets the snapshot only if none exists, and clears self.window only if it is still this window."""
        w = self.window
        if w.closer:
            raise Failure("end_busy", "end(%s) closing in progress" % w.case, status=409)
        if w.snapshot is None:
            w.closing = w.closer = True
            try:
                deadline = time.monotonic() + self.drain_s
                while w.inflight > 0 and time.monotonic() < deadline:
                    self.drain_wait(max(0.0, deadline - time.monotonic()))
                    if self.window is not w:
                        raise Failure("end_busy", "window %s was closed by another end" % w.case, status=409)
            finally:
                w.closer = False
            if w.snapshot is None:
                summary = {"case": w.case, "counts": dict(w.counts), "failures": list(w.failures),
                           "slow": list(w.slow), "timeout_candidates": list(w.timeout_candidates),
                           "occurrences": list(w.occurrences), "unconsumed": w.unconsumed(),
                           "entries": {s: len(e) for s, e in w.entries.items()}, "inflight_at_close": w.inflight,
                           "elapsed_s": round(time.time() - w.started, 3)}
                w.snapshot = {"summary": summary, "entries": {s: list(e) for s, e in w.entries.items()}}
        for store, entries in sorted(w.snapshot["entries"].items()):
            if store in w.published:
                continue
            write_json_exclusive(store_path(self.root, store, w.case),
                                 {"case": w.case, "store": store, "server": self.name, "entries": entries,
                                  "summary": w.snapshot["summary"]}, log=self.log)
            w.published.add(store)
        if self.window is w:
            self.window = None
        return w.snapshot["summary"]

    def _mine(self, token):
        """The open window if it is the one `token` was captured from, else None (the single matching site)."""
        w = self.window
        return w if w is not None and token is not None and w.token == token else None

    def _record(self, token, counter, record):
        """Count a failure and attribute it to its originating window (token): into that window while it has not
        frozen, else into that token's late list (never into another window or generation, even one with the same
        case id)."""
        w = self._mine(token)
        in_window = w is not None and w.snapshot is None and (not w.closing or counter == "client_gone")
        self.counts[counter] += 1
        if in_window:
            w.counts[counter] += 1
            w.failures.append(record)
        else:
            self.late.setdefault(late_key(token), []).append(record)
        self.log(record)

    def note_client_gone(self, token, method, path, err):
        """Best effort: the client closed the connection and a write of the answer failed. After a client-side
        timeout the first small write usually still succeeds into the kernel buffer, so most timeouts are not seen
        here; V3 also uses the timeout candidates and the driver's comparison of occurrence records."""
        with self.lock:
            self._record(token, "client_gone", {"failure": "client_gone", "method": method, "path": path,
                                                "message": "%s: %s" % (type(err).__name__, err),
                                                "case": token[1] if token else None})

    def request_done(self, token):
        """The answer of a request captured with `token` has been written (or failed); end(k) may be waiting."""
        with self.lock:
            w = self._mine(token)
            if w is not None and w.inflight > 0:
                w.inflight -= 1
                self.drained.notify_all()

    def refuse_unread(self, endpoint, method, path, message):
        """A request refused before its body was read (411 chunked, 413 too large), recorded like any refusal: in the
        open window, or in the late list while that window closes."""
        with self.lock:
            token = self.window.token if self.window is not None else None
            self._record(token, "refused", {"failure": "refused", "message": message, "method": method, "path": path,
                                            "endpoint": endpoint, "case": token[1] if token else None})

    # ------------------------------------------------------------------ data path
    def count(self, counter):
        self.counts[counter] += 1
        if self.window is not None and not self.window.closing:
            self.window.counts[counter] += 1

    def handle(self, endpoint, method, path, query, headers, raw):
        """Returns (status, content_type, body, failure_counter_or_None, token). `token` is the generation token of
        the window the request arrived in, captured under the lock; the caller writes the answer, then calls
        request_done(token). An exception escaping here releases the inflight slot itself (the caller never gets
        the token)."""
        with self.lock:
            w = self.window
            token = w.token if w is not None else None
            if w is not None:
                w.inflight += 1
            keyed = []             # _handle appends the request's entry once it is keyed
            try:
                try:
                    if w is not None and w.closing:
                        raise Failure("closing", "window %s is closing; no request is accepted" % w.case)
                    status, ctype, body = self._handle(endpoint, method, path, query, headers, raw, keyed)
                    self._occurred(w, keyed, status, None)
                    return status, ctype, body, None, token
                except Exception as err:  # never a dropped connection: any other error is a loud internal failure
                    failure = err if isinstance(err, Failure) else Failure("internal", "%s: %s" % (type(err).__name__,
                                                                                                  err))
                self._occurred(w, keyed, failure.status, failure.counter)
                self._record(token, failure.counter, {"failure": failure.counter, "message": failure.message,
                                                      "method": method, "path": path, "query": query,
                                                      "endpoint": endpoint, "case": token[1] if token else None})
                body = json.dumps({"status": {"error": "q1e %s: %s" % (failure.counter, failure.message)},
                                   "time": 0}).encode()
                return failure.status, "application/json", body, failure.counter, token
            except BaseException:
                self.request_done(token)
                raise

    def _occurred(self, w, keyed, status, failure):
        """One occurrence record per keyed answer in a window, whatever its source or outcome. The server judges
        no retry; the Q1-e2 driver compares these per key between phases (v2.2 V3)."""
        if w is None or not keyed:
            return
        entry = keyed[0]
        w.occurrences.append({"key": entry["key"], "occurrence": entry["occurrence"], "endpoint": entry["endpoint"],
                              "method": entry["method"], "path": entry["path"], "query": entry["query"],
                              "status": status, "latency_ms": entry.get("elapsed_ms", 0),
                              "source": entry.get("source"), "failure": failure})

    def _handle(self, endpoint, method, path, query, headers, raw, keyed):
        decision = self.classify(endpoint, method, path, query)
        if decision[0] == "refuse":
            raise Failure("refused", decision[1], status=403)
        klass = decision[1]
        cfg = self.config[klass]
        mode = cfg["mode"]
        if mode == "off":
            raise Failure("refused", "class %s is off" % klass, status=403)
        w = self.window
        if mode in WINDOWED and w is None:
            raise Failure("outside_window", "%s mode needs an open case window" % mode)
        canonical = canonical_body(raw)
        key = request_key(endpoint, method, path, query, canonical)
        fq19 = None
        if cfg.get("fq19") and mode == "replay":
            # F-Q-19: key on the transformed body (the lab never sends the refused images); the untouched body,
            # its key and the removed parts stay in the served log for audit.
            transformed, record = fq19_strip(raw)
            if record["removed"]:
                untouched_key = key
                canonical = canonical_body(transformed)
                key = request_key(endpoint, method, path, query, canonical)
                fq19 = dict(record, untouched_key=untouched_key, transformed_key=key, bound=FQ19_BOUND)
        entry = {"endpoint": endpoint, "class": klass, "method": method, "path": path, "query": query, "key": key,
                 "request": canonical}
        entry.update(_bytes_field("request_raw", raw))
        if fq19 is not None:
            entry["fq19"] = fq19
        if w is not None:
            w.occurrence[key] = w.occurrence.get(key, 0) + 1
            entry["occurrence"] = w.occurrence[key]
            keyed.append(entry)
        if decision[0] == "canned":
            _, _, status, ctype, body = decision
            self.count("canned")
            entry.update({"source": "canned", "status": status, "content_type": ctype, "elapsed_ms": 0})
            entry.update(_bytes_field("response", body))
            self._store(cfg, entry)
            return status, ctype, body
        if mode == "pass":
            status, ctype, body, elapsed = self._forward(endpoint, method, path, query, headers, raw, klass, cfg,
                                                         entry)
            return status, ctype, body
        if mode in ("replay", "record-on-miss"):
            fb = cfg["fallback"]
            if fb and "%s %s" % (method, path) in fb["routes"]:
                hit = w.fallbacks[(fb["store"], fb["case"])].get(key)
                if hit is None:
                    raise Failure("unknown", "no fallback answer in %s/%s for %s %s" % (fb["store"], fb["case"],
                                                                                         method, path))
                return self._replayed(cfg, entry, hit, "fallback:%s/%s" % (fb["store"], fb["case"]))
            hit, why = w.next_answer(cfg["read"], key)
            if hit is not None:
                return self._replayed(cfg, entry, hit, "replay:%s" % cfg["read"])
            if mode == "replay":
                raise Failure(why, "%s %s %s?%s not answerable from %s/%s" % (why, method, path, query,
                                                                               cfg["read"], w.case))
        # record, or a record-on-miss miss
        status, ctype, body, elapsed = self._forward(endpoint, method, path, query, headers, raw, klass, cfg, entry)
        entry.update({"status": status, "content_type": ctype})
        entry.update(_bytes_field("response", body))
        self._store(cfg, entry)
        return status, ctype, body

    def _replayed(self, cfg, entry, hit, source):
        self.count("replayed")
        body = _field_bytes(hit, "response")
        entry.update({"source": source, "status": hit["status"], "content_type": hit.get("content_type", ""),
                      "elapsed_ms": 0, "recorded_seq": hit.get("seq")})
        if cfg["write"]:
            entry.update(_bytes_field("response", body))
            self._store(cfg, entry)
        return hit["status"], hit.get("content_type", ""), body

    def _store(self, cfg, entry):
        w = self.window
        if w is None or not cfg["write"]:
            return
        entry["seq"] = len(w.entries[cfg["write"]])
        w.entries[cfg["write"]].append(entry)

    def _forward(self, endpoint, method, path, query, headers, raw, klass, cfg, entry=None):
        base = self.upstreams.get(endpoint)
        if not base:
            raise Failure("no_upstream", "endpoint %r has no upstream" % endpoint)
        send = raw
        if cfg["exact"] and self.transform is not None:
            transformed, pb3 = self.transform(method, path, raw, cfg)
            if transformed is not None:
                send = transformed
                if entry is not None:
                    entry["transformed"] = canonical_body(transformed)
                    if pb3 is not None:
                        entry["pb3_exclusion"] = pb3      # audit note only: R4 recomputes from the stored bytes
        attempt = entry.get("occurrence", 1) if entry is not None else 1
        started = time.monotonic()
        try:
            status, ctype, body = http_call(base, method, path, query, headers, send)
        except (OSError, http.client.HTTPException) as err:
            elapsed = int((time.monotonic() - started) * 1000)
            if entry is not None:
                entry.update({"source": "upstream", "elapsed_ms": elapsed})
            self._timed({"call": "%s %s" % (method, path), "endpoint": endpoint, "class": klass, "elapsed_ms": elapsed,
                         "attempt": attempt, "error": "%s: %s" % (type(err).__name__, err)})
            raise Failure("upstream_error", "upstream %s: %s" % (base, err), status=502)
        elapsed = int((time.monotonic() - started) * 1000)
        if entry is not None:
            entry.update({"source": "upstream", "elapsed_ms": elapsed})
        self.count("forwarded")
        self._timed({"call": "%s %s" % (method, path), "endpoint": endpoint, "class": klass, "status": status,
                     "elapsed_ms": elapsed, "attempt": attempt})
        return status, ctype, body, elapsed

    def _timed(self, record):
        """Log one upstream call (success or failure) with its case and attempt (the key's occurrence n); above
        slow_ms it is counted and listed. V3 timeout candidates are facts about this one call: elapsed >= margin_ms
        or an upstream exception. Retries are judged by the driver from the occurrence records, not here."""
        record["case"] = self.window.case if self.window else None
        if record["elapsed_ms"] > self.slow_ms:
            self.count("slow")
            record["slow"] = True
            if self.window is not None:
                self.window.slow.append(record)
        reasons = [r for r, hit in (("margin", record["elapsed_ms"] >= self.margin_ms), ("error", "error" in record))
                   if hit]
        if reasons:
            self.count("timeout_candidate")
            record["timeout_candidate"] = reasons
            if self.window is not None:
                self.window.timeout_candidates.append(record)
        self.log(record)


FORWARD_HEADERS = ("content-type", "api-key", "authorization")


def http_call(base, method, path, query, headers, body):
    """One upstream call; only Content-Type and the credential headers are forwarded, never compressed."""
    parts = urlsplit(base)
    conn_class = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    conn = conn_class(parts.hostname, parts.port, timeout=UPSTREAM_TIMEOUT)
    try:
        target = parts.path.rstrip("/") + path + ("?" + query if query else "")
        out = {"Accept-Encoding": "identity", "Content-Length": str(len(body))}
        for name, value in headers.items():
            if name.lower() in FORWARD_HEADERS:
                out[name] = value
        conn.request(method, target, body=body if body or method not in ("GET", "HEAD") else None, headers=out)
        response = conn.getresponse()
        data = response.read()
        return response.status, response.getheader("Content-Type", ""), data
    finally:
        conn.close()


def make_data_handler(core, endpoint):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _serve(self):
            if self.headers.get("Transfer-Encoding"):
                return self._refuse_unread(411, "Content-Length required")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._refuse_unread(413, "body too large")
            raw = self.rfile.read(length) if length else b""
            split = urlsplit(self.path)
            status, ctype, body, failure, token = core.handle(endpoint, self.command, split.path, split.query,
                                                              dict(self.headers.items()), raw)
            try:
                self._answer(status, ctype, body, failure)
            except (BrokenPipeError, ConnectionResetError) as err:
                self.close_connection = True
                core.note_client_gone(token, self.command, split.path, err)
            finally:
                core.request_done(token)

        def _refuse_unread(self, status, message):
            core.refuse_unread(endpoint, self.command, urlsplit(self.path).path, message)
            self.close_connection = True   # the body was never read
            self._answer(status, "application/json", json.dumps({"status": {"error": "q1e: " + message}}).encode(),
                         "refused")

        def _answer(self, status, ctype, body, failure):
            self.send_response(status)
            if ctype:
                self.send_header("Content-Type", ctype)
            if failure:
                self.send_header(FAILURE_HEADER, failure)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _serve

    return Handler


def make_control_handler(core):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _serve(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            status, doc = core.control(self.command, urlsplit(self.path).path, raw)
            body = json.dumps(doc, sort_keys=True).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_PUT = _serve

    return Handler


def serve(core, listeners, control_port, ready=None):
    """Start one data server per (endpoint, host, port) and the control server on 127.0.0.1; returns the servers."""
    servers = []
    for endpoint, host, port in listeners:
        servers.append(ThreadingHTTPServer((host, port), make_data_handler(core, endpoint)))
    servers.append(ThreadingHTTPServer(("127.0.0.1", control_port), make_control_handler(core)))
    for server in servers:
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return servers


def ctl(port, verb, arg=None):
    """Command-line control client: state | counts | mode '<json>' | begin <case> | end <case>."""
    routes = {"state": ("GET", "/_q1e/state", None), "counts": ("GET", "/_q1e/counts", None), "mode": ("PUT", "/_q1e/mode", arg),
              "begin": ("POST", "/_q1e/begin", json.dumps({"case": arg})),
              "end": ("POST", "/_q1e/end", json.dumps({"case": arg}))}
    if verb not in routes:
        raise SystemExit("ctl verbs: state | counts | mode '<json>' | begin <case> | end <case>")
    method, path, body = routes[verb]
    request = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), method=method,
                                     data=body.encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=CONTROL_TIMEOUT) as response:
            print(response.read().decode())
            return 0
    except urllib.error.HTTPError as err:
        print(err.read().decode())
        return 1
