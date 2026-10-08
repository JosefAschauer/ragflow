"""Gate T lab setup: the lab tenant's chat model row for the local chat stub, through the Go API.

Runs in a container on the internal lab network (like docs/develop/audits/go_applier_20261003/d6_lab.py,
which it imports from /audit). The row is a plain OpenAI-API-Compatible model whose base URL is the stub's
(the lab's `fork_sidecar.chat_stub_url` carries the same URL). The tenant's `llm_id` is a separate lab DB
write (docs/develop/audits/go_toc_20261007/slice_tc_notes.md).

    python lab_chat_setup.py create    # provider, instance, model; prints the ref
    python lab_chat_setup.py show
"""
import json
import sys

sys.path.insert(0, "/audit")
import d6_lab  # noqa: E402

PROVIDER = "OpenAI-API-Compatible"
INSTANCE = "chat-stub"
MODEL = "lab-chat-stub"
BASE_URL = "http://172.24.0.2:18090/v1"
MAX_TOKENS = 32768
REF = f"{MODEL}@{INSTANCE}@{PROVIDER}"


def create():
    token = d6_lab.login()
    status, body, _ = d6_lab.call("PUT", "/providers", {"provider_name": PROVIDER}, token)
    print("provider", status, body.get("code"), str(body.get("message", ""))[:100])
    status, body, _ = d6_lab.call("POST", f"/providers/{PROVIDER}/instances", {
        "instance_name": INSTANCE, "api_key": "", "base_url": BASE_URL,
        "model_info": [{"model_name": MODEL, "model_type": ["chat"], "max_tokens": MAX_TOKENS}]}, token)
    print("instance", status, body.get("code"), str(body.get("message", ""))[:200])
    show(token)
    print("ref", REF)


def show(token=None):
    token = token or d6_lab.login()
    status, body, _ = d6_lab.call("GET", f"/providers/{PROVIDER}/instances/{INSTANCE}/models", token=token)
    print("models", status, json.dumps(body.get("data"), ensure_ascii=False)[:600])


if __name__ == "__main__":
    {"create": create, "show": show}[sys.argv[1]]()
