#!/usr/bin/env python3
"""Post-deploy acceptance for RC-352 (lab only, API 127.0.0.1:13000). Derived from rc350_deploy_20261130/smoke.py.

The chat stub (script mode) answers every model call with REPLY = "<think>T</think>" + BODY, in two modes:
inline (the tags in delta.content, as the RC-350 run) and channel (run option reasoning_channel: T as
delta.reasoning_content, BODY as content). FORK = "<think>T</think>\\n\\n" + BODY. Per mode:

R.  One retrieval per test dataset (inline mode only).
N.  Native stream (solo path): final answer == FORK; no non-final frame's answer carries a think tag; the
    non-final answers join to T + BODY; exactly one start_to_think and one end_to_think frame, in that order.
L.  Legacy stream: closing frame final:true, answer == FORK.
O1. OpenAI stream: no content delta carries "<think>"/"</think>" or T; reasoning_content deltas join to T; content
    deltas join to BODY; last chunk final_content contains "</think>\\n\\n".
O2. OpenAI non-stream: content == BODY.
A.  Ask (throwaway search app over TCM): one final, starts <think>, contains "</think>\\n\\n|".
Throwaways are deleted. Uses the tcm-copy API token (never printed). Usage: smoke_rc352.py <out-dir>
"""
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
STUB_LLM = "lab-chat-stub@chat-stub@OpenAI-API-Compatible"
THOUGHT = "Stub reasoning line."
BODY = "| a | b |\n|---|---|\n| 1 | 2 |"
REPLY = f"<think>{THOUGHT}</think>{BODY}"
FORK = f"<think>{THOUGHT}</think>\n\n{BODY}"
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
log, fails = [], [0]
tag = "rc352smoke-" + uuid.uuid4().hex[:8]


def check(name, ok, detail=""):
    fails[0] += 0 if ok else 1
    line = f"{'PASS' if ok else 'FAIL'} {name} {detail}"
    print(line, flush=True)
    log.append(line)


def note(name, detail):
    line = f"NOTE {name} {detail}"
    print(line, flush=True)
    log.append(line)


def call(method, path, body=None, raw=None, ctype="application/json", timeout=300):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text, status = resp.read().decode("utf-8", "replace"), resp.status
    except urllib.error.HTTPError as err:
        text, status = err.read().decode("utf-8", "replace"), err.code
    log.append(f"{method} {path} {'<file>' if raw is not None else json.dumps(body)[:400]} -> {status} {text[:3000]}")
    try:
        return status, json.loads(text), text
    except ValueError:
        return status, {"raw": text[:400]}, text


def sse_frames(text):
    frames = []
    for part in text.split("\n\n"):
        part = part.strip()
        if part.startswith("data:"):
            try:
                frames.append(json.loads(part[5:]))
            except ValueError:
                pass
    return frames


def dataset_id(name):
    _, res, _ = call("GET", f"/datasets?name={name}&page_size=10")
    for d in res.get("data") or []:
        if d.get("name") == name:
            return d["id"]
    return None


def stub(*args):
    return subprocess.run(["timeout", "30", "docker", "exec", "ragflow-go-chat-stub-chat-stub-1", "/lab-python/bin/python",
                           "-B", "/stub/chat_stub.py", "ctl", *args], capture_output=True, text=True)


MODE = ["inline"]


def stub_run(suffix, fn):
    """Runs fn() inside one chat-stub script run whose default reply is REPLY, in the current MODE."""
    run = f"{tag}-{MODE[0]}-{suffix}"
    spec = {"mode": "script", "default": REPLY, "reasoning_channel": MODE[0] == "channel"}
    r = stub("begin", run, json.dumps(spec))
    check(f"stub run {suffix} begun", r.returncode == 0, r.stderr.strip()[:200])
    try:
        return fn()
    finally:
        stub("end", run)


def fork_form(name, answer):
    check(f"{name} starts <think>", answer.startswith("<think>"), repr(answer[:60]))
    check(f"{name} has </think>\\n\\n|", "</think>\n\n|" in answer, repr(answer[:120]))


# R. retrieval
tcm = None
for name in ("Psychology", "music", "TCM"):
    ds = dataset_id(name)
    if name == "TCM":
        tcm = ds
    t0 = time.time()
    status, res, _ = call("POST", "/retrieval", {"question": "What does this collection cover?", "dataset_ids": [ds]})
    chunks = len((res.get("data") or {}).get("chunks") or [])
    check(f"retrieval {name}", status == 200 and res.get("code") == 0 and chunks > 0,
          f"http {status} code {res.get('code')} chunks {chunks} {time.time() - t0:.1f}s")

status, res, _ = call("POST", "/chats", {"name": tag, "llm_id": STUB_LLM, "dataset_ids": [],
                                          "prompt_config": {"system": "You are a test assistant.", "parameters": []}})
chat = (res.get("data") or {}).get("id")
check("stub chat created", res.get("code") == 0 and chat, f"code {res.get('code')} {res.get('message', '')}")
status, res, _ = call("POST", "/searches", {"name": tag, "description": "RC-352 smoke throwaway"})
search = (res.get("data") or {}).get("search_id") or (res.get("data") or {}).get("id")
check("search app created", res.get("code") == 0 and search, f"code {res.get('code')} {res.get('message', '')}")
if search:
    status, res, _ = call("PUT", f"/searches/{search}",
                          {"name": tag, "search_config": {"kb_ids": [tcm], "chat_id": STUB_LLM}})
    check("search app configured", res.get("code") == 0, f"code {res.get('code')} {res.get('message', '')}")

