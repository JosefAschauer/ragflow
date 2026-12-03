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

Adjudication (the fork's residual-VLM lane, artifact_enrichment.py _adjudicate_candidate)
  Such a request carries its member crops as data URIs, so it is not served by hash: its user message's text
  is the locator JSON {"member_ids", "reason"}, and the run's `adjudications` answer it by member ids
  (before any fixture lookup, in both modes), with the body the fork parses:
    {"member_ids": ["c1", "c2"], "decision": "merge"}   answers {"decision": "merge", "member_ids": ["c1", "c2"]}
    {"decision": "split"}                                 every adjudication request no keyed answer names
  A keyed answer wins over an unkeyed one. An adjudication request without an answer is a miss. Failure rules
  name the candidate by its member ids:
    {"kind": "adjudication", "member_ids": ["c1", "c2"], "action": "error_text"}
    {"kind": "adjudication", "action": "http500"}         every adjudication request
  The transcript line of an adjudication request carries its member_ids.

Recording (record mode, for harvesting only, never for an acceptance run)
  The answer is computed from the request by `answer_for` (the same function the fixture renderer uses) and
  stored with the full body in <transcripts>/<run>.harvest.json.

Scripted replies (script mode)
  The first reply whose `contains` occurs in the request's message text (every message's string content and the
  text parts of list contents, joined with newlines, in message order) answers it; `contains` may also be a list of
  texts, all of which must occur (P-PARSERS T2 U6: one extra's template phrase and one chunk's sentence); otherwise
  `default`; with
  neither, the request is a miss. Adjudication requests are still answered by `adjudications` first. A script
  request's kind is `kind_of(body)` (so "batch" for every non-levels request); a failure rule may name the reply
  that answered it: {"kind": "batch", "reply": 1, "action": "http500"} ({"reply": "default"} for the default).

Streaming (every mode)
  A 200 reply to a request with `"stream": true` is an event stream: a role chunk, the text in about 8 pieces cut at
  whitespace, a `finish_reason: "stop"` chunk, a usage chunk when `stream_options.include_usage` is true, then
  `data: [DONE]`; a blank line ends every event. Errors (500) stay JSON.

Reasoning channel (run option `"reasoning_channel": true`, default off)
  A reply text of the form `<think>R</think>A` goes out as a reasoning model's: R as `delta.reasoning_content`
  pieces before the A pieces in `delta.content` (stream), or `message.reasoning_content` = R and `content` = A
  (JSON). Any other text, and every reply without the option, keeps the inline form above.

Transcripts
  <transcripts>/<run>.jsonl holds one line per request (seq, time, hash, hit, kind, first_chunk, action,
  status, model, bytes, stream; reply in script mode). <run>.bodies.jsonl holds each request's parsed body
  {"seq", "body"}. `end` writes <run>.summary.json (counts and a digest of the sorted hash multiset).

Control (same port, no published port; reachable from the networks the stub joins)
  PUT /_run/<run>   body {"mode": "strict"|"record"|"script", "fail": [rules], "fixtures": [names],
                          "adjudications": [answers], "replies": [{"contains" (a text or a list), "text"}],
                          "default": text|null, "reasoning_channel": bool}                  -> begins a run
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
ADJUDICATION_DECISIONS = ("merge", "split", "abstain")
MAX_BODY = 64 * 1024 * 1024
STREAM_PIECES = 8
# Go reads a stream with bufio.Scanner capped at 1 MiB per line (ParseSSEStream, base_model.go): a longer
# `data:` line fails the stream. A quarter of the cap for the escaped content leaves room for the envelope.
STREAM_PIECE_BYTES = 256 * 1024


def canonical_body(body):
    """The canonical form of a request body: parsed JSON, sorted keys, no whitespace, UTF-8 characters kept."""
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def request_hash(body):
    """sha256 over the canonical body (finding 25): model, messages and every sampling field are in it."""
    return canonical_hash(canonical_body(body))


def canonical_hash(canonical):
    return hashlib.sha256(canonical.encode("utf-8", "surrogatepass")).hexdigest()


def user_text(body):
    """The text of the last user message: the string, or the text parts of a multimodal content list."""
    return content_text(next((m.get("content") for m in reversed(messages_of(body)) if m.get("role") == "user"), ""))


