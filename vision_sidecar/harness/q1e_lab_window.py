"""Gate Q1 slice Q1-e2a lab oracle window: enter | leave | status (entry point q1e_lab_window.sh).

Plan: docs/develop/audits/go_query_seam_20261008/q1e2_plan_v2.md "Window", as amended by q1e2_plan_v2_1.md and
q1e2_plan_v2_2.md; the final leave list L1-L10 of v2.2's addendum is authoritative. A host process, standard library
only (Python 3.10). Every docker and mysql call runs under `timeout N`.

Q1-e3 (q1e3_plan_v2.md blocker 2, v2.1 N11, v2.2 R9): db_change adds, for the dataset tenant, a VLLM provider (or
reuses it), an instance named `default` and the model jinaai/jina-reranker-m0, whose extras mirror every buildConfig
key of production's tenant_model PROD_RERANK_MODEL_ID and instance PROD_RERANK_INSTANCE_ID (the base_url is
q1e-model:18102), so both sides take the dialogs' verbatim ref jinaai/jina-reranker-m0@default@VLLM. preconditions
resolves that ref in production by read-only SELECTs (it must land on those two rows), refuses an existing `default`
VLLM instance of the tenant in the lab, and refuses the labelled L/M stores of this run's blocks (q1e3/blocks.json).
Window evidence goes to docs/develop/audits/go_query_seam_20261008/q1e3/window/<run>/.

State: /home/jo/rf/ragflow-go-lab/q1e-window/state.json (0600), written before the first change. It holds the run
id, the original conf sha256/mode/owner/inode, the containers' running state and image ids, and one ordered step log
of {step, started, done} entries, each written and fsynced before the step acts (enter and leave share the log).
DB before-rows and planned insert ids go to journal.json (0600), fsynced before any write.

enter steps: preconditions, ingestor_stop, d_before, conf_backup, conf_change, db_change, profile_start,
api_recreate, probes_up, smoke. A refused or failed step stops enter; `leave` then undoes exactly what started.

leave (v2.2 addendum, the only order; `started` markers select the steps, never their order):
  L1  restore the DB from the journal                 when db_change started
  L2  restore the conf in place (backup sha first)    when conf_change started; a partial conf_backup alone is deleted
  L3  recreate api admin without the override         when conf_change or api_recreate started
  L4  rm -sf the four named q1e services              when profile_start started (already gone = done)
  L5  network rm both q1e networks                    when profile_start started (already gone = done)
  L6  D_after == D_before                             when d_before is done (else skipped, recorded); a failure is
                                                      recorded and does not stop L7; a retry after L7 ran stops the
                                                      ingestor again (quiescence) and re-runs L7-L9
  L7  start the ingestor                              when ingestor_stop started and the ingestor ran before
  L8  topology assertion (no L14 stand-in left); L14 probes down   always
  L9  lab smoke on all three datasets                 always
  L10 remove state.json                               every applicable step done and L6 passed (or skipped)
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import q1e_driver as drv  # noqa: E402

STATE_DIR = "/home/jo/rf/ragflow-go-lab/q1e-window"
EVIDENCE = os.path.join(drv.EVIDENCE_ROOT, "window")       # q1e3/window/<run>/ (q1e3_plan_v2.md minor 15)
CONF = "/home/jo/rf/config_go/service_conf.go-lab.yaml"
CONF_MODE = 0o640
BACKUP_DIR = "/mnt/backup/ragflow-go-lab/db-backups"
APP = os.path.join(REPO, "docker", "compose.go-app.yml")
APP_Q1E = os.path.join(REPO, "docker", "compose.go-app.q1e.yml")
EGRESS = os.path.join(REPO, "docker", "compose.go-egress.yml")
PROBES = os.path.join(HERE, "q1e_l14_window_probes.sh")
# Above the probes script's inner budgets: four probes of 900 s plus about 30 docker calls of 60 s each.
PROBES_TIMEOUT = 4 * 900 + 30 * 60
STANDIN_PREFIX = "q1e-l14-standin-"
# How docker reports an absent object (rc 1 with one of these on stderr); any other failure is an error, not absence.
ABSENT = re.compile(r"No such (container|network|object)|network \S+ not found")
CATALOG = os.path.join(REPO, "vision_sidecar", "vendor", "conf", "llm_factories.json")
API, ADMIN, INGESTOR = "ragflow-go-app-api-1", "ragflow-go-app-admin-1", "ragflow-go-app-ingestor-1"
JINA_EGRESS = "ragflow-go-egress-jina-egress-1"
LAB_MYSQL = "ragflow-go-stack-mysql-go-1"
Q1E_SERVICES = ("q1e-model", "q1e-embed-egress", "q1e-rerank-egress", "q1e-lab-proxy")
Q1E_CONTAINERS = tuple("ragflow-go-egress-%s-1" % s for s in Q1E_SERVICES)
Q1E_NETWORKS = ("ragflow-go-lab_q1e", "ragflow-go-lab_q1e-egress")
API_DEFAULT_NETWORKS = {"ragflow-go-lab_qdrant-go-private", "ragflow-go-lab_model-egress"}
DEFAULT_INSTANCE = "290fe40f604311f1a650e1f56dd3f4e6"      # the dataset tenant's `default` HuggingFace instance
KNOWN_STATUSES = ("CREATED", "SCHEDULED", "RUNNING", "STOPPING", "COMPLETED", "FAILED", "STOPPED")
ACTIVE_STATUSES = ("CREATED", "SCHEDULED", "RUNNING", "STOPPING")   # common.ActiveTaskStatuses
ENTER_STEPS = drv.ENTER_STEPS
# needs_key is not compared (operator ruling 2026-10-12): production's instance stores a key, so the fork's needs_key
# is true; the lab instance has none. Store keys never include headers, so the comparison is unaffected. Both values
# are recorded in pre_p1_check.json as a deviation.
RERANK_FIELDS = ("llm_factory", "llm_name", "runtime_model_name", "max_tokens", "profile")
# The model and instance extra keys the lab's buildConfig reads (route/models.go:149-190), mirrored from production's
# rows when present; the instance base_url is the window's q1e-model listener.
MODEL_EXTRA_KEYS = ("max_tokens", "runtime_model_name", "profile")
INSTANCE_EXTRA_KEYS = ("runtime_model_name", "profile")
LAB_RERANK_BASE = "http://q1e-model:18102"
# storedKey of a provider instance's api_key column, computed in SQL (the key is never read).
KEYED_SQL = (
    "CASE WHEN api_key IS NULL OR api_key = '' THEN 0 WHEN NOT JSON_VALID(api_key) THEN 1 "
    "WHEN JSON_TYPE(CAST(api_key AS JSON)) <> 'OBJECT' THEN 1 "
    "WHEN JSON_LENGTH(JSON_REMOVE(CAST(api_key AS JSON), '$.api_key', '$.is_tools')) > 0 THEN 1 "
    "WHEN JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key') IS NULL THEN 0 "
    "WHEN JSON_TYPE(JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key')) = 'NULL' THEN 0 "
    "WHEN JSON_TYPE(JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key')) = 'STRING' "
    "THEN CHAR_LENGTH(JSON_UNQUOTE(JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key'))) > 0 "
    "WHEN JSON_TYPE(JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key')) = 'BOOLEAN' "
    "THEN JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key') = CAST('true' AS JSON) "
    "WHEN JSON_TYPE(JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key')) IN ('ARRAY', 'OBJECT') "
    "THEN JSON_LENGTH(JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key')) > 0 "
    "ELSE CAST(JSON_UNQUOTE(JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key')) AS DOUBLE) <> 0 END")


# The lab dump; the root password reaches mysqldump through MYSQL_PWD, never its argv.
DUMP_SH = ('MYSQL_PWD="$(cat "$MYSQL_ROOT_PASSWORD_FILE")" exec mysqldump -uroot --single-transaction --routines '
           '--triggers ragflow_go 2>/dev/null')


class StepFailed(Exception):
    pass


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    with open(path, "rb") as stream:
        return sha256_bytes(stream.read())


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_private_json(path, doc):
    """Atomic 0600 write: temp file, fsync, rename, fsync of the directory."""
    tmp = "%s.tmp.%s" % (path, uuid.uuid4().hex)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(doc, stream, indent=1, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    fsync_dir(os.path.dirname(path))


# ---------------------------------------------------------------- the served reranker config (plan v2.1 N5, v2.2 M7)
def stored_key(raw):
    """route/models.go storedKey: whether a provider instance's api_key column stores a credential."""
    if raw is None or raw == "":
        return False
    try:
        parsed = json.loads(raw)
    except ValueError:
        return True
    if not isinstance(parsed, dict):
        return True
    if set(parsed) - {"api_key", "is_tools"}:
        return True
    return bool(parsed.get("api_key"))


