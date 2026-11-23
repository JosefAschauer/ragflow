"""RC-241 lab check through the Go API (127.0.0.1:13000), every model call answered by the chat stub (nothing paid).

Usage: python3 -I e2e_rc241.py <outdir>
Chat 966f337e (TCM, llm and vision grounding = lab-chat-stub; the RC-144 E3 throwaway), the grounded Stage-2 route.
For each stored value of `llm_setting.structured_citation_attribution` (written into the lab MySQL `dialog` row with
JSON_SET), one non-stream turn; the Stage-2 request the stub received is read for the rendered
`claim_anchor_mode=<bool>` line of `vision_grounded_answer.md`.
  B0  false  (bool)    control: off
  S0  "false" (string) RC-241: raw bool() turned it on; the coerced toggle keeps it off
  B1  true   (bool)    control: on
The stored value is restored to bool false at the end (also on error). Writes <case>.txt and summary.json.
"""
import json
import re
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
STAGE2_HEAD = "You are answering a user question from visual evidence"
MODE = re.compile(r"claim_anchor_mode=(True|False|true|false)")
CASES = [("B0", "false"), ("S0", "'\"false\"'"), ("B1", "true")]  # SQL JSON value expressions


def sql(statement):
    out = subprocess.run(["timeout", "30", "docker", "exec", "ragflow-go-stack-mysql-go-1", "sh", "-c",
                          'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go -N -e "$0"',
                          statement], capture_output=True, text=True, check=True)
    return out.stdout.strip()


def set_value(expr):
    # expr is a JSON value: false / true, or a quoted string cast with CAST(... AS JSON)
    sql("update dialog set llm_setting = JSON_SET(llm_setting, '$.structured_citation_attribution', CAST(%s AS JSON)) "
        "where id='%s'" % (expr, CHAT))
    return sql("select JSON_EXTRACT(llm_setting, '$.structured_citation_attribution') from dialog where id='%s'" % CHAT)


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


def stage2_modes(label):
    path = TRANSCRIPTS / (label + ".bodies.jsonl")
    if not path.exists():
        return []
    found = []
    for line in path.read_text().splitlines():
        text = "\n".join(str(m.get("content")) for m in json.loads(line)["body"].get("messages", []))
        if STAGE2_HEAD in text:
            found.append(MODE.findall(text))
    return found


def main():
    outdir = Path(sys.argv[1])
    outdir.mkdir(parents=True, exist_ok=True)
    summary = {"chat": CHAT, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cases": {}}
    try:
        for name, expr in CASES:
            stored = set_value(expr)
            label = "rc241-%s-%d" % (name.lower(), int(time.time()))
            begin = stub("begin", label, json.dumps({"mode": "script", "default": PLAIN}))
            t0 = time.time()
            status, raw = call({"chat_id": CHAT, "question": QUESTION, "stream": False})
            elapsed = round(time.time() - t0, 1)
            end = stub("end", label)
            (outdir / (name + ".txt")).write_text(raw)
            modes = stage2_modes(label)
            summary["cases"][name] = {"stored": stored, "status": status, "seconds": elapsed,
                                      "stage2_claim_anchor_mode": modes, "stub_begin": begin[:200],
                                      "stub_end": end[:400]}
            print(name, "stored=%s" % stored, status, elapsed, json.dumps(modes), flush=True)
    finally:
        summary["restored"] = set_value("false")
        print("restored", summary["restored"], flush=True)
    summary["ended"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (outdir / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
