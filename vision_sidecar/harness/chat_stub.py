"""Gate T local chat stub: an OpenAI-compatible /v1/chat/completions endpoint with scripted answers.

Harness code (docker/compose.chat-stub.yml, plan v3.3 acceptance 2/3, rebase prompt L28): the TOC step
runs the fork's own chat client, and the cloud chat model is never called to build a TOC. The stub is the
chat model of the lab tenant and of the oracle tenant, so both sides send the same request bodies.

Serving (strict mode, the default)
  Every request body is canonicalised and hashed (REQUEST_HASH below); the hash selects a fixture entry
  {kind, first_chunk, answer}. A request without a fixture entry is a MISS: it is recorded, answered with
  HTTP 500 and fails the run (zero misses are required). A request outside a run is a miss as well.
  Failure rules of the run (begin) turn a fixture hit into an HTTP 500 or an `**ERROR**` text answer:
    {"kind": "batch", "first_chunk": 3, "action": "http500"}   one named batch (its first chunk index)
    {"kind": "batch", "action": "http500"}                      every batch
    {"kind": "levels", "action": "error_text"}                  the levels call answers `**ERROR**...`
    {"kind": "levels", "action": "http500"}
  A request that matches a rule is a hit (the fixture identified it).

Recording (record mode, for harvesting only, never for an acceptance run)
  The answer is computed from the request by `answer_for` (the same function the fixture renderer uses) and
  stored with the full body in <transcripts>/<run>.harvest.json.

Transcripts
  <transcripts>/<run>.jsonl holds one line per request (seq, time, hash, hit, kind, first_chunk, action,
  status, model, bytes). `end` writes <run>.summary.json (counts and a digest of the sorted hash multiset).

Control (same port, no published port; reachable from the networks the stub joins)
  PUT /_run/<run>   body {"mode": "strict"|"record", "fail": [rules], "fixtures": [names]}  -> begins a run
  DELETE /_run/<run>                                                                         -> ends it, summary
  GET /_run                                                                                  -> state
Command line: `chat_stub.py serve` runs the server; `chat_stub.py ctl <begin|end|state> ...` talks to it.
"""
import ast
import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LISTEN = ("0.0.0.0", int(os.environ.get("CHAT_STUB_PORT", "18090")))
FIXTURES = Path(os.environ.get("CHAT_STUB_FIXTURES", "/fixtures"))
TRANSCRIPTS = Path(os.environ.get("CHAT_STUB_TRANSCRIPTS", "/transcripts"))
ERROR_TEXT = "**ERROR**: chat stub injected failure"
MAX_BODY = 64 * 1024 * 1024


def canonical_body(body):
    """The canonical form of a request body: parsed JSON, sorted keys, no whitespace, UTF-8 characters kept."""
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def request_hash(body):
    """sha256 over the canonical body (finding 25): model, messages and every sampling field are in it."""
    return hashlib.sha256(canonical_body(body).encode("utf-8", "surrogatepass")).hexdigest()


def kind_of(body):
    """"levels" for the fork's assign_toc_levels prompt, else "batch" (the TOC-from-text prompt)."""
    system = next((m.get("content", "") for m in body.get("messages", []) if m.get("role") == "system"), "")
    return "levels" if system.startswith("You are given a JSON array of TOC") else "batch"


def batch_chunks(body):
    """{chunk index: text} of a batch request, parsed from the prompt's INPUT lines."""
    user = next((m.get("content", "") for m in reversed(body.get("messages", [])) if m.get("role") == "user"), "")
    found = {}
    for line in user.split("INPUT\n", 1)[-1].splitlines():
        line = line.strip()
        if line.startswith("{"):
            found.update({int(key): value for key, value in json.loads(line).items()})
    return found


def levels_titles(body):
    user = next((m.get("content", "") for m in reversed(body.get("messages", [])) if m.get("role") == "user"), "")
    return ast.literal_eval(user)


def squash(text):
    return re.sub(r"\s+", " ", text).strip()


class Shape:
    """Titles and levels shaped like a production TOC: [{"level", "title"}] read from the production
    document's TOC chunk (read-only). A chunk "has" a title when the whitespace-squashed title occurs in it."""

    def __init__(self, entries):
        self.entries = [(str(e["level"]), squash(e["title"])) for e in entries if squash(e.get("title", "")) and len(squash(e["title"])) >= 4]
        self.levels = {}
        for level, title in self.entries:
            self.levels.setdefault(title, level)

    def titles_in(self, text):
        text = squash(text)
        hits = []
        for title in self.levels:
            at = text.find(title)
            if at >= 0:
                hits.append((at, title))
        return [title for _, title in sorted(hits)]

    def level(self, title):
        return self.levels.get(squash(title), "2")


