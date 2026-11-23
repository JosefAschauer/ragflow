"""RC-250 lab smoke through the Go API (127.0.0.1:13000), every model call answered by the chat stub (nothing paid).

Usage: python3 -I e2e_rc250.py <outdir>
Chat 966f337e (TCM, llm and vision grounding = lab-chat-stub). One stream and one non-stream turn. Each exercises
Go's GetDialogWithColumnTexts on MySQL, the answer frame's `dialog_columns`, and the sidecar's overlay on both
entries (async_chat, rag_agent). A turn passes when it answers http 200 with the stub's text and the stub received
model requests for the run. Writes <case>.txt and summary.json.
"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
CHAT = "966f337eca2d4e2f89ae273e8808daea"
QUESTION = "What does the spleen govern?"
PLAIN = "The spleen governs transformation and transportation."
TRANSCRIPTS = Path("/home/jo/rf/ragflow_go/.runtime/chat-stub/transcripts")
CASES = [("stream", True), ("non_stream", False)]


def call(body, timeout=900):
    req = urllib.request.Request(API + "/chat/completions", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", "replace")


def stub(*args):
    out = subprocess.run(["timeout", "30", "docker", "exec", "ragflow-go-chat-stub-chat-stub-1", "/lab-python/bin/python",
                          "-B", "/stub/chat_stub.py", "ctl", *args], capture_output=True, text=True)
    return out.stdout.strip() + out.stderr.strip()


def stub_requests(label):
    path = TRANSCRIPTS / (label + ".bodies.jsonl")
    return len(path.read_text().splitlines()) if path.exists() else 0


def main():
    outdir = Path(sys.argv[1])
    outdir.mkdir(parents=True, exist_ok=True)
    summary = {"chat": CHAT, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cases": {}}
    for name, stream in CASES:
        label = "rc250-%s-%d" % (name.replace("_", ""), int(time.time()))
        begin = stub("begin", label, json.dumps({"mode": "script", "default": PLAIN}))
        t0 = time.time()
        status, raw = call({"chat_id": CHAT, "question": QUESTION, "stream": stream})
        elapsed = round(time.time() - t0, 1)
        end = stub("end", label)
        (outdir / (name + ".txt")).write_text(raw)
        requests = stub_requests(label)
        ok = status == 200 and "transformation and transportation" in raw and '"code": 500' not in raw \
            and requests > 0 and "lab_error" not in raw
        summary["cases"][name] = {"label": label, "status": status, "seconds": elapsed, "stub_requests": requests,
                                  "pass": ok, "stub_begin": begin[:200], "stub_end": end[:400]}
        print(name, status, elapsed, "stub_requests=%d" % requests, "PASS" if ok else "FAIL", flush=True)
    summary["ended"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (outdir / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
