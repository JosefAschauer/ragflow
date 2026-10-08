"""Gate T: the fork chat client's three bounds (LLM_TIMEOUT_SECONDS, LLM_MAX_RETRIES, LLM_BASE_DELAY) as the lab's sidecar
sees them: the sidecar's own bootstrap (isolate("index") clears the environment: canonical_bootstrap.py, `os.environ.clear()`),
then the fork's OpenAI-compatible chat class. The oracle prints the same dictionary (oracle_run.chat_client_defaults).
Run: python -c "exec(open('/harness/chat_env_probe.py').read())"   (inside the lab image, repo mounted at /sidecar)"""
import json, os, sys
sys.path.insert(0, "/sidecar")
for k, v in dict(HF_HOME="/lab-hf", HOME="/tmp", TMPDIR="/tmp", NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data", DB_TYPE="mysql",
                 LITELLM_LOCAL_MODEL_COST_MAP="True", CUDA_VISIBLE_DEVICES="", DEVICE="cpu",
                 LLM_TIMEOUT_SECONDS="777", LLM_MAX_RETRIES="9", LLM_BASE_DELAY="9.5").items():  # a hostile parent environment
    os.environ[k] = v
import canonical_bootstrap as b
b.isolate("index")
b.load_index_modules()
from rag.llm.chat_model import OpenAI_APIChat
client = OpenAI_APIChat("k", "m", "http://127.0.0.1:1/v1")
print("PROBE " + json.dumps({"env": {k: os.environ.get(k) for k in ("LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES", "LLM_BASE_DELAY")},
                             "timeout_seconds": client.client.timeout, "max_retries": client.max_retries, "base_delay": client.base_delay}))
