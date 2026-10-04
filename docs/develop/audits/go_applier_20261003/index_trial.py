"""Gate C+B isolated trial: fork index path through the Go gateway.

Lab-only writes (qdrant-go, mysql-go ragflow_go_lab) plus inference through the
egress forwarder. Run from the repository root with the host venv:

    python docs/develop/audits/go_applier_20261003/index_trial.py <step>

Steps: reset, prepare, gateway, index, readback, compensate, stop. Each step
prints what it did and appends it to index-trial.log; a failed step exits
non-zero. Nothing here prints credentials. `reset` removes only this trial's
lab collection, its migration-state row and its task row.
"""
import json
from pathlib import Path
import subprocess
import sys
import time

LAB = Path(__file__).resolve().parents[4]
AUDIT = Path(__file__).resolve().parent
WORK = Path("/tmp/ragflow-go-index-trial")
ALPINE = "alpine@sha256:48b0309ca019d89d40f670aa1bc06e426dc0931948452e8491e3d65087abc07d"
VISION_IMAGE = "sha256:765e899aad6a0a7af7eab5afe25a2eaaf7539ef9064a7c7db1619fb9dd856ed9"
GATEWAY = "golab-forkindex-gateway"
RESULT = json.loads((AUDIT / "result-go-docling1003.json").read_bytes())
SCOPE = RESULT["scope"]
COLLECTION = f"ragflow_{SCOPE['tenant_id']}"
TASK_ID = "idx-task-docling-1"


def run(*args, check=True, **kwargs):
    return subprocess.run(list(args), check=check, text=True, capture_output=True, **kwargs)


LOG = AUDIT / "index-trial.log"


def log(*parts):
    line = " ".join(str(p) for p in parts)
    print(line)
    with LOG.open("a") as stream:
        stream.write(time.strftime("%Y-%m-%dT%H:%M:%SZ ", time.gmtime()) + line + "\n")


def attempt():
    chunks = []
    for c in RESULT["chunks"]:
        chunk = {"id": c["id"]}
        if "available_int" in c:
            chunk["available_int"] = str(c["available_int"])
        if "compile_kwd" in c:
            chunk["compiled"] = True
        chunks.append(chunk)
    return {"collection": COLLECTION, "kb_id": SCOPE["kb_id"], "doc_id": SCOPE["doc_id"], "task_id": TASK_ID,
            "doc_enabled": True, "chunks": chunks, "objects": [[o["bucket"], o["key"]] for o in RESULT["objects"]]}


def prepare():
    WORK.mkdir(mode=0o770, exist_ok=True)
    WORK.chmod(0o770)
    journal = WORK / "journal"
    journal.mkdir(mode=0o770, exist_ok=True)
    journal.chmod(0o770)
    for old in journal.iterdir():
        old.unlink()
    config = {"listen": ":18090", "qdrant_url": "http://qdrant-go:6333", "journal_dir": "/journal",
              "kvrocks": {"Addr": "kvrocks-go:6379", "PasswordFile": "/run/secrets/kvrocks-password"},
              "mysql": {"Host": "mysql-go", "Port": 3306, "User": "golab", "Database": "ragflow_go_lab",
                        "PasswordFile": "/run/secrets/mysql-password"},
              "attempt": attempt()}
    (WORK / "gateway.json").write_text(json.dumps(config))
    task = {"id": TASK_ID, "tenant_id": SCOPE["tenant_id"], "kb_id": SCOPE["kb_id"], "doc_id": SCOPE["doc_id"],
            "name": "outline-fixture.pdf", "parser_id": "naive", "language": "English",
            "parser_config": {"layout_recognize": "Docling", "filename_embd_weight": 0.1},
            "kb_parser_config": {"chunk_token_num": 0, "children_delimiter": ""}}
    request = {"schema": "fork-index.v1", "request_id": "idx-docling-1", "profile": "fork-python-v1", "scope": SCOPE,
               "task": task, "chunks": RESULT["chunks"], "collection": COLLECTION, "doc_status": "1",
               "model_config": {"llm_factory": "HuggingFace", "llm_name": "jinaai/jina-embeddings-v4",
                                "model_type": "embedding", "api_base": "http://model-egress:18080",
                                "max_tokens": 4096},
               "embedding_batch_size": 16, "doc_bulk_size": 4, "gateway_url": "http://forkindex:18090"}
    (WORK / "index-request.json").write_text(json.dumps(request))
    for path in WORK.iterdir():
        if path.is_file():
            path.chmod(0o640)
    log("prepared", WORK, "chunks", len(RESULT["chunks"]), "collection", COLLECTION)