def catalog_max_tokens(factory, model, path=CATALOG):
    """forkrun.FactoryCatalog.MaxTokens: the first listed max_tokens of the factory's model, else 8192."""
    try:
        with open(path, encoding="utf-8") as stream:
            catalog = json.load(stream)
    except OSError:
        return None
    for f in catalog.get("factory_llm_infos", []):
        if f.get("name") == factory:
            for llm in f.get("llm", []):
                if llm.get("llm_name") == model:
                    return int(llm.get("max_tokens", 8192))
    return 8192


def served_rerank(provider_name, model_name, model_extra, instance_extra, api_key, ref_provider=None):
    """The lab's served rerank config (route/models.go providerInstance + buildConfig): factory = the provider name,
    max_tokens = a truthy extra.max_tokens else the catalog's, runtime = model extra, then instance extra, else the
    model name; profile = model extra, else instance extra; needs_key = storedKey(instance api_key)."""
    mx = json.loads(model_extra or "{}")
    ix = json.loads(instance_extra or "{}")
    max_tokens = mx.get("max_tokens") or catalog_max_tokens(ref_provider or provider_name, model_name)
    runtime = mx.get("runtime_model_name") or ix.get("runtime_model_name") or model_name
    return {"llm_factory": provider_name, "llm_name": model_name, "runtime_model_name": runtime,
            "max_tokens": int(max_tokens) if max_tokens is not None else None,
            "profile": mx.get("profile", ix.get("profile")), "needs_key": stored_key(api_key),
            "api_base": ix.get("base_url")}


def fork_rerank(resolved):
    """The fork's config for the resolved production rows (tenant_model_service.py
    get_model_config_from_provider_instance:525-607): llm_factory = the provider name, llm_name = the model name,
    max_tokens = model extra or the catalog's, runtime_model_name = model extra, instance extra, else the model name,
    profile = model extra, else instance extra; needs_key = storedKey of the instance key, computed in SQL."""
    mx = json.loads(resolved["model"]["extra"] or "{}")
    ix = json.loads(resolved["instance"]["extra"] or "{}")
    max_tokens = mx.get("max_tokens") or catalog_max_tokens(resolved["provider"]["provider_name"],
                                                           resolved["model"]["model_name"])
    return {"llm_factory": resolved["provider"]["provider_name"], "llm_name": resolved["model"]["model_name"],
            "runtime_model_name": mx.get("runtime_model_name") or ix.get("runtime_model_name")
            or resolved["model"]["model_name"],
            "max_tokens": int(max_tokens), "profile": mx.get("profile", ix.get("profile")),
            "needs_key": str(resolved["instance"]["keyed"]) == "1"}


def resolve_prod_rerank(select, tenant=drv.TENANT):
    """resolve_model_id for RERANK_REF under kb.tenant_id (tenant_model_service.py:492-512, 678-703) as read-only
    SELECTs, each lookup asserting exactly one row: the provider by (tenant, name); the instance by (provider, name),
    or the single active instance when the name is `default` and none matches (the fallback, recorded); the model by
    (provider, instance, name) with the rerank type bit. StepFailed unless it lands on production's model and instance
    ids (step 0 item 8)."""
    providers = select("SELECT id, provider_name FROM tenant_model_provider WHERE tenant_id = %s AND provider_name = "
                       "%s" % (lit(tenant), lit(drv.RERANK_PROVIDER)))
    if len(providers) != 1:
        raise StepFailed("production: %d %s providers for the tenant" % (len(providers), drv.RERANK_PROVIDER))
    provider = providers[0]
    instances = select("SELECT id, instance_name, status, extra, %s AS keyed FROM tenant_model_instance WHERE "
                       "provider_id = %s ORDER BY id" % (KEYED_SQL, lit(provider["id"])))
    named = [i for i in instances if i["instance_name"] == drv.RERANK_INSTANCE]
    active = [i for i in instances if i["status"] == "active"]
    fallback = False
    if len(named) == 1:
        instance = named[0]
    elif not named and drv.RERANK_INSTANCE == "default" and len(active) == 1:
        instance, fallback = active[0], True
    else:
        raise StepFailed("production: instance %r is ambiguous (%d named, %d active)"
                         % (drv.RERANK_INSTANCE, len(named), len(active)))
    models = [m for m in select("SELECT id, model_name, model_type, status, extra FROM tenant_model WHERE "
                                "provider_id = %s AND instance_id = %s AND model_name = %s"
                                % (lit(provider["id"]), lit(instance["id"]), lit(drv.RERANK_MODEL)))
              if int(m["model_type"]) & 16]
    if len(models) != 1:
        raise StepFailed("production: %d rerank model rows for %s" % (len(models), drv.RERANK_REF))
    resolved = {"provider": provider, "instance": instance, "model": models[0], "default_fallback": fallback}
    if (models[0]["id"], instance["id"]) != (drv.PROD_RERANK_MODEL_ID, drv.PROD_RERANK_INSTANCE_ID):
        raise StepFailed("production resolves %s to model %s / instance %s, not %s / %s"
                         % (drv.RERANK_REF, models[0]["id"], instance["id"], drv.PROD_RERANK_MODEL_ID,
                            drv.PROD_RERANK_INSTANCE_ID))
    return resolved


