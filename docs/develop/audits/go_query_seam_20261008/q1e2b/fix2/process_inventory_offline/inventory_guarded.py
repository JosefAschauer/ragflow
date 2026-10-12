import sys, json, os
sys.path.insert(0, "/sidecar/harness"); sys.path.insert(0, "/sidecar")
real = sys.stdout; sys.stdout = sys.stderr
import canonical_bootstrap as cb
import q1e_prod_retrieval as hh
counters, guard_record = hh.isolate([])
seen = []
def hook(event, args):
    if event in ("subprocess.Popen", "os.system", "os.posix_spawn", "os.fork", "os.forkpty", "os.exec", "os.spawn"):
        argv = args[1] if event == "subprocess.Popen" else args[:2]
        seen.append([event, [str(a) for a in (argv or [])][:6]])
sys.addaudithook(hook)
os.makedirs("/tmp/c", exist_ok=True)
open("/tmp/c/service_conf.yaml", "w").write(sys.stdin.read())
os.environ["RAGFLOW_CONFIG"] = "/tmp/c/service_conf.yaml"; os.environ["DOC_ENGINE"] = "qdrant"
from lab_imports import activate
activate(resource_base="/lab-assets")
results = {}
import common.settings as _st
_st.init_settings = lambda *a, **k: None
import rag.utils.redis_conn as _rc
import q1e_prod_retrieval as _h
_rc.REDIS_CONN = _h.InertRedis(_h.Counters())
for name in ("common.config_utils", "peewee", "minio", "rag.utils.redis_conn", "common.settings", "api.apps",
             "api.db.services.tenant_llm_service", "api.db.services.langfuse_service", "api.db.db_models",
             "rag.utils.qdrant_conn", "rag.nlp.search", "rag.utils.vision_rag", "rag.utils.vision_sparse",
             "api.db.services.knowledgebase_service", "api.db.services.llm_service", "api.db.services.document_service",
             "api.db.joint_services.tenant_model_service", "api.apps.restful_apis.chunk_api", "quart"):
    try:
        __import__(name); results[name] = "ok"
    except BaseException as e:
        import traceback
        tb = list(traceback.StackSummary.extract(traceback.walk_tb(e.__traceback__), lookup_lines=False))
        results[name] = "%s: %s at %s" % (type(e).__name__, str(e)[:150], [(f.filename, f.lineno) for f in tb if "python3.13/importlib" not in f.filename and "frozen" not in f.filename])
real.write(json.dumps({"guard": counters.snapshot()["counts"], "guard_log": counters.logs_since({}).get("process"), "spawns": seen, "imports": results, "executed": cb.executed(), "process_guard": guard_record}) + "\n")
