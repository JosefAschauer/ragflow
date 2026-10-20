"""W2a step-0 answer stub: an OpenAI-compatible /v1/chat/completions for the fork's chat-turn calls.

Design: docs/develop/audits/vision_critical_path_20261018/w2a_design.md, "Step 0 harness" items 1 and 7; call-site
table: w2a/chat_calls.md (rows P1-P3, S1, G1/G2, A1, A2, F1, F2, C1, and the X1 describe call). Each request is
classified by its system message (the user message for S1's template and X1) and answered in the format that
call's parser expects, derived from the request itself. A request matching no row is a recorded MISS answered with
a fixed `**ERROR**` text, so the fork's own error handling runs. Stream and non-stream. Standard library only; it
listens on loopback inside the step-0 container. Never `{{CLAIM:cN}}` anchors (structured attribution would run).

  python3 -B answer_stub.py --port 18091
Control: POST /control/case {"case_id", "question", "answer_shape", "planner_mode"}; GET /records; GET /health.
"""
import argparse
import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MISS_REPLY = "**ERROR**: w2a step-0 stub has no reply for this request"
# (row, where the key is matched, the text the message starts with). Order matters only for A2, which is matched
# last by containment: its system message is the dialog's own prompt with citation_prompt.md appended.
SYSTEM_KEYS = (
    ("P1", "## Role\nA structured planner for multi-turn retrieval-augmented chat."),
    ("P2", "## Role\nA retrieval query rewriting assistant."),
    ("P3", "## Role\nA conversation-turn intent classifier for retrieval-augmented chat."),
    ("G", "You are grounding a user request against retrieved document images."),
    ("A1", "You are answering a user question from visual evidence that was already extracted from"),
    ("F1", "You are a strict faithfulness checker."),
    ("F2", "You revise an answer using a faithfulness verdict."),
    ("C1", "You verify whether answer claims are supported by candidate evidence blocks."),
)
S1_SYSTEM = "You classify requests. Output JSON only."
S1_USER = "## Role\nYou decide the answer shape of a user's request to a document assistant."
X1_USER = "Read this page/image and transcribe every passage that relates to the user question."
A2_TAIL = "Based on the provided document or chat history, add citations to the input text using the format specified later."
MAX_CITES = 4

REGION_RE = re.compile(r"\[Region (\d+)(?:\]| \| text-only\])")
EVIDENCE_RE = re.compile(r"\[Evidence (\d+)[,\]]")
KNOWLEDGE_ID_RE = re.compile(r"(?m)^ID: (\d+)\s*$")
MODE_RE = re.compile(r"Task mode:\n(\w+)")


def text_of(content):
    """A message's text and its image count (content parts or a plain string)."""
    if isinstance(content, str):
        return content, 0
    texts, images = [], 0
    for part in content or []:
        if isinstance(part, dict):
            if part.get("type") == "text":
                texts.append(str(part.get("text", "")))
            elif part.get("type") in ("image_url", "image"):
                images += 1
    return "\n".join(texts), images


def split_messages(body):
    """(system text, last user text, image count) of a chat-completions body."""
    system, user, images = "", "", 0
    for message in body.get("messages") or []:
        if not isinstance(message, dict):
            continue
        text, count = text_of(message.get("content"))
        images += count
        if message.get("role") == "system" and not system:
            system = text
        elif message.get("role") == "user":
            user = text
    return system, user, images


def classify(body):
    """The chat_calls.md row of a request, or "MISS"."""
    system, user, _ = split_messages(body)
    if system.startswith(S1_SYSTEM) and user.startswith(S1_USER):
        return "S1"
    for row, head in SYSTEM_KEYS:
        if system.startswith(head):
            return row
    if not system and user.startswith(X1_USER):
        return "X1"
    if system and A2_TAIL in system:
        return "A2"
    return "MISS"


def section(text, start, end):
    """The text between the first `start` and the following `end` (to the end when `end` is absent)."""
    begin = text.find(start)
    if begin < 0:
        return ""
    begin += len(start)
    stop = text.find(end, begin)
    return text[begin:] if stop < 0 else text[begin:stop]


def _cites(ids):
    unique = list(dict.fromkeys(ids))[:MAX_CITES]
    return " ".join("[ID:%s]" % i for i in unique)