def mirrored_extras(resolved):
    """The lab rows' extra columns: every buildConfig key present in production's model and instance extra, the
    instance base_url replaced by the window's q1e-model listener."""
    mx = json.loads(resolved["model"]["extra"] or "{}")
    ix = json.loads(resolved["instance"]["extra"] or "{}")
    model = {k: mx[k] for k in MODEL_EXTRA_KEYS if k in mx}
    instance = dict({k: ix[k] for k in INSTANCE_EXTRA_KEYS if k in ix}, base_url=LAB_RERANK_BASE)
    return model, instance


def rerank_diffs(lab, prod):
    return {f: {"lab": lab.get(f), "production": prod.get(f)} for f in RERANK_FIELDS if lab.get(f) != prod.get(f)}


# ---------------------------------------------------------------- conf
def window_conf(text):
    """The oracle-window conf: qdrant.host q1e-lab-proxy (port unchanged); query.endpoints += q1e-model:18101 and
    q1e-model:18102. Each replacement must match exactly once."""
    pairs = (("qdrant:\n  # The fork's qdrant keys (L17); REST only. The lab instance on the private network.\n"
              "  host: qdrant-go\n",
              "qdrant:\n  # The fork's qdrant keys (L17); REST only. The lab instance on the private network.\n"
              "  host: q1e-lab-proxy\n"),
             ('    endpoints: ["model-egress:18080"]\n',
              '    endpoints: ["model-egress:18080", "q1e-model:18101", "q1e-model:18102"]\n'))
    for old, new in pairs:
        if text.count(old) != 1:
            raise StepFailed("window conf: expected exactly one %r, found %d" % (old.strip()[:60], text.count(old)))
        text = text.replace(old, new)
    return text


def write_in_place(path, data):
    """Truncate and write, keeping the inode (the conf is bind-mounted read-only into the app containers)."""
    with open(path, "r+b") as stream:
        stream.seek(0)
        stream.write(data)
        stream.truncate()
        stream.flush()
        os.fsync(stream.fileno())


