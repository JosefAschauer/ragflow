#!/usr/bin/env python3
"""RC-350 residual runtime check (M6b agentic final, M8f authoritative OpenAI stream final), lab only.

One upstream-kind throwaway dataset (one small txt, real parse + encode), one throwaway chat on the chat stub pinned to
the agentic route by prompt_config.reasoning = 5 (reasoningLevelAgentic). Four turns per run, each wrapped in its own
stub run: native stream, native non-stream, OpenAI stream (extra_body.reference true), OpenAI non-stream. Every turn
must be proven agentic by a new api log line "agentic turn done"; without it the turn is INVALID (counted as a FAIL).
Throwaways are deleted. Uses the tcm-copy API token (never printed).

Usage: probe.py <out-dir> {channel|think}
  channel  stub reply = SENTENCE, reasoning PADDED_T sent as reasoning_content (reasoning_channel)
  think    stub reply = <think>PADDED_T</think> + SENTENCE (inline tags)

Expected (design r3 U6, U8; fork _extract_visible_answer):
  native stream final, OpenAI stream final_content: "<think>" + trimmed thought + "</think>\\n\\n" + body
  native non-stream answer, OpenAI non-stream content: body only, no <think>
The mutant definitions of M6b / M8f were not recorded; these assertions are the ones a mutant dropping
ForkVisibleAnswer at the agentic call site (M6b) or the authoritative final_content case (M8f) would fail.
"""
import json, re, subprocess, sys, time, uuid
import urllib.error, urllib.request
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
STUB_LLM = "lab-chat-stub@chat-stub@OpenAI-API-Compatible"
EMBED = "jinaai/jina-embeddings-v4@default@HuggingFace"
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
MODE = sys.argv[2] if len(sys.argv) > 2 else "channel"
tag = "rc350ag-" + uuid.uuid4().hex[:8]
log, fails = [], [0]
SENTENCE = "Lantern tortoises migrate across the Velmora salt flats every autumn in long single-file columns."
DOC = SENTENCE + """
The copper bell of the Ostrava observatory was recast in 1872 after a lightning strike split its rim.
Glassblowers in the river town of Kesh cool their finished bowls slowly in banks of warm volcanic sand.
"""
QUESTION = "Where do lantern tortoises migrate every autumn?"
PADDED_T = "  \nRecall the migration notes.\n  "
FORM = re.compile(r"\A<think>(.*)</think>\n\n(.*)\Z", re.S)


def call(method, path, body=None, raw=None, ctype="application/json", timeout=900):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text, status = r.read().decode("utf-8", "replace"), r.status
    except urllib.error.HTTPError as e:
        text, status = e.read().decode("utf-8", "replace"), e.code
    log.append(f"{method} {path} {'<file>' if raw is not None else json.dumps(body)[:300]} -> {status} {text[:3000]}")
    try:
        return status, json.loads(text), text
    except ValueError:
        return status, {}, text


def say(line):
    print(line, flush=True); log.append(line)


def check(name, ok, detail=""):
    fails[0] += 0 if ok else 1
    say(f"{'PASS' if ok else 'FAIL'} {name} {detail}")


def stub(*a):
    return subprocess.run(["timeout", "30", "docker", "exec", "ragflow-go-chat-stub-chat-stub-1", "/lab-python/bin/python",
                           "-B", "/stub/chat_stub.py", "ctl", *a], capture_output=True, text=True)


def agentic_lines(since):
    r = subprocess.run(["timeout", "30", "docker", "logs", "--since", since, "ragflow-go-app-api-1"],
                       capture_output=True, text=True)
    return [l for l in (r.stdout + r.stderr).splitlines() if "agentic turn done" in l]


def sse(text):
    frames = []
    for part in text.split("\n\n"):
        part = part.strip()
        if part.startswith("data:"):
            body = part[5:].strip()
            if body == "[DONE]":
                continue
            try: frames.append(json.loads(body))
            except ValueError: pass
    return frames


def form_check(name, s):
    m = FORM.match(s or "")
    check(f"{name}: fork form <think>T</think>\\n\\nA", bool(m), repr((s or "")[:200]))
    if m:
        thought, body = m.group(1), m.group(2)
        check(f"{name}: thought trimmed", thought == thought.strip() and thought != "", repr(thought))
        check(f"{name}: body has no leading space, no think tag", body == body.lstrip() and "<think>" not in body
              and "</think>" not in body, repr(body[:120]))
        check(f"{name}: body carries the sentence", SENTENCE[:40] in body)


def turn(name, fn):
    spec = {"mode": "script", "default": SENTENCE if MODE == "channel" else "<think>" + PADDED_T + "</think>" + SENTENCE}
    if MODE == "channel":
        spec = {"mode": "script", "default": "<think>" + PADDED_T + "</think>" + SENTENCE, "reasoning_channel": True}
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1))
    r = stub("begin", f"{tag}-{name}", json.dumps(spec))
    check(f"{name}: stub begun", r.returncode == 0, r.stderr.strip()[:200])
    try:
        res = fn()
    finally:
        stub("end", f"{tag}-{name}")
    time.sleep(2)
    lines = agentic_lines(since)
    (out / f"{name}_agentic_log.txt").write_text("\n".join(lines) + "\n")
    check(f"{name}: route proof (agentic turn done logged)", len(lines) >= 1, f"{len(lines)} line(s)")
    return res


_, res, _ = call("POST", "/datasets?dataset_kind=upstream", {"name": tag, "embedding_model": EMBED,
                                                             "parse_type": 1, "parser_id": "naive",
                                                             "parser_config": {"chunk_token_size": 24}})