def messages_of(body):
    """The request's message objects; a non-dict entry is skipped."""
    messages = body.get("messages")
    return [m for m in messages if isinstance(m, dict)] if isinstance(messages, list) else []


def content_text(content):
    """A message content's text: the string, or the text parts of a multimodal content list joined with newlines."""
    if isinstance(content, list):
        return "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict) and part.get("type") == "text")
    return content if isinstance(content, str) else ""


def message_text(body):
    """Every message's string content and the text parts of list contents, joined with newlines, in message order."""
    texts = []
    for message in messages_of(body):
        content = message.get("content")
        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            texts.extend(part["text"] for part in content
                         if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str))
    return "\n".join(texts)


def valid_contains(contains):
    """A reply's `contains`: a non-empty text, or a non-empty list of non-empty texts (all must occur)."""
    if isinstance(contains, str):
        return bool(contains)
    return isinstance(contains, list) and bool(contains) and all(isinstance(c, str) and c for c in contains)


def matches(contains, text):
    """Whether a reply's `contains` occurs in the message text: the text, or every text of the list."""
    return contains in text if isinstance(contains, str) else all(c in text for c in contains)


def valid_replies(replies, default):
    """The run spec's scripted replies: a list of {"contains": a non-empty text or a non-empty list of them, "text":
    text}; default text or null."""
    return isinstance(replies, list) and all(
        isinstance(r, dict) and valid_contains(r.get("contains")) and isinstance(r.get("text"), str)
        for r in replies) and (default is None or isinstance(default, str))


def escaped_size(char):
    """An upper bound of the bytes json.dumps (ensure_ascii) spends on one character."""
    if " " <= char <= "~":
        return 2 if char in '"\\' else 1
    return 12 if ord(char) > 0xFFFF else 6


def cut_by_size(piece):
    """The piece cut so that no part's escaped content exceeds STREAM_PIECE_BYTES; the parts concatenate to it."""
    if len(piece) * 12 <= STREAM_PIECE_BYTES:
        return [piece]
    parts, start, size = [], 0, 0
    for at, char in enumerate(piece):
        cost = escaped_size(char)
        if size + cost > STREAM_PIECE_BYTES:
            parts.append(piece[start:at])
            start, size = at, 0
        size += cost
    return parts + [piece[start:]]


