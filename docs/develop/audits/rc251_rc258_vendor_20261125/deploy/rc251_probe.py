"""RC-251 live probe through the Go API (127.0.0.1:13000), every model call answered by the chat stub (nothing paid).

Usage: python3 -I rc251_probe.py <phase> <out.json>
  phase `off`: chat 966f337e with prompt_config.reasoning false; one plain stream turn (the request-count baseline).
  phase `on`:  the same chat with prompt_config.reasoning true (set by the operator of the probe, restored after):
    - body `reasoning: "0"`, stream and non-stream: served (the fork's reasoning_enabled is off), the stub's text, and
      the same number of stub requests as the baseline (no DeepResearcher round);
    - no body key: refused `lab refused reasoning` (control: the dialog value is in effect).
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
PHASES = {
    "off": [("plain_stream", {}, True, "served")],
    "on": [("body0_stream", {"reasoning": "0"}, True, "served"),
           ("body0_non_stream", {"reasoning": "0"}, False, "served"),
           ("nokey_stream", {}, True, "refused")],
}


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
    phase, out = sys.argv[1], Path(sys.argv[2])
    result = {"phase": phase, "chat": CHAT, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cases": {}}
    for name, extra, stream, want in PHASES[phase]:
        label = "rc251-%s-%d" % (name.replace("_", ""), int(time.time()))
        stub("begin", label, json.dumps({"mode": "script", "default": PLAIN}))
        status, raw = call({"chat_id": CHAT, "question": QUESTION, "stream": stream, **extra})
        stub("end", label)
        requests = stub_requests(label)
        if want == "served":
            ok = status == 200 and "transformation and transportation" in raw and "lab refused" not in raw \
                and '"code": 500' not in raw and requests > 0
        else:
            ok = "lab refused reasoning" in raw and requests == 0
        result["cases"][name] = {"label": label, "http": status, "want": want, "stub_requests": requests, "pass": ok,
                                 "body": raw[:600]}
        print(name, status, "stub_requests=%d" % requests, "PASS" if ok else "FAIL", flush=True)
    result["ended"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False))
    sys.exit(0 if all(c["pass"] for c in result["cases"].values()) else 1)


main()