def answer_for(body, shape):
    """The scripted answer to a request body: headings of a batch (chunks that contain a production title),
    or the levels of a title list."""
    if kind_of(body) == "levels":
        return json.dumps([{"level": shape.level(t), "title": t} for t in levels_titles(body)], ensure_ascii=False)
    out = []
    for index, text in sorted(batch_chunks(body).items()):
        titles = shape.titles_in(text)
        if not titles:
            out.append({"title": "-1", "chunk_id": str(index)})
        for title in titles:
            out.append({"title": title, "chunk_id": str(index)})
    return json.dumps(out, ensure_ascii=False)


def load_fixtures(names=None):
    """{hash: entry} from every <fixtures>/*.fixtures.json (or the named ones). Equal hashes must agree."""
    merged = {}
    for path in sorted(FIXTURES.glob("*.fixtures.json")):
        if names and path.name[: -len(".fixtures.json")] not in names:
            continue
        for key, entry in json.loads(path.read_text(encoding="utf-8")).get("entries", {}).items():
            if key in merged and merged[key] != entry:
                raise SystemExit("fixture hash %s differs between files" % key)
            merged[key] = entry
    return merged


def load_shape():
    return Shape(json.loads((FIXTURES / "toc_prod_o1_shape.json").read_text(encoding="utf-8"))["entries"])


class Run:
    def __init__(self, label, mode, fail, names):
        self.label, self.mode, self.fail, self.names = label, mode, fail, names
        self.fixtures = load_fixtures(names) if mode == "strict" else {}
        self.seq = 0
        self.records = []
        self.harvest = {}
        self.started = time.time()
        TRANSCRIPTS.mkdir(parents=True, exist_ok=True)
        self.log = open(TRANSCRIPTS / (label + ".jsonl"), "w", encoding="utf-8")

    def action_for(self, kind, first_chunk):
        for rule in self.fail:
            if rule.get("kind") == kind and rule.get("first_chunk") in (None, first_chunk):
                return rule["action"]
        return None

    def decide(self, body, shape):
        """(record, status, text): the stub's reaction to one request."""
        key = request_hash(body)
        with LOCK:
            self.seq += 1
            seq = self.seq
        if self.mode == "record":
            kind = kind_of(body)
            first = min(batch_chunks(body)) if kind == "batch" else None
            text = answer_for(body, shape)
            with LOCK:
                self.harvest[key] = {"kind": kind, "first_chunk": first, "answer": text, "body": body}
            entry, hit = {"kind": kind, "first_chunk": first, "answer": text}, True
        else:
            entry = self.fixtures.get(key)
            hit = entry is not None
        record = {"seq": seq, "t": round(time.time() - self.started, 3), "hash": key, "hit": hit, "model": body.get("model"),
                  "kind": entry["kind"] if hit else kind_of(body), "first_chunk": entry.get("first_chunk") if hit else None, "action": None}
        if not hit:
            record["status"] = 500
            return record, 500, None
        action = self.action_for(record["kind"], record["first_chunk"])
        record["action"] = action
        if action == "http500":
            record["status"] = 500
            return record, 500, None
        record["status"] = 200
        return record, 200, ERROR_TEXT if action == "error_text" else entry["answer"]

    def write(self, record):
        with LOCK:
            self.records.append(record)
            self.log.write(json.dumps(record, sort_keys=True) + "\n")
            self.log.flush()

    def summary(self):
        hashes = sorted(r["hash"] for r in self.records)
        counts = {}
        for r in self.records:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        return {"run": self.label, "mode": self.mode, "fail": self.fail, "fixtures": self.names, "requests": len(self.records),
                "hits": sum(1 for r in self.records if r["hit"]), "misses": sum(1 for r in self.records if not r["hit"]),
                "statuses": {str(k): v for k, v in sorted(counts.items())},
                "kinds": {k: sum(1 for r in self.records if r["kind"] == k) for k in sorted({r["kind"] for r in self.records})},
                "distinct_hashes": len(set(hashes)), "multiset_sha256": hashlib.sha256("\n".join(hashes).encode()).hexdigest(),
                "seconds": round(time.time() - self.started, 1)}


