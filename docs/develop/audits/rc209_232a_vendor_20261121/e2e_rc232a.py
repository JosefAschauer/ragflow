"""RC-209 + RC-232a lab check through the Go API (127.0.0.1:13000), every model call answered by the chat stub.

Usage: python3 -I e2e_rc232a.py <outdir>
Chat 966f337e (TCM, llm and vision grounding = lab-chat-stub; the RC-144 E3 throwaway), the grounded Stage-2 route.
Cases (each stream and non-stream unless noted):
  Q0  quote on,  plain stub answer   — control: the Stage-2 prompt keeps the citation rules.
  Q1  quote off, plain stub answer   — RC-232a: the Stage-2 prompt renders citations_off; the answer has no markers.
  L0  quote on,  looping stub answer, stream — RC-209: the streaming final carries `answer_tail` (repetition notice).
  L1  quote off, looping stub answer, stream — RC-209 + RC-232a together.
Writes <case>.txt (raw HTTP body) and summary.json. Nothing paid: the stub answers in script mode.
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
LOOP_UNIT = "The major scale follows the pattern whole, whole, half, whole, whole, whole, half steps. "
LOOP = LOOP_UNIT * 80
PLAIN = "A major scale is built from the step pattern whole, whole, half, whole, whole, whole, half."
TRANSCRIPTS = Path("/home/jo/rf/ragflow_go/.runtime/chat-stub/transcripts")
OFF_RULE = "Write the answer without citation markers, claim anchors, or a list of sources"
STAGE2_HEAD = "You are answering a user question from visual evidence"
NOTICE = "began repeating the same text"
MARKER = re.compile(r"\[ID:\d+\]|\{\{CLAIM:|\[\d+\]")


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


def stage2_prompts(label):
    path = TRANSCRIPTS / (label + ".bodies.jsonl")
    if not path.exists():
        return []
    found = []
    for line in path.read_text().splitlines():
        text = json.dumps(json.loads(line)["body"].get("messages", []), ensure_ascii=False)
        if STAGE2_HEAD in text:
            found.append({"off_rule": OFF_RULE in text, "cite_with_id_rule": "[ID:" in text})
    return found


def finals(raw, stream):
    """(final answer, final event data or the non-stream data, number of delta events)."""
    if not stream:
        try:
            data = json.loads(raw).get("data")
        except ValueError:
            return None, None, 0
        return (data.get("answer") if isinstance(data, dict) else None), data, 0
    last, final, deltas = None, None, 0
    for line in raw.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            d = json.loads(line[5:])
        except ValueError:
            continue
        data = d.get("data")
        if isinstance(data, dict) and "answer" in data:
            last = data["answer"]
            if data.get("final"):
                final = data
            else:
                deltas += 1
    return last, final, deltas


def main():
    outdir = Path(sys.argv[1])
    outdir.mkdir(parents=True, exist_ok=True)
    cases = [("Q0", True, PLAIN, (False, True)), ("Q1", False, PLAIN, (False, True)),
             ("L0", True, LOOP, (True,)), ("L1", False, LOOP, (True,))]
    summary = {"chat": CHAT, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cases": {}}
    for name, quote, text, modes in cases:
        for stream in modes:
            key = "%s_%s" % (name, "stream" if stream else "plain")
            label = "rc232a-%s" % key.lower().replace("_", "-")
            begin = stub("begin", label, json.dumps({"mode": "script", "default": text}))
            t0 = time.time()
            status, raw = call({"chat_id": CHAT, "question": QUESTION, "stream": stream, "quote": quote})
            elapsed = round(time.time() - t0, 1)
            end = stub("end", label)
            (outdir / (key + ".txt")).write_text(raw)
            answer, final, deltas = finals(raw, stream)
            answer = answer or ""
            tail = final.get("answer_tail") if isinstance(final, dict) else None
            summary["cases"][key] = {
                "quote": quote, "status": status, "seconds": elapsed, "answer_chars": len(answer),
                "markers_in_answer": len(MARKER.findall(answer)), "notice_in_answer": NOTICE in answer,
                "final_has_answer_tail": isinstance(final, dict) and "answer_tail" in final,
                "answer_tail": tail, "delta_events": deltas, "stage2_prompts": stage2_prompts(label),
                "answer_end": answer[-300:], "stub_begin": begin[:200], "stub_end": end[:400]}
            print(key, status, elapsed, json.dumps({k: summary["cases"][key][k] for k in (
                "markers_in_answer", "notice_in_answer", "final_has_answer_tail", "stage2_prompts")}), flush=True)
    summary["ended"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (outdir / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