def stream_pieces(text):
    """The text in about STREAM_PIECES pieces cut at whitespace boundaries, and further by escaped size; the
    pieces concatenate to the text."""
    tokens = re.findall(r"\s+|\S+", text)
    size = -(-len(tokens) // STREAM_PIECES)
    return [part for at in range(0, len(tokens), size) for part in cut_by_size("".join(tokens[at:at + size]))] if tokens else []


def split_reasoning(text):
    """(R, A) of a reply `<think>R</think>A`; (None, text) for any other text."""
    if text.startswith("<think>") and "</think>" in text:
        reasoning, _, answer = text[len("<think>"):].partition("</think>")
        return reasoning, answer
    return None, text


# Raw characters a body line may carry inside JSON strings that are not valid UTF-8 (lone surrogates) or that
# str.splitlines() breaks on (U+0085, U+2028, U+2029); json.dumps always escapes the other line breaks.
LINE_UNSAFE = re.compile("[\ud800-\udfff\x85\u2028\u2029]")


def line_safe(canonical):
    """The canonical body with LINE_UNSAFE characters as \\uXXXX escapes: the same JSON value, one UTF-8 line."""
    return LINE_UNSAFE.sub(lambda m: "\\u%04x" % ord(m.group()), canonical)


def valid_fail(rules):
    """The run spec's failure rules: a list of objects whose `reply`, if any, is null, a non-bool int or "default"."""
    return isinstance(rules, list) and all(
        isinstance(r, dict) and (r.get("reply") is None or r["reply"] == "default" or type(r["reply"]) is int) for r in rules)


def adjudication_members(body):
    """The member ids of an adjudication request (its user text is exactly the locator JSON {"member_ids",
    "reason"}, artifact_enrichment.py _adjudicate_candidate), else None."""
    try:
        locator = json.loads(user_text(body))
    except ValueError:
        return None
    if not isinstance(locator, dict) or set(locator) != {"member_ids", "reason"} or not isinstance(locator["member_ids"], list):
        return None
    return [str(member) for member in locator["member_ids"]]


def valid_adjudications(answers):
    """The run spec's adjudication answers: a list of {"decision"[, "member_ids"]} with a known decision."""
    return isinstance(answers, list) and all(
        isinstance(a, dict) and set(a) <= {"decision", "member_ids"} and a.get("decision") in ADJUDICATION_DECISIONS
        and (a.get("member_ids") is None or (isinstance(a["member_ids"], list) and all(isinstance(m, str) for m in a["member_ids"])))
        for a in answers)


def kind_of(body):
    """"adjudication" for the residual-VLM lane's request, "levels" for the fork's assign_toc_levels prompt, else
    "batch" (the TOC-from-text prompt)."""
    if adjudication_members(body) is not None:
        return "adjudication"
    system = content_text(next((m.get("content") for m in messages_of(body) if m.get("role") == "system"), ""))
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
    def __init__(self, label, mode, fail, names, adjudications=(), replies=(), default=None, reasoning_channel=False):
        self.label, self.mode, self.fail, self.names = label, mode, fail, names
        self.reasoning_channel = reasoning_channel
        self.adjudications = list(adjudications)
        self.replies, self.default = list(replies), default
        self.fixtures = load_fixtures(names) if mode == "strict" else {}
        self.seq = 0
        self.records = []
        self.harvest = {}
        self.started = time.time()
        TRANSCRIPTS.mkdir(parents=True, exist_ok=True)
        self.log = open(TRANSCRIPTS / (label + ".jsonl"), "w", encoding="utf-8")
        self.bodies_name = label + ".bodies.jsonl"
        self.bodies = open(TRANSCRIPTS / self.bodies_name, "w", encoding="utf-8")

    def action_for(self, kind, first_chunk, members=None, reply=None):
        for rule in self.fail:
            if (rule.get("kind") == kind and rule.get("first_chunk") in (None, first_chunk) and rule.get("member_ids") in (None, members)
                    and (rule.get("reply") is None or (type(rule["reply"]) is type(reply) and rule["reply"] == reply))):
                return rule["action"]
        return None

    def script_entry(self, body):
        """(reply, entry) of a script request: the first reply whose `contains` occurs in the message text (its index),
        else the default ("default"), else (None, None) (a miss)."""
        text = message_text(body)
        index = next((i for i, r in enumerate(self.replies) if matches(r["contains"], text)), None)
        if index is not None:
            answer, reply = self.replies[index]["text"], index
        elif self.default is not None:
            answer, reply = self.default, "default"
        else:
            return None, None
        return reply, {"kind": kind_of(body), "first_chunk": None, "answer": answer}

    def adjudication_entry(self, members):
        """The fixture-shaped entry answering an adjudication request: the answer naming these member ids, else
        the first unkeyed answer, else None (a miss)."""
        keyed = [a for a in self.adjudications if a.get("member_ids") == members]
        unkeyed = [a for a in self.adjudications if a.get("member_ids") is None]
        answer = (keyed or unkeyed or [None])[0]
        if answer is None:
            return None
        return {"kind": "adjudication", "first_chunk": None,
                "answer": json.dumps({"decision": answer["decision"], "member_ids": members})}

    def decide(self, body, shape):
        """(record, status, text, canonical body): the stub's reaction to one request."""
        canonical = canonical_body(body)
        key = canonical_hash(canonical)
        with LOCK:
            self.seq += 1
            seq = self.seq
        members = adjudication_members(body)
        reply = None
        if members is not None:
            # Matched before the hash lookup: the body carries the crops, the locator names the candidate.
            entry = self.adjudication_entry(members)
            hit = entry is not None
        elif self.mode == "record":
            kind = kind_of(body)
            first = min(batch_chunks(body)) if kind == "batch" else None
            text = answer_for(body, shape)
            with LOCK:
                self.harvest[key] = {"kind": kind, "first_chunk": first, "answer": text, "body": body}
            entry, hit = {"kind": kind, "first_chunk": first, "answer": text}, True
        elif self.mode == "script":
            reply, entry = self.script_entry(body)
            hit = entry is not None
        else:
            entry = self.fixtures.get(key)
            hit = entry is not None
        record = {"seq": seq, "t": round(time.time() - self.started, 3), "hash": key, "hit": hit, "model": body.get("model"),
                  "kind": entry["kind"] if hit else kind_of(body), "first_chunk": entry.get("first_chunk") if hit else None, "action": None}
        if members is not None:
            record["member_ids"] = members
        if self.mode == "script":
            record["reply"] = reply
        if not hit:
            record["status"] = 500
            return record, 500, None, canonical
        action = self.action_for(record["kind"], record["first_chunk"], members, reply)
        record["action"] = action
        if action == "http500":
            record["status"] = 500
            return record, 500, None, canonical
        record["status"] = 200
        return record, 200, ERROR_TEXT if action == "error_text" else entry["answer"], canonical

    def write(self, record, canonical):
        """The transcript line and the body line, built around the canonical body string (no second serialisation)."""
        with LOCK:
            self.records.append(record)
            self.log.write(json.dumps(record, sort_keys=True) + "\n")
            self.log.flush()
            self.bodies.write('{"seq": %d, "body": %s}\n' % (record["seq"], line_safe(canonical)))
            self.bodies.flush()

    def summary(self):
        hashes = sorted(r["hash"] for r in self.records)
        counts = {}
        for r in self.records:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        return {"run": self.label, "mode": self.mode, "fail": self.fail, "fixtures": self.names, "bodies": self.bodies_name, "requests": len(self.records),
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

    def stream(self, record, body, text, reasoning=None):
        """The 200 reply as an event stream: role, reasoning pieces if any, content pieces, finish_reason, usage if
        asked, [DONE]."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        envelope = {"id": "stub-" + record["hash"][:12], "object": "chat.completion.chunk", "created": 0, "model": body.get("model", "")}
        thought = [({"reasoning_content": piece}, None) for piece in stream_pieces(reasoning)] if reasoning else []
        deltas = [({"role": "assistant"}, None)] + thought + [({"content": piece}, None) for piece in stream_pieces(text)] + [({}, "stop")]
        chunks: list[dict] = [dict(envelope, choices=[{"index": 0, "delta": delta, "finish_reason": finish}]) for delta, finish in deltas]
        options = body.get("stream_options")
        if isinstance(options, dict) and options.get("include_usage") is True:
            chunks.append(dict(envelope, choices=[], usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}))
        for chunk in chunks:
            self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")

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
        record, status, text, canonical = run.decide(body, STATE["shape"])
        record["bytes"] = len(raw)
        record["stream"] = status == 200 and body.get("stream") is True
        run.write(record, canonical)
        if status != 200:
            self.reply(status, {"error": {"message": "chat stub: " + ("fixture miss" if not record["hit"] else "injected failure"), "type": "stub"}})
            return
        reasoning = None
        if run.reasoning_channel:
            reasoning, text = split_reasoning(text)
        if record["stream"]:
            self.stream(record, body, text, reasoning)
            return
        message = {"role": "assistant", "content": text}
        if reasoning is not None:
            message["reasoning_content"] = reasoning
        self.reply(200, {"id": "stub-" + record["hash"][:12], "object": "chat.completion", "created": 0, "model": body.get("model", ""),
                         "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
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
        if mode not in ("strict", "record", "script"):
            self.reply(400, {"error": "mode"})
            return
        adjudications = spec.get("adjudications", [])
        if not valid_adjudications(adjudications):
            self.reply(400, {"error": "adjudications"})
            return
        replies, default = spec.get("replies", []), spec.get("default")
        if not valid_replies(replies, default):
            self.reply(400, {"error": "replies"})
            return
        if not valid_fail(spec.get("fail", [])):
            self.reply(400, {"error": "fail"})
            return
        reasoning_channel = spec.get("reasoning_channel", False)
        if not isinstance(reasoning_channel, bool):
            self.reply(400, {"error": "reasoning_channel"})
            return
        STATE["run"] = Run(label, mode, spec.get("fail", []), spec.get("fixtures") or None, adjudications, replies, default,
                           reasoning_channel)
        self.reply(200, {"run": label, "mode": mode, "fixtures": len(STATE["run"].fixtures)})

    def do_DELETE(self):
        run = STATE["run"]
        if run is None or self.path != "/_run/" + run.label:
            self.reply(404, {"error": "no such active run"})
            return
        STATE["run"] = None
        run.log.close()
        run.bodies.close()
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
