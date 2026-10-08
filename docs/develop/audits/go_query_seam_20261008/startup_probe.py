import sys, time, resource
t0 = time.monotonic()
sys.path.insert(0, "/sidecar")
import canonical_bootstrap as cb
cb.isolate("index")
import peewee
peewee.Database.connect = cb.deny
from lab_imports import activate
activate(resource_base="/lab-assets")
t1 = time.monotonic()
import importlib
for m in ("rag.utils.qdrant_conn", "rag.nlp.search", "api.db.services.dialog_service"):
    a = time.monotonic()
    try:
        importlib.import_module(m); r = "ok"
    except BaseException as e:
        r = f"FAIL {type(e).__name__}: {e}"
    print(f"{m}: {time.monotonic()-a:.2f}s {r}", flush=True)
print(f"bootstrap {t1-t0:.2f}s total {time.monotonic()-t0:.2f}s maxrss {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024:.0f} MiB")
print("processes", cb.executed())
