"""RC-144 lab end-to-end turns through the Go API (127.0.0.1:13000), every model call answered by the chat stub.

Usage: python3 -I e2e_rc144.py <outdir> <phase: before|after> [--create-e3]
E1: chat 4fd968f6 (music, lab-chat-stub), stub default = a looping answer.
E2: same chat, stub default = a plain answer.
E3: throwaway chat on TCM with llm_id and vision_grounding_id = lab-chat-stub (id kept in <outdir>/e3_chat_id).
Each case runs non-stream and stream. Writes <case>_<mode>.txt (raw HTTP body) and summary.json.
"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
STUB = "lab-chat-stub@chat-stub@OpenAI-API-Compatible"
MUSIC_CHAT = "4fd968f6552d4a44b20d842b8af51aa1"
TCM_CHAT = "7e44d1a33d9411f1b9f73b0066ccd637"
TCM_KB = "415b04a62bad11f1b4cf95d41b044d0b"
LOOP_UNIT = "The major scale follows the pattern whole, whole, half, whole, whole, whole, half steps. "
LOOP = LOOP_UNIT * 80
PLAIN = "A major scale is built from the step pattern whole, whole, half, whole, whole, whole, half."
QUESTION_MUSIC = "How is a major scale built?"
QUESTION_TCM = "What does the spleen govern?"


def call(method, path, body=None, timeout=600):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + path, data=data, method=method,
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


def create_e3(outdir):
    status, body = call("GET", "/chats/" + TCM_CHAT)
    src = json.loads(body)["data"]
    llm_setting = dict(src.get("llm_setting") or {})
    llm_setting["vision_grounding_id"] = STUB
    req = {"name": "rc144-e3-stub-throwaway", "dataset_ids": [TCM_KB], "llm_id": STUB,
           "llm_setting": llm_setting, "prompt_config": src.get("prompt_config") or {},
           "rerank_id": src.get("rerank_id")}
    for key in ("top_n", "top_k", "similarity_threshold", "vector_similarity_weight"):
        if src.get(key) is not None:
            req[key] = src[key]
    status, body = call("POST", "/chats", req)
    data = json.loads(body)
    if status != 200 or data.get("code") != 0:
        raise SystemExit("E3 create failed: %s %s" % (status, body[:500]))
    chat_id = data["data"]["id"]
    (outdir / "e3_chat_id").write_text(chat_id)
    (outdir / "e3_create.json").write_text(json.dumps({"request": req, "status": status, "response": data}, indent=1))
    return chat_id


TRANSCRIPTS = Path("/home/jo/rf/ragflow_go/.runtime/chat-stub/transcripts")


def stub_requests(label):
    """Per stub request: (images in the message parts, max_tokens). A grounding call carries page images."""
    out = []
    path = TRANSCRIPTS / (label + ".bodies.jsonl")
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        body = json.loads(line)["body"]
        images = sum(1 for m in body.get("messages", []) if isinstance(m.get("content"), list)
                     for p in m["content"] if isinstance(p, dict) and p.get("type") == "image_url")
        out.append([images, body.get("max_tokens")])
    return out


def turn(chat_id, question, stream):
    return call("POST", "/chat/completions", {"chat_id": chat_id, "question": question, "stream": stream}, timeout=900)


def final_answer(raw, stream):
    if not stream:
        try:
            d = json.loads(raw)
        except ValueError:
            return None, raw[:300]
        data = d.get("data")
        return (data.get("answer") if isinstance(data, dict) else None), json.dumps(d)[:300]
    last = None
    for line in raw.splitlines():
        if line.startswith("data:"):
            try:
                d = json.loads(line[5:])
            except ValueError:
                continue
            if isinstance(d.get("data"), dict) and "answer" in d["data"]:
                last = d["data"]["answer"]
    return last, raw[-300:]


def main():
    outdir = Path(sys.argv[1]); phase = sys.argv[2]
    outdir.mkdir(parents=True, exist_ok=True)
    e3 = (outdir.parent / "e3_chat_id")
    if "--create-e3" in sys.argv:
        e3_id = create_e3(outdir.parent)
    else:
        e3_id = e3.read_text().strip()
    # E1/E2 run on the TCM stub chat: the music chat answers "no relevant content" before the answer call.
    cases = [("E1", e3_id, QUESTION_TCM, LOOP), ("E2", e3_id, QUESTION_TCM, PLAIN),
             ("E3", MUSIC_CHAT, QUESTION_MUSIC, PLAIN)]
    summary = {"phase": phase, "e3_chat": e3_id, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cases": {}}
    for name, chat_id, question, text in cases:
        for stream in (False, True):
            label = "rc144-%s-%s-%s" % (phase, name.lower(), "stream" if stream else "plain")
            begin = stub("begin", label, json.dumps({"mode": "script", "default": text}))
            t0 = time.time()
            status, raw = turn(chat_id, question, stream)
            elapsed = round(time.time() - t0, 1)
            end = stub("end", label)
            key = "%s_%s" % (name, "stream" if stream else "plain")
            (outdir / (key + ".txt")).write_text(raw)
            answer, tail = final_answer(raw, stream)
            summary["cases"][key] = {"status": status, "seconds": elapsed, "answer_chars": len(answer or ""),
                                     "loop_units_in_answer": (answer or "").count(LOOP_UNIT.strip()),
                                     "repetition_notice": "began repeating the same text" in (answer or ""),
                                     "answer_tail": (answer or "")[-400:], "body_tail": tail,
                                     "stub_requests": stub_requests(label),
                                     "stub_begin": begin[:200], "stub_end": end[:400]}
            print(key, status, elapsed, "chars", len(answer or ""), "units", (answer or "").count(LOOP_UNIT.strip()), flush=True)
    summary["ended"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (outdir / "summary.json").write_text(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