LOCK = threading.Lock()
STATE = {"run": None, "shape": None, "unscoped": 0}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, payload, content_type="application/json"):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_BODY:
            return None
        return self.rfile.read(length)

    def do_POST(self):
        raw = self.read_body()
        if self.path != "/v1/chat/completions" or raw is None:
            self.reply(404, {"error": "not found"})
            return
        try:
            body = json.loads(raw.decode("utf-8"))
        except ValueError:
            self.reply(400, {"error": "not json"})
            return
        run = STATE["run"]
        if run is None:
            with LOCK:
                STATE["unscoped"] += 1
            TRANSCRIPTS.mkdir(parents=True, exist_ok=True)
            with (TRANSCRIPTS / "_unscoped.jsonl").open("a") as unscoped:
                unscoped.write(json.dumps({"t": time.time(), "hash": request_hash(body)}) + "\n")
            self.reply(500, {"error": "no active run: request refused"})
            return
        record, status, text = run.decide(body, STATE["shape"])
        record["bytes"] = len(raw)
        run.write(record)
        if status != 200:
            self.reply(status, {"error": {"message": "chat stub: " + ("fixture miss" if not record["hit"] else "injected failure"), "type": "stub"}})
            return
        self.reply(200, {"id": "stub-" + record["hash"][:12], "object": "chat.completion", "created": 0, "model": body.get("model", ""),
                         "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
                         "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})

    def do_PUT(self):
        label = self.path[len("/_run/"):] if self.path.startswith("/_run/") else None
        if not label or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", label):
            self.reply(404, {"error": "not found"})
            return
        spec = json.loads((self.read_body() or b"{}").decode("utf-8") or "{}")
        if STATE["run"] is not None:
            self.reply(409, {"error": "run %s is active" % STATE["run"].label})
            return
        mode = spec.get("mode", "strict")
        if mode not in ("strict", "record"):
            self.reply(400, {"error": "mode"})
            return
        STATE["run"] = Run(label, mode, spec.get("fail", []), spec.get("fixtures") or None)
        self.reply(200, {"run": label, "mode": mode, "fixtures": len(STATE["run"].fixtures)})

    def do_DELETE(self):
        run = STATE["run"]
        if run is None or self.path != "/_run/" + run.label:
            self.reply(404, {"error": "no such active run"})
            return
        STATE["run"] = None
        run.log.close()
        summary = run.summary()
        (TRANSCRIPTS / (run.label + ".summary.json")).write_text(json.dumps(summary, indent=1, sort_keys=True))
        if run.harvest:
            (TRANSCRIPTS / (run.label + ".harvest.json")).write_text(json.dumps(run.harvest, sort_keys=True, ensure_ascii=False))
        self.reply(200, summary)

    def do_GET(self):
        if self.path == "/_run":
            run = STATE["run"]
            self.reply(200, {"active": run.label if run else None, "unscoped": STATE["unscoped"],
                             "requests": len(run.records) if run else 0})
        elif self.path == "/healthz":
            self.reply(200, {"ok": True})
        else:
            self.reply(404, {"error": "not found"})


def serve():
    STATE["shape"] = load_shape()
    TRANSCRIPTS.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(LISTEN, Handler)
    server.daemon_threads = True
    print("chat stub on %s:%d; %d fixture entries" % (LISTEN[0], LISTEN[1], len(load_fixtures())), flush=True)
    server.serve_forever()


def ctl(args):
    base = "http://127.0.0.1:%d" % LISTEN[1]
    verb = args[0]
    if verb == "begin":
        label = args[1]
        spec = json.loads(args[2]) if len(args) > 2 else {}
        request = urllib.request.Request(base + "/_run/" + label, data=json.dumps(spec).encode(), method="PUT")
    elif verb == "end":
        request = urllib.request.Request(base + "/_run/" + args[1], method="DELETE")
    elif verb == "state":
        request = urllib.request.Request(base + "/_run")
    else:
        raise SystemExit("ctl begin <run> [spec json] | end <run> | state")
    try:
        print(urllib.request.urlopen(request, timeout=30).read().decode())
    except urllib.error.HTTPError as error:
        print(error.read().decode())
        raise SystemExit(1)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "serve":
        serve()
    elif len(sys.argv) >= 3 and sys.argv[1] == "ctl":
        ctl(sys.argv[2:])
    else:
        raise SystemExit(__doc__)
