"""Q1-e2a lab oracle window: crash-safety tests in a fake mode (stdlib unittest; no docker, no MySQL).

vision_sidecar/harness/q1e_lab_window.py drives every external effect through its Ops object. FakeOps keeps an
in-memory lab (containers, networks, model rows, ingestion_task statuses, digests); the conf is a real file in a
temporary directory, so the in-place writes, the sha256/mode/owner/inode assertions and the backup are the real code.
Docker's rule that a network with an attached container cannot be removed is modelled, so a wrong leave order fails.
Plan: docs/develop/audits/go_query_seam_20261008/q1e2_plan_v2.md + _v2_1.md + _v2_2.md (final leave list L1-L10)."""
import copy
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HARNESS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "harness")
sys.path.insert(0, HARNESS)
import q1e_driver as drv  # noqa: E402
import q1e_lab_window as lw  # noqa: E402

CONF_TEXT = """general:
  doc_engine: qdrant
qdrant:
  # The fork's qdrant keys (L17); REST only. The lab instance on the private network.
  host: qdrant-go
  http_port: 6333
  timeout: 60
fork_sidecar:
  query:
    workers: 1
    endpoints: ["model-egress:18080"]
    max_content_length: 1000000000
"""
# Production's rows behind RERANK_REF (step 0 item 8): the tenant's VLLM provider, its instances, the rerank model.
PROD_RERANK = {"provider": {"id": "pp", "provider_name": "VLLM"},
               "instances": [{"id": "0e95", "instance_name": "vllm-8000", "status": "active",
                              "extra": '{"base_url": "http://vllm:8000/v1"}', "keyed": "1"},
                             {"id": drv.PROD_RERANK_INSTANCE_ID, "instance_name": "default", "status": "active",
                              "extra": '{"base_url": "http://jina-reranker-m0:8000"}', "keyed": "1"}],
               "models": [{"id": drv.PROD_RERANK_MODEL_ID, "model_name": "jinaai/jina-reranker-m0",
                           "model_type": "272", "status": "active", "extra": '{"max_tokens": 3096}',
                           "instance_id": drv.PROD_RERANK_INSTANCE_ID}]}


def prod_select_fake(prod, sqls=None):
    """Answers resolve_prod_rerank's three lookups from `prod` (the SQL text selects the table)."""
    def select(sql):
        if sqls is not None:
            sqls.append(sql)
        if "FROM tenant_model_provider" in sql:
            return [dict(prod["provider"])]
        if "FROM tenant_model_instance" in sql:
            return [dict(i) for i in prod["instances"]]
        if "FROM tenant_model WHERE" in sql:
            inst = re.search(r"instance_id = '([^']+)'", sql).group(1)
            return [{k: v for k, v in m.items() if k != "instance_id"} for m in prod["models"]
                    if m["instance_id"] == inst]
        raise AssertionError(sql)
    return select


class Injected(Exception):
    pass


