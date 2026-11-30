#!/usr/bin/env python3
"""RC-356 runtime check, lab only (API 127.0.0.1:13000).

One upstream-kind throwaway dataset (one small txt, real parse + encode), one throwaway chat on the chat stub, one
streamed turn whose stub reply quotes a sentence of the only chunk (so the final carries an inserted [ID:n] marker the
stream text lacks). Then the session is reloaded and the stored assistant content is compared with the final answer.
Throwaways (chat, dataset) are deleted. Uses the tcm-copy API token (never printed).
Usage: probe.py <out-dir> [plain|think|channel]
  plain   stub reply = the sentence
  think   stub reply = <think>T</think> + sentence (inline tags)
  channel the same reply with reasoning_channel (T sent as reasoning_content)
"""
import json, re, subprocess, sys, time, uuid
import urllib.error, urllib.request
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
STUB_LLM = "lab-chat-stub@chat-stub@OpenAI-API-Compatible"
EMBED = "jinaai/jina-embeddings-v4@default@HuggingFace"
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
MODE = sys.argv[2] if len(sys.argv) > 2 else "plain"
tag = "rc356-" + uuid.uuid4().hex[:8]
log, fails = [], [0]
SENTENCE = "Lantern tortoises migrate across the Velmora salt flats every autumn in long single-file columns."
DOC = SENTENCE + """
The copper bell of the Ostrava observatory was recast in 1872 after a lightning strike split its rim.
Glassblowers in the river town of Kesh cool their finished bowls slowly in banks of warm volcanic sand.
"""
QUESTION = "Where do lantern tortoises migrate every autumn?"


def call(method, path, body=None, raw=None, ctype="application/json", timeout=300):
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


def sse(text):
    frames = []
    for part in text.split("\n\n"):
        part = part.strip()
        if part.startswith("data:"):
            try: frames.append(json.loads(part[5:]))
            except ValueError: pass
    return frames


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
                                                                   "parameters": [{"key": "knowledge", "optional": False}]}})
            chat = (res.get("data") or {}).get("id")
            check("chat created", bool(chat), f"{res.get('code')} {res.get('message', '')}")
    if chat:
        spec = {"mode": "script", "default": SENTENCE if MODE == "plain" else "<think>Recall the migration notes.</think>" + SENTENCE}
        if MODE == "channel":
            spec["reasoning_channel"] = True
        say(f"mode {MODE} stub {json.dumps(spec)}")
        r = stub("begin", f"{tag}-chat", json.dumps(spec))
        check("stub begun", r.returncode == 0, r.stderr.strip()[:200])
        try:
            _, _, text = call("POST", "/chat/completions", {"chat_id": chat, "question": QUESTION, "stream": True})
        finally:
            stub("end", f"{tag}-chat")
        frames = sse(text)
        (out / "chat_frames.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1))
        datas = [f["data"] for f in frames if isinstance(f.get("data"), dict)]
        finals = [x for x in datas if x.get("final") is True]
        final = finals[-1] if finals else {}
        streamed = "".join(x.get("answer") or "" for x in datas if x.get("final") is not True)
        final_answer = final.get("answer") or ""
        session = final.get("session_id") or next((x.get("session_id") for x in datas if x.get("session_id")), None)
        say(f"streamed {streamed!r}")
        say(f"final    {final_answer!r}")
        check("final carries [ID:n]", bool(re.search(r"\[ID:\d+\]", final_answer)))
        check("stream text lacks [ID:n] (precondition)", not re.search(r"\[ID:\d+\]", streamed))
        check("session id seen", bool(session), str(session))
        if session:
            _, res, _ = call("GET", f"/chats/{chat}/sessions/{session}")
            (out / "session.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
            msgs = (res.get("data") or {}).get("messages") or []
            assistant = [m for m in msgs if m.get("role") == "assistant"]
            stored = (assistant[-1].get("content") if assistant else "") or ""
            say(f"stored   {stored!r}")
            check("stored content carries [ID:n]", bool(re.search(r"\[ID:\d+\]", stored)))
            check("stored content equals the final answer", stored == final_answer)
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
