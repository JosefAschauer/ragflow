"""Gate T: the lab's fork LLM answer cache on Kvrocks (keys forkllm:<mode>:<16 hex>, rebase prompt L28).
    lab_llm_cache.py count|flush [prefix]     default prefix forkllm:   (flush prints the count before and after)
Runs in a container on the lab network with the Kvrocks password mounted at /run/secrets/kvrocks-password."""
import json
import sys

import valkey

cmd = sys.argv[1]
prefix = sys.argv[2] if len(sys.argv) > 2 else "forkllm:"
client = valkey.Valkey(host="kvrocks-go", port=6379, password=open("/run/secrets/kvrocks-password").read().strip(), socket_timeout=10)
keys = lambda: sorted(k.decode() for k in client.scan_iter(match=prefix + "*", count=500))
before = keys()
out = {"prefix": prefix, "before": len(before), "namespaces": sorted({":".join(k.split(":")[:2]) for k in before})}
if cmd == "flush":
    for key in before:
        client.delete(key)
    out["after"] = len(keys())
print(json.dumps(out))