for mode in ("inline", "channel"):
    MODE[0] = mode
    if not chat:
        break
    # N. native stream turn
    status, _, text = stub_run("native", lambda: call("POST", "/chat/completions",
                                                      {"chat_id": chat, "question": "Show the table.", "stream": True}))
    frames = sse_frames(text)
    (out / f"{mode}_native_frames.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1))
    datas = [f["data"] if isinstance(f.get("data"), dict) else f for f in frames]
    finals = [d for d in datas if d.get("final") is True]
    check(f"{mode} native stream answered", status == 200 and len(finals) == 1, f"http {status} frames {len(frames)} finals {len(finals)}")
    if finals:
        answer = finals[-1].get("answer") or ""
        check(f"{mode} native final == FORK", answer == FORK, repr(answer[:120]))
    deltas = [d for d in datas if d.get("final") is not True and "answer" in d]
    tagged = [d.get("answer") for d in deltas if "think>" in (d.get("answer") or "")]
    check(f"{mode} native deltas carry no tag text", not tagged, repr(tagged[:3]))
    joined = "".join(d.get("answer") or "" for d in deltas)
    check(f"{mode} native deltas join to T + BODY", joined == THOUGHT + BODY, repr(joined[:160]))
    order = [("S" if d.get("start_to_think") is True else "E") for d in deltas
             if d.get("start_to_think") is True or d.get("end_to_think") is True]
    check(f"{mode} native markers S then E once", order == ["S", "E"], repr(order))

    # L. legacy stream turn
    status, _, text = stub_run("legacy", lambda: call("POST", "/chat/completions",
                                                      {"chat_id": chat, "question": "Show the table.", "stream": True,
                                                       "legacy": True}))
    frames = sse_frames(text)
    (out / f"{mode}_legacy_frames.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1))
    answers = [f["data"] for f in frames if isinstance(f.get("data"), dict)]
    check(f"{mode} legacy stream answered", status == 200 and len(answers) >= 2, f"http {status} answer frames {len(answers)}")
    if answers:
        last = answers[-1]
        check(f"{mode} legacy closing frame final:true", last.get("final") is True, f"final {last.get('final')!r}")
        check(f"{mode} legacy closing == FORK", (last.get("answer") or "") == FORK, repr((last.get("answer") or "")[:120]))

    # O1. OpenAI-compatible stream with reference
    oa = {"model": "model", "messages": [{"role": "user", "content": "Show the table."}]}
    status, _, text = stub_run("openai-stream", lambda: call("POST", f"/openai/{chat}/chat/completions",
                                                             dict(oa, stream=True, extra_body={"reference": True})))
    frames = sse_frames(text)
    (out / f"{mode}_openai_stream_frames.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1))
    odeltas = [((f.get("choices") or [{}])[0].get("delta") or {}) for f in frames]
    check(f"{mode} openai stream answered", status == 200 and len(odeltas) >= 2, f"http {status} chunks {len(odeltas)}")
    if odeltas:
        body = odeltas[:-1]
        bad = [d.get("content") for d in body if d.get("content") and ("think>" in d["content"] or THOUGHT in d["content"])]
        check(f"{mode} openai content deltas carry no reasoning", not bad, repr(bad[:3]))
        reasoning = "".join(d.get("reasoning_content") or "" for d in body)
        content = "".join(d.get("content") or "" for d in body)
        check(f"{mode} openai reasoning_content joins to T", reasoning == THOUGHT, repr(reasoning))
        check(f"{mode} openai content joins to BODY", content == BODY, repr(content))
        final_content = odeltas[-1].get("final_content")
        check(f"{mode} openai final_content has </think>\\n\\n", isinstance(final_content, str) and "</think>\n\n" in final_content,
              repr((final_content or "")[:120]))

    # O2. OpenAI non-stream
    status, res, _ = stub_run("openai-nonstream", lambda: call("POST", f"/openai/{chat}/chat/completions",
                                                               dict(oa, stream=False)))
    (out / f"{mode}_openai_nonstream.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    msg = ((res.get("choices") or [{}])[0].get("message") or {}).get("content")
    check(f"{mode} openai non-stream content == BODY", status == 200 and msg == BODY, f"http {status} {msg!r:.120}")

    # A. Ask
    if search:
        status, _, text = stub_run("ask", lambda: call("POST", f"/searches/{search}/completions",
                                                       {"question": "Which herbs are described in this collection?"}))
        frames = sse_frames(text)
        (out / f"{mode}_ask_frames.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1))
        datas = [f.get("data") for f in frames if isinstance(f.get("data"), dict)]
        errors = [f for f in frames if f.get("code") not in (0, None)]
        finals = [d for d in datas if d.get("final") is True]
        check(f"{mode} ask answered", status == 200 and not errors and len(finals) == 1,
              f"http {status} frames {len(frames)} finals {len(finals)} errors {json.dumps(errors)[:300]}")
        if finals:
            fork_form(f"{mode} ask final", finals[-1].get("answer") or "")

if search:
    status, res, _ = call("DELETE", f"/searches/{search}")
    check("throwaway search app deleted", res.get("code") == 0, f"code {res.get('code')} {res.get('message', '')}")
if chat:
    status, res, _ = call("DELETE", "/chats", {"ids": [chat]})
    check("throwaway chat deleted", res.get("code") == 0, f"code {res.get('code')} {res.get('message', '')}")

log.append(f"FAILS {fails[0]}")
(out / "smoke.log").write_text("\n".join(log) + "\n")
(out / "result.txt").write_text("\n".join(x for x in log if x.startswith(("PASS", "FAIL", "NOTE"))) + f"\nFAILS {fails[0]}\n")
print("FAILS", fails[0])
sys.exit(1 if fails[0] else 0)