class FakeOps:
    def __init__(self):
        self.containers = {
            lw.API: {"id": "apiid", "status": "running", "image": "img", "network_mode": "ragflow-go-app_default",
                     "networks": {n: "172.20.0.8" for n in lw.API_DEFAULT_NETWORKS}},
            lw.ADMIN: {"id": "adminid", "status": "running", "image": "img", "network_mode": "container:apiid",
                       "networks": {}},
            lw.INGESTOR: {"id": "ingid", "status": "running", "image": "img", "network_mode": "x",
                          "networks": {"ragflow-go-lab_qdrant-go-private": "172.20.0.9"}},
            lw.JINA_EGRESS: {"id": "jid", "status": "running", "image": "alp", "network_mode": "x",
                             "networks": {"ragflow-go-lab_model-egress": "172.23.0.3"}},
        }
        self.networks = set()
        self.db = {"tenant_model_instance": {lw.DEFAULT_INSTANCE: {
                       "id": lw.DEFAULT_INSTANCE, "instance_name": "default", "provider_id": "p1", "api_key": "",
                       "status": "active", "extra": '{"base_url":"http://model-egress:18080"}', "create_time": 1,
                       "create_date": "2026-10-10 00:00:00.000", "update_time": 1,
                       "update_date": "2026-10-10 00:00:00.000"}},
                   "tenant_model_provider": {"p1": {"id": "p1", "provider_name": "HuggingFace", "tenant_id": drv.TENANT,
                                                    "create_time": 1, "create_date": None, "update_time": 1,
                                                    "update_date": None}},
                   "tenant_model": {"m1": {"id": "m1", "model_name": "jinaai/jina-embeddings-v4", "provider_id": "p1",
                                           "instance_id": lw.DEFAULT_INSTANCE, "model_type": 130, "status": "active",
                                           "extra": '{"max_tokens": 4096}'}},
                   "other": {"x": {"id": "x"}}}
        self.statuses = [{"COMPLETED": 112, "FAILED": 8, "STOPPED": 2}]   # successive task_statuses answers (last repeats)
        self.prod_idle_rc = 0
        self.prod = copy.deepcopy(PROD_RERANK)
        self.calls = []
        self.fail = {}          # op name -> number of calls to fail (raises Injected)
        self.probes_rc = {"up": 0, "down": 0}
        self.smoke_rc = 0
        self.lab_smoke_rc = 0
        self.qdrant = {"ragflow_t": 375306}
        self.on_digest = None
        self.journal_path = None
        self.standin_list = []          # leftover L14 stand-in containers
        self.standins_after_down = []   # stand-ins the down probes leave behind

    def _op(self, name, *args):
        self.calls.append((name,) + args)
        if name in ("insert", "set_extra") and self.journal_path and not os.path.exists(self.journal_path):
            raise AssertionError("a DB write before the journal was written")
        if self.fail.get(name):
            self.fail[name] -= 1
            raise Injected(name)

    # containers and networks
    def inspect(self, name):
        c = self.containers.get(name)
        return copy.deepcopy(c) if c else None

    def image_id(self, ref):
        return "sha256:app"

    def network_exists(self, name):
        return name in self.networks

    def network_rm(self, name):
        self._op("network_rm", name)
        attached = [c for c, v in self.containers.items() if name in v["networks"]]
        if attached:
            raise lw.StepFailed("network %s has active endpoints %s" % (name, attached))
        self.networks.discard(name)

    def stop(self, name):
        self._op("stop", name)
        self.containers[name]["status"] = "exited"

    def start(self, name):
        self._op("start", name)
        self.containers[name]["status"] = "running"

    def app_recreate(self, override):
        self._op("app_recreate_pre", override)
        if override and "ragflow-go-lab_q1e" not in self.networks:
            raise lw.StepFailed("network ragflow-go-lab_q1e declared as external, but could not be found")
        nets = {n: "172.20.0.8" for n in lw.API_DEFAULT_NETWORKS}
        if override:
            nets["ragflow-go-lab_q1e"] = "172.25.0.3"
        self.containers[lw.API].update(id="api%d" % len(self.calls), status="running", networks=nets)
        self.containers[lw.ADMIN].update(status="running", network_mode="container:" + self.containers[lw.API]["id"])
        self._op("app_recreate", override)

    def profile_up(self):
        self.networks |= set(lw.Q1E_NETWORKS)
        nets = {"ragflow-go-egress-q1e-model-1": {"ragflow-go-lab_q1e": "172.25.0.2", "ragflow-go-lab_q1e-egress": "172.26.0.2"},
                "ragflow-go-egress-q1e-embed-egress-1": {"ragflow-go-lab_q1e-egress": "172.26.0.3", "rf_ragflow-network": "172.18.0.30"},
                "ragflow-go-egress-q1e-rerank-egress-1": {"ragflow-go-lab_q1e-egress": "172.26.0.4", "rf_ragflow-network": "172.18.0.31"},
                "ragflow-go-egress-q1e-lab-proxy-1": {"ragflow-go-lab_qdrant-go-private": "172.20.0.20"}}
        for name, n in nets.items():
            self.containers[name] = {"id": name, "status": "running", "image": "img", "network_mode": "x", "networks": n}
        self._op("profile_up")

    def profile_rm(self):
        self._op("profile_rm")
        for name in lw.Q1E_CONTAINERS:
            self.containers.pop(name, None)

    def server_state(self, server):
        name = drv.SERVERS[server]["container"]
        if name not in self.containers:
            return None
        classes = ("qdrant",) if server == "proxy" else drv.MODEL_CLASSES
        return {"config": {c: {"mode": "off"} for c in classes}}

    # lab MySQL
    def row_json(self, table, row_id):
        row = self.db.get(table, {}).get(row_id)
        return copy.deepcopy(row) if row else None

    def provider_row(self, tenant, name):
        for row in self.db["tenant_model_provider"].values():
            if row["tenant_id"] == tenant and row["provider_name"] == name:
                return copy.deepcopy(row)
        return None

    def task_statuses(self):
        self.calls.append(("task_statuses",))
        return dict(self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0])

    def insert(self, table, row):
        self._op("insert", table)
        if row["id"] in self.db[table]:
            raise lw.StepFailed("duplicate key")
        if table == "tenant_model_provider" and self.provider_row(row["tenant_id"], row["provider_name"]):
            raise lw.StepFailed("duplicate provider (unique tenant_id + provider_name)")
        self.db[table][row["id"]] = dict(row)

    def set_extra(self, table, row_id, extra):
        self._op("set_extra", table, row_id)
        self.db[table][row_id]["extra"] = extra

    def delete(self, table, ids):
        self._op("delete", table, tuple(ids))
        for i in ids:
            self.db[table].pop(i, None)

    def dump(self, path):
        self._op("dump", path)
        with open(path, "x") as stream:
            stream.write("-- Dump completed\n")
        return {"path": path, "bytes": 18, "sha256": "x"}

    def digest(self):
        self._op("digest")
        if self.on_digest:
            self.on_digest()
        if self.containers[lw.INGESTOR]["status"] == "running":   # a running ingestor writes while D is read
            self.qdrant["ragflow_t"] += 1
        return json.loads(json.dumps({"tables": self.db, "qdrant": self.qdrant, "minio": {"objects": 1}}, sort_keys=True))

    # production
    def prod_idle(self):
        self.calls.append(("prod_idle",))
        return self.prod_idle_rc, '{"check":"prod_idle","active":%d}' % (0 if self.prod_idle_rc == 0 else 11)

    def prod_select(self, sql):
        self.calls.append(("prod_select",))
        return prod_select_fake(self.prod)(sql)

    def lab_vllm_instances(self, tenant):
        providers = {r["id"] for r in self.db["tenant_model_provider"].values()
                     if r["tenant_id"] == tenant and r["provider_name"] == "VLLM"}
        return [(r["instance_name"], r["id"]) for r in self.db["tenant_model_instance"].values()
                if r["provider_id"] in providers]

    # helpers
    def probes(self, phase, state_path, log_path):
        self._op("probes", phase)
        with open(log_path, "w") as stream:
            stream.write("fake probes %s\n" % phase)
        if phase == "down":
            self.standin_list += self.standins_after_down
        return self.probes_rc[phase]

    def standins(self):
        return list(self.standin_list)

    def smoke(self, run, out_dir):
        self._op("smoke", run)
        return self.smoke_rc

    def lab_smoke(self, out_dir):
        self._op("lab_smoke")
        return self.lab_smoke_rc


class WindowTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="q1e-window-test-")
        self.conf = os.path.join(self.tmp, "service_conf.go-lab.yaml")
        with open(self.conf, "w") as stream:
            stream.write(CONF_TEXT)
        os.chmod(self.conf, 0o640)
        for d in ("state", "evidence", "backup", "stores"):
            os.makedirs(os.path.join(self.tmp, d))
        self.ops = FakeOps()
        self.initial_db = copy.deepcopy(self.ops.db)
        self.initial_sha = lw.sha256_file(self.conf)
        self.initial_inode = os.stat(self.conf).st_ino
        self.lines = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def window(self):
        w = lw.Window(self.ops, state_dir=os.path.join(self.tmp, "state"), conf=self.conf,
                      evidence=os.path.join(self.tmp, "evidence"), backup_dir=os.path.join(self.tmp, "backup"),
                      owner=(os.getuid(), os.getgid()), out=self.lines.append)
        w.store_root = os.path.join(self.tmp, "stores")
        w.index_path = os.path.join(self.tmp, "blocks.json")
        self.ops.journal_path = w.journal_path
        w.ready_budget = 1
        return w

    @property
    def state_path(self):
        return os.path.join(self.tmp, "state", "state.json")

    def calls(self, name):
        return [c for c in self.ops.calls if c[0] == name]

    def index(self, call):
        return self.ops.calls.index(call)

    def assertRestored(self):
        self.assertFalse(os.path.exists(self.state_path), self.lines)
        self.assertEqual(lw.sha256_file(self.conf), self.initial_sha)
        st = os.stat(self.conf)
        self.assertEqual((st.st_ino, st.st_mode & 0o7777), (self.initial_inode, 0o640))
        self.assertEqual(self.ops.db, self.initial_db)
        self.assertEqual(self.ops.containers[lw.INGESTOR]["status"], "running")
        self.assertEqual(self.ops.containers[lw.JINA_EGRESS]["status"], "running")
        self.assertEqual(self.ops.networks, set())
        self.assertFalse(any(n in self.ops.containers for n in lw.Q1E_CONTAINERS))
        self.assertEqual(set(self.ops.containers[lw.API]["networks"]), lw.API_DEFAULT_NETWORKS)


