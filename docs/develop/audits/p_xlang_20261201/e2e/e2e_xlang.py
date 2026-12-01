"""P-XLANG lab end-to-end pins P4 and P5 through the Go API (127.0.0.1:13000); every model call goes to the chat stub.

Usage: python3 -I e2e_xlang.py <outdir> [--create]
--create makes a throwaway chat copied from the stub chat 966f337e (llm_id and vision_grounding_id on lab-chat-stub,
dataset TCM) with prompt_config.cross_languages = ["German", "English"]; its id is kept in <outdir>/chat_id.
P4: the stub answers the translate request with "<de>===<en>" (no spaces, generator.py does not strip the pieces).
P5: the stub answers the translate request with "**ERROR**"; the vendored cross_languages falls back to the question.
Each pin runs non-stream and stream. Writes <case>.txt (raw body), <case>.requests.json and summary.json.
"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
SOURCE_CHAT = "966f337e"  # prefix; resolved against the chat list
TRANSLATOR = "A streamlined multilingual translator"
QUESTION = "What does the spleen govern?"
DE = "Was regiert die Milz?"
EN = "What does the spleen govern according to TCM?"
PLAIN = "The spleen governs transformation and transportation."
TRANSCRIPTS = Path("/home/jo/rf/ragflow_go/.runtime/chat-stub/transcripts")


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


def resolve_source():
    status, body = call("GET", "/chats?page=1&page_size=100")
    items = json.loads(body)["data"]
    items = items.get("chats", items.get("items", [])) if isinstance(items, dict) else items
    match = [c for c in items if c["id"].startswith(SOURCE_CHAT)]
    if len(match) != 1:
        raise SystemExit("source chat %s: %d matches" % (SOURCE_CHAT, len(match)))
    status, body = call("GET", "/chats/" + match[0]["id"])
    return json.loads(body)["data"]


def create(outdir):
    src = resolve_source()
    prompt_config = dict(src.get("prompt_config") or {})
    prompt_config["cross_languages"] = ["German", "English"]
    prompt_config["keyword"] = False
    req = {"name": "p-xlang-e2e-stub-throwaway", "dataset_ids": src.get("dataset_ids"), "llm_id": src.get("llm_id"),
           "llm_setting": src.get("llm_setting") or {}, "prompt_config": prompt_config, "rerank_id": src.get("rerank_id")}
    for key in ("top_n", "top_k", "similarity_threshold", "vector_similarity_weight"):
        if src.get(key) is not None:
            req[key] = src[key]
    status, body = call("POST", "/chats", req)
    data = json.loads(body)
    if status != 200 or data.get("code") != 0:
        raise SystemExit("create failed: %s %s" % (status, body[:800]))
    chat_id = data["data"]["id"]
    (outdir / "chat_id").write_text(chat_id)
    (outdir / "create.json").write_text(json.dumps({"source": src.get("id"), "request": req, "response": data}, indent=1))
    return chat_id


def message_text(body):
    parts = []
    for m in body.get("messages", []):
        c = m.get("content")
        if isinstance(c, str):
            parts.append(c)
        elif isinstance(c, list):
            parts.extend(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
    return "\n".join(parts)


def requests_of(label):
    path = TRANSCRIPTS / (label + ".bodies.jsonl")
    if not path.exists():
        return []
    out = []
    for i, line in enumerate(path.read_text().splitlines()):
        text = message_text(json.loads(line)["body"])
        out.append({"index": i, "translate": TRANSLATOR in text, "joined_translation": (DE + "\n" + EN) in text,
                    "german": DE in text, "question": QUESTION in text, "chars": len(text), "head": text[:160]})
    return out


def answer_of(raw, stream):
    if not stream:
        try:
            data = json.loads(raw).get("data")
        except ValueError:
            return None
        return data.get("answer") if isinstance(data, dict) else None
    last = None
    for line in raw.splitlines():
        if line.startswith("data:"):
            try:
                d = json.loads(line[5:])
            except ValueError:
                continue
            if isinstance(d.get("data"), dict) and "answer" in d["data"]:
                last = d["data"]["answer"]
    return last


def main():
    outdir = Path(sys.argv[1])
    outdir.mkdir(parents=True, exist_ok=True)
    chat_id = create(outdir) if "--create" in sys.argv else (outdir / "chat_id").read_text().strip()
    cases = [("P4", DE + "===" + EN), ("P5", "**ERROR**")]
    summary = {"chat": chat_id, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cases": {}}
    for name, translate_reply in cases:
        for stream in (False, True):
            key = "%s_%s" % (name, "stream" if stream else "plain")
            label = "p-xlang-%s-%d" % (key.lower().replace("_", "-"), int(time.time()))
            spec = {"mode": "script", "replies": [{"contains": TRANSLATOR, "text": translate_reply}], "default": PLAIN}
            begin = stub("begin", label, json.dumps(spec))
            t0 = time.time()
            status, raw = call("POST", "/chat/completions", {"chat_id": chat_id, "question": QUESTION, "stream": stream},
                               timeout=900)
            elapsed = round(time.time() - t0, 1)
            end = stub("end", label)
            reqs = requests_of(label)
            (outdir / (key + ".txt")).write_text(raw)
            (outdir / (key + ".requests.json")).write_text(json.dumps(reqs, indent=1))
            later = [r for r in reqs if not r["translate"]]
            summary["cases"][key] = {
                "label": label, "status": status, "seconds": elapsed, "answer": (answer_of(raw, stream) or "")[:300],
                "requests": len(reqs), "translate_requests": sum(r["translate"] for r in reqs),
                "later_with_joined_translation": sum(r["joined_translation"] for r in later),
                "later_with_question": sum(r["question"] for r in later),
                "later_with_german": sum(r["german"] for r in later),
                "last_request_has_question": bool(reqs) and reqs[-1]["question"],
                "stub_begin": begin[:200], "stub_end": end[:600]}
            print(key, json.dumps(summary["cases"][key])[:600], flush=True)
    summary["ended"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (outdir / "summary.json").write_text(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