ds = (res.get("data") or {}).get("id")
check("dataset created", bool(ds), str(res.get("code")))
chat = None
try:
    if ds:
        boundary = uuid.uuid4().hex
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{tag}.txt\"\r\n"
                f"Content-Type: text/plain\r\n\r\n{DOC}\r\n--{boundary}--\r\n").encode()
        _, res, _ = call("POST", f"/datasets/{ds}/documents", raw=body, ctype=f"multipart/form-data; boundary={boundary}")
        docs = res.get("data") or []
        doc = docs[0]["id"] if docs else None
        check("doc uploaded", bool(doc), str(res.get("code")))
        _, res, _ = call("POST", f"/datasets/{ds}/chunks", {"document_ids": [doc]})
        check("parse started", res.get("code") == 0, str(res.get("code")))
        run, d = None, {}
        for _ in range(60):
            time.sleep(5)
            _, res, _ = call("GET", f"/datasets/{ds}/documents?id={doc}")
            d = ((res.get("data") or {}).get("docs") or [{}])[0]
            run = d.get("ingestion_status") or d.get("run")
            if run in ("COMPLETED", "DONE", "FAILED", "FAIL", "CANCEL", "CANCELED"):
                break
        check("parse done", run in ("COMPLETED", "DONE"), f"run {run} chunks {d.get('chunk_count')}")
        if run in ("COMPLETED", "DONE"):
            _, res, _ = call("POST", "/chats", {"name": tag, "llm_id": STUB_LLM, "dataset_ids": [ds],
                                                 "prompt_config": {"system": "You are a test assistant. {knowledge}",
                                                                   "parameters": [{"key": "knowledge", "optional": False}],
                                                                   "reasoning": 5}})
            chat = (res.get("data") or {}).get("id")
            check("chat created", bool(chat), f"{res.get('code')} {res.get('message', '')}")
            if chat:
                _, res, _ = call("GET", f"/chats?id={chat}")
                rows = (res.get("data") or {}).get("chats") or []
                pc = (rows[0] if rows else {}).get("prompt_config") or {}
                check("chat keeps prompt_config.reasoning 5", pc.get("reasoning") == 5, repr(pc.get("reasoning")))
    if chat:
        say(f"mode {MODE}")
        # native stream
        _, _, text = turn("native-stream", lambda: call("POST", "/chat/completions",
                                                         {"chat_id": chat, "question": QUESTION, "stream": True}))
        frames = sse(text)
        (out / "native_stream_frames.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1))
        datas = [f["data"] for f in frames if isinstance(f.get("data"), dict)]
        finals = [x for x in datas if x.get("final") is True]
        final = finals[-1] if finals else {}
        final_answer = final.get("answer") or ""
        say(f"native stream final {final_answer!r}")
        form_check("native stream final", final_answer)
        session = final.get("session_id") or next((x.get("session_id") for x in datas if x.get("session_id")), None)
        if session:
            _, res, _ = call("GET", f"/chats/{chat}/sessions/{session}")
            (out / "native_stream_session.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
            msgs = (res.get("data") or {}).get("messages") or []
            assistant = [m for m in msgs if m.get("role") == "assistant"]
            stored = (assistant[-1].get("content") if assistant else "") or ""
            say(f"native stream stored {stored!r}")
            check("native stream stored equals final", stored == final_answer)
        # native non-stream
        _, res, _ = turn("native-nonstream", lambda: call("POST", "/chat/completions",
                                                          {"chat_id": chat, "question": QUESTION, "stream": False}))
        (out / "native_nonstream.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
        ans = ((res.get("data") or {}).get("answer")) or ""
        say(f"native non-stream answer {ans!r}")
        check("native non-stream: no <think>", "<think>" not in ans and "</think>" not in ans and SENTENCE[:40] in ans,
              repr(ans[:160]))
        # OpenAI stream
        oa = {"model": "model", "messages": [{"role": "user", "content": QUESTION}]}
        _, _, text = turn("openai-stream", lambda: call("POST", f"/openai/{chat}/chat/completions",
                                                        dict(oa, stream=True, extra_body={"reference": True})))
        frames = sse(text)
        (out / "openai_stream_frames.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1))
        deltas = [((f.get("choices") or [{}])[0].get("delta") or {}) for f in frames if f.get("choices")]
        fcs = [d.get("final_content") for d in deltas if d.get("final_content") is not None]
        fc = fcs[-1] if fcs else None
        say(f"openai stream final_content {fc!r}")
        check("openai stream: final_content present", isinstance(fc, str), f"{len(deltas)} chunks")
        form_check("openai stream final_content", fc or "")
        # OpenAI non-stream
        _, res, _ = turn("openai-nonstream", lambda: call("POST", f"/openai/{chat}/chat/completions",
                                                          dict(oa, stream=False, extra_body={"reference": True})))
        (out / "openai_nonstream.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
        msg = (((res.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
        say(f"openai non-stream content {msg!r}")
        check("openai non-stream: no <think>", "<think>" not in msg and "</think>" not in msg and SENTENCE[:40] in msg,
              repr(msg[:160]))
finally:
    if chat:
        _, res, _ = call("DELETE", "/chats", {"ids": [chat]})
        check("throwaway chat deleted", res.get("code") == 0, str(res.get("code")))
    if ds:
        _, res, _ = call("DELETE", "/datasets", {"ids": [ds]})
        check("throwaway dataset deleted", res.get("code") == 0, str(res.get("code")))

log.append(f"FAILS {fails[0]}")
(out / "probe_log.txt").write_text("\n".join(log) + "\n")
(out / "result.txt").write_text("\n".join(x for x in log if x.startswith(("PASS", "FAIL"))) + f"\nFAILS {fails[0]}\n")
print("FAILS", fails[0])
sys.exit(1 if fails[0] else 0)