class EnterLeaveTests(WindowTestBase):
    def test_full_enter_then_leave_restores_everything_in_the_final_order(self):
        w = self.window()
        self.assertEqual(w.enter("rtest1"), 0, self.lines)
        with open(self.state_path) as stream:
            state = json.load(stream)
        self.assertTrue(state["entered"])
        self.assertEqual([e["step"] for e in state["log"]], list(lw.ENTER_STEPS))
        self.assertTrue(all(e["started"] and e["done"] for e in state["log"]))
        self.assertEqual(drv.entered_run(state), "rtest1")
        with open(self.conf) as stream:
            conf = stream.read()
        self.assertIn("  host: q1e-lab-proxy\n", conf)
        self.assertIn('endpoints: ["model-egress:18080", "q1e-model:18101", "q1e-model:18102"]', conf)
        self.assertEqual(os.stat(self.conf).st_ino, self.initial_inode)
        self.assertEqual(json.loads(self.ops.db["tenant_model_instance"][lw.DEFAULT_INSTANCE]["extra"])["base_url"],
                         "http://q1e-model:18101")
        models = [r for r in self.ops.db["tenant_model"].values() if r["model_type"] == 16]
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["model_name"], "jinaai/jina-reranker-m0")
        self.assertEqual(json.loads(models[0]["extra"]), {"max_tokens": 3096})
        inst = self.ops.db["tenant_model_instance"][models[0]["instance_id"]]
        self.assertEqual((inst["instance_name"], json.loads(inst["extra"])), ("default", {"base_url": lw.LAB_RERANK_BASE}))
        self.assertEqual(self.ops.containers[lw.INGESTOR]["status"], "exited")
        self.assertEqual(w.leave(), 0, self.lines)
        self.assertRestored()
        # final order: L1 db, L2 conf, L3 api recreate (detaches the api), L4 rm, L5 network rm, L6 D, L7 ingestor
        recreate_default = self.index(("app_recreate", False))
        self.assertLess(self.index(("delete", "tenant_model", tuple(m["id"] for m in models))), recreate_default)
        self.assertLess(recreate_default, self.index(("profile_rm",)))
        self.assertLess(self.index(("profile_rm",)), self.index(("network_rm", "ragflow-go-lab_q1e")))
        digests = [i for i, c in enumerate(self.ops.calls) if c[0] == "digest"]
        self.assertLess(self.index(("network_rm", "ragflow-go-lab_q1e-egress")), digests[-1])
        self.assertLess(digests[-1], self.index(("start", lw.INGESTOR)))
        self.assertLess(self.index(("start", lw.INGESTOR)), self.index(("probes", "down")))
        self.assertLess(self.index(("probes", "down")), self.index(("lab_smoke",)))
        archived = os.path.join(self.tmp, "state", "runs", "rtest1", "state.json")
        with open(archived) as stream:
            steps = [e["step"] for e in json.load(stream)["log"]]
        self.assertEqual(steps[len(lw.ENTER_STEPS):], ["L%d" % i for i in range(1, 11)])

    def test_a_second_enter_refuses_and_touches_nothing(self):
        w = self.window()
        self.assertEqual(w.enter("rtest2"), 0)
        before = list(self.ops.calls)
        self.assertEqual(self.window().enter("rtest3"), 2)
        self.assertEqual(self.ops.calls, before)
        self.assertEqual(self.window().leave(), 0, self.lines)
        self.assertRestored()

    def test_leave_with_no_window_is_a_no_op(self):
        self.assertEqual(self.window().leave(), 0)
        self.assertEqual(self.ops.calls, [])

    def test_leave_after_an_early_refusal_skips_every_undo_and_removes_state(self):
        self.ops.prod_idle_rc = 3
        w = self.window()
        self.assertEqual(w.enter("rtest4"), 1)
        self.assertTrue(os.path.exists(self.state_path))
        self.assertEqual(self.calls("stop"), [])
        self.assertEqual(self.window().leave(), 0, self.lines)
        self.assertRestored()
        for name in ("app_recreate", "profile_rm", "network_rm", "delete", "start", "digest"):
            self.assertEqual(self.calls(name), [], name)
        self.assertEqual(len(self.calls("lab_smoke")), 1)
        self.assertEqual(self.calls("probes"), [("probes", "down")])

    def test_leave_after_a_refusal_once_the_ingestor_stopped_restarts_it_and_removes_state(self):
        # NEW-1: quiescence fails after the stop; no D_before exists; L6 is skipped, L7 still starts the ingestor
        self.ops.statuses = [{"COMPLETED": 1}, {"COMPLETED": 1, "RUNNING": 1}]
        self.assertEqual(self.window().enter("rtest5"), 1)
        self.assertEqual(self.ops.containers[lw.INGESTOR]["status"], "exited")
        self.assertEqual(self.window().leave(), 0, self.lines)
        self.assertRestored()
        self.assertEqual(self.calls("digest"), [])
        self.assertEqual(len(self.calls("start")), 1)

    def test_leave_after_a_failed_dump_restarts_the_ingestor(self):
        self.ops.fail["dump"] = 1
        self.assertEqual(self.window().enter("rtest6"), 1)
        self.assertEqual(self.window().leave(), 0, self.lines)
        self.assertRestored()
        self.assertEqual(len(self.calls("start")), 1)

    def test_leave_after_a_failure_at_each_later_step_restores(self):
        cases = {"db_change": None,            # the third insert (tenant_model) fails: see below
                 "profile_start": lambda o: o.fail.__setitem__("profile_up", 1),
                 "api_recreate": lambda o: o.fail.__setitem__("app_recreate", 1),  # after the api joined q1e
                 "probes_up": lambda o: o.probes_rc.__setitem__("up", 1),
                 "smoke": lambda o: setattr(o, "smoke_rc", 1)}
        for step, inject in cases.items():
            with self.subTest(step=step):
                self.tearDown()
                self.setUp()
                if step == "db_change":
                    original = self.ops.insert
                    count = {"n": 0}

                    def insert(table, row, original=original, count=count):
                        count["n"] += 1
                        if count["n"] == 3:          # the tenant_model insert: the update and two inserts are in
                            raise Injected("insert")
                        return original(table, row)
                    self.ops.insert = insert
                else:
                    inject(self.ops)
                self.assertEqual(self.window().enter("rt" + step.replace("_", "")), 1, self.lines)
                with open(self.state_path) as stream:
                    self.assertEqual(json.load(stream)["enter_failed"]["step"], step)
                self.assertEqual(self.window().leave(), 0, self.lines)
                self.assertRestored()

    def test_a_crash_inside_the_conf_write_is_restored_from_the_backup(self):
        original = lw.write_in_place
        calls = {"n": 0}

        def torn(path, data):
            calls["n"] += 1
            if calls["n"] == 1:          # the window conf: half written, then the process dies
                with open(path, "r+b") as stream:
                    stream.seek(0)
                    stream.write(data[: len(data) // 2])
                    stream.truncate()
                raise Injected("crash in write_in_place")
            return original(path, data)
        lw.write_in_place = torn
        try:
            self.assertEqual(self.window().enter("rtorn"), 1)
            self.assertNotEqual(lw.sha256_file(self.conf), self.initial_sha)
            self.assertEqual(self.window().leave(), 0, self.lines)
        finally:
            lw.write_in_place = original
        self.assertRestored()

    def test_a_partial_conf_backup_is_deleted_and_the_conf_left_untouched(self):
        # conf_backup started but not done (its sha check fails: the conf changed after enter began)
        def edit():
            with open(self.conf, "a") as stream:
                stream.write("# edited by someone else\n")
        self.ops.on_digest = edit
        self.assertEqual(self.window().enter("rpartial"), 1)
        edited = lw.sha256_file(self.conf)
        bak = self.conf + ".bak-rpartial-q1e"
        self.assertTrue(os.path.exists(bak))
        self.ops.on_digest = None
        self.assertEqual(self.window().leave(), 0, self.lines)
        self.assertFalse(os.path.exists(bak))
        self.assertEqual(lw.sha256_file(self.conf), edited)      # never overwritten by the window
        self.assertEqual(self.calls("app_recreate"), [])
        self.assertFalse(os.path.exists(self.state_path))
        self.assertEqual(self.ops.containers[lw.INGESTOR]["status"], "running")

    def test_conf_restore_checks_the_backup_before_truncating(self):
        self.assertEqual(self.window().enter("rbak"), 0)
        window_sha = lw.sha256_file(self.conf)
        with open(self.conf + ".bak-rbak-q1e", "a") as stream:
            stream.write("corrupt\n")
        self.assertEqual(self.window().leave(), 1)
        self.assertEqual(lw.sha256_file(self.conf), window_sha)      # not truncated
        self.assertTrue(os.path.exists(self.state_path))
        self.assertEqual(self.calls("app_recreate"), [("app_recreate", True)])

    def test_each_active_status_refuses_enter_before_the_ingestor_stops(self):
        for status in ("CREATED", "SCHEDULED", "RUNNING", "STOPPING"):   # internal/common/constants.go ActiveTaskStatuses
            with self.subTest(status=status):
                self.tearDown()
                self.setUp()
                self.ops.statuses = [{"COMPLETED": 3, status: 1}]
                self.assertEqual(self.window().enter("ract"), 1)
                with open(self.state_path) as stream:
                    failed = json.load(stream)["enter_failed"]
                self.assertEqual(failed["step"], "preconditions")
                self.assertIn(status, failed["error"])
                self.assertEqual(self.calls("stop"), [])
                self.assertEqual(self.window().leave(), 0)
                self.assertRestored()

    def test_an_unknown_status_refuses_enter(self):
        self.ops.statuses = [{"COMPLETED": 3, "CANCELLED": 1}]
        self.assertEqual(self.window().enter("runk"), 1)
        with open(self.state_path) as stream:
            self.assertIn("unknown ingestion_task status values ['CANCELLED']", json.load(stream)["enter_failed"]["error"])
        self.assertEqual(self.calls("stop"), [])
        self.assertEqual(self.window().leave(), 0)
        self.assertRestored()

    def test_a_reranker_that_differs_from_production_refuses_enter(self):
        def runtime_not_mirrored():
            # a production key the mirror does not copy: the planned lab config differs (runtime_model_name)
            self.ops.prod["models"][0]["extra"] = '{"max_tokens": 3096, "runtime_model_name": "served-m0"}'
            lw.MODEL_EXTRA_KEYS = ("max_tokens",)

        def other_factory():
            self.ops.prod["provider"]["provider_name"] = "OpenAI-API-Compatible"   # the fork's llm_factory
        orig = lw.MODEL_EXTRA_KEYS
        for case, change, field in (("runtime", runtime_not_mirrored, "runtime_model_name"),
                                    ("factory", other_factory, "llm_factory")):
            with self.subTest(case=case):
                self.setUp()
                change()
                try:
                    self.assertEqual(self.window().enter("rkey"), 1)
                finally:
                    lw.MODEL_EXTRA_KEYS = orig
                with open(self.state_path) as stream:
                    error = json.load(stream)["enter_failed"]["error"]
                self.assertIn("pre-P1 check", error)
                self.assertIn(field, error)
                self.assertEqual(self.calls("insert"), [])
                self.assertEqual(self.window().leave(), 0)
                self.assertRestored()
                self.tearDown()

    def test_every_buildconfig_extra_key_is_mirrored_and_the_check_passes(self):
        self.ops.prod["models"][0]["extra"] = '{"max_tokens": 2048, "runtime_model_name": "served-m0", "profile": "p1"}'
        self.ops.prod["instances"][1]["extra"] = ('{"base_url": "http://jina-reranker-m0:8000", '
                                                  '"runtime_model_name": "inst-rt", "profile": "ip"}')
        w = self.window()
        self.assertEqual(w.enter("rmirror"), 0, self.lines)
        model = [r for r in self.ops.db["tenant_model"].values() if r["model_type"] == 16][0]
        inst = self.ops.db["tenant_model_instance"][model["instance_id"]]
        self.assertEqual(json.loads(model["extra"]), {"max_tokens": 2048, "runtime_model_name": "served-m0",
                                                      "profile": "p1"})
        self.assertEqual(json.loads(inst["extra"]), {"runtime_model_name": "inst-rt", "profile": "ip",
                                                     "base_url": lw.LAB_RERANK_BASE})
        with open(os.path.join(self.tmp, "evidence", "rmirror", "window", "pre_p1_check.json")) as stream:
            check = json.load(stream)
        self.assertEqual(check["diffs"], {})
        self.assertEqual((check["served"]["profile"], check["production"]["profile"]), ("p1", "p1"))
        self.assertEqual(check["deviation_needs_key"], {"lab": False, "production": True})
        self.assertEqual(self.window().leave(), 0, self.lines)
        self.assertRestored()

    def test_an_existing_default_vllm_instance_refuses_enter(self):
        self.ops.db["tenant_model_provider"]["pv"] = {"id": "pv", "provider_name": "VLLM", "tenant_id": drv.TENANT,
                                                      "create_time": 2, "create_date": None, "update_time": 2,
                                                      "update_date": None}
        self.ops.db["tenant_model_instance"]["iv"] = {"id": "iv", "instance_name": "default", "provider_id": "pv",
                                                      "api_key": "", "status": "active", "extra": "{}"}
        self.initial_db = copy.deepcopy(self.ops.db)
        self.assertEqual(self.window().enter("rguard"), 1)
        with open(self.state_path) as stream:
            failed = json.load(stream)["enter_failed"]
        self.assertEqual(failed["step"], "preconditions")
        self.assertIn("already has an instance named 'default'", failed["error"])
        self.assertEqual(self.calls("insert"), [])
        self.assertEqual(self.window().leave(), 0)
        self.assertRestored()

    def test_db_change_rereads_the_default_guard_right_before_it_inserts(self):     # v2.3 finding 13
        calls = []
        original = self.ops.lab_vllm_instances

        def appears_later(tenant):
            calls.append(tenant)
            return [("default", "late")] if len(calls) > 1 else original(tenant)
        self.ops.lab_vllm_instances = appears_later
        self.assertEqual(self.window().enter("rlate"), 1)
        with open(self.state_path) as stream:
            state = json.load(stream)
        self.assertEqual(state["enter_failed"]["step"], "db_change")
        self.assertEqual(self.calls("insert"), [])
        self.assertEqual(self.calls("set_extra"), [])
        self.assertEqual(self.window().leave(), 0)
        self.assertRestored()

    def test_a_production_lookup_that_does_not_land_on_the_measured_rows_refuses_enter(self):
        for case, change in (("other model", lambda p: p["models"][0].update(id="2c38zzzz")),
                             ("two default instances", lambda p: p["instances"].append(dict(p["instances"][1],
                                                                                            id="dup"))),
                             ("no rerank bit", lambda p: p["models"][0].update(model_type="2"))):
            with self.subTest(case=case):
                self.setUp()
                change(self.ops.prod)
                self.assertEqual(self.window().enter("rland"), 1)
                with open(self.state_path) as stream:
                    self.assertIn("production", json.load(stream)["enter_failed"]["error"])
                self.assertEqual(self.calls("insert"), [])
                self.assertEqual(self.window().leave(), 0)
                self.tearDown()

    def test_the_single_active_default_fallback_is_recorded(self):
        prod = copy.deepcopy(PROD_RERANK)
        prod["instances"] = [dict(prod["instances"][1], instance_name="rerank-8000")]
        resolved = lw.resolve_prod_rerank(prod_select_fake(prod))
        self.assertTrue(resolved["default_fallback"])
        two = copy.deepcopy(prod)
        two["instances"].append(dict(prod["instances"][0], id="other", instance_name="rerank-9000"))
        with self.assertRaises(lw.StepFailed):                    # the fallback needs exactly one active instance
            lw.resolve_prod_rerank(prod_select_fake(two))
        self.assertFalse(lw.resolve_prod_rerank(prod_select_fake(PROD_RERANK))["default_fallback"])

    def test_the_run_stores_of_every_block_of_the_run_refuse_enter(self):
        index = {"runs": {"rst": {"rundir": "/x", "proof": "PSY"}},
                 "blocks": {"psy": {"run": "rst", "cases": ["k"], "labels": {k: "PSY" for k in drv.BLOCK_KINDS}},
                            "other": {"run": "rzz", "cases": ["j"], "labels": {k: "OT" for k in drv.BLOCK_KINDS}}}}
        with open(os.path.join(self.tmp, "blocks.json"), "w") as stream:
            json.dump(index, stream)
        os.makedirs(os.path.join(self.tmp, "stores", "MPSY.rst"))
        self.assertEqual(self.window().enter("rst"), 1)
        with open(self.state_path) as stream:
            state = json.load(stream)
        self.assertIn("store MPSY.rst exists", state["enter_failed"]["error"])
        self.assertEqual(self.window().leave(), 0)
        w = self.window()
        w.state = {"run": "rst"}
        self.assertEqual(w.run_stores(), ["SMOKEL.rst", "SMOKEM.rst", "LPSY.rst", "MPSY.rst"])

    def test_an_existing_vllm_provider_is_reused_and_never_inserted_or_deleted(self):
        self.ops.db["tenant_model_provider"]["pv"] = {"id": "pv", "provider_name": "VLLM", "tenant_id": drv.TENANT,
                                                      "create_time": 2, "create_date": None, "update_time": 2,
                                                      "update_date": None}
        self.initial_db = copy.deepcopy(self.ops.db)
        self.assertEqual(self.window().enter("rreuse"), 0, self.lines)
        self.assertNotIn(("insert", "tenant_model_provider"), self.ops.calls)
        inst = [r for r in self.ops.db["tenant_model_instance"].values()
                if r["instance_name"] == drv.RERANK_INSTANCE and r["id"] != lw.DEFAULT_INSTANCE]
        self.assertEqual([r["provider_id"] for r in inst], ["pv"])
        self.assertEqual(self.window().leave(), 0, self.lines)
        self.assertRestored()
        self.assertFalse(any(c[0] == "delete" and c[1] == "tenant_model_provider" for c in self.ops.calls))

    def test_a_d_mismatch_keeps_state_but_still_starts_the_ingestor(self):
        self.assertEqual(self.window().enter("rdiff"), 0)
        self.ops.qdrant["ragflow_t"] += 1
        self.assertEqual(self.window().leave(), 1)
        self.assertTrue(os.path.exists(self.state_path))
        self.assertEqual(self.ops.containers[lw.INGESTOR]["status"], "running")
        with open(self.state_path) as stream:
            log = {e["step"]: e for e in json.load(stream)["log"]}
        self.assertIn("error", log["L6"])
        self.assertTrue(log["L7"]["done"] and log["L8"]["done"] and log["L9"]["done"])
        self.assertNotIn("L10", log)

    def test_leave_resumes_after_a_failed_step_without_repeating_done_steps(self):
        self.assertEqual(self.window().enter("rresume"), 0)
        self.ops.fail["network_rm"] = 1
        self.assertEqual(self.window().leave(), 1)
        self.assertTrue(os.path.exists(self.state_path))
        self.assertEqual(self.ops.containers[lw.INGESTOR]["status"], "exited")    # L7 not reached
        recreates = len(self.calls("app_recreate"))
        self.assertEqual(self.window().leave(), 0, self.lines)
        self.assertEqual(len(self.calls("app_recreate")), recreates)            # L3 not repeated
        self.assertRestored()

    def test_l3_runs_when_only_conf_change_started(self):
        # report item 12: the conf changed, the api was never recreated with the override; L3 still recreates it
        self.ops.fail["profile_up"] = 1
        self.assertEqual(self.window().enter("rconf"), 1)
        with open(self.state_path) as stream:
            state = json.load(stream)
        w = self.window()
        w.state = state
        self.assertTrue(w.done("conf_change"))
        self.assertFalse(w.started("api_recreate"))
        self.assertEqual(self.window().leave(), 0, self.lines)
        self.assertEqual(self.calls("app_recreate"), [("app_recreate", False)])
        self.assertRestored()

    def test_an_existing_backup_of_the_run_refuses_enter_and_is_kept(self):
        # finding 11: an earlier run with the same id died after conf_backup; its backup is never deleted
        bak = self.conf + ".bak-rbakx-q1e"
        with open(bak, "w") as stream:
            stream.write("earlier backup\n")
        self.assertEqual(self.window().enter("rbakx"), 1)
        with open(self.state_path) as stream:
            failed = json.load(stream)["enter_failed"]
        self.assertEqual(failed["step"], "preconditions")
        self.assertIn("conf backup", failed["error"])
        self.assertEqual(self.window().leave(), 0, self.lines)
        with open(bak) as stream:
            self.assertEqual(stream.read(), "earlier backup\n")

    def test_a_retried_l6_stops_the_ingestor_again_and_restarts_it(self):
        # finding 7: the first leave's L6 fails, L7 starts the ingestor; the retry must not digest with it running
        self.assertEqual(self.window().enter("rretry"), 0)
        self.ops.qdrant["ragflow_t"] += 1
        self.assertEqual(self.window().leave(), 1)
        self.assertEqual(self.ops.containers[lw.INGESTOR]["status"], "running")
        self.ops.qdrant["ragflow_t"] -= 1                    # the cause is fixed by hand
        mark = len(self.ops.calls)
        self.assertEqual(self.window().leave(), 0, self.lines)
        retry = self.ops.calls[mark:]
        self.assertLess(retry.index(("stop", lw.INGESTOR)), retry.index(("digest",)))
        self.assertLess(retry.index(("digest",)), retry.index(("start", lw.INGESTOR)))
        self.assertRestored()

    def test_a_retried_l6_that_fails_quiescence_still_restarts_the_ingestor(self):
        # the re-stop strands a task: L6 fails before its digest, and L7 must still start the ingestor again
        self.assertEqual(self.window().enter("rretry2"), 0)
        self.ops.qdrant["ragflow_t"] += 1
        self.assertEqual(self.window().leave(), 1)
        self.ops.statuses = [{"COMPLETED": 1, "RUNNING": 1}]
        mark = len(self.ops.calls)
        self.assertEqual(self.window().leave(), 1)
        retry = self.ops.calls[mark:]
        self.assertLess(retry.index(("stop", lw.INGESTOR)), retry.index(("start", lw.INGESTOR)))
        self.assertNotIn(("digest",), retry)
        self.assertEqual(self.ops.containers[lw.INGESTOR]["status"], "running")
        with open(self.state_path) as stream:
            log = {e["step"]: e for e in json.load(stream)["log"]}
        self.assertIn("before the retried digest", log["L6"]["error"])
        self.assertTrue(log["L7"]["done"])

    def test_an_l6_retry_after_l7_lost_its_done_flag_still_stops_the_ingestor(self):
        # review fix1 C: L7 started the ingestor but is not done (a failed post-start inspect, or a retry that died
        # after clearing L7-L9 and before its stop); the next L6 must still stop it before digesting
        self.assertEqual(self.window().enter("rlost"), 0)
        self.ops.qdrant["ragflow_t"] += 1
        self.assertEqual(self.window().leave(), 1)
        with open(self.state_path) as stream:
            st = json.load(stream)
        for e in st["log"]:
            if e["step"] in ("L7", "L8", "L9"):
                e["done"] = None
        with open(self.state_path, "w") as stream:
            json.dump(st, stream)
        self.assertEqual(self.ops.containers[lw.INGESTOR]["status"], "running")
        self.ops.qdrant["ragflow_t"] -= 1
        mark = len(self.ops.calls)
        self.assertEqual(self.window().leave(), 0, self.lines)
        retry = self.ops.calls[mark:]
        self.assertLess(retry.index(("stop", lw.INGESTOR)), retry.index(("digest",)))
        self.assertLess(retry.index(("digest",)), retry.index(("start", lw.INGESTOR)))
        self.assertRestored()

    def test_a_leftover_standin_fails_l8_before_the_probes(self):
        # finding 6: a stand-in left by a killed probes run
        self.assertEqual(self.window().enter("rstand"), 0)
        self.ops.standin_list = ["q1e-l14-standin-4242"]
        self.assertEqual(self.window().leave(), 1)
        with open(self.state_path) as stream:
            log = {e["step"]: e for e in json.load(stream)["log"]}
        self.assertIn("topology:", log["L8"]["error"])
        self.assertIn("q1e-l14-standin-4242", log["L8"]["error"])
        self.assertEqual(self.calls("probes"), [("probes", "up")])

    def test_a_standin_left_by_the_down_probes_fails_l8(self):
        self.assertEqual(self.window().enter("rstand2"), 0)
        self.ops.standins_after_down = ["q1e-l14-standin-77"]
        self.assertEqual(self.window().leave(), 1)
        with open(self.state_path) as stream:
            log = {e["step"]: e for e in json.load(stream)["log"]}
        self.assertIn("probes down left stand-in containers", log["L8"]["error"])

    def test_l10_makes_the_archive_durable_before_removing_state(self):
        # finding 13: the archived record is fsynced (file and directory) while state.json still exists
        seen = []
        original = lw.fsync_dir

        def recording(path):
            seen.append((path, os.path.exists(self.state_path)))
            return original(path)
        self.assertEqual(self.window().enter("rdur"), 0)
        lw.fsync_dir = recording
        try:
            self.assertEqual(self.window().leave(), 0, self.lines)
        finally:
            lw.fsync_dir = original
        archive = os.path.join(self.tmp, "state", "runs", "rdur")
        self.assertIn((archive, True), seen)
        self.assertRestored()

    def test_jina_egress_keeps_running_and_a_stopped_jina_egress_fails_l8(self):
        self.assertEqual(self.window().enter("rjina"), 0)
        self.ops.containers[lw.JINA_EGRESS]["status"] = "exited"
        self.assertEqual(self.window().leave(), 1)
        with open(self.state_path) as stream:
            log = {e["step"]: e for e in json.load(stream)["log"]}
        self.assertIn("jina-egress is not running", log["L8"]["error"])


class RealOpsTests(unittest.TestCase):
    """lw.Ops with its subprocess layer replaced: no docker, no MySQL."""

    def ops(self, answers):
        ops = lw.Ops()
        ops.calls = []

        def sh(argv, timeout=120, stdin=None, check=False):
            ops.calls.append(list(argv))
            return answers.pop(0)
        ops.sh = sh
        return ops

    def test_inspect_is_tri_state(self):
        # finding 3: only docker's "absent" answer is absence; a timeout or a daemon error fails the step
        doc = [{"Id": "i", "State": {"Status": "running"}, "Image": "img", "HostConfig": {"NetworkMode": "m"},
                "NetworkSettings": {"Networks": {"n": {"IPAddress": "1.2.3.4"}}}}]
        self.assertEqual(self.ops([(0, json.dumps(doc), "")]).inspect("c")["networks"], {"n": "1.2.3.4"})
        self.assertIsNone(self.ops([(1, "[]\n", "Error response from daemon: No such container: c\n")]).inspect("c"))
        for answer in ((124, "", ""), (1, "", "Cannot connect to the Docker daemon at unix:///var/run/docker.sock")):
            with self.subTest(answer=answer):
                with self.assertRaises(lw.StepFailed):
                    self.ops([answer]).inspect("c")

    def test_network_exists_is_tri_state(self):
        self.assertTrue(self.ops([(0, "[{}]", "")]).network_exists("n"))
        self.assertFalse(self.ops([(1, "[]\n", "Error response from daemon: network n not found\n")]).network_exists("n"))
        for answer in ((124, "", ""), (1, "", "permission denied while trying to connect to the Docker daemon")):
            with self.subTest(answer=answer):
                with self.assertRaises(lw.StepFailed):
                    self.ops([answer]).network_exists("n")

    def test_standins_lists_only_prefixed_names_and_fails_on_a_docker_error(self):
        ops = self.ops([(0, "q1e-l14-standin-12\nother-standin\n", "")])
        self.assertEqual(ops.standins(), ["q1e-l14-standin-12"])
        self.assertIn("name=^q1e-l14-standin-", ops.calls[0])
        with self.assertRaises(lw.StepFailed):
            self.ops([(124, "", "")]).standins()

    def test_the_dump_password_never_reaches_an_argv(self):
        # finding 2: mysqldump reads the root password from MYSQL_PWD
        seen = []

        def run(argv, stdout=None, timeout=None):
            seen.append(argv)
            stdout.write(b"-- Dump completed on 2026-10-12\n")
            return subprocess.CompletedProcess(argv, 0)
        original = lw.subprocess.run
        tmp = tempfile.mkdtemp(prefix="q1e-dump-test-")
        lw.subprocess.run = run
        try:
            lw.Ops().dump(os.path.join(tmp, "d.sql"))
        finally:
            lw.subprocess.run = original
            shutil.rmtree(tmp, ignore_errors=True)
        script = seen[0][-1]
        self.assertIn('MYSQL_PWD="$(cat "$MYSQL_ROOT_PASSWORD_FILE")" exec mysqldump', script)
        self.assertIsNone(re.search(r"(^|\s)-p", script), script)

    def test_the_column_list_query_runs_with_the_raised_group_concat_limit(self):
        # finding 8: SET and GROUP_CONCAT in one mysql session
        sent = []
        ops = lw.Ops()

        def lab_sql(sql, timeout=300):
            sent.append(sql)
            if "information_schema.tables" in sql:
                return ["t1"]
            if "GROUP_CONCAT" in sql:
                return ["t1\t`id`,`name`"]
            return ["t1\t3\t12345"]
        ops.lab_sql = lab_sql
        ops.qdrant_counts = lambda: {}
        original = lw.minio_digest
        lw.minio_digest = lambda: {"objects": 0}
        try:
            self.assertEqual(ops.digest()["tables"], {"t1": [3, "12345"]})
        finally:
            lw.minio_digest = original
        concat = [q for q in sent if "GROUP_CONCAT" in q]
        self.assertEqual(len(concat), 1)
        self.assertTrue(concat[0].startswith("SET SESSION group_concat_max_len = 1048576;\n"), concat[0])

    def test_minio_digest_fails_on_a_missing_root_or_an_unreadable_directory(self):
        # finding 9
        tmp = tempfile.mkdtemp(prefix="q1e-minio-test-")
        try:
            with self.assertRaises(lw.StepFailed):
                lw.minio_digest(os.path.join(tmp, "absent"))
            os.makedirs(os.path.join(tmp, "b", "o1"))
            with open(os.path.join(tmp, "b", "o1", "xl.meta"), "w") as stream:
                stream.write("x")
            self.assertEqual(lw.minio_digest(os.path.join(tmp, "b"))["objects"], 1)
            if os.geteuid() != 0:
                locked = os.path.join(tmp, "b", "locked")
                os.makedirs(locked)
                os.chmod(locked, 0)
                try:
                    with self.assertRaises(lw.StepFailed):
                        lw.minio_digest(os.path.join(tmp, "b"))
                finally:
                    os.chmod(locked, 0o700)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


STUB_PROD_RO = r"""#!/bin/bash
printf 'ARGV %s\n' "$*" >> "$STUB_LOG"
case "$*" in
  *"exec ragflow_test"*) echo stub-password;;
  *"exec -i rf-mysql-1"*) cat > /dev/null
     printf 'active\tstale_known\tnull_update_time\tnull_progress\ttotal\tro\n0\t11\t0\t0\t100\t1\n';;
esac
exit 0
"""


class ScriptStubBase(unittest.TestCase):
    """Runs a harness shell script with a stub `docker` first on PATH (records its argv; never the real docker)."""

    stub = ""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="q1e-script-test-")
        os.makedirs(os.path.join(self.tmp, "bin"))
        docker = os.path.join(self.tmp, "bin", "docker")
        with open(docker, "w") as stream:
            stream.write(self.stub)
        os.chmod(docker, stat.S_IRWXU)
        self.log = os.path.join(self.tmp, "docker.log")
        self.env = dict(os.environ, PATH=os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"],
                        STUB_LOG=self.log)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def script(self, name, args, env=None, timeout=None):
        argv = (["timeout", "-s", "TERM", str(timeout)] if timeout else []) + ["bash", os.path.join(HARNESS, name)] + args
        return subprocess.run(argv, capture_output=True, text=True, env=dict(self.env, **(env or {})), timeout=120)

    def docker_calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as stream:
            return [line for line in stream.read().splitlines() if line.startswith("ARGV ")]


class ProdRoGuardTests(ScriptStubBase):
    """q1e_prod_ro.sh check() (finding 1) and the idle statement (finding 10), against a stub docker."""

    stub = STUB_PROD_RO

    def test_non_read_statements_are_refused_before_any_docker_call(self):
        for q in ("select 1 \\! id", "SELECT 1 \\. /tmp/x.sql", "select 1 into outfile '/tmp/x'",
                  "SELECT * FROM task INTO\n  DUMPFILE '/tmp/x'", "select 1; select 2", "update task set x = 1",
                  "select * from task for update", "select get_lock('x', 1)",
                  "select 1 into/**/outfile '/tmp/x'", "select 1 into/*!*/outfile '/tmp/x'",
                  "select * from task for/**/update", "select 1 into -- c\noutfile '/tmp/x'", "select 1 # c"):
            with self.subTest(q=q):
                os.path.exists(self.log) and os.remove(self.log)
                r = self.script("q1e_prod_ro.sh", [q])
                self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
                self.assertIn("refused:", r.stderr)
                self.assertEqual(self.docker_calls(), [])

    def test_the_in_tree_statements_pass_and_run_without_the_system_command(self):
        sqls = []
        lw.resolve_prod_rerank(prod_select_fake(PROD_RERANK, sqls))
        g0_sqls = []
        import q1e_data_gates as gates

        def g0_select(sql):
            g0_sqls.append(sql)
            return [{"id": "a"}] if sql.startswith(("SELECT * ", "DESCRIBE")) else \
                [{"id": "a", "enable_vision_rag": "true", "visual_graph_enabled": "false",
                  "visual_graph_neighbor_k": "NULL"}]
        gates.g0(["a"], select=g0_select, sql=lambda q: [])
        statements = sqls + g0_sqls + ["SELECT %s FROM dialog WHERE id IN ('a', 'b') ORDER BY id"
                                       % ", ".join(drv.DIALOG_COLUMNS)]
        for q in statements:
            with self.subTest(q=q[:40]):
                r = self.script("q1e_prod_ro.sh", [q])
                self.assertEqual(r.returncode, 0, r.stderr)
        mysql = [c for c in self.docker_calls() if "rf-mysql-1" in c]
        self.assertEqual(len(mysql), len(statements))
        for call in mysql:
            self.assertIn("--skip-system-command", call)
            self.assertIn('--init-command="SET SESSION TRANSACTION READ ONLY"', call)
            self.assertNotIn("stub-password", call)

    def test_idle_counts_a_null_update_time_as_active(self):
        r = self.script("q1e_prod_ro.sh", ["idle"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["stale_known"], 11)
        call = [c for c in self.docker_calls() if "rf-mysql-1" in c][0]
        self.assertIn("progress >= 0 AND progress < 1 AND (update_time IS NULL OR (id, update_time) NOT IN (", call)


STUB_PROBES = r"""#!/bin/bash
printf 'ARGV %s\n' "$*" >> "$STUB_LOG"
case "$1 $2" in
  "network inspect")
    case "$*" in
      *.Containers*) printf '%s' "$STUB_PROD";;
      *.IPAM.Config*) printf '%s' "$STUB_GW"; exit "${STUB_GW_RC:-0}";;
    esac;;
  "network ls") echo net1;;
  "inspect -f")
    c="${@: -1}"
    case " $STUB_NOIP " in *" $c "*) ;; *) echo 172.30.0.9;; esac;;
  "start -a") sleep "${STUB_START_SLEEP:-0}";;
esac
exit 0
"""


class ProbesScriptTests(ScriptStubBase):
    """q1e_l14_window_probes.sh discovery and stand-in cleanup (findings 5 and 6), against a stub docker."""

    stub = STUB_PROBES

    def setUp(self):
        super().setUp()
        self.state = os.path.join(self.tmp, "state.json")
        with open(self.state, "w") as stream:
            json.dump({"addresses": {}}, stream)
        self.env.update(STUB_PROD="rf-mysql-1=172.18.0.2/16 ragflow-go-egress-x-1=172.18.0.9/16 ",
                        STUB_GW="172.18.0.1 172.20.0.1 ", STUB_NOIP="")

    def test_the_stub_lab_passes_and_the_standin_is_removed(self):
        for phase in ("up", "down"):
            with self.subTest(phase=phase):
                r = self.script("q1e_l14_window_probes.sh", [phase, self.state])
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("result=PASS", r.stdout)
                self.assertTrue(any("rm -f q1e-l14-standin-" in c for c in self.docker_calls()))

    def test_an_empty_discovery_fails_before_any_probe(self):
        for var in ("STUB_PROD", "STUB_GW"):
            with self.subTest(var=var):
                os.path.exists(self.log) and os.remove(self.log)
                r = self.script("q1e_l14_window_probes.sh", ["up", self.state], env={var: ""})
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("result=FAIL (discovery)", r.stdout)
                self.assertFalse(any(c.startswith("ARGV exec ") for c in self.docker_calls()))

    def test_a_partial_discovery_with_a_failed_inspect_fails(self):
        r = self.script("q1e_l14_window_probes.sh", ["up", self.state], env={"STUB_GW_RC": "1"})
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("result=FAIL (discovery)", r.stdout)
        self.assertFalse(any(c.startswith("ARGV exec ") for c in self.docker_calls()))

    def test_every_lab_address_used_by_a_probe_is_required(self):
        for phase, container, var in (("up", "ragflow-go-stack-mysql-go-1", "MY"),
                                      ("up", "ragflow-go-stack-kvrocks-go-1", "KV"),
                                      ("up", "ragflow-go-stack-minio-go-1", "MI"),
                                      ("up", "ragflow-go-stack-nats-go-1", "NA"),
                                      ("up", "ragflow-go-chat-stub-chat-stub-1", "CS"),
                                      ("down", "ragflow-go-egress-jina-egress-1", "JE"),
                                      ("down", "ragflow-go-chat-stub-chat-stub-1", "CS")):
            with self.subTest(phase=phase, var=var):
                r = self.script("q1e_l14_window_probes.sh", [phase, self.state], env={"STUB_NOIP": container})
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("missing address %s" % var, r.stdout)

    def test_a_killed_run_still_removes_the_standin(self):
        # the caller's timeout fires while the stand-in runs: the trap removes it after the probe returns
        r = self.script("q1e_l14_window_probes.sh", ["up", self.state], env={"STUB_START_SLEEP": "4"}, timeout=2)
        self.assertNotIn("result=", r.stdout)
        self.assertNotIn("exit=", r.stdout.split("stand-in", 1)[-1])
        self.assertTrue(any("rm -f q1e-l14-standin-" in c for c in self.docker_calls()), self.docker_calls())


class ConfAndRerankTests(unittest.TestCase):
    def test_window_conf_replaces_each_line_exactly_once(self):
        new = lw.window_conf(CONF_TEXT)
        self.assertEqual(new.count("host: q1e-lab-proxy"), 1)
        self.assertNotIn("host: qdrant-go", new)
        self.assertIn('"q1e-model:18101", "q1e-model:18102"]', new)
        with self.assertRaises(lw.StepFailed):
            lw.window_conf(CONF_TEXT + CONF_TEXT)
        with self.assertRaises(lw.StepFailed):
            lw.window_conf(CONF_TEXT.replace("host: qdrant-go", "host: other"))

    def test_stored_key_follows_route_models_go(self):
        self.assertFalse(lw.stored_key(""))
        self.assertTrue(lw.stored_key("x"))
        self.assertTrue(lw.stored_key("0"))
        self.assertTrue(lw.stored_key('"abc"'))
        self.assertFalse(lw.stored_key('{"api_key": "", "is_tools": true}'))
        self.assertTrue(lw.stored_key('{"api_key": "k"}'))
        self.assertTrue(lw.stored_key('{"other": ""}'))

    def test_served_config_equals_the_fork_config_only_with_the_mirrored_extra(self):
        resolved = lw.resolve_prod_rerank(prod_select_fake(PROD_RERANK))
        prod = lw.fork_rerank(resolved)
        model, instance = lw.mirrored_extras(resolved)
        lab = lw.served_rerank("VLLM", drv.RERANK_MODEL, json.dumps(model), json.dumps(instance), "")
        self.assertEqual(lw.rerank_diffs(lab, prod), {})
        self.assertEqual((lab["needs_key"], prod["needs_key"]), (False, True))   # recorded deviation, not compared
        bare = lw.served_rerank("VLLM", drv.RERANK_MODEL, "{}", '{"base_url":"http://q1e-model:18102"}', "")
        with_profile = dict(resolved, model=dict(resolved["model"], extra='{"max_tokens": 3096, "profile": "x"}'))
        self.assertEqual(set(lw.rerank_diffs(bare, lw.fork_rerank(with_profile))), {"max_tokens", "profile"})
        self.assertIn("profile", lw.RERANK_FIELDS)


if __name__ == "__main__":
    unittest.main()
