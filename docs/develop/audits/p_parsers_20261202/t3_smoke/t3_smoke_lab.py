"""P-PARSERS T3a cloud smoke (Q-B option 1, operator 2026-12-04), lab side. Reuses the T1 oracle user and helpers
(oracle_t1/t1_lab.py, mounted at /gen) and adds one image instance whose base_url is the real OpenRouter endpoint,
with production's figure model. The instance carries no key: under image_model: cloud the sidecar reads the image
key file (/run/secrets/image-model-api-key in the ingestor), so nothing here reads or sends a key.

    python t3_smoke_lab.py bootstrap-cloud   the cloud image instance (OpenAI-API-Compatible t3-cloud)
    python t3_smoke_lab.py teardown-cloud    drop that instance (then t1_lab.py teardown drops the rest)
"""
import json
import sys

sys.path.insert(0, "/gen")
import t1_lab  # noqa: E402

PROVIDER, INSTANCE = "OpenAI-API-Compatible", "t3-cloud"
MODEL, BASE = "qwen/qwen3-vl-235b-a22b-instruct", "https://openrouter.ai/api/v1"


def bootstrap_cloud():
    token = t1_lab.login()
    status, body, _ = t1_lab.call("PUT", "/providers", {"provider_name": PROVIDER}, token)
    print("provider", PROVIDER, status, body.get("code"), str(body.get("message", ""))[:80])
    status, body, _ = t1_lab.call("POST", f"/providers/{PROVIDER}/instances", {
        "instance_name": INSTANCE, "api_key": "", "base_url": BASE,
        "model_info": [{"model_name": MODEL, "model_type": ["image2text"], "max_tokens": 8192}]}, token)
    print("instance", INSTANCE, status, body.get("code"), str(body.get("message", ""))[:120])
    t1_lab.ok("instance", status, body)  # a creation error (e.g. a stale t3-cloud) aborts before any SQL
    status, body, _ = t1_lab.call("GET", f"/providers/{PROVIDER}/instances/{INSTANCE}/models", token=token)
    print("models", INSTANCE, json.dumps(t1_lab.ok("models", status, body))[:400])


def teardown_cloud():
    token = t1_lab.login()
    status, body, _ = t1_lab.call("DELETE", f"/providers/{PROVIDER}/instances", {"instances": [INSTANCE]}, token)
    print("drop instance", INSTANCE, status, body.get("code"), str(body.get("message", ""))[:120])


if __name__ == "__main__":
    {"bootstrap-cloud": bootstrap_cloud, "teardown-cloud": teardown_cloud}[sys.argv[1]]()