def gateway_container(*command, name=None, detach=False):
    args = ["docker", "run", "--rm", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", "1000:1000", "--memory", "256m", "--pids-limit", "64",
            "--network", "ragflow-go-lab_qdrant-go-private",
            "--mount", f"type=bind,src={LAB}/.runtime/forkindex,dst=/forkindex,readonly",
            "--mount", f"type=bind,src={WORK},dst=/trial,readonly",
            "--mount", f"type=bind,src={WORK}/journal,dst=/journal",
            "--mount", "type=bind,src=/home/jo/rf/config_go/secrets/infra/mysql-password,dst=/run/secrets/mysql-password,readonly",
            "--mount", "type=bind,src=/home/jo/rf/config_go/secrets/infra/kvrocks-password,dst=/run/secrets/kvrocks-password,readonly"]
    if name:
        args += ["--name", name]
    if detach:
        args += ["-d"]
    return args + ["--entrypoint", "/forkindex/golabforkindex", ALPINE, "-config", "/trial/gateway.json", *command]


def gateway():
    log(run(*gateway_container("-migrate")).stderr.strip())
    # The attempt's task row (lab database only).
    sql = (f"INSERT INTO task (id, doc_id, to_page) VALUES ('{TASK_ID}', '{SCOPE['doc_id']}', 3) "
           "ON DUPLICATE KEY UPDATE id=id")
    run("docker", "exec", "ragflow-go-stack-mysql-go-1", "sh", "-c",
        'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go_lab -e "$0"', sql)
    args = gateway_container(name=GATEWAY, detach=True)
    args.remove("--rm")
    run(*args)
    run("docker", "network", "connect", "--alias", "forkindex", "ragflow-go-lab_index", GATEWAY)
    time.sleep(2)
    log(run("docker", "logs", GATEWAY).stderr.strip())
    if run("docker", "inspect", "-f", "{{.State.Running}}", GATEWAY, check=False).stdout.strip() != "true":
        log("gateway is not running")
        sys.exit(1)


def index():
    mounts = [("vision_sidecar", "/sidecar"), (".runtime/vision/python", "/lab-python"),
              (".runtime/vision/site-packages", "/lab-python/lib/python3.13/site-packages"),
              (".runtime/vision/assets", "/lab-assets"), (".runtime/vision/rag-res", "/lab-assets/rag/res"),
              (".runtime/vision/nltk-data", "/lab-assets/ragflow_deps/nltk_data"),
              ("vision_sidecar/vendor/conf", "/lab-assets/conf"),
              ("vision_sidecar/vendor/rag/prompts", "/lab-assets/rag/prompts"),
              (".runtime/vision/hf-cache", "/lab-hf")]
    args = ["docker", "create", "-i", "--name", "golab-index-sidecar", "--network", "ragflow-go-lab_index",
            "--read-only", "--user", "0:1000", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--cpus", "8", "--memory", "12g", "--memory-swap", "12g", "--pids-limit", "256",
            "--tmpfs", "/tmp:rw,size=536870912,mode=1777"]
    for src, dst in mounts:
        args += ["--mount", f"type=bind,src={LAB / src},dst={dst},readonly"]
    args += ["-w", "/sidecar", "--entrypoint", "/usr/bin/timeout", VISION_IMAGE, "1300",
             "/lab-python/bin/python", "-B", "/sidecar/canonical.py"]
    run("docker", "rm", "-f", "golab-index-sidecar", check=False)
    (AUDIT / "index-result.json").unlink(missing_ok=True)
    run(*args)
    run("docker", "network", "connect", "ragflow-go-lab_model-egress", "golab-index-sidecar")
    started = time.time()
    done = subprocess.run(["docker", "start", "-ai", "golab-index-sidecar"], input=(WORK / "index-request.json").read_bytes(),
                          capture_output=True)
    run("docker", "rm", "-f", "golab-index-sidecar", check=False)
    elapsed = time.time() - started
    log("index rc", done.returncode, "elapsed %.1fs" % elapsed, "stderr", done.stderr.decode()[-300:])
    if done.returncode != 0:
        sys.exit(1)
    (AUDIT / "index-result.json").write_bytes(done.stdout)
    result = json.loads(done.stdout)
    log({k: result[k] for k in ("token_count", "vector_size", "chunk_count", "accounting")},
        "events", result["embedding_events"], "executed", result.get("executed"))