def reply_for(row, body, case):
    """The reply text for a classified request, in its parser's format (w2a_design.md item 7)."""
    system, user, _ = split_messages(body)
    question = case.get("question") or ""
    if row == "P1":
        # FOLLOW_UP_PLAN_SCHEMA (generator.py:1043): mode + rewrite_query required. The driver passes production's
        # stored plan fields for the case when it has them (turn_state), else the logged mode and the question.
        plan = dict(case.get("planner") or {})
        plan.setdefault("mode", case.get("planner_mode") or "fresh")
        plan.setdefault("rewrite_query", question)
        return json.dumps(plan)
    if row == "P2":
        return question
    if row == "P3":
        return "continuation"
    if row == "S1":
        return json.dumps({"shape": case.get("answer_shape") or "focused"})
    if row == "G":
        mode = MODE_RE.search(system)
        if mode and mode.group(1) == "extraction":
            return "Transcribed passage for the request (w2a step-0 stub)."
        # The rendered evidence order and locator text (vision_multimodal_grounding.md), before the rules.
        listed = section(system, "Evidence order:\n", "\nRules:\n")
        regions = list(dict.fromkeys(int(n) for n in REGION_RE.findall(listed)))
        # One block per region the prompt lists, no Page field (the parser fills it in, vision_pipeline.py:4799).
        return "\n".join("[Region %d | Identifier: NOT_APPLICABLE] Visible evidence of region %d for the request." % (n, n)
                         for n in regions)
    if row == "A1":
        ids = EVIDENCE_RE.findall(section(system, "Evidence:\n", "\nAnswer contract:\n"))
        return ("The answer is drawn from the grounded evidence for this request and summarised here. %s"
                % _cites(ids)).strip()
    if row == "A2":
        # The knowledge blocks (generator.py:714) come before the appended citation prompt, whose examples have ids too.
        ids = KNOWLEDGE_ID_RE.findall(system[:system.find(A2_TAIL)])
        return ("The answer is drawn from the retrieved knowledge for this request and summarised here. %s"
                % _cites(ids)).strip()
    if row == "F1":
        return "OK"
    if row == "F2":
        return "The answer is drawn from the evidence for this request (revised by the w2a step-0 stub)."
    if row == "C1":
        return json.dumps({"claims": []})
    if row == "X1":
        return "Transcribed visual passage for the question (w2a step-0 stub)."
    return MISS_REPLY


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.case: dict = {}
        self.records: list[dict] = []
        self.sequence = 0

    def record(self, entry):
        with self.lock:
            self.sequence += 1
            entry["seq"] = self.sequence
            self.records.append(entry)
            return self.sequence


STATE = State()


def completion(reply, model, response_id, stream):
    created = int(time.time())
    if not stream:
        return json.dumps({"id": response_id, "object": "chat.completion", "created": created, "model": model,
                           "choices": [{"index": 0, "finish_reason": "stop",
                                        "message": {"role": "assistant", "content": reply}}],
                           "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}).encode()
    chunks = []
    for index, piece in enumerate((reply[:len(reply) // 2], reply[len(reply) // 2:])):
        delta = {"content": piece} if index else {"role": "assistant", "content": piece}
        chunks.append({"id": response_id, "object": "chat.completion.chunk", "created": created, "model": model,
                       "choices": [{"index": 0, "delta": delta, "finish_reason": None}]})
    chunks.append({"id": response_id, "object": "chat.completion.chunk", "created": created, "model": model,
                   "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})
    return b"".join(b"data: " + json.dumps(c).encode() + b"\n\n" for c in chunks) + b"data: [DONE]\n\n"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send(self, status, payload, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/health":
            return self.send(200, b'{"ok": true}')
        if self.path == "/records":
            with STATE.lock:
                return self.send(200, json.dumps(STATE.records).encode())
        return self.send(404, b'{"error": "not found"}')

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        if self.path == "/control/case":
            case = json.loads(raw)
            with STATE.lock:
                STATE.case = dict(case)
            return self.send(200, b'{"ok": true}')
        if self.path.rstrip("/") not in ("/v1/chat/completions", "/chat/completions"):
            return self.send(404, b'{"error": "not found"}')
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        row = classify(body) if isinstance(body, dict) else "MISS"
        with STATE.lock:
            case = dict(STATE.case)
        reply = reply_for(row, body, case)
        stream = bool(isinstance(body, dict) and body.get("stream"))
        _, _, images = split_messages(body) if isinstance(body, dict) else ("", "", 0)
        seq = STATE.record({"case_id": case.get("case_id"), "row": row, "stream": stream, "images": images,
                            "body_sha256": hashlib.sha256(raw).hexdigest(), "body_bytes": len(raw),
                            "reply_chars": len(reply), "at": time.time()})
        response_id = "w2a-step0-%d" % seq
        model = body.get("model", "stub") if isinstance(body, dict) else "stub"
        payload = completion(reply, model, response_id, stream)
        return self.send(200, payload, "text/event-stream" if stream else "application/json")


def serve(port, host="127.0.0.1"):
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    server = serve(args.port)
    print("answer-stub: listening on 127.0.0.1:%d" % server.server_address[1], flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
