"""Replay recorded Stage-2 answer prompts against OpenRouter (answer_degeneration_experiment.md).

The API key is read from stdin (one line) and never written anywhere. Output: one JSON line per call on stdout
(content, usage, provider, settings); no request headers are recorded.
"""
import json
import re
import sys
import time
import urllib.request

PAID = sys.argv[1]
CASES = json.load(open(sys.argv[2]))["cases"]
KEY = sys.stdin.readline().strip()
ONLY = set(sys.argv[3].split(",")) if len(sys.argv) > 3 else None
RUNS = [("rc25_control", "governor_vessel", "bad"), ("step23", "insomnia_acupoints", "bad"),
        ("step23c", "sinusitis_a#non_stream", "bad"), ("rc25_control", "herpes_table", "healthy"),
        ("step1_run3", "sinusitis_a", "healthy")]
SETTINGS = [(0.5, 0.5), (0.0, 0.0)]
PROVIDERS = ["Parasail", "Venice"]


def record(directory, label):
    for line in open(f"{PAID}/{directory}/paid_records.txt"):
        if f'"label": "{label}"' in line and '"type": "turn"' in line:
            return json.loads(line)
    raise SystemExit("no record " + directory + " " + label)


def question(label):
    case_id = label.split("#")[0]
    case = next(c for c in CASES if c["case_id"] == case_id)
    history = [m for m in (case.get("history") or []) if m.get("role") in ("user", "assistant")]
    return history + [{"role": "user", "content": case["question"]}]


def call(system, messages, penalties, provider):
    body = {"model": "qwen/qwen3-vl-235b-a22b-instruct", "messages": [{"role": "system", "content": system}] + messages,
            "temperature": 0, "top_p": 0.75, "presence_penalty": penalties[0], "frequency_penalty": penalties[1],
            "chat_template_kwargs": {"enable_thinking": False},
            "provider": {"order": [provider], "allow_fallbacks": False}}
    request = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            data = json.load(response)
    except Exception as error:  # report the class only; bodies can echo the request
        return {"error": type(error).__name__, "status": getattr(error, "code", None)}
    choice = (data.get("choices") or [{}])[0]
    return {"id": data.get("id"), "provider": data.get("provider"), "usage": data.get("usage"),
            "finish_reason": choice.get("finish_reason"), "content": (choice.get("message") or {}).get("content"),
            "seconds": round(time.monotonic() - started, 1), "error_body": bool(data.get("error"))}


for directory, label, kind in RUNS:
    if ONLY and label not in ONLY:
        continue
    turn = record(directory, label)
    # a stream turn keeps the prompt in its first event; a non-stream turn in its single response (`data`)
    system = turn["events"][0]["prompt"] if turn.get("events") else turn["data"]["prompt"]
    messages = question(label)
    for penalties in SETTINGS:
        for provider in PROVIDERS:
            out = call(system, messages, penalties, provider)
            out.update(case=label, source=directory, kind=kind, penalties=penalties, pinned=provider)
            text = out.get("content") or ""
            out["key_leak"] = bool(re.search(r"sk-or-", text))
            print(json.dumps(out, ensure_ascii=False), flush=True)