def stop(signal="SIGTERM"):
    expected = {"SIGTERM": "0", "SIGUSR2": "3"}[signal]  # 3 = compensated, 4 = compensation failed
    run("docker", "kill", "--signal", signal, GATEWAY)
    code = run("docker", "wait", GATEWAY).stdout.strip()
    log("gateway", signal, "exit", code, run("docker", "logs", GATEWAY, check=False).stderr.strip()[-600:])
    run("docker", "rm", GATEWAY, check=False)
    if code != expected:
        log("gateway exit", code, "expected", expected)
        sys.exit(1)


def mysql(sql):
    return run("docker", "exec", "ragflow-go-stack-mysql-go-1", "sh", "-c",
               'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go_lab -N -e "$0"', sql).stdout.strip()


def readback():
    out = WORK / "out"
    out.mkdir(mode=0o777, exist_ok=True)
    out.chmod(0o777)
    (out / "readback-points.json").unlink(missing_ok=True)
    done = run("docker", "run", "--rm", "--network", "ragflow-go-lab_qdrant-go-private", "--read-only", "--cap-drop", "ALL",
               "--cap-add", "DAC_OVERRIDE", "--user", "0:1000",
               "--mount", f"type=bind,src={LAB}/.runtime/vision/python,dst=/lab-python,readonly",
               "--mount", f"type=bind,src={AUDIT},dst=/w,readonly", "--mount", f"type=bind,src={out},dst=/out",
               "--entrypoint", "/lab-python/bin/python", VISION_IMAGE, "-B", "/w/readback_points.py", COLLECTION, check=False)
    log("readback rc", done.returncode, done.stdout.strip().replace("\n", " | "), done.stderr.strip()[-200:])
    if done.returncode != 0:
        sys.exit(1)
    log("state", mysql("select json_extract(value, '$.phase'), update_time is not null from system_settings"),
        "task_chunk_ids_null", mysql(f"select chunk_ids is null from task where id = '{TASK_ID}'"))


def reset():
    # Lab-only cleanup of this trial's own state, so run 1 starts from a fresh collection.
    done = run("docker", "run", "--rm", "--network", "ragflow-go-lab_qdrant-go-private", "--read-only", "--cap-drop", "ALL",
               "--cap-add", "DAC_OVERRIDE", "--user", "0:1000",
               "--mount", f"type=bind,src={LAB}/.runtime/vision/python,dst=/lab-python,readonly",
               "--entrypoint", "/lab-python/bin/python", VISION_IMAGE, "-c",
               "import sys, urllib.request as u, urllib.error as e\n"
               f"req = u.Request('http://qdrant-go:6333/collections/{COLLECTION}', method='DELETE')\n"
               "try:\n    print(u.urlopen(req, timeout=30).read().decode())\n"
               "except e.HTTPError as err:\n    print('status', err.code); sys.exit(0 if err.code == 404 else 1)",
               check=False)
    if done.returncode != 0:
        log("reset failed", done.stdout.strip(), done.stderr.strip()[-300:])
        sys.exit(1)
    mysql(f"delete from system_settings where name = 'qdrant.text_lexical_migration.{COLLECTION}'")
    mysql(f"delete from task where id = '{TASK_ID}'")
    log("reset", COLLECTION, done.stdout.strip()[-200:])


if __name__ == "__main__":
    step = sys.argv[1]
    {"reset": reset, "prepare": prepare, "gateway": gateway, "index": index, "readback": readback, "stop": stop,
     "compensate": lambda: stop("SIGUSR2")}[step]()
