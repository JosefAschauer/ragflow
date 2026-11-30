#!/usr/bin/env python3
"""RC-353 runtime probe, lab only (API 127.0.0.1:13000). Does the Ask final carry [ID:n] markers?

1. Retrieve on TCM with QUESTION; take the top chunk's first long sentence S.
2. Throwaway search app (kb_ids=[TCM], chat_id=stub). The chat stub (script mode) answers every model call with S
   (no markers), so a citation scorer would match S to its chunk.
3. Stream /searches/<id>/completions with QUESTION; record whether the final answer has [ID:n], and the reference.
Throwaways are deleted. Uses the tcm-copy API token (never printed). Usage: probe.py <out-dir>
"""
import json, re, subprocess, sys, uuid
import urllib.error, urllib.request
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
STUB_LLM = "lab-chat-stub@chat-stub@OpenAI-API-Compatible"
QUESTION = "Which herbs are described in this collection?"
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
tag = "rc353probe-" + uuid.uuid4().hex[:8]
log = []


def call(method, path, body=None, timeout=300):
    req = urllib.request.Request(API + path, data=None if body is None else json.dumps(body).encode(), method=method,
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text, status = r.read().decode("utf-8", "replace"), r.status
    except urllib.error.HTTPError as e:
        text, status = e.read().decode("utf-8", "replace"), e.code
    log.append(f"{method} {path} {json.dumps(body)[:300]} -> {status} {text[:2000]}")
    try:
        return status, json.loads(text), text
    except ValueError:
        return status, {}, text


def stub(*a):
    return subprocess.run(["timeout", "30", "docker", "exec", "ragflow-go-chat-stub-chat-stub-1", "/lab-python/bin/python",
                           "-B", "/stub/chat_stub.py", "ctl", *a], capture_output=True, text=True)


def say(line):
    print(line, flush=True); log.append(line)


_, res, _ = call("GET", "/datasets?name=TCM&page_size=10")
tcm = next(d["id"] for d in res["data"] if d["name"] == "TCM")
_, res, _ = call("POST", "/retrieval", {"question": QUESTION, "dataset_ids": [tcm]})
chunks = res["data"]["chunks"]
say(f"retrieval chunks {len(chunks)}; chunk keys {sorted(chunks[0].keys())}")
sentence = None
for ck in chunks:
    for s in re.split(r"(?<=[.!?。])\s+", ck.get("content") or ""):
        s = s.strip()
        if 60 <= len(s) <= 300 and "[" not in s:
            sentence = s; break
    if sentence:
        break
say(f"stub reply sentence {sentence!r}")

_, res, _ = call("POST", "/searches", {"name": tag, "description": "RC-353 probe throwaway"})
search = (res.get("data") or {}).get("search_id") or (res.get("data") or {}).get("id")
try:
    _, res, _ = call("PUT", f"/searches/{search}", {"name": tag, "search_config": {"kb_ids": [tcm], "chat_id": STUB_LLM}})
    say(f"search app configured code {res.get('code')}")
    run = tag + "-ask"
    r = stub("begin", run, json.dumps({"mode": "script", "default": sentence}))
    say(f"stub begin rc {r.returncode} {r.stderr.strip()[:200]}")
    try:
        status, _, text = call("POST", f"/searches/{search}/completions", {"question": QUESTION})
    finally:
        stub("end", run)
    frames = []
    for part in text.split("\n\n"):
        part = part.strip()
        if part.startswith("data:"):
            try: frames.append(json.loads(part[5:]))
            except ValueError: pass
    (out / "ask_frames.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1))
    finals = [f["data"] for f in frames if isinstance(f.get("data"), dict) and f["data"].get("final") is True]
    say(f"ask http {status} frames {len(frames)} finals {len(finals)}")
    if finals:
        ans = finals[-1].get("answer") or ""
        ref = finals[-1].get("reference") or {}
        say(f"final answer {ans!r}")
        has_marker = bool(re.search(r"\[ID:\d+\]", ans))
        say(f"final has [ID:n] {has_marker}")
        say(f"reference chunks {len(ref.get('chunks') or [])} doc_aggs {len(ref.get('doc_aggs') or [])}")
finally:
    _, res, _ = call("DELETE", f"/searches/{search}")
    say(f"throwaway search deleted code {res.get('code')}")
(out / "probe.log").write_text("\n".join(log) + "\n")
