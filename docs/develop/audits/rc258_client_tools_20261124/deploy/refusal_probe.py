"""RC-258 live probe through the Go API (127.0.0.1:13000): a fork chat body carrying `tools` or `toolcall_session`
is refused with code 102 `lab refused client_tools`, stream and non-stream. Nothing reaches a model (the refusal is
decided before any write or worker call). Usage: python3 -I refusal_probe.py <out.json>
"""
import json
import sys
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
CHAT = "966f337eca2d4e2f89ae273e8808daea"
CASES = [
    ("tools_stream", {"tools": [{"type": "function", "function": {"name": "f"}}]}, True),
    ("session_non_stream", {"toolcall_session": None}, False),
]


def call(body):
    req = urllib.request.Request(API + "/chat/completions", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", "replace")


def main():
    result = {}
    for name, extra, stream in CASES:
        status, raw = call({"chat_id": CHAT, "question": "What does the spleen govern?", "stream": stream, **extra})
        ok = "lab refused client_tools" in raw and ('"code": 102' in raw or '"code":102' in raw)
        result[name] = {"http": status, "pass": ok, "body": raw[:600]}
    Path(sys.argv[1]).write_text(json.dumps(result, indent=1))
    print(json.dumps({k: {"http": v["http"], "pass": v["pass"]} for k, v in result.items()}))
    sys.exit(0 if all(v["pass"] for v in result.values()) else 1)


main()