# ---------------------------------------------------------------- real operations
class Ops:
    """Docker, lab MySQL, production read-only checks and the helper programs. Every call under `timeout N`."""

    def __init__(self, evidence_dir=None):
        self.evidence_dir = evidence_dir

    def sh(self, argv, timeout=120, stdin=None, check=False):
        r = subprocess.run(["timeout", str(timeout)] + list(argv), input=stdin, capture_output=True,
                           timeout=timeout + 30)
        out, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
        if check and r.returncode != 0:
            raise StepFailed("%s: rc=%d %s" % (" ".join(argv[:6]), r.returncode, err[-800:]))
        return r.returncode, out, err

    # containers and networks
    def absent_or_raise(self, what, rc, err):
        """rc != 0 from a docker inspect: True when docker says the object is absent, else StepFailed."""
        if rc == 1 and ABSENT.search(err):
            return True
        raise StepFailed("%s: docker inspect failed (rc=%d): %s" % (what, rc, err.strip()[-300:]))

    def inspect(self, name):
        """The container's facts, None when it is absent; StepFailed when docker cannot answer."""
        rc, out, err = self.sh(["docker", "inspect", "--type", "container", name], 30)
        if rc != 0 and self.absent_or_raise(name, rc, err):
            return None
        doc = json.loads(out)[0]
        return {"id": doc["Id"], "status": doc["State"]["Status"], "image": doc["Image"],
                "network_mode": doc["HostConfig"].get("NetworkMode"),
                "networks": {n: v.get("IPAddress") for n, v in (doc["NetworkSettings"].get("Networks") or {}).items()}}

    def image_id(self, ref):
        rc, out, _ = self.sh(["docker", "image", "inspect", "-f", "{{.Id}}", ref], 30)
        return out.strip() if rc == 0 else None

    def network_exists(self, name):
        """True/False; StepFailed when docker cannot answer."""
        rc, _, err = self.sh(["docker", "network", "inspect", name], 30)
        return rc == 0 or not self.absent_or_raise(name, rc, err)

    def standins(self):
        """Names of leftover L14 stand-in containers (any state)."""
        rc, out, err = self.sh(["docker", "ps", "-a", "--filter", "name=^" + STANDIN_PREFIX, "--format",
                                "{{.Names}}"], 30)
        if rc != 0:
            raise StepFailed("docker ps failed (rc=%d): %s" % (rc, err.strip()[-300:]))
        return [n for n in out.split() if n.startswith(STANDIN_PREFIX)]

    def network_rm(self, name):
        self.sh(["docker", "network", "rm", name], 60, check=True)

    def stop(self, name):
        self.sh(["docker", "stop", "-t", "60", name], 120, check=True)

    def start(self, name):
        self.sh(["docker", "start", name], 120, check=True)

    def app_recreate(self, override):
        argv = ["docker", "compose", "-p", "ragflow-go-app", "-f", APP] + (["-f", APP_Q1E] if override else []) + [
            "up", "-d", "--no-deps", "--pull", "never", "--force-recreate", "api", "admin"]
        self.sh(argv, 300, check=True)
        self.wait_api()

    def wait_api(self, budget=240):
        probe = ("import socket\nfor p in (9380, 9381):\n    socket.create_connection(('127.0.0.1', p), 2).close()\n")
        deadline = time.monotonic() + budget
        while time.monotonic() < deadline:
            if self.sh(["docker", "exec", API, "/usr/bin/python3", "-c", probe], 30)[0] == 0:
                return
            time.sleep(3)
        raise StepFailed("api/admin did not listen on 9380/9381 within %d s" % budget)

    def profile_up(self):
        self.sh(["docker", "compose", "-p", "ragflow-go-egress", "-f", EGRESS, "--profile", "q1e", "up", "-d",
                 "--pull", "never"] + list(Q1E_SERVICES), 300, check=True)

    def profile_rm(self):
        self.sh(["docker", "compose", "-p", "ragflow-go-egress", "-f", EGRESS, "--profile", "q1e", "rm", "-sf"]
                + list(Q1E_SERVICES), 300, check=True)

    def server_state(self, server):
        cfg = drv.SERVERS[server]
        script = "/q1e/q1e_qdrant_proxy.py" if server == "proxy" else "/q1e/q1e_model_server.py"
        rc, out, _ = self.sh(["docker", "exec", cfg["container"], "/usr/bin/python3", "-B", script, "ctl", "--control",
                              str(cfg["port"]), "state"], 60)
        return json.loads(out) if rc == 0 and out.strip() else None

    # lab MySQL (statements on stdin; JSON documents out, one per line)
    def lab_sql(self, sql, timeout=300):
        rc, out, err = self.sh(["docker", "exec", "-i", LAB_MYSQL, "sh", "-c",
                                'MYSQL_PWD="$(cat /run/secrets/mysql-password)" exec mysql -ugolab ragflow_go --batch '
                                '--raw --skip-column-names --default-character-set=utf8mb4'], timeout, stdin=sql.encode())
        if rc != 0:
            raise StepFailed("lab sql failed: %s" % err[-800:])
        return [line for line in out.split("\n") if line != ""]

    def columns(self, table):
        lines = self.lab_sql("SELECT column_name FROM information_schema.columns WHERE table_schema = 'ragflow_go' "
                             "AND table_name = %s ORDER BY ordinal_position" % lit(table))
        if not lines:
            raise StepFailed("no columns for %s" % table)
        return lines

    def row_json(self, table, row_id):
        cols = self.columns(table)
        obj = ", ".join("%s, `%s`" % (lit(c), c) for c in cols)
        lines = self.lab_sql("SELECT JSON_OBJECT(%s) FROM `%s` WHERE id = %s" % (obj, table, lit(row_id)))
        return json.loads(lines[0]) if lines else None

    def provider_row(self, tenant, name):
        lines = self.lab_sql("SELECT id FROM tenant_model_provider WHERE tenant_id = %s AND provider_name = %s"
                             % (lit(tenant), lit(name)))
        return self.row_json("tenant_model_provider", lines[0]) if lines else None

    def task_statuses(self):
        lines = self.lab_sql("SELECT JSON_OBJECTAGG(s, n) FROM (SELECT IFNULL(status, '<NULL>') s, COUNT(*) n "
                             "FROM ingestion_task GROUP BY status) t")
        return json.loads(lines[0]) if lines and lines[0] != "NULL" else {}

    def insert(self, table, row):
        cols = list(row)
        self.lab_sql("INSERT INTO `%s` (%s) VALUES (%s)" % (table, ", ".join("`%s`" % c for c in cols),
                                                           ", ".join(lit(row[c]) for c in cols)))

    def set_extra(self, table, row_id, extra):
        self.lab_sql("UPDATE `%s` SET extra = %s WHERE id = %s" % (table, lit(extra), lit(row_id)))

    def delete(self, table, ids):
        if ids:
            self.lab_sql("DELETE FROM `%s` WHERE id IN (%s)" % (table, ", ".join(lit(i) for i in ids)))

    def dump(self, path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            r = subprocess.run(["timeout", "1800", "docker", "exec", LAB_MYSQL, "sh", "-c",
                                DUMP_SH], stdout=stream, timeout=1900)
            stream.flush()
            os.fsync(stream.fileno())
        with open(path, "rb") as stream:
            stream.seek(max(0, os.path.getsize(path) - 300))
            tail = stream.read()
        if r.returncode != 0 or b"Dump completed" not in tail:
            raise StepFailed("lab dump incomplete (rc=%d): %s" % (r.returncode, path))
        return {"path": path, "bytes": os.path.getsize(path), "sha256": sha256_file(path)}

    def digest(self):
        """Lab-wide D (v2.2 V4 first form): per table COUNT(*) and BIT_XOR(CRC32(JSON_ARRAY(<all columns>))), the
        lab Qdrant collections' exact point counts, the lab MinIO bucket's object listing digest."""
        tables = self.lab_sql("SELECT table_name FROM information_schema.tables WHERE table_schema = 'ragflow_go' "
                              "AND table_type = 'BASE TABLE' ORDER BY table_name")
        cols = {}
        for line in self.lab_sql("SET SESSION group_concat_max_len = 1048576;\n"
                                 "SELECT table_name, GROUP_CONCAT(CONCAT('`', column_name, '`') ORDER BY "
                                 "ordinal_position SEPARATOR ',') FROM information_schema.columns WHERE table_schema = "
                                 "'ragflow_go' GROUP BY table_name"):
            name, joined = line.split("\t", 1)
            cols[name] = joined
        sql = "".join(
            "SELECT %s, COUNT(*), COALESCE(BIT_XOR(CRC32(JSON_ARRAY(%s))), 0) FROM `%s`;\n" % (lit(t), cols[t], t)
            for t in tables)
        out = {}
        for line in self.lab_sql(sql, 900):
            t, n, x = line.split("\t")
            out[t] = [int(n), x]
        if set(out) != set(tables):
            raise StepFailed("digest covered %d of %d tables" % (len(out), len(tables)))
        return {"tables": out, "qdrant": self.qdrant_counts(), "minio": minio_digest()}

    def qdrant_counts(self):
        src = ("import json, urllib.request\n"
               "def q(m, p, b=None):\n"
               "    r = urllib.request.Request('http://qdrant-go:6333' + p, data=json.dumps(b).encode() if b is not None"
               " else None, method=m, headers={'Content-Type': 'application/json'})\n"
               "    return json.loads(urllib.request.urlopen(r, timeout=600).read())\n"
               "names = sorted(c['name'] for c in q('GET', '/collections')['result']['collections'])\n"
               "print(json.dumps({n: q('POST', '/collections/%s/points/count' % n, {'exact': True})['result']['count']"
               " for n in names}))\n")
        rc, out, err = self.sh(["docker", "run", "--rm", "--pull", "never", "--network", "container:" + API, "--user",
                                "1000:1000", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                                "--entrypoint", "/usr/bin/python3", drv.APP_IMAGE, "-B", "-I", "-c", src], 900)
        if rc != 0:
            raise StepFailed("qdrant counts failed: %s" % err[-500:])
        return json.loads(out.strip().splitlines()[-1])

    # production (read-only)
    def prod_idle(self):
        rc, out, err = self.sh([drv.PROD_RO, "idle"], 200)
        return rc, out.strip() or err.strip()

    def prod_select(self, sql):
        """One read-only production SELECT (q1e_prod_ro.sh); rows as dicts."""
        rc, out, err = self.sh([drv.PROD_RO, sql], 200)
        if rc != 0:
            raise StepFailed("production SELECT failed: %s" % err[-300:])
        return drv.parse_tsv(out)

    def lab_vllm_instances(self, tenant):
        """The lab tenant's VLLM provider instances (name, id): the `default` guard."""
        lines = self.lab_sql("SELECT i.instance_name, i.id FROM tenant_model_provider p JOIN tenant_model_instance i "
                             "ON i.provider_id = p.id WHERE p.tenant_id = %s AND p.provider_name = %s"
                             % (lit(tenant), lit(drv.RERANK_PROVIDER)))
        return [tuple(line.split("\t")) for line in lines]

    # helper programs
    def probes(self, phase, state_path, log_path):
        rc, out, err = self.sh(["bash", PROBES, phase, state_path], PROBES_TIMEOUT)
        with open(log_path, "w", encoding="utf-8") as stream:
            stream.write(out + err)
        return rc

    def smoke(self, run, out_dir):
        rc, out, err = self.sh(["python3", "-B", os.path.join(HERE, "q1e_driver.py"), "smoke", "--run", run, "--out",
                                out_dir], 1800)
        with open(os.path.join(out_dir, "smoke.log"), "w", encoding="utf-8") as stream:
            stream.write(out + err)
        return rc

    def lab_smoke(self, out_dir):
        rc, out, err = self.sh(["python3", "-B", os.path.join(HERE, "q1e_driver.py"), "lab-smoke", "--out", out_dir],
                               2400)
        with open(os.path.join(out_dir, "lab_smoke.log"), "w", encoding="utf-8") as stream:
            stream.write(out + err)
        return rc


def lit(value):
    """A MySQL literal for the window's own constants and journaled values (NULL, integers, quoted strings)."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    text = str(value)
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def minio_digest(root="/home/jo/rf/ragflow-go-lab/minio/ragflow-go"):
    """The lab bucket's object listing: xl.meta count, total size, sha256 of the sorted (path, size) list. A missing
    root or an unreadable directory fails (never an empty or partial listing)."""
    def unreadable(err):          # also the missing root: os.walk reports its scandir error here
        raise StepFailed("minio listing: %s" % err)
    items = []
    for base, _, files in os.walk(root, onerror=unreadable):
        for f in files:
            if f == "xl.meta":
                p = os.path.join(base, f)
                items.append("%s\t%d" % (os.path.relpath(p, root), os.path.getsize(p)))
    items.sort()
    return {"objects": len(items), "bytes": sum(int(i.rsplit("\t", 1)[1]) for i in items),
            "sha256": sha256_bytes("\n".join(items).encode())}


# ---------------------------------------------------------------- the window
class Window:
    def __init__(self, ops, state_dir=STATE_DIR, conf=CONF, evidence=EVIDENCE, backup_dir=BACKUP_DIR,
                 owner=(1000, 1000), out=print):
        self.ops, self.state_dir, self.conf, self.evidence = ops, state_dir, conf, evidence
        self.backup_dir, self.owner, self.out = backup_dir, owner, out
        self.store_root, self.ready_budget, self.index_path = drv.STORE_ROOT, 90, drv.INDEX_FILE
        self.state_path = os.path.join(state_dir, "state.json")
        self.journal_path = os.path.join(state_dir, "journal.json")
        self.state = None

    # state and log
    def save(self):
        write_private_json(self.state_path, self.state)

    def entry(self, name):
        for item in self.state["log"]:
            if item["step"] == name:
                return item
        return None

    def started(self, name):
        e = self.entry(name)
        return bool(e and e.get("started"))

    def done(self, name):
        e = self.entry(name)
        return bool(e and e.get("done"))

    def begin_step(self, name):
        e = self.entry(name)
        if e is None:
            e = {"step": name, "started": None, "done": None}
            self.state["log"].append(e)
        e["started"], e["done"] = now(), None
        e.pop("error", None)
        self.save()
        return e

    def finish_step(self, e, **extra):
        e.update(extra)
        e["done"] = now()
        self.save()

    def fail_step(self, e, err):
        e["error"] = str(err)[:4000]
        self.save()

    def run_dir(self, *parts):
        path = os.path.join(self.evidence, self.state["run"], *parts)
        os.makedirs(path, exist_ok=True)
        return path

    def conf_facts(self):
        st = os.stat(self.conf)
        return {"sha256": sha256_file(self.conf), "mode": st.st_mode & 0o7777, "uid": st.st_uid, "gid": st.st_gid,
                "inode": st.st_ino}

    # ------------------------------------------------------------ enter
    def enter(self, run=None):
        if os.path.exists(self.state_path):
            self.out("refused: %s exists (a window is open or was not left); run leave" % self.state_path)
            return 2
        os.makedirs(self.state_dir, mode=0o700, exist_ok=True)
        run = run or time.strftime("r%Y%m%dt%H%M%S", time.gmtime())
        if not drv.qc.STORE_ID.match("SMOKEL." + run):
            self.out("refused: bad run id %r" % run)
            return 2
        containers = {n: self.ops.inspect(n) for n in (API, ADMIN, INGESTOR, JINA_EGRESS)}
        self.state = {"run": run, "created": now(), "conf": self.conf_facts(),
                      "containers": {n: (c and {"status": c["status"], "image": c["image"]}) for n, c in containers.items()},
                      "ingestor_was_running": bool(containers[INGESTOR] and containers[INGESTOR]["status"] == "running"),
                      "app_image": self.ops.image_id(drv.APP_IMAGE), "log": [], "entered": False}
        self.save()
        steps = (("preconditions", self.s_preconditions), ("ingestor_stop", self.s_ingestor_stop),
                 ("d_before", self.s_d_before), ("conf_backup", self.s_conf_backup), ("conf_change", self.s_conf_change),
                 ("db_change", self.s_db_change), ("profile_start", self.s_profile_start),
                 ("api_recreate", self.s_api_recreate), ("probes_up", self.s_probes_up), ("smoke", self.s_smoke))
        for name, action in steps:
            e = self.begin_step(name)
            try:
                extra = action() or {}
            except Exception as err:  # every failure stops enter; leave undoes what started
                self.fail_step(e, "%s: %s" % (type(err).__name__, err))
                self.state["enter_failed"] = {"step": name, "error": e["error"]}
                self.save()
                self.out("enter stopped at %s: %s" % (name, e["error"]))
                self.out("run `q1e_lab_window.sh leave` to restore")
                return 1
            self.finish_step(e, **extra)
            self.out("enter %s done" % name)
        self.state["entered"] = True
        self.save()
        self.out("window entered: run %s" % run)
        return 0

    def quiescence(self):
        statuses = self.ops.task_statuses()
        unknown = sorted(s for s in statuses if s not in KNOWN_STATUSES)
        active = {s: statuses[s] for s in ACTIVE_STATUSES if statuses.get(s)}
        problems = []
        if unknown:
            problems.append("unknown ingestion_task status values %s" % unknown)
        if active:
            problems.append("active lab ingestion tasks %s" % active)
        return statuses, problems

    def planned_rerank(self):
        model, instance = mirrored_extras(self.state["prod_rerank"])
        return served_rerank(drv.RERANK_PROVIDER, drv.RERANK_MODEL, json.dumps(model), json.dumps(instance), "")

    def run_stores(self):
        """The stores this run's window writes: the smoke stores and, from the block index, every block of the run's
        L and M under their labels (q1e3_plan_v2_1.md "Window precondition")."""
        run = self.state["run"]
        names = ["SMOKEL." + run, "SMOKEM." + run]
        index = drv.read_json(self.index_path) or {"blocks": {}}
        for name, block in sorted((index.get("blocks") or {}).items()):
            if block.get("run") == run:
                names += [drv.store_name(kind, block["labels"][kind], run) for kind in ("L", "M")]
        return names

    def s_preconditions(self):
        problems = []
        for name in (API, ADMIN):
            c = self.ops.inspect(name)
            if not c or c["status"] != "running":
                problems.append("%s is not running" % name)
        j = self.ops.inspect(JINA_EGRESS)
        if not j or j["status"] != "running":
            problems.append("jina-egress is not running")
        for name in Q1E_CONTAINERS:
            if self.ops.inspect(name):
                problems.append("%s exists before the window" % name)
        for net in Q1E_NETWORKS:
            if self.ops.network_exists(net):
                problems.append("network %s exists before the window" % net)
        statuses, quiet = self.quiescence()
        problems += quiet
        rc, idle = self.ops.prod_idle()
        if rc != 0:
            problems.append("production is not idle (q1e_prod_ro.sh idle rc=%d): %s" % (rc, idle))
        resolved = None
        try:
            resolved = resolve_prod_rerank(self.ops.prod_select)
        except StepFailed as err:
            problems.append(str(err))
        if resolved:
            prod = fork_rerank(resolved)
            self.state["prod_rerank"] = resolved
            self.state["prod_rerank_config"] = prod
            planned = self.planned_rerank()
            diffs = rerank_diffs(planned, prod)
            if diffs:
                problems.append("pre-P1 check (planned rows): the lab's served reranker differs from production's "
                                "%s: %s" % (drv.RERANK_REF, json.dumps(diffs, sort_keys=True)))
        else:
            planned = None
        existing = [i for i in self.ops.lab_vllm_instances(drv.TENANT) if i[0] == drv.RERANK_INSTANCE]
        if existing:
            problems.append("the lab tenant's %s provider already has an instance named %r (%s): refused"
                            % (drv.RERANK_PROVIDER, drv.RERANK_INSTANCE, existing))
        for store in self.run_stores():
            if os.path.exists(os.path.join(self.store_root, store)):
                problems.append("store %s exists" % store)
        if os.path.exists(self.backup_path()):     # an earlier run's backup: never overwritten, never deleted by leave
            problems.append("conf backup %s exists" % self.backup_path())
        record = {"statuses": statuses, "prod_idle": idle, "prod_idle_rc": rc,
                  "prod_rerank": self.state.get("prod_rerank"), "prod_rerank_config": self.state.get("prod_rerank_config"),
                  "planned_rerank": planned, "stores_checked": self.run_stores(), "problems": problems}
        self.save()
        drv.write_json(os.path.join(self.run_dir("window"), "preconditions.json"), record)
        if problems:
            raise StepFailed("; ".join(problems))
        return {"statuses": statuses, "prod_idle": idle}

    def s_ingestor_stop(self):
        c = self.ops.inspect(INGESTOR)
        if c and c["status"] == "running":
            self.ops.stop(INGESTOR)
        statuses, problems = self.quiescence()
        if problems:
            raise StepFailed("after the ingestor stop: " + "; ".join(problems))
        return {"statuses_after_stop": statuses, "was_running": self.state["ingestor_was_running"]}

    def s_d_before(self):
        dump = self.ops.dump(os.path.join(self.backup_dir, "ragflow_go-pre-q1e-%s.sql" % self.state["run"]))
        self.state["dump"] = dump
        self.state["d_before"] = self.ops.digest()
        self.save()
        drv.write_json(os.path.join(self.run_dir("window"), "d_before.json"), self.state["d_before"])
        return {"dump": dump["path"]}

    def backup_path(self):
        return "%s.bak-%s-q1e" % (self.conf, self.state["run"])

    def s_conf_backup(self):
        bak = self.backup_path()
        with open(self.conf, "rb") as stream:
            data = stream.read()
        fd = os.open(bak, os.O_WRONLY | os.O_CREAT | os.O_EXCL, CONF_MODE)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(bak, CONF_MODE)
        fsync_dir(os.path.dirname(bak))
        if sha256_file(bak) != self.state["conf"]["sha256"]:
            raise StepFailed("conf backup sha256 differs from the original")
        return {"backup": bak}

    def s_conf_change(self):
        if not self.done("conf_backup"):
            raise StepFailed("conf_backup is not done")
        with open(self.conf, "rb") as stream:
            text = stream.read()
        if sha256_bytes(text) != self.state["conf"]["sha256"]:
            raise StepFailed("the conf changed since enter started")
        new = window_conf(text.decode("utf-8")).encode("utf-8")
        self.state["conf"]["window_sha256"] = sha256_bytes(new)
        self.save()
        write_in_place(self.conf, new)
        self.assert_conf(self.state["conf"]["window_sha256"])
        return {}

    def assert_conf(self, want_sha):
        facts = self.conf_facts()
        problems = []
        if facts["sha256"] != want_sha:
            problems.append("sha256")
        if facts["mode"] != CONF_MODE:
            problems.append("mode %o" % facts["mode"])
        if (facts["uid"], facts["gid"]) != tuple(self.owner):
            problems.append("owner %d:%d" % (facts["uid"], facts["gid"]))
        if facts["inode"] != self.state["conf"]["inode"]:
            problems.append("inode")
        if problems:
            raise StepFailed("conf assertion failed: %s" % ", ".join(problems))

    def s_db_change(self):
        ms = int(time.time() * 1000)
        date = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ms / 1000)) + ".%03d" % (ms % 1000)
        base = {"create_time": ms, "create_date": date, "update_time": ms, "update_date": date}
        before_instance = self.ops.row_json("tenant_model_instance", DEFAULT_INSTANCE)
        if before_instance is None:
            raise StepFailed("the default instance %s is missing" % DEFAULT_INSTANCE)
        provider = self.ops.provider_row(drv.TENANT, drv.RERANK_PROVIDER)
        existing = [i for i in self.ops.lab_vllm_instances(drv.TENANT) if i[0] == drv.RERANK_INSTANCE]
        if existing:      # re-read right before the inserts (v2.3 finding 13)
            raise StepFailed("the lab tenant's %s provider has an instance named %r (%s): refused"
                             % (drv.RERANK_PROVIDER, drv.RERANK_INSTANCE, existing))
        ids = {"provider": provider["id"] if provider else uuid.uuid4().hex, "instance": uuid.uuid4().hex,
               "model": uuid.uuid4().hex}
        extra = json.loads(before_instance["extra"] or "{}")
        extra["base_url"] = "http://q1e-model:18101"
        journal = {"run": self.state["run"], "written": now(),
                   "before_rows": {"tenant_model_instance": {DEFAULT_INSTANCE: before_instance}},
                   "reused_provider": provider,
                   "updates": [{"table": "tenant_model_instance", "id": DEFAULT_INSTANCE, "column": "extra",
                                "new": json.dumps(extra, separators=(",", ":"))}],
                   "inserts": ([] if provider else [{"table": "tenant_model_provider", "id": ids["provider"]}]) + [
                       {"table": "tenant_model_instance", "id": ids["instance"]},
                       {"table": "tenant_model", "id": ids["model"]}]}
        if provider:
            journal["before_rows"]["tenant_model_provider"] = {provider["id"]: provider}
        write_private_json(self.journal_path, journal)    # before any write (fsynced)
        self.ops.set_extra("tenant_model_instance", DEFAULT_INSTANCE, journal["updates"][0]["new"])
        if not provider:
            self.ops.insert("tenant_model_provider", dict(base, id=ids["provider"], provider_name=drv.RERANK_PROVIDER,
                                                          tenant_id=drv.TENANT))
        model_extra, instance_extra = mirrored_extras(self.state["prod_rerank"])
        self.ops.insert("tenant_model_instance", dict(base, id=ids["instance"], instance_name=drv.RERANK_INSTANCE,
                                                      provider_id=ids["provider"], api_key="", status="active",
                                                      extra=json.dumps(instance_extra, separators=(",", ":"))))
        self.ops.insert("tenant_model", dict(base, id=ids["model"], model_name=drv.RERANK_MODEL,
                                             provider_id=ids["provider"], instance_id=ids["instance"], model_type=16,
                                             status="active", extra=json.dumps(model_extra, separators=(",", ":"))))
        # Pre-P1 check on the rows as written (q1e2_plan_v2_2.md M7, re-targeted by q1e3_plan_v2_1.md N11 and v2.2
        # R9): the lab's served config against the fork's config for production's model and instance rows.
        prov = self.ops.row_json("tenant_model_provider", ids["provider"])
        inst = self.ops.row_json("tenant_model_instance", ids["instance"])
        model = self.ops.row_json("tenant_model", ids["model"])
        lab = served_rerank(prov["provider_name"], model["model_name"], model["extra"], inst["extra"], inst["api_key"],
                            ref_provider=drv.RERANK_PROVIDER)
        prod = self.state["prod_rerank_config"]
        diffs = rerank_diffs(lab, prod)
        record = {"ids": ids, "served": lab, "production": prod,
                  "production_rows": {"model": drv.PROD_RERANK_MODEL_ID, "instance": drv.PROD_RERANK_INSTANCE_ID,
                                      "default_fallback": self.state["prod_rerank"]["default_fallback"]},
                  "diffs": diffs, "ref": drv.RERANK_REF,
                  "deviation_needs_key": {"lab": lab.get("needs_key"), "production": prod.get("needs_key")}}
        drv.write_json(os.path.join(self.run_dir("window"), "pre_p1_check.json"), record)
        if diffs:
            raise StepFailed("pre-P1 check: the lab's served reranker differs from production's: %s" % json.dumps(diffs))
        return {"ids": ids}

    def s_profile_start(self):
        self.ops.profile_up()
        deadline = time.monotonic() + self.ready_budget
        states = {}
        while time.monotonic() < deadline:
            states = {s: self.ops.server_state(s) for s in drv.SERVERS}
            if all(states.values()):
                break
            time.sleep(2)
        if not all(states.values()):
            raise StepFailed("q1e servers did not answer control: %s" % sorted(k for k, v in states.items() if not v))
        for s, st in states.items():
            if any(cfg["mode"] != "off" for cfg in st["config"].values()):
                raise StepFailed("%s does not start with every class off: %s" % (s, st["config"]))
        addresses = {}
        for name in Q1E_CONTAINERS:
            c = self.ops.inspect(name)
            if not c or c["status"] != "running":
                raise StepFailed("%s is not running" % name)
            addresses[name] = c["networks"]
        self.state["addresses"] = addresses
        self.save()
        return {"addresses": addresses}

    def s_api_recreate(self):
        self.ops.app_recreate(override=True)
        api = self.ops.inspect(API)
        if not api or "ragflow-go-lab_q1e" not in api["networks"]:
            raise StepFailed("the api is not on ragflow-go-lab_q1e after the recreate")
        return {"api_networks": api["networks"]}

    def s_probes_up(self):
        rc = self.ops.probes("up", self.state_path, os.path.join(self.run_dir("window"), "probes_up.log"))
        if rc != 0:
            raise StepFailed("L14 probes up exit %d" % rc)
        return {}

    def s_smoke(self):
        rc = self.ops.smoke(self.state["run"], self.run_dir("smoke"))
        if rc != 0:
            raise StepFailed("smoke failed (exit %d)" % rc)
        return {"stores": ["SMOKEL." + self.state["run"], "SMOKEM." + self.state["run"]]}

    # ------------------------------------------------------------ leave
    def leave(self):
        if not os.path.exists(self.state_path):
            self.out("no window: %s absent" % self.state_path)
            return 0
        with open(self.state_path, encoding="utf-8") as stream:
            self.state = json.load(stream)
        plan = [
            ("L1", self.started("db_change"), "db_change not started", self.l1_db),
            ("L2", self.started("conf_change") or self.started("conf_backup"), "conf_backup not started", self.l2_conf),
            ("L3", self.started("conf_change") or self.started("api_recreate"), "conf_change/api_recreate not started",
             self.l3_api),
            ("L4", self.started("profile_start"), "profile_start not started", self.l4_services),
            ("L5", self.started("profile_start"), "profile_start not started", self.l5_networks),
            ("L6", self.done("d_before"), "no D_before", self.l6_digest),
            ("L7", self.started("ingestor_stop") and self.state.get("ingestor_was_running"),
             "ingestor_stop not started or the ingestor was not running", self.l7_ingestor),
            ("L8", True, "", self.l8_topology),
            ("L9", True, "", self.l9_smoke),
        ]
        ok = True
        for name, applies, why, action in plan:
            e = self.entry(name)
            if e and (e.get("done") or e.get("skipped")):
                continue
            if not applies:
                self.state["log"].append({"step": name, "started": None, "done": None, "skipped": why})
                self.save()
                self.out("leave %s skipped (%s)" % (name, why))
                continue
            e = self.begin_step(name)
            try:
                extra = action() or {}
            except Exception as err:
                self.fail_step(e, "%s: %s" % (type(err).__name__, err))
                self.out("leave %s FAILED: %s" % (name, e["error"]))
                if name == "L6":       # recorded; does not stop L7
                    ok = False
                    continue
                self.out("leave stopped; state kept in %s" % self.state_path)
                return 1
            self.finish_step(e, **extra)
            self.out("leave %s done" % name)
        if not ok:
            self.out("leave: L6 failed; state.json kept (L10 not run)")
            return 1
        e = self.begin_step("L10")
        archive = os.path.join(self.state_dir, "runs", self.state["run"])
        os.makedirs(archive, mode=0o700, exist_ok=True)
        self.finish_step(e)
        shutil.copy2(self.state_path, os.path.join(archive, "state.json"))
        with open(os.path.join(archive, "state.json"), "rb") as stream:
            os.fsync(stream.fileno())
        if os.path.exists(self.journal_path):
            os.replace(self.journal_path, os.path.join(archive, "journal.json"))
        fsync_dir(archive)                      # the archived record is durable before state.json goes
        fsync_dir(os.path.dirname(archive))
        os.remove(self.state_path)
        fsync_dir(self.state_dir)
        self.out("window left: state archived in %s, state.json removed" % archive)
        return 0

    def l1_db(self):
        if not os.path.exists(self.journal_path):
            return {"note": "no journal: no DB write happened"}
        with open(self.journal_path, encoding="utf-8") as stream:
            journal = json.load(stream)
        for item in reversed(journal["inserts"]):
            self.ops.delete(item["table"], [item["id"]])
        for upd in journal["updates"]:
            before = journal["before_rows"][upd["table"]][upd["id"]]
            self.ops.set_extra(upd["table"], upd["id"], before["extra"])
        problems = []
        for item in journal["inserts"]:
            if self.ops.row_json(item["table"], item["id"]) is not None:
                problems.append("%s %s still present" % (item["table"], item["id"]))
        for table, rows in journal["before_rows"].items():
            for row_id, before in rows.items():
                if self.ops.row_json(table, row_id) != before:
                    problems.append("%s %s differs from its before-row" % (table, row_id))
        if problems:
            raise StepFailed("; ".join(problems))
        return {"deleted": [i["id"] for i in journal["inserts"]], "restored": [u["id"] for u in journal["updates"]]}

    def l2_conf(self):
        bak = self.backup_path()
        if not self.started("conf_change"):
            if self.done("conf_backup"):
                return {"note": "conf_change never started; conf untouched; backup kept", "backup": bak}
            if os.path.exists(bak):
                os.remove(bak)
            return {"note": "partial conf backup deleted; conf untouched"}
        if sha256_file(bak) != self.state["conf"]["sha256"]:      # checked before the target is truncated
            raise StepFailed("conf backup sha256 differs from state.json; the conf is not touched")
        with open(bak, "rb") as stream:
            data = stream.read()
        write_in_place(self.conf, data)
        self.assert_conf(self.state["conf"]["sha256"])
        return {"restored_sha256": self.state["conf"]["sha256"]}

    def l3_api(self):
        self.ops.app_recreate(override=False)
        return {}

    def l4_services(self):
        present = [n for n in Q1E_CONTAINERS if self.ops.inspect(n)]
        if present:
            self.ops.profile_rm()
        left = [n for n in Q1E_CONTAINERS if self.ops.inspect(n)]
        if left:
            raise StepFailed("q1e containers still present: %s" % left)
        return {"removed": present}

    def l5_networks(self):
        removed = []
        for net in Q1E_NETWORKS:
            if self.ops.network_exists(net):
                self.ops.network_rm(net)
                removed.append(net)
        left = [n for n in Q1E_NETWORKS if self.ops.network_exists(n)]
        if left:
            raise StepFailed("q1e networks still present: %s" % left)
        return {"removed": removed}

    def l6_digest(self):
        restopped = False
        # A retried L6: a previous leave reached L7 (done, or started and failed) or a retry died before its stop.
        # Decided from the live ingestor and L7's `started`, which the clearing below keeps, never from `done` alone.
        c = self.ops.inspect(INGESTOR)
        running = bool(c and c["status"] == "running")
        if running or self.started("L7"):
            for name in ("L7", "L8", "L9"):     # first, so L7 restarts the ingestor whatever happens below
                e = self.entry(name)
                if e:
                    e["done"] = None
            self.save()
            if running:
                self.ops.stop(INGESTOR)
                restopped = True
            statuses, problems = self.quiescence()
            if problems:
                raise StepFailed("before the retried digest: " + "; ".join(problems))
        after = self.ops.digest()
        self.state["d_after"] = after
        self.save()
        drv.write_json(os.path.join(self.run_dir("window"), "d_after.json"), after)
        if after != self.state["d_before"]:
            before = self.state["d_before"]
            diff = {"tables": {t: [before["tables"].get(t), after["tables"].get(t)]
                               for t in set(before["tables"]) | set(after["tables"])
                               if before["tables"].get(t) != after["tables"].get(t)},
                    "qdrant": before["qdrant"] != after["qdrant"], "minio": before["minio"] != after["minio"]}
            raise StepFailed("D_after differs from D_before: %s" % json.dumps(diff, sort_keys=True)[:3000])
        return {"equal": True, "restopped_ingestor": restopped}

    def l7_ingestor(self):
        c = self.ops.inspect(INGESTOR)
        if not c or c["status"] != "running":
            self.ops.start(INGESTOR)
        c = self.ops.inspect(INGESTOR)
        if not c or c["status"] != "running":
            raise StepFailed("the ingestor is not running after start")
        return {}

    def l8_topology(self):
        problems = []
        for net in Q1E_NETWORKS:
            if self.ops.network_exists(net):
                problems.append("network %s present" % net)
        for name in Q1E_CONTAINERS:
            if self.ops.inspect(name):
                problems.append("%s present" % name)
        j = self.ops.inspect(JINA_EGRESS)
        if not j or j["status"] != "running":
            problems.append("jina-egress is not running")
        api, admin = self.ops.inspect(API), self.ops.inspect(ADMIN)
        if not api or api["status"] != "running" or set(api["networks"]) != API_DEFAULT_NETWORKS:
            problems.append("api not running on its default networks: %s" % (api and sorted(api["networks"])))
        if not admin or admin["status"] != "running" or admin["network_mode"] != "container:%s" % (api or {}).get("id"):
            problems.append("admin not running in the api's namespace: %s" % (admin and admin["network_mode"]))
        ing = self.ops.inspect(INGESTOR)
        want = "running" if self.state.get("ingestor_was_running") else None
        if want and (not ing or ing["status"] != "running"):
            problems.append("the ingestor ran before the window and is not running")
        left = self.ops.standins()
        if left:
            problems.append("L14 stand-in containers left: %s" % left)
        if problems:
            raise StepFailed("topology: " + "; ".join(problems))
        rc = self.ops.probes("down", self.state_path, os.path.join(self.run_dir("window"), "probes_down.log"))
        if rc != 0:
            raise StepFailed("L14 probes down exit %d" % rc)
        left = self.ops.standins()
        if left:
            raise StepFailed("L14 probes down left stand-in containers: %s" % left)
        return {"api_networks": sorted(api["networks"])}

    def l9_smoke(self):
        rc = self.ops.lab_smoke(self.run_dir("window"))
        if rc != 0:
            raise StepFailed("lab smoke failed (exit %d)" % rc)
        return {}

    # ------------------------------------------------------------ status
    def status(self):
        if os.path.exists(self.state_path):
            with open(self.state_path, encoding="utf-8") as stream:
                self.out(stream.read())
        else:
            self.out("state.json absent (no window open)")
        topo = {n: (lambda c: c and {"status": c["status"], "networks": c["networks"], "network_mode": c["network_mode"]})(
            self.ops.inspect(n)) for n in (API, ADMIN, INGESTOR, JINA_EGRESS) + Q1E_CONTAINERS}
        topo["q1e_networks"] = {n: self.ops.network_exists(n) for n in Q1E_NETWORKS}
        self.out(json.dumps(topo, indent=1, sort_keys=True))
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Q1-e2a lab oracle window")
    parser.add_argument("command", choices=("enter", "leave", "status"))
    parser.add_argument("--run", default=None, help="run id for enter (default r<UTC timestamp>)")
    args = parser.parse_args(argv)
    window = Window(Ops())
    return {"enter": lambda: window.enter(args.run), "leave": window.leave, "status": window.status}[args.command]()


if __name__ == "__main__":
    sys.exit(main())
