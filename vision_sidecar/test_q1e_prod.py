"""Q1-e2b: the production harness's adapters (negative tests, host stdlib, no vendored import) and the driver's
production-side logic (conf build, env decisions, the P2/P4 phase against the real Q1-e1 servers with a fake harness,
stage extraction, gates (a)-(d), V3 flags with the F2 subtraction, rerank determinism) on synthetic stores.
Plan: docs/develop/audits/go_query_seam_20261008/q1e2_plan_v2*.md; q1e_plan_v2*.md; contract:
q1e1_implementation_report.md "Q1-e2 driver contract (revised in fix round 3, amended in fix round 4)"."""
import contextlib
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
from unittest import mock
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "harness"))
sys.path.insert(0, HERE)
import q1e_common as qc  # noqa: E402
import q1e_driver as drv  # noqa: E402
import q1e_prod_retrieval as h  # noqa: E402
import test_q1e_driver as td  # noqa: E402


# ================================================================================================ harness adapters
class SocketGuardTests(unittest.TestCase):
    def setUp(self):
        self.counters = h.Counters()
        self.calls = []
        self.guard = h.SocketGuard([16333, 3306], self.counters,
                                   lambda host, port, *a, **k: self.calls.append(("resolve", host, port)) or ["ok"],
                                   lambda sock, addr: self.calls.append(("connect", addr)),
                                   lambda sock, addr: self.calls.append(("connect_ex", addr)) or 0)

    def test_allowed_loopback_ports_reach_the_original(self):
        self.assertEqual(self.guard.getaddrinfo("127.0.0.1", 16333), ["ok"])
        self.guard.connect(None, ("127.0.0.1", 3306))
        self.assertEqual(self.calls, [("resolve", "127.0.0.1", 16333), ("connect", ("127.0.0.1", 3306))])
        self.assertFalse(self.counters.counts.get("socket.denied_named"))

    def test_each_named_denial_is_refused_and_counted_before_any_original_call(self):
        for port in (6379, 6333, 8081, 8002):
            with self.assertRaises(h.GuardRefused):
                self.guard.getaddrinfo("127.0.0.1", port)
            with self.assertRaises(h.GuardRefused):
                self.guard.connect(None, ("127.0.0.1", port))
            with self.assertRaises(h.GuardRefused):
                self.guard.connect_ex(None, ("127.0.0.1", port))
            self.assertEqual(self.counters.counts["socket.denied_named.%d" % port], 3)
        self.assertEqual(self.counters.counts["socket.denied_named"], 12)
        self.assertEqual(self.calls, [])

    def test_other_hosts_ports_and_families_are_refused(self):
        for host, port in (("redis", 6379), ("10.0.0.1", 3306), ("::1", 3306), ("127.0.0.1", 9999),
                           ("localhost", 16333)):
            with self.assertRaises(h.GuardRefused):
                self.guard.getaddrinfo(host, port)
        with self.assertRaises(h.GuardRefused):
            self.guard.connect(None, "/var/run/mysqld/mysqld.sock")
        self.assertEqual(self.counters.counts["socket.denied_other"], 6)
        self.assertEqual(self.calls, [])


class StatementGuardTests(unittest.TestCase):
    def test_a_plain_select_is_admitted(self):
        c = h.Counters()
        g = h.StatementGuard(c)
        g.check("SELECT `t1`.`id` FROM `tenant_llm` AS `t1` WHERE (`t1`.`id` = %s)")
        g.check("  select 1")
        self.assertEqual(c.counts["sql.admitted"], 2)

    def test_every_non_read_statement_is_refused(self):
        c = h.Counters()
        g = h.StatementGuard(c)
        for sql in ("UPDATE `tenant_llm` SET `used_tokens` = (`used_tokens` + %s) WHERE (`id` = %s)",
                    "INSERT INTO t VALUES (1)", "DELETE FROM t", "REPLACE INTO t VALUES (1)", "SET autocommit=1",
                    "CREATE TABLE x (a int)", "LOCK TABLES t READ", "BEGIN",
                    "SELECT * FROM t FOR UPDATE", "SELECT * FROM t FOR SHARE", "SELECT * FROM t LOCK IN SHARE MODE",
                    "SELECT GET_LOCK('x', 1)", "SELECT RELEASE_LOCK('x')", "SELECT 1 INTO OUTFILE '/tmp/x'",
                    "SELECT 1 INTO DUMPFILE '/tmp/x'", "SELECT 1; DELETE FROM t", "SELECT 1 /* x */",
                    "SELECT 1 -- x", "SELECT 1 # x"):
            with self.subTest(sql=sql), self.assertRaises(h.GuardRefused):
                g.check(sql)
        self.assertEqual(c.counts["sql.refused"], 19)
        self.assertFalse(c.counts.get("sql.admitted"))

    def test_the_wrapped_execute_sql_never_calls_the_original_on_a_refusal(self):
        calls = []
        wrapped = h.StatementGuard(h.Counters()).wrap_execute_sql(lambda db, sql, params=None, *a: calls.append(sql))
        wrapped(None, "SELECT 1")
        with self.assertRaises(h.GuardRefused):
            wrapped(None, "UPDATE t SET a = 1")
        self.assertEqual(calls, ["SELECT 1"])


class FakeCursor:
    def __init__(self, value):
        self.value, self.executed = value, []

    def execute(self, sql):
        self.executed.append(sql)

    def fetchone(self):
        return (self.value,)

    def close(self):
        pass


class FakeConn:
    def __init__(self, value):
        self.cur, self.closed = FakeCursor(value), False

    def cursor(self):
        return self.cur

    def close(self):
        self.closed = True


class ReadOnlyConnectTests(unittest.TestCase):
    def test_a_read_only_connection_is_returned(self):
        c = h.Counters()
        conn = FakeConn(1)
        self.assertIs(h.read_only_connect(lambda db: conn, c)(None), conn)
        self.assertEqual(conn.cur.executed, ["SELECT @@session.transaction_read_only"])
        self.assertEqual(c.counts["sql.read_only_checked"], 1)

    def test_a_writable_connection_is_closed_and_refused(self):
        c = h.Counters()
        conn = FakeConn(0)
        with self.assertRaises(h.GuardRefused):
            h.read_only_connect(lambda db: conn, c)(None)
        self.assertTrue(conn.closed)
        self.assertEqual(c.counts["sql.read_only_check_failed"], 1)


class InertRedisTests(unittest.TestCase):
    def test_the_secret_key_is_answered_locally_and_known_calls_are_inert(self):
        c = h.Counters()
        r = h.InertRedis(c)
        self.assertEqual(r.get_or_create_secret_key("ragflow:system:secret_key", "generated"), "generated")
        self.assertIsNone(r.get("k"))
        self.assertFalse(r.is_alive())
        self.assertEqual([x["call"] for x in c.logs["redis"]], ["get_or_create_secret_key", "get", "is_alive"])

    def test_an_unknown_method_raises_and_is_counted(self):
        c = h.Counters()
        with self.assertRaises(h.GuardRefused):
            h.InertRedis(c).queue_product("q", {})
        self.assertEqual(c.counts["redis.unmapped"], 1)


class RealStorage:
    def __init__(self):
        self.calls = []

    def get(self, bucket, fnm):
        self.calls.append(("get", bucket, fnm))
        return b"png"

    def obj_exist(self, bucket, fnm):
        self.calls.append(("obj_exist", bucket, fnm))
        return True

    def put(self, *a):
        self.calls.append(("put",) + a)

    def rm(self, *a):
        self.calls.append(("rm",) + a)


class StorageTests(unittest.TestCase):
    def test_reads_reach_minio_and_are_logged(self):
        c, real = h.Counters(), RealStorage()
        s = h.GuardedStorage(real, c)
        self.assertEqual(s.get("kb", "img"), b"png")
        self.assertTrue(s.obj_exist("kb", "img"))
        self.assertEqual(real.calls, [("get", "kb", "img"), ("obj_exist", "kb", "img")])
        self.assertEqual([x["op"] for x in c.logs["storage"]], ["get", "obj_exist"])

    def test_every_other_storage_call_is_refused_without_reaching_minio(self):
        c, real = h.Counters(), RealStorage()
        s = h.GuardedStorage(real, c)
        for op in ("put", "rm", "copy", "move", "health", "remove_bucket"):
            with self.subTest(op=op), self.assertRaises(h.GuardRefused):
                getattr(s, op)("kb", "x")
        self.assertEqual(real.calls, [])
        self.assertEqual(c.counts["storage.refused"], 6)

    def test_the_minio_client_admits_http_get_and_head_only(self):
        c, sent = h.Counters(), []
        url_open = h.guard_url_open(lambda client, method, *a, **k: sent.append(method), c)
        url_open(None, "GET", "us-east-1")
        url_open(None, "HEAD", "us-east-1")
        for method in ("PUT", "POST", "DELETE"):
            with self.assertRaises(h.GuardRefused):
                url_open(None, method, "us-east-1")
        self.assertEqual(sent, ["GET", "HEAD"])
        self.assertEqual(c.counts["storage.http_refused"], 3)


class UsageAndLangfuseTests(unittest.TestCase):
    def test_usage_is_a_recording_no_op_with_the_call_site(self):
        c = h.Counters()
        recorder = h.UsageRecorder(c)

        def vendored_caller():
            return recorder(98, 1234)
        self.assertEqual(vendored_caller(), 1)
        self.assertEqual(c.counts["usage.calls"], 1)
        record = c.logs["usage"][0]
        self.assertEqual((record["model_id"], record["used_tokens"]), (98, 1234))
        self.assertTrue(record["site"].startswith("test_q1e_prod.py:"), record)

    def test_langfuse_keys_are_none(self):
        c = h.Counters()
        self.assertIsNone(h.langfuse_none(c)(tenant_id="t"))
        self.assertEqual(c.counts["langfuse.filter_by_tenant"], 1)

    def test_install_classmethod_replaces_the_service_method(self):
        class Service:
            @classmethod
            def increase_usage_by_id(cls, model_id, used):
                raise AssertionError("the real write ran")
        c = h.Counters()
        h.install_classmethod(Service, "increase_usage_by_id", h.UsageRecorder(c))
        self.assertEqual(Service.increase_usage_by_id(98, 5), 1)
        self.assertEqual(c.counts["usage.calls"], 1)


class ModelRewriteTests(unittest.TestCase):
    PORTS = {"embed": 18111, "rerank": 18112}

    def test_production_hosts_are_rewritten_on_a_copy(self):
        c = h.Counters()
        embed = {"api_base": "http://jina-hf-runtime:8080", "llm_name": "jinaai/jina-embeddings-v4", "id": None}
        # the provider-instance shape of RERANK_REF (tenant_model_service.py:580-607): no id, the bare model name
        rerank = {"api_base": "http://jina-reranker-m0:8000/", "llm_name": "jinaai/jina-reranker-m0",
                  "llm_factory": "VLLM", "max_tokens": 3096}
        self.assertEqual(h.rewrite_model_config(embed, self.PORTS, c)["api_base"], "http://127.0.0.1:18111")
        out = h.rewrite_model_config(rerank, self.PORTS, c)
        self.assertEqual(out["api_base"], "http://127.0.0.1:18112")
        self.assertEqual({k: v for k, v in out.items() if k != "api_base"},
                         {k: v for k, v in rerank.items() if k != "api_base"})
        self.assertEqual(rerank["api_base"], "http://jina-reranker-m0:8000/")
        self.assertEqual(embed["api_base"], "http://jina-hf-runtime:8080")

    def test_any_other_model_base_is_refused(self):
        c = h.Counters()
        for base in ("http://vllm-jinaai:8000", "https://jina-hf-runtime:8080", "http://jina-hf-runtime:8081",
                     "http://127.0.0.1:8002", "", None):
            with self.subTest(base=base), self.assertRaises(h.GuardRefused):
                h.rewrite_model_config({"api_base": base, "llm_name": "x"}, self.PORTS, c)
        self.assertEqual(c.counts["model.refused"], 6)


class VendoredAssertionTests(unittest.TestCase):
    VENDOR = os.path.join(HERE, "vendor")

    def test_every_assertion_holds_on_the_vendored_tree(self):
        self.assertEqual(h.vendored_assertion_failures(self.VENDOR), [])
        self.assertEqual({row[0] for row in h.VENDORED_ASSERTIONS},
                         {"conf", "MySQL", "Redis", "storage", "usage", "Langfuse", "models", "auth"})

    def test_a_moved_usage_line_and_a_missing_file_are_reported(self):
        tmp = tempfile.mkdtemp()
        try:
            for rel in {row[1] for row in h.VENDORED_ASSERTIONS}:
                os.makedirs(os.path.dirname(os.path.join(tmp, rel)), exist_ok=True)
                shutil.copyfile(os.path.join(self.VENDOR, rel), os.path.join(tmp, rel))
            path = os.path.join(tmp, "api/db/services/llm_service.py")
            with open(path, encoding="utf-8") as stream:
                lines = stream.read().split("\n")
            lines.insert(300, "# moved")
            with open(path, "w", encoding="utf-8") as stream:
                stream.write("\n".join(lines))
            os.remove(os.path.join(tmp, "rag/utils/redis_conn.py"))
            failures = h.vendored_assertion_failures(tmp)
            self.assertTrue(any("llm_service.py:343" in f for f in failures), failures)
            self.assertTrue(any("llm_service.py:362" in f for f in failures), failures)
            self.assertTrue(any("redis_conn.py unreadable" in f for f in failures), failures)
            self.assertFalse(any(":254" in f or ":260" in f for f in failures), failures)
        finally:
            shutil.rmtree(tmp)


def fe(argv, candidates, cwd=None, env=None, preexec_fn=None, **slots):
    """fork_exec arguments in this runtime's full layout (h.FORK_EXEC_LAYOUT); `slots` sets other positions."""
    count, preexec_at = h.FORK_EXEC_LAYOUT[tuple(sys.version_info[:2])]
    args = [argv, candidates, True, (), cwd, env] + [-1] * (count - 6)
    args[preexec_at] = preexec_fn
    for at, value in slots.items():
        args[int(at[1:])] = value
    return tuple(args)


class ProcessGuardTests(unittest.TestCase):
    def test_every_process_event_is_refused_counted_and_logged(self):
        c = h.Counters()
        guard = h.ProcessGuard(c, lambda event, args: "prog:" + event)
        for event in sorted(h.PROCESS_EVENTS):
            with self.subTest(event=event), self.assertRaises(h.GuardRefused):
                guard.audit(event, ("/bin/true",))
        guard.audit("open", ("/tmp/x", "r", 0))                 # any other event passes
        self.assertEqual(c.counts["process.refused"], len(h.PROCESS_EVENTS))
        self.assertEqual({x["event"] for x in c.logs["process"]}, set(h.PROCESS_EVENTS))
        self.assertTrue(set(h.PROCESS_EVENTS) >= {"subprocess.Popen", "os.system", "os.posix_spawn", "os.fork",
                                                  "os.forkpty", "os.exec"})

    def test_only_the_stdlib_probes_are_admitted_by_full_argv_cwd_and_env_and_only_through_popen(self):
        c = h.Counters()
        guard = h.ProcessGuard(c)
        self.assertEqual(set(guard.resolved), set(h.PROCESS_ALLOWED))       # both resolve on this runtime
        guard.audit("subprocess.Popen", ("uname", ["uname", "-p"], None, None))
        self.assertEqual(guard.token.value, ("uname", "-p"))
        guard.audit("subprocess.Popen", (b"/sbin/ldconfig", [b"/sbin/ldconfig", b"-p"], None,
                                         {"LC_ALL": "C", "LANG": "C"}))
        self.assertEqual(guard.token.value, ("/sbin/ldconfig", "-p"))
        self.assertNotIn("process.refused", c.counts)
        for event, args in (("subprocess.Popen", ("uname", ["uname", "-a"], None, None)),
                            ("subprocess.Popen", ("/bin/sh", ["uname", "-p"], None, None)),
                            ("subprocess.Popen", ("/sbin/ldconfig", ["/sbin/ldconfig", "-p", "x"], None, None)),
                            ("subprocess.Popen", ("uname", ["uname", "-p"], None, {"PATH": "/tmp"})),
                            ("subprocess.Popen", ("uname", ["uname", "-p"], "/tmp", None)),
                            ("subprocess.Popen", ("/sbin/ldconfig", ["/sbin/ldconfig", "-p"], None, None)),
                            ("subprocess.Popen", ("/sbin/ldconfig", ["/sbin/ldconfig", "-p"], None, {"LC_ALL": "C"})),
                            ("os.posix_spawn", ("uname", ["uname", "-p"], {})),
                            ("os.exec", ("uname", ["uname", "-p"], None)),
                            ("os.exec", ("uname", ["uname", "-p"], None, None)),     # only a Popen is admitted
                            ("os.system", (b"uname -p",))):
            guard.audit("subprocess.Popen", ("uname", ["uname", "-p"], None, None))
            with self.subTest(event=event, args=args), self.assertRaises(h.GuardRefused):
                guard.audit(event, args)
            self.assertIsNone(guard.token.value)                              # a refusal never leaves a token
        self.assertEqual(c.counts["process.refused"], 11)

    def test_programs_resolve_at_install_under_the_given_path(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        guard = h.ProcessGuard(h.Counters(), path=tmp)                       # no uname on that PATH
        self.assertNotIn(("uname", "-p"), guard.resolved)
        with self.assertRaises(h.GuardRefused):
            guard.audit("subprocess.Popen", ("uname", ["uname", "-p"], None, None))
        record = h.ProcessGuard(h.Counters()).record()
        self.assertEqual({tuple(r["argv"]) for r in record}, set(h.PROCESS_ALLOWED))
        self.assertTrue(all(os.path.isabs(r["program"]) and os.path.isabs(r["realpath"]) for r in record))

    def fakes(self):
        """A fake _imp and subprocess.Popen for install (the real ones stay untouched in this process)."""
        created = []
        imp = type("imp", (), {"create_builtin": staticmethod(lambda spec: created.append(spec.name) or "module"),
                               "create_dynamic": staticmethod(lambda spec, *a: created.append(spec.name) or "dyn")})
        popen = type("Popen", (), {"_execute_child": lambda popen, *a, **k: "child"})
        return imp, popen, created

    def guarded(self):
        c, calls = h.Counters(), []
        posix = type("px", (), {"fork_exec": staticmethod(lambda *a, **k: calls.append(a) or 7)})
        mp_util = type("mp", (), {"spawnv_passfds": staticmethod(lambda *a: None)})
        guard = h.ProcessGuard(c)
        imp, popen, _ = self.fakes()
        guard.install(lambda hook: None, mp_util, posix, imp, popen)
        return c, calls, posix, guard

    def test_fork_exec_needs_the_admitted_popen_token_and_runs_the_resolved_program(self):
        c, calls, posix, guard = self.guarded()
        uname = guard.resolved[("uname", "-p")][0].encode()
        with self.assertRaises(h.GuardRefused):                                # no Popen before it (N1 c)
            posix.fork_exec(*fe([b"uname", b"-p"], [uname]))
        admit = lambda: guard.audit("subprocess.Popen", ("uname", ["uname", "-p"], None, None))
        admit()
        self.assertEqual(posix.fork_exec(*fe([b"uname", b"-p"], [b"/nonexistent/uname", uname])), 7)
        self.assertEqual(calls, [fe([b"uname", b"-p"], (uname,))])
        with self.assertRaises(h.GuardRefused):                                # one-shot
            posix.fork_exec(*fe([b"uname", b"-p"], [uname]))
        for argv, candidates, cwd, env in (([b"/bin/true"], [b"/bin/true"], None, None),
                                           ([b"uname", b"-a"], [uname], None, None),
                                           ([b"uname", b"-p"], [uname], b"/tmp", None),
                                           ([b"uname", b"-p"], [uname], None, [b"PATH=/tmp"])):
            admit()
            with self.subTest(argv=argv, cwd=cwd, env=env), self.assertRaises(h.GuardRefused):
                posix.fork_exec(*fe(argv, candidates, cwd, env))
        self.assertEqual(c.counts["process.admitted"], 1)
        self.assertEqual(c.counts["process.refused"], 6)

    def test_fork_exec_refuses_an_executable_list_that_is_not_the_resolved_program(self):
        c, calls, posix, guard = self.guarded()
        uname = guard.resolved[("uname", "-p")][0].encode()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        planted = os.path.join(tmp, "uname")
        os.symlink("/bin/echo", planted)
        for candidates in ([b"/bin/echo"], [os.fsencode(planted), uname], [b"/nonexistent/uname"]):   # N1 a, b
            guard.audit("subprocess.Popen", ("uname", ["uname", "-p"], None, None))
            with self.subTest(candidates=candidates), self.assertRaises(h.GuardRefused):
                posix.fork_exec(*fe([b"uname", b"-p"], candidates))
        self.assertEqual(calls, [])
        guard.audit("subprocess.Popen", ("/sbin/ldconfig", ["/sbin/ldconfig", "-p"], None,
                                         {"LC_ALL": "C", "LANG": "C"}))
        self.assertEqual(posix.fork_exec(*fe([b"/sbin/ldconfig", b"-p"], (b"/sbin/ldconfig",), None,
                                             [b"LC_ALL=C", b"LANG=C"])), 7)
        self.assertEqual(calls[0][1], (b"/sbin/ldconfig",))

    def test_install_rebinds_every_module_alias_of_fork_exec(self):
        c = h.Counters()
        original = lambda *a, **k: "forked"
        posix = type("px", (), {"fork_exec": staticmethod(original)})
        alias = type(sys)("q1e_fork_exec_alias")
        alias._fork_exec = original
        sys.modules["q1e_fork_exec_alias"] = alias
        try:
            guard = h.ProcessGuard(c)
            guard.install(lambda hook: None, type("mp", (), {"spawnv_passfds": None}), posix, *self.fakes()[:2])
            self.assertEqual(alias._fork_exec, guard.fork_exec)
            with self.assertRaises(h.GuardRefused):
                alias._fork_exec(*fe([b"uname", b"-p"], [b"/usr/bin/uname"]))
        finally:
            sys.modules.pop("q1e_fork_exec_alias")
        self.assertEqual(c.counts["process.refused"], 1)

    def test_fork_exec_refuses_a_preexec_fn_any_callable_and_another_layout(self):     # F4
        c, calls, posix, guard = self.guarded()
        uname = guard.resolved[("uname", "-p")][0].encode()
        count, preexec_at = h.FORK_EXEC_LAYOUT[tuple(sys.version_info[:2])]
        callable_at = "_%d" % (preexec_at - 1)                                  # umask: not the preexec_fn slot
        admit = lambda: guard.audit("subprocess.Popen", ("uname", ["uname", "-p"], None, None))
        for name, args, kwargs in (("preexec_fn", fe([b"uname", b"-p"], [uname], preexec_fn=lambda: None), {}),
                                   ("non-callable preexec_fn", fe([b"uname", b"-p"], [uname], preexec_fn=0), {}),
                                   ("callable elsewhere", fe([b"uname", b"-p"], [uname], **{callable_at: print}), {}),
                                   ("short", fe([b"uname", b"-p"], [uname])[:6], {}),
                                   ("long", fe([b"uname", b"-p"], [uname]) + (None,), {}),
                                   ("keyword", fe([b"uname", b"-p"], [uname]), {"x": 1})):
            admit()
            with self.subTest(name), self.assertRaises(h.GuardRefused):
                posix.fork_exec(*args, **kwargs)
        self.assertEqual(calls, [])
        self.assertEqual(c.counts["process.refused"], 6)
        guard.layout = None                                                     # a runtime without a known layout
        admit()
        with self.assertRaises(h.GuardRefused):
            posix.fork_exec(*fe([b"uname", b"-p"], [uname]))
        self.assertEqual(calls, [])

    def test_a_popen_failing_after_its_audit_event_leaves_no_token(self):          # F4
        c = h.Counters()
        posix = type("px", (), {"fork_exec": staticmethod(lambda *a, **k: 7)})
        imp, _, _ = self.fakes()
        guard = h.ProcessGuard(c)

        def execute_child(popen, fail):
            guard.audit("subprocess.Popen", ("uname", ["uname", "-p"], None, None))
            if fail:
                raise ValueError("bad pass_fds")
            return "no fork_exec"
        popen = type("Popen", (), {"_execute_child": execute_child})
        guard.install(lambda hook: None, type("mp", (), {"spawnv_passfds": None}), posix, imp, popen)
        uname = guard.resolved[("uname", "-p")][0].encode()
        for fail in (True, False):
            with self.subTest(fail=fail):
                if fail:
                    with self.assertRaises(ValueError):
                        popen()._execute_child(fail)
                else:
                    self.assertEqual(popen()._execute_child(fail), "no fork_exec")
                self.assertIsNone(guard.token.value)
                with self.assertRaises(h.GuardRefused):
                    posix.fork_exec(*fe([b"uname", b"-p"], [uname]))
        self.assertNotIn("process.admitted", c.counts)

    def test_re_creating_posixsubprocess_or_imp_is_refused(self):                  # F3
        c, calls, posix, guard = self.guarded()
        for name in sorted(h.REIMPORT_REFUSED):
            with self.subTest(event="import", name=name), self.assertRaises(h.GuardRefused):
                guard.audit("import", (name, None, [], [], []))
        guard.audit("import", ("json", None, [], [], []))                       # every other import passes
        self.assertEqual(h.REIMPORT_REFUSED, {"_posixsubprocess", "_imp"})
        imp, popen, created = self.fakes()
        h.ProcessGuard(c).install(lambda hook: None, type("mp", (), {"spawnv_passfds": None}), posix, imp, popen)
        spec = lambda name: type("spec", (), {"name": name})()
        for create in ("create_builtin", "create_dynamic"):
            for name in sorted(h.REIMPORT_REFUSED) + [None]:
                with self.subTest(create=create, name=name), self.assertRaises(h.GuardRefused):
                    getattr(imp, create)(spec(name))
            self.assertIn(getattr(imp, create)(spec("_json")), ("module", "dyn"))
        self.assertEqual(created, ["_json", "_json"])
        self.assertEqual(c.counts["process.refused"], 2 + 2 * 3)

    def test_every_refusal_counter_is_known_to_the_driver(self):
        self.assertIn("process.refused", h.REFUSAL_COUNTERS)
        self.assertEqual(set(h.REFUSAL_COUNTERS), set(drv.REFUSALS))
        self.assertEqual(drv.adapter_problems({"adapters": {"process.refused": 1}}),
                         ["adapter refusal process.refused=1"])

    def test_install_hooks_the_audit_and_replaces_the_unaudited_spawns(self):
        c, hooks = h.Counters(), []
        mp_util = type("mp", (), {"spawnv_passfds": staticmethod(lambda *a: "spawned")})
        posix = type("px", (), {"fork_exec": staticmethod(lambda *a, **k: "forked")})
        h.ProcessGuard(c).install(hooks.append, mp_util, posix, *self.fakes()[:2])
        self.assertEqual(len(hooks), 1)
        with self.assertRaises(h.GuardRefused):
            hooks[0]("subprocess.Popen", ("/bin/true", ["true"], None, None))
        with self.assertRaises(h.GuardRefused):
            mp_util.spawnv_passfds("/lab-python/bin/python", ["python"], [])
        with self.assertRaises(h.GuardRefused):
            posix.fork_exec(["/bin/true"], [b"/bin/true"])
        self.assertEqual(c.counts["process.refused"], 3)

    def test_this_runtime_sends_ctypes_ldconfig_through_fork_exec(self):
        # N7: with os.POSIX_SPAWN_CLOSEFROM, subprocess would send /sbin/ldconfig -p (close_fds=True) through
        # os.posix_spawn, which the guard refuses: the harness start-up would fail closed. The lab runtime (3.13.11)
        # lacks it; this test runs there too.
        self.assertFalse(hasattr(os, "POSIX_SPAWN_CLOSEFROM"), "ldconfig would take os.posix_spawn (refused)")

    def test_a_real_process_cannot_create_a_child_once_installed(self):
        program = r"""
import json, os, sys, _imp, _posixsubprocess, subprocess
import multiprocessing.util as mp_util
sys.path.insert(0, sys.argv[1])
import q1e_prod_retrieval as h
c = h.Counters()
h.ProcessGuard(c).install(sys.addaudithook, mp_util, _posixsubprocess, _imp, subprocess.Popen)
import ctypes.util
out = {}
routes = list(h.probe_routes(subprocess, mp_util, _posixsubprocess, plant=sys.argv[2]))
routes += [("system", lambda: os.system("/bin/true")), ("execv", lambda: os.execv("/bin/true", ["true"])),
           ("uname_p", lambda: subprocess.run(["uname", "-p"], stdout=subprocess.DEVNULL, check=True)),
           ("find_library", lambda: ctypes.util.find_library("c") or 1 / 0)]
for name, attempt in routes:
    try:
        attempt()
        out[name] = "created"
    except h.GuardRefused:
        out[name] = "refused"
    except Exception as err:
        out[name] = "other: %s" % type(err).__name__
print(json.dumps({"results": out, "refused": c.counts.get("process.refused"),
                  "admitted": c.counts.get("process.admitted"), "alias": hasattr(subprocess, "_fork_exec")}))
"""
        plant = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, plant)
        r = __import__("subprocess").run([sys.executable, "-c", program, os.path.join(HERE, "harness"), plant],
                                         capture_output=True, text=True, timeout=60)
        doc = json.loads(r.stdout.strip().splitlines()[-1])
        results = doc["results"]
        self.assertEqual((results.pop("uname_p"), results.pop("find_library")), ("created", "created"), doc)
        names = set(results)
        if not doc["alias"]:                                  # 3.10 has no subprocess._fork_exec alias
            self.assertEqual(results.pop("fork_exec_alias"), "other: AttributeError", doc)
        self.assertEqual(set(results.values()), {"refused"}, doc)
        self.assertEqual(names, set(drv.PROBE_PROCESSES) | {"system", "execv"})   # the driver expects every route
        self.assertEqual((doc["refused"], doc["admitted"]), (len(results), 2), doc)


class Field:
    def __init__(self, name):
        self.name = name

    def __eq__(self, value):
        return Expr([(self.name, value)])

    __hash__ = object.__hash__


class Expr:
    def __init__(self, terms):
        self.terms = terms

    def __and__(self, other):
        return Expr(self.terms + other.terms)


def fake_model(rows):
    class Model:
        id, user_id, tenant_id = Field("id"), Field("user_id"), Field("tenant_id")

        @classmethod
        def get_or_none(cls, expr):
            for row in rows:
                if all(getattr(row, k, None) == v for k, v in expr.terms):
                    return row
            return None
    return Model


class Row:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeModules:
    """Fake vendored modules for install_adapters: records the import order and, at `import api.apps`, what was
    already installed."""

    def __init__(self):
        self.order, self.at_apps = [], None
        self.real_redis, self.real_storage = object(), object()
        test = self

        class Database:
            def execute_sql(self, sql, params=None):
                return "executed"

        class MySQLDatabase(Database):
            def _connect(self):
                return self.conn

        class Minio:
            def _url_open(self, method, *a, **k):
                return "sent " + method

        class TenantLLMService:
            @classmethod
            def increase_usage_by_id(cls, model_id, used):
                raise AssertionError("the real usage write ran")

            @classmethod
            def model_instance(cls, model_config, lang="Chinese", **kwargs):
                return ("instance", model_config)

        class TenantLangfuseService:
            @classmethod
            def filter_by_tenant(cls, tenant_id):
                raise AssertionError("the real Langfuse read ran")
        self.peewee = type(sys)("peewee")
        self.peewee.Database, self.peewee.MySQLDatabase = Database, MySQLDatabase
        self.original_execute_sql, self.original_connect = Database.execute_sql, MySQLDatabase._connect
        self.original_url_open = Minio._url_open
        self.minio = type(sys)("minio")
        self.minio.Minio = Minio
        self.config_utils = type(sys)("common.config_utils")
        self.config_utils.CONFIGS = {"mysql": {"host": "127.0.0.1"}, "minio": {"host": "127.0.0.1:9000"}}
        self.redis_conn = type(sys)("rag.utils.redis_conn")
        self.redis_conn.REDIS_CONN = self.real_redis
        self.settings = type(sys)("common.settings")
        self.settings.STORAGE_IMPL = self.real_storage
        self.consumer = type(sys)("q1e_fake_consumer")            # a from-import of both, to be rebound
        self.consumer.REDIS_CONN, self.consumer.STORAGE_IMPL = self.real_redis, self.real_storage
        self.apps = type(sys)("api.apps")
        self.apps.app = "app"
        self.tenant = type(sys)("api.db.services.tenant_llm_service")
        self.tenant.TenantLLMService = TenantLLMService
        self.langfuse = type(sys)("api.db.services.langfuse_service")
        self.langfuse.TenantLangfuseService = TenantLangfuseService
        self.db_models = type(sys)("api.db.db_models")
        self.modules = {"peewee": self.peewee, "minio": self.minio, "common.config_utils": self.config_utils,
                        "rag.utils.redis_conn": self.redis_conn, "common.settings": self.settings,
                        "api.apps": self.apps, "api.db.services.tenant_llm_service": self.tenant,
                        "api.db.services.langfuse_service": self.langfuse, "api.db.db_models": self.db_models}

        def importer(name):
            test.order.append(name)
            if name == "api.apps":
                test.at_apps = {
                    "execute_sql_guarded": test.peewee.Database.execute_sql is not test.original_execute_sql,
                    "connect_checked": test.peewee.MySQLDatabase._connect is not test.original_connect,
                    "url_open_guarded": test.minio.Minio._url_open is not test.original_url_open,
                    "redis_inert": isinstance(test.redis_conn.REDIS_CONN, h.InertRedis),
                    "mysql_conf": dict(test.config_utils.CONFIGS["mysql"]),
                    "minio_conf": dict(test.config_utils.CONFIGS["minio"])}
            return test.modules[name]
        self.importer = importer


class InstallTests(unittest.TestCase):
    PORTS = {"ro": 16333, "mysql": 3306, "minio": 9000, "embed": 18111, "rerank": 18112}

    def setUp(self):
        self.fake = FakeModules()
        sys.modules["q1e_fake_consumer"] = self.fake.consumer
        self.counters = h.Counters()
        self.secrets = {"mysql_password": "pw-m", "minio_user": "mu", "minio_password": "pw-o"}
        self.installed = h.install_adapters(self.counters, self.secrets, self.PORTS, importer=self.fake.importer)

    def tearDown(self):
        sys.modules.pop("q1e_fake_consumer", None)

    def test_every_guard_is_active_before_api_apps_is_imported(self):
        f = self.fake
        self.assertEqual(f.order[:5], ["common.config_utils", "peewee", "minio", "rag.utils.redis_conn", "api.apps"])
        self.assertEqual(f.at_apps["mysql_conf"], {"host": "127.0.0.1", "password": "pw-m",
                                                   "init_command": "SET SESSION TRANSACTION READ ONLY"})
        self.assertEqual(f.at_apps["minio_conf"], {"host": "127.0.0.1:9000", "user": "mu", "password": "pw-o"})
        for check in ("execute_sql_guarded", "connect_checked", "url_open_guarded", "redis_inert"):
            self.assertTrue(f.at_apps[check], check)
        self.assertEqual(self.secrets, {})
        self.assertEqual(self.installed["app"], "app")

    def test_the_installed_peewee_and_minio_guards_refuse(self):
        f = self.fake
        with self.assertRaises(h.GuardRefused):
            f.peewee.Database.execute_sql(None, "UPDATE t SET a = 1")
        self.assertEqual(f.peewee.Database.execute_sql(f.peewee.Database(), "SELECT 1"), "executed")
        with self.assertRaises(h.GuardRefused):
            f.minio.Minio._url_open(f.minio.Minio(), "PUT")
        self.assertEqual(f.minio.Minio._url_open(f.minio.Minio(), "GET"), "sent GET")
        db = f.peewee.MySQLDatabase()
        db.conn = FakeConn(0)
        with self.assertRaises(h.GuardRefused):
            f.peewee.MySQLDatabase._connect(db)
        self.assertTrue(db.conn.closed)
        db.conn = FakeConn(1)
        self.assertIs(f.peewee.MySQLDatabase._connect(db), db.conn)

    def test_redis_and_storage_are_rebound_everywhere(self):
        f = self.fake
        self.assertIsInstance(f.redis_conn.REDIS_CONN, h.InertRedis)
        self.assertIs(f.consumer.REDIS_CONN, f.redis_conn.REDIS_CONN)
        self.assertIsInstance(f.settings.STORAGE_IMPL, h.GuardedStorage)
        self.assertIs(f.consumer.STORAGE_IMPL, f.settings.STORAGE_IMPL)
        self.assertIs(self.installed["real_storage"], f.real_storage)

    def test_usage_langfuse_and_model_instance_are_replaced(self):
        service = self.fake.tenant.TenantLLMService
        self.assertEqual(service.increase_usage_by_id("m1", 5), 1)   # recorded, never written, whatever the id
        self.assertIsNone(self.fake.langfuse.TenantLangfuseService.filter_by_tenant(tenant_id="t"))
        # the provider-instance shape of RERANK_REF: no id, the bare model name
        config = {"api_base": "http://jina-reranker-m0:8000", "llm_name": "jinaai/jina-reranker-m0", "llm_factory": "VLLM"}
        kind, passed = service.model_instance(config, lang="English")
        self.assertEqual(passed["api_base"], "http://127.0.0.1:18112")
        self.assertEqual(config["api_base"], "http://jina-reranker-m0:8000")
        with self.assertRaises(h.GuardRefused):
            service.model_instance({"api_base": "http://elsewhere:1", "llm_name": "x"})
        self.assertEqual(self.counters.counts["usage.calls"], 1)
        self.assertEqual(self.counters.counts["model.refused"], 1)


class OwnerAndEnvTests(unittest.TestCase):
    def models(self, role):
        db = type(sys)("db_models")
        db.User = fake_model([Row(id="t1")])
        db.UserTenant = fake_model([Row(user_id="t1", tenant_id="t1", role=role)])
        return db

    def test_the_owner_is_loaded(self):
        user, membership = h.load_owner(self.models("owner"), "t1")
        self.assertEqual((user.id, membership.role), ("t1", "owner"))

    def test_a_non_owner_or_a_missing_row_is_refused(self):
        self.assertIsNone(h.load_owner(self.models("normal"), "t1")[0])
        self.assertIsNone(h.load_owner(self.models("owner"), "t2")[0])

    def test_the_owner_fixture_sets_g_user_before_each_request(self):
        import asyncio
        hooks, g = [], type("G", (), {})()
        app = type("App", (), {"before_request": lambda self, f: hooks.append(f) or f})()
        h.install_owner_fixture(app, g, "the-user")
        asyncio.run(hooks[0]())
        self.assertEqual(g.user, "the-user")

    def test_env_names_the_isolation_set_are_refused(self):
        self.assertEqual(h.env_conflicts({"DOC_ENGINE": "qdrant", "DB_TYPE": "x", "RAGFLOW_CONFIG": "/y"},
                                         {"DB_TYPE": "mysql", "PATH": "/bin"}), ["DB_TYPE", "RAGFLOW_CONFIG"])
        self.assertEqual(h.env_conflicts({"DOC_ENGINE": "qdrant"}, {"PATH": "/bin"}), [])


class SocketInstallAndRebindTests(unittest.TestCase):
    def test_install_patches_resolve_connect_and_connect_ex(self):
        saved = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex
        c = h.Counters()
        try:
            h.SocketGuard([16333], c, *saved).install()
            with self.assertRaises(h.GuardRefused):
                socket.getaddrinfo("127.0.0.1", 6379)
            with socket.socket() as sock:
                with self.assertRaises(h.GuardRefused):
                    sock.connect(("127.0.0.1", 6379))
                with self.assertRaises(h.GuardRefused):
                    sock.connect_ex(("127.0.0.1", 6333))
        finally:
            socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex = saved
        self.assertEqual(c.counts["socket.denied_named"], 3)

    def test_rebind_replaces_every_module_binding_except_skipped(self):
        original, replacement = object(), object()
        a, b = type(sys)("q1e_rebind_a"), type(sys)("q1e_rebind_b")
        a.X = b.X = original
        sys.modules.update({"q1e_rebind_a": a, "q1e_rebind_b": b})
        try:
            h.rebind(original, replacement, skip=(b,))
            self.assertIs(a.X, replacement)
            self.assertIs(b.X, original)
        finally:
            sys.modules.pop("q1e_rebind_a")
            sys.modules.pop("q1e_rebind_b")


# ================================================================================================ driver: conf, env
PROD_CONF = """ragflow:
  host: 0.0.0.0
  http_port: 9380
mysql:
  name: 'rag_flow'
  user: 'root'
  password: 'SECRET-mysql'
  host: 'mysql'
  port: 3306
  max_connections: 900
minio:
  user: 'admin'
  password: 'SECRET-minio'
  host: 'minio:9000'
  bucket: 'ragflow'
  access_key: 'SECRET-ak'
  secret_key: 'SECRET-sk'
qdrant:
  host: 'qdrant'
  http_port: 6333
  grpc_port: 6334
  https: false
  prefer_grpc: false
  timeout: 10
  sparse_model: 'token'
  sparse_vocab_size: 4294967296
  text_index_tokenizer: 'multilingual'
redis:
  db: 1
  password: 'SECRET-redis'
  host: 'redis:6379'
user_default_llm:
  default_models:
    embedding_model:
      name: 'jinaai/jina-embeddings-v4___HuggingFace'
      api_key: 'SECRET-llm'
      base_url: 'http://jina-hf-runtime:8080'
"""


class ConfTests(unittest.TestCase):
    def test_secrets_are_dropped_at_every_depth_and_only_hosts_and_ports_change(self):
        import yaml
        text, record = drv.build_harness_conf(PROD_CONF, 16333)
        self.assertNotIn("SECRET", text)
        self.assertNotIn("SECRET", json.dumps(record))
        self.assertEqual(sorted(record["dropped_secret_keys"]),
                         ["minio.access_key", "minio.password", "minio.secret_key", "minio.user", "mysql.password",
                          "redis.password", "user_default_llm.default_models.embedding_model.api_key"])
        doc = yaml.safe_load(text)
        self.assertNotIn("user", doc["minio"])                 # the MinIO access-key half travels on stdin only
        self.assertNotIn("admin", text)
        self.assertEqual(doc["mysql"]["user"], "root")
        self.assertEqual((doc["mysql"]["host"], doc["mysql"]["port"]), ("127.0.0.1", 3306))
        self.assertEqual(doc["minio"]["host"], "127.0.0.1:9000")
        self.assertEqual((doc["qdrant"]["host"], doc["qdrant"]["http_port"]), ("127.0.0.1", 16333))
        self.assertEqual(set(record["rewritten"]), {"mysql.host", "minio.host", "qdrant.host", "qdrant.http_port"})
        self.assertEqual(doc["qdrant"]["timeout"], 10)
        self.assertEqual(doc["qdrant"]["text_index_tokenizer"], "multilingual")
        self.assertEqual(doc["redis"]["host"], "redis:6379")
        self.assertEqual(doc["user_default_llm"]["default_models"]["embedding_model"]["base_url"],
                         "http://jina-hf-runtime:8080")

    def test_a_qdrant_api_key_or_grpc_is_refused(self):
        for text in (PROD_CONF.replace("qdrant:\n", "qdrant:\n  api_key: 'k'\n"),
                     PROD_CONF.replace("  prefer_grpc: false\n", "  prefer_grpc: true\n")):
            with self.subTest(text=text[:0]), self.assertRaises(drv.DriverAbort):
                drv.build_harness_conf(text, 16333)

    def test_env_decisions_never_mirror_secrets(self):
        names = {"DOC_ENGINE", "MYSQL_ROOT_PASSWORD", "HF_TOKEN", "LLM_API_KEY", "DEVICE", "VISION_SPARSE_MODEL",
                 "RAGFLOW_SYMBOL_MAP_PATHS", "SERENEDB_DSN", "DB_PASS", "AWS_CREDENTIALS"}
        decisions = drv.env_decisions(names | {"UNREAD"}, names | {"VENDOR_ONLY"})
        self.assertEqual(decisions["DOC_ENGINE"], "mirror")
        self.assertEqual(decisions["VISION_SPARSE_MODEL"], "mirror")
        for name in ("MYSQL_ROOT_PASSWORD", "HF_TOKEN", "LLM_API_KEY", "SERENEDB_DSN", "DB_PASS", "AWS_CREDENTIALS"):
            self.assertEqual(decisions[name], "not mirrored: a secret")
        self.assertTrue(decisions["DEVICE"].startswith("not mirrored: isolation"))
        self.assertTrue(decisions["RAGFLOW_SYMBOL_MAP_PATHS"].startswith("not mirrored"))
        self.assertNotIn("UNREAD", decisions)
        self.assertNotIn("VENDOR_ONLY", decisions)

    def test_env_mirror_is_an_allowlist_and_never_mirrors_isolation_names(self):
        names = {"CUDA_VISIBLE_DEVICES", "HF_HUB_OFFLINE", "DB_TYPE", "SOME_NEW_URL", "MAX_CONTENT_LENGTH"}
        decisions = drv.env_decisions(names, names)
        self.assertEqual(decisions["MAX_CONTENT_LENGTH"], "mirror")
        for name in ("CUDA_VISIBLE_DEVICES", "HF_HUB_OFFLINE", "DB_TYPE"):
            self.assertEqual(decisions[name], "not mirrored: set by the isolation")
        self.assertEqual(decisions["SOME_NEW_URL"], "not mirrored: not on the allowlist")
        self.assertFalse(drv.ENV_MIRROR_ALLOWED & drv.ISOLATION_ENV)
        self.assertFalse([n for n in drv.ENV_MIRROR_ALLOWED if drv.ENV_SECRET.search(n)])

    def test_isolation_env_matches_canonical_bootstrap(self):
        import ast
        with open(os.path.join(HERE, "canonical_bootstrap.py"), encoding="utf-8") as stream:
            tree = ast.parse(stream.read())
        keys = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "update" and \
                    "environ" in ast.dump(node.func):
                keys |= {k.arg for k in node.keywords}
        self.assertTrue(keys)
        self.assertEqual(drv.ISOLATION_ENV, frozenset(keys | {"RAGFLOW_CONFIG"}))

    def test_env_mirror_reads_values_of_allowlisted_names_only(self):
        calls = []

        def fake_exec(argv, timeout=30, input_text=None):
            calls.append(argv[-1])
            if "cmdline" in argv[-1]:
                return 0, "57\n", ""
            if "cut -d=" in argv[-1]:
                return 0, "DOC_ENGINE\nCUDA_VISIBLE_DEVICES\nSOME_NEW_URL\nMYSQL_PASSWORD\n", ""
            return 0, "DOC_ENGINE=qdrant\nSOME_NEW_URL=http://u:pw@h\nMYSQL_PASSWORD=pw\n", ""
        env, record = drv.env_mirror(fake_exec, vendor_names={"DOC_ENGINE", "CUDA_VISIBLE_DEVICES", "SOME_NEW_URL",
                                                              "MYSQL_PASSWORD"})
        self.assertEqual(env, {"DOC_ENGINE": "qdrant"})
        self.assertIn("(DOC_ENGINE)=", calls[-1])
        self.assertNotIn("pw", json.dumps(record))


class HarnessProtocolTests(unittest.TestCase):
    """The driver's harness client against a local stand-in program (the same line protocol)."""
    PROGRAM = r'''
import json, sys
boot = json.loads(sys.stdin.readline())
sys.stderr.write("vendored log line with %s inside\n" % boot["secrets"]["mysql_password"]); sys.stderr.flush()
print(json.dumps({"ready": True, "echo": boot["secrets"]["minio_password"], "conf": boot["conf"]}), flush=True)
for line in sys.stdin:
    d = json.loads(line)
    if d["op"] == "quit":
        break
    print(json.dumps({"http": 200, "op": d["op"], "body": {"code": 0, "data": {"chunks": [{"id": "c"}]}},
                      "adapters": {}}), flush=True)
'''

    MYSQL_PW = 'pw"my\\sql'      # a quote and a backslash: its JSON and repr forms differ from the literal

    def local(self, tmp, program):
        class Local(drv.Harness):
            def command(inner):
                return [sys.executable, "-c", program]
        secrets = {"mysql_password": self.MYSQL_PW, "minio_user": "admin", "minio_password": "Zq7"}
        return Local("local", tmp, {"conf": "x: 1"}, secrets, start_timeout=30, request_timeout=30)

    def close(self, harness):
        harness.proc.stdin.write(b'{"op": "quit"}\n')
        harness.proc.stdin.flush()
        harness.proc.wait(10)
        for pipe in (harness.proc.stdin, harness.proc.stdout, harness.proc.stderr):
            pipe.close()

    def test_secrets_go_on_stdin_and_every_form_is_scrubbed_from_stderr(self):
        tmp = tempfile.mkdtemp()
        try:
            program = self.PROGRAM.replace(
                'sys.stderr.write("vendored log line with %s inside\\n" % boot["secrets"]["mysql_password"])',
                'pw = boot["secrets"]["mysql_password"]; sys.stderr.write("lit %s json %s repr %r short [%s]\\n" % '
                '(pw, json.dumps(pw), pw, boot["secrets"]["minio_password"]))').replace(
                '"echo": boot["secrets"]["minio_password"], ', '')
            harness = self.local(tmp, program)
            self.assertTrue(harness.start()["ready"])
            self.assertEqual(harness.retrieve({"q": 1})["http"], 200)
            self.close(harness)
            with open(os.path.join(tmp, "local.stderr.log"), "rb") as stream:
                log = stream.read()
            for form in (self.MYSQL_PW, json.dumps(self.MYSQL_PW)[1:-1], repr(self.MYSQL_PW)[1:-1]):
                self.assertNotIn(form.encode(), log)
            self.assertIn(b"short [<redacted>]", log)              # no length floor
            self.assertGreaterEqual(harness.scrubbed, 4)
            self.assertEqual(harness.stdout_secret_hits, 0)
        finally:
            shutil.rmtree(tmp)

    def test_scrub_redacts_overlapping_secrets_without_a_remainder(self):    # N4
        harness = drv.Harness("x", "/nonexistent", {}, {"mysql_password": "r4nd0m", "minio_user": "admin",
                                                         "minio_password": "admin_s3cr3t"})
        self.assertEqual(harness.scrub(b"login admin_s3cr3t failed"), b"login <redacted> failed")
        self.assertEqual(harness.scrub(b"user admin, key admin_s3cr3t."), b"user <redacted>, key <redacted>.")
        harness = drv.Harness("x", "/nonexistent", {}, {"minio_password": "s3cr3t_admin", "minio_user": "admin",
                                                         "mysql_password": "_s3"})
        self.assertEqual(harness.scrub(b"[s3cr3t_admin]"), b"[<redacted>]")
        harness = drv.Harness("x", "/nonexistent", {}, {"mysql_password": "abcXY", "minio_password": "XYdef"})
        self.assertEqual(harness.scrub(b"<abcXYdef>"), b"<<redacted>>")          # overlapping, neither inside the other
        self.assertEqual(harness.scrub(b"clean line"), b"clean line")

    def test_stdout_is_never_rewritten_a_secret_withholds_the_answer(self):
        tmp = tempfile.mkdtemp()
        try:
            program = self.PROGRAM.replace('"echo": boot["secrets"]["minio_password"], ', '').replace(
                '"body": {"code": 0, "data": {"chunks": [{"id": "c"}]}}',
                '"body": {"code": 0, "data": {"chunks": [{"id": "c", "content": "administration " + '
                '(boot["secrets"]["mysql_password"] if d.get("leak") else "")}]}}')
            harness = self.local(tmp, program)
            harness.start()
            clean = harness.retrieve({"q": 1})
            self.assertEqual(clean["body"]["data"]["chunks"][0]["content"], "administration ")   # the user: unaltered
            leak = harness.request({"op": "retrieve", "leak": True})
            self.assertIsNone(leak["http"])
            self.assertEqual(leak["secret_in_stdout"], 1)
            self.assertNotIn(self.MYSQL_PW, json.dumps(leak))
            self.assertTrue(drv.adapter_problems(leak))
            self.assertEqual(harness.stdout_secret_hits, 1)
            self.close(harness)
        finally:
            shutil.rmtree(tmp)

    def test_a_secret_in_the_ready_line_fails_the_start_up(self):
        tmp = tempfile.mkdtemp()
        try:
            harness = self.local(tmp, self.PROGRAM)              # its ready line echoes the MinIO password
            with self.assertRaises(drv.DriverAbort):
                harness.start()
            harness.proc.kill()
            harness.proc.wait(10)
            for pipe in (harness.proc.stdin, harness.proc.stdout, harness.proc.stderr):
                pipe.close()
        finally:
            shutil.rmtree(tmp)

    def test_the_harness_container_command_is_hardened_and_carries_no_secret(self):
        cmd = drv.Harness("n", "/tmp", {}, {"mysql_password": "pw"}).command()
        joined = " ".join(cmd)
        for flag in ("--network host", "--user 0:1000", "--read-only", "--cap-drop ALL",
                     "--security-opt no-new-privileges", "--tmpfs /tmp", "--rm -i"):
            self.assertIn(flag, joined)
        self.assertNotIn("pw", cmd)
        self.assertTrue(all(v.endswith(":ro") for i, v in enumerate(cmd) if i and cmd[i - 1] == "-v"))


# ================================================================================================ driver: phases
class Up:
    """A started host server stand-in around a real Q1-e1 core (the test owns its lifecycle)."""

    def __init__(self, server):
        self.server, self.started, self.stopped = server, 0, 0

    def start(self):
        self.started += 1

    def stop(self):
        self.stopped += 1


class FakeHarness:
    """The harness side of P2/P4 on the real Q1-e1 servers: start-up reads GET / and GET /collections through the proxy;
    a retrieval sends points/query and /embed; adapters and timing as scripted."""
    script = {}

    def __init__(self, name, out_dir, boot, secrets):
        self.rs = FakeHarness.rs
        self.scrubbed, self.ready = 0, None

    def start(self):
        td.post("http://127.0.0.1:%d/" % self.rs.proxy_port, b"", "GET")
        td.post("http://127.0.0.1:%d/collections" % self.rs.proxy_port, b"", "GET")
        if FakeHarness.script.get("startup_embed"):            # a model-host request during start-up
            try:
                td.post("http://127.0.0.1:%d/embed" % self.rs.embed_port, b'{"inputs": ["s"]}')
            except Exception:
                pass
        self.ready = {"ready": True, "counters": dict(FakeHarness.script.get("startup_counters") or {})}
        return self.ready

    def retrieve(self, payload):
        td.post("http://127.0.0.1:%d/collections/c1/points/query" % self.rs.proxy_port, b'{"limit": 3}')
        td.post("http://127.0.0.1:%d/embed" % self.rs.embed_port, b'{"inputs": ["q"]}')
        return dict(td.OK_ANSWER, adapters=dict(FakeHarness.script.get("adapters") or {}))

    def stats(self):
        return {"stats": dict(FakeHarness.script.get("stats") or {}), "logs": {}}

    def stop(self):
        pass


class ProdPhaseTests(unittest.TestCase):
    CASES = [{"id": "k1", "prod": {"question": "q"}, "rerank": False},
             {"id": "k2", "prod": {"question": "q2"}, "rerank": True}]

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.out = tempfile.mkdtemp()
        self.rs = td.RealServers(self.root)
        FakeHarness.rs = self.rs
        FakeHarness.script = {}

    def tearDown(self):
        self.rs.close()
        shutil.rmtree(self.root)
        shutil.rmtree(self.out)

    def run_phase(self):
        servers = self.rs.driver_servers()
        modes = {"ro": {"qdrant": {"mode": "record", "write": "P.t"}},
                 "host": {"embedding": {"mode": "record", "write": "M.t"}}}
        return drv.prod_harness_phase("p2", "t", self.out, self.CASES, modes["ro"], modes, {}, "conf", {},
                                      root=self.root, harness_cls=FakeHarness,
                                      servers={"ro": Up(servers["proxy"]), "host": Up(servers["model"])}, settle_s=0)

    def test_a_clean_phase_records_the_startup_window_and_every_case(self):
        result = self.run_phase()
        self.assertTrue(result["ok"], json.dumps(result, default=str)[:3000])
        startup = drv.load_store(self.root, "P.t", "startup")
        self.assertEqual(sorted(e["path"] for e in startup["entries"]), ["/", "/collections"])
        for k in ("k1", "k2"):
            self.assertTrue(drv.load_store(self.root, "P.t", k))
            self.assertTrue(drv.load_store(self.root, "M.t", k))
        self.assertEqual(result["refusals"], {})

    def test_an_adapter_refusal_in_a_case_fails_it_and_the_phase(self):
        FakeHarness.script = {"adapters": {"sql.refused": 1}, "stats": {"sql.refused": 1}}
        result = self.run_phase()
        self.assertFalse(result["ok"])
        self.assertIn({"api": "adapter refusal sql.refused=1"}, result["cases"]["k1"]["failures"])
        self.assertEqual(result["refusals"], {"sql.refused": 1})

    def test_a_refusal_during_start_up_fails_the_phase(self):
        FakeHarness.script = {"startup_counters": {"socket.denied_named": 1}}
        result = self.run_phase()
        self.assertFalse(result["ok"])
        self.assertEqual(result["startup"]["failures"], [{"startup_refusals": {"socket.denied_named": 1}}])

    def test_a_delta_between_the_startup_window_and_the_first_case_fails_the_run(self):
        servers = self.rs.driver_servers()
        ro = Up(servers["proxy"])
        orig_end = servers["proxy"].end

        def end_then_straggler(case):
            answer = orig_end(case)
            if case == "startup":                      # a request after end(startup), before begin(k1)
                td.post("http://127.0.0.1:%d/collections/c1/index" % self.rs.proxy_port, b"{}", "DELETE")
            return answer
        servers["proxy"].end = end_then_straggler
        modes = {"ro": {"qdrant": {"mode": "record", "write": "P.t"}},
                 "host": {"embedding": {"mode": "record", "write": "M.t"}}}
        result = drv.prod_harness_phase("p2", "t", self.out, self.CASES, modes["ro"], modes, {}, "conf", {},
                                        root=self.root, harness_cls=FakeHarness,
                                        servers={"ro": ro, "host": Up(servers["model"])}, settle_s=0)
        self.assertFalse(result["ok"])
        self.assertTrue(any(f["rule"] == 2 and f["server"] == "ro" and f["before_case"] == "k1"
                            for f in result["run_failures"]), result["run_failures"])

    def test_a_model_host_request_during_start_up_fails_the_run(self):
        FakeHarness.script = {"startup_embed": True}
        result = self.run_phase()
        self.assertFalse(result["ok"])
        self.assertTrue(any(f["rule"] == 2 and f["server"] == "host" and f["before_case"] == "k1"
                            for f in result["run_failures"]), result["run_failures"])

    def test_labelled_modes_read_the_run_and_write_their_own_stores(self):
        b = blk("r1", P="FX1", R="FX1", Pstartup="FX1", T4P="FX1", T4H="FX1")
        m = drv.p2_modes(b)
        self.assertEqual(m["ro"]["qdrant"]["write"], "PFX1.r1")
        self.assertEqual((m["host"]["rerank"]["read"], m["host"]["rerank"]["write"]), ("M.r1", "RFX1.r1"))
        self.assertEqual(m["host"]["embedding"], {"mode": "replay", "read": "M.r1"})
        self.assertEqual(drv.p2_modes(blk("r1"))["ro"]["qdrant"]["write"], "P.r1")
        p4 = drv.p4_modes(b)
        self.assertEqual((p4["prod"]["ro"]["qdrant"]["read"], p4["prod"]["ro"]["qdrant"]["write"]), ("F.r1", "T4PFX1.r1"))
        self.assertEqual(p4["prod"]["ro"]["qdrant"]["fallback"]["store"], "PFX1.r1")
        self.assertEqual(p4["prod_startup"]["qdrant"], {"mode": "replay", "read": "PFX1.r1", "write": "T4PFX1.r1"})
        self.assertEqual({v["write"] for v in p4["prod"]["host"].values()}, {"T4HFX1.r1"})
        self.assertEqual((p4["lab"]["proxy"]["qdrant"]["read"], p4["lab"]["proxy"]["qdrant"]["write"]),
                         ("L.r1", "T4L.r1"))


def blk(run, rundir="/nonexistent", **labels):
    """A block entry: every kind unlabelled unless named (e.g. P="FX1")."""
    lab = {k: "" for k in drv.BLOCK_KINDS}
    lab.update(labels)
    return {"name": "b", "run": run, "cases": [], "labels": lab, "rundir": rundir}


class IsolatedRepo(unittest.TestCase):
    """A private repository tree for the compare tests (q1e3 fix round 2, finding 5): drv.REPO and the roots derived
    from it point at a mkdtemp, so no test writes into the live checkout."""

    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="q1e-prod-repo-")
        evidence = os.path.join(self.repo, "docs", "q1e3")
        self._isolation = [mock.patch.object(drv, name, value) for name, value in (
            ("REPO", self.repo), ("STORE_ROOT", os.path.join(self.repo, ".runtime", "q1e", "stores")),
            ("EVIDENCE_ROOT", evidence), ("INDEX_FILE", os.path.join(evidence, "blocks.json")),
            ("RETAIN_ROOT", os.path.join(self.repo, ".runtime", "q1e", "q1e3", "evidence")),
            ("WINDOW_EVIDENCE", os.path.join(evidence, "window")))]
        for patch in self._isolation:
            patch.start()

    def tearDown(self):
        for patch in reversed(self._isolation):
            patch.stop()
        shutil.rmtree(self.repo, ignore_errors=True)


def repo_tmp():
    """A temporary directory inside the (patched, private) repository tree."""
    return tempfile.mkdtemp(dir=drv.REPO)


def index_of(run, rundir, case_ids, cases_file=None, **labels):
    lab = {k: "" for k in drv.BLOCK_KINDS}
    lab.update(labels)
    return {"runs": {run: {"rundir": os.path.relpath(rundir, drv.REPO), "proof": "X"}},
            "blocks": {"b": {"run": run, "cases": list(case_ids), "labels": lab,
                             "cases_file": cases_file or {"path": "cases.json", "sha256": "0" * 64}}}}


# ================================================================================================ driver: P3 stages
FILTER = {"must": [{"key": "kb_id", "match": {"any": ["kb"]}}]}


def entry(path, body, status=200, method="POST", response=None, source="upstream", key=None, klass="qdrant"):
    canonical = qc.canonical_body(json.dumps(body).encode()) if body is not None else ""
    return {"method": method, "path": path, "request": canonical, "status": status, "class": klass,
            "key": key or qc.request_key("", method, path, "", canonical), "source": source,
            "response": json.dumps(response) if response is not None else ""}


TEXT = {"limit": 1024, "query": {"fusion": "rrf"}, "with_payload": True, "prefetch": [
    {"query": [0.1, 0.2], "using": "dense", "filter": FILTER, "score_threshold": 0.2, "limit": 1024},
    {"query": {"indices": [1], "values": [1.5]}, "using": "sparse", "filter": FILTER, "limit": 1024}]}
VISION_DENSE = {"limit": 20, "query": {"nearest": [[0.1], [0.2]]}, "using": "vision_late", "with_payload": True,
                "prefetch": [{"query": [[0.3]], "using": "vision_dense", "filter": FILTER, "limit": 128}]}
VISION_3STAGE = {"limit": 20, "query": [[0.1]], "using": "vision_late", "score_threshold": 0.5,
                 "params": {"quantization": {"rescore": True, "oversampling": 2.0}}, "prefetch": [
                     {"query": [[0.2]], "using": "vision_pooled", "limit": 64,
                      "prefetch": {"query": [0.4], "using": "vision_global", "filter": FILTER, "limit": 512}},
                     {"query": {"indices": [3], "values": [0.7]}, "using": "sparse", "filter": FILTER, "limit": 24}]}
VISION_SPARSE = {"limit": 24, "query": {"nearest": {"indices": [1], "values": [2.0]}}, "using": "sparse",
                 "filter": FILTER, "with_payload": True}
TP = "/collections/ragflow_t/points/query"
VP = "/collections/ragflow_t_kb_vision/points/query"


class StageTests(unittest.TestCase):
    def test_every_structure_is_promoted_with_its_own_filter_threshold_and_limit(self):
        stages = drv.extract_stages([entry(TP, TEXT), entry(VP, VISION_DENSE), entry(VP, VISION_3STAGE),
                                     entry(VP, VISION_SPARSE), entry(VP, VISION_SPARSE, status=500),
                                     entry("/collections/ragflow_t/points/scroll", {"limit": 1})])
        by = {s["stage"]: s for s in stages}
        self.assertEqual([s["stage"] for s in stages],
                         ["text_dense", "text_sparse", "vision_dense_expr_stage1", "vision_dense_expr_maxsim",
                          "vision_3stage_global", "vision_3stage_pooled", "vision_3stage_maxsim",
                          "vision_sparse_sibling", "vision_sparse"])
        self.assertEqual(by["text_dense"]["body"], {"query": [0.1, 0.2], "using": "dense", "filter": FILTER,
                                                    "score_threshold": 0.2, "limit": 1024, "with_payload": False,
                                                    "with_vector": False})
        self.assertEqual(by["text_sparse"]["gate"], "drift")
        self.assertEqual(by["vision_3stage_global"]["body"]["filter"], FILTER)
        self.assertEqual(by["vision_3stage_global"]["body"]["using"], "vision_global")
        self.assertNotIn("filter", by["vision_3stage_pooled"]["body"])
        self.assertEqual(by["vision_3stage_pooled"]["body"]["prefetch"]["using"], "vision_global")
        maxsim = by["vision_3stage_maxsim"]["body"]
        self.assertEqual(len(maxsim["prefetch"]), 1)
        self.assertEqual((maxsim["score_threshold"], maxsim["params"]["quantization"]["rescore"]), (0.5, True))
        self.assertEqual(by["vision_sparse_sibling"]["gate"], "c")
        self.assertEqual(by["vision_sparse"]["body"]["filter"], FILTER)
        self.assertEqual(by["vision_dense_expr_maxsim"]["body"]["prefetch"], VISION_DENSE["prefetch"])
        self.assertEqual(VISION_3STAGE["prefetch"][0]["prefetch"]["using"], "vision_global")   # input untouched

    def test_a_failed_stage_send_fails_its_case(self):
        req = drv.stage_request(lambda stages: [200, 503])
        self.assertEqual(drv.stage_check(req([{}, {}])), ["stage sends failed: [200, 503]"])
        self.assertEqual(drv.stage_check(drv.stage_request(lambda stages: [200])([{}, {}])),
                         ["stage sends failed: [200]"])
        self.assertEqual(drv.stage_check(drv.stage_request(lambda stages: [200, 200])([{}, {}])), [])


# ================================================================================================ driver: gates
def points(*pairs):
    return {"result": {"points": [{"id": i, "score": s} for i, s in pairs]}, "status": "ok"}


class GateTests(unittest.TestCase):
    def test_gate_a_compares_the_bodies_as_multisets(self):
        lab = [entry(TP, TEXT), entry(TP, TEXT), entry("/collections/x", None, method="GET")]
        self.assertTrue(drv.gate_a_qdrant(lab, [entry(TP, TEXT), entry(TP, TEXT)])["equal"])
        once = drv.gate_a_qdrant(lab, [entry(TP, TEXT)])
        self.assertFalse(once["equal"])
        self.assertEqual(once["only_lab"], [{"path": TP, "count": 1}])
        changed = dict(TEXT, limit=1023)
        self.assertFalse(drv.gate_a_qdrant(lab, [entry(TP, TEXT), entry(TP, changed)])["equal"])
        self.assertFalse(drv.gate_a_qdrant([], [])["equal"])
        scroll = "/collections/ragflow_t/points/scroll"
        a = {"filter": {"must": [{"key": "id", "match": {"any": ["x", "y"]}}]}, "limit": 256}
        b = {"filter": {"must": [{"key": "id", "match": {"any": ["y", "x"]}}]}, "limit": 256}
        order = drv.gate_a_qdrant([entry(scroll, a)], [entry(scroll, b)])
        self.assertFalse(order["equal"])
        self.assertTrue(order["differ_only_in_match_any_order"])
        self.assertEqual(order["per_route"], {"query": None, "scroll": False, "by_id": None})
        mixed = drv.gate_a_qdrant([entry(TP, TEXT), entry(scroll, a)], [entry(TP, TEXT), entry(scroll, b)])
        self.assertEqual(mixed["per_route"], {"query": True, "scroll": False, "by_id": None})
        self.assertFalse(drv.gate_a_qdrant(lab, [entry(TP, TEXT), entry(TP, changed)])["differ_only_in_match_any_order"])

    def test_gate_a_encode_fails_on_a_replay_miss(self):
        model = [entry("/embed", {"i": 1}, klass="embedding"), entry("/pooling", {"i": 1}, klass="visual")]
        hit = lambda p: {"endpoint": "embed", "path": p, "source": "replay:M.t", "status": 200, "key": p}
        answer = {"summary": {"occurrences": [hit("/embed"), hit("/pooling")]}}
        self.assertTrue(drv.gate_a_encode(model, answer)["equal"])
        miss = {"endpoint": "embed", "path": "/pooling", "source": None, "status": 500, "failure": "unknown",
                "key": "x"}
        row = drv.gate_a_encode(model, {"summary": {"occurrences": [hit("/embed"), miss]}})
        self.assertFalse(row["equal"])
        self.assertEqual(row["misses"][0]["failure"], "unknown")

    def occ(self, method, path, source="upstream", status=200, latency=5, failure=None, n=1):
        return {"key": qc.request_key("", method, path, "", ""), "method": method, "path": path, "source": source,
                "status": status, "latency_ms": latency, "failure": failure, "occurrence": n}

    def test_v3_subtracts_the_gateway_index_get_before_comparing(self):
        coll = "/collections/c1"
        p1 = {"summary": {"occurrences": [self.occ("GET", coll), self.occ("GET", coll, n=2)]}}
        p2 = {"summary": {"occurrences": [self.occ("GET", coll), self.occ("PUT", coll + "/index", source="canned")]}}
        self.assertEqual(drv.v3_flags(p1, p2), [])
        p2_no_put = {"summary": {"occurrences": [self.occ("GET", coll)]}}
        flags = drv.v3_flags(p1, p2_no_put)
        self.assertEqual([f["flag"] for f in flags], ["count"])

    def test_v3_flags_slow_calls_candidates_client_gone_and_retries(self):
        coll = "/collections/c1"
        p1 = {"summary": {"slow": [{"call": "POST q", "elapsed_ms": 11000}],
                          "timeout_candidates": [{"call": "POST q", "timeout_candidate": ["margin"]}],
                          "failures": [{"failure": "client_gone", "path": "q"}],
                          "occurrences": [self.occ("GET", coll, status=502, failure="upstream_error"),
                                          self.occ("GET", coll, n=2)]}}
        p2 = {"summary": {"occurrences": [self.occ("GET", coll), self.occ("GET", coll, n=2)]}}
        kinds = [f["flag"] for f in drv.v3_flags(p1, p2)]
        self.assertEqual(sorted(kinds), ["client_gone", "retry_after_failure_or_margin", "slow", "timeout_candidate"])

    def test_v3_ignores_canned_and_replayed_occurrences(self):
        p1 = {"summary": {"occurrences": [self.occ("POST", "/q", source="replay:L.t")]}}
        p2 = {"summary": {"occurrences": [self.occ("PUT", "/collections/c9", source="canned")]}}
        self.assertEqual(drv.v3_flags(p1, p2), [])

    STAGES = [{"stage": "text_dense", "gate": "b", "collection": "c", "path": TP, "body": {"a": 1}},
              {"stage": "vision_sparse", "gate": "c", "collection": "v", "path": VP, "body": {"b": 1}},
              {"stage": "vision_dense_expr_stage1", "gate": "b", "collection": "v", "path": VP, "body": {"c": 1}}]

    def answers(self, bodies_points, drop=()):
        return [entry(s["path"], s["body"], response=bodies_points[i]) for i, s in enumerate(self.STAGES)
                if i not in drop]

    def test_gate_bc_compares_ids_and_scores_exactly(self):
        lab = [points(("p1", 0.9), ("p2", 0.8)), points(("p3", 1.5)), points(("p4", 0.1))]
        prod = [points(("p1", 0.9), ("p2", 0.8)), points(("p3", 1.5000001)), points(("p4", 0.1))]
        rows = drv.gate_bc(self.answers(lab), self.answers(prod), self.STAGES)
        self.assertEqual([r["outcome"] for r in rows], ["passed", "failed", "passed"])
        self.assertEqual(rows[1]["reason"], "ids or scores differ")
        self.assertAlmostEqual(rows[1]["overlap_max_abs_score_diff"], 1e-7)
        self.assertEqual(rows[0]["max_abs_score_diff"], 0.0)

    def test_gate_bc_pairs_by_request_key_and_a_missing_answer_fails_only_its_stage(self):
        same = [points(("p1", 0.9)), points(("p3", 1.5)), points(("p4", 0.1))]
        rows = drv.gate_bc(self.answers(same), self.answers(same, drop=(1,)), self.STAGES)
        self.assertEqual([r["outcome"] for r in rows], ["passed", "failed", "passed"])
        self.assertTrue(rows[1]["reason"].startswith("no 2xx answer"), rows[1])
        reordered = list(reversed(self.answers(same)))         # record order does not matter, the key does
        self.assertEqual([r["outcome"] for r in drv.gate_bc(self.answers(same), reordered, self.STAGES)],
                         ["passed"] * 3)
        status = [dict(e, status=503) if i == 2 else e for i, e in enumerate(self.answers(same))]
        self.assertEqual(drv.gate_bc(self.answers(same), status, self.STAGES)[2]["outcome"], "failed")

    def test_gate_bc_pairs_repeated_bodies_by_occurrence(self):
        stages = [self.STAGES[0], dict(self.STAGES[0], stage="text_dense_again")]
        lab = [entry(TP, {"a": 1}, response=points(("p1", 0.9))), entry(TP, {"a": 1}, response=points(("p2", 0.8)))]
        prod = [entry(TP, {"a": 1}, response=points(("p1", 0.9))), entry(TP, {"a": 1}, response=points(("p2", 0.7)))]
        self.assertEqual([r["outcome"] for r in drv.gate_bc(lab, prod, stages)], ["passed", "failed"])

    def test_gate_bc_unparsable_fails_and_both_empty_is_vacuous(self):
        stage = self.STAGES[:1]
        bad = [dict(entry(TP, {"a": 1}), response="not json")]
        good = [entry(TP, {"a": 1}, response=points(("p1", 0.9)))]
        self.assertEqual(drv.gate_bc(bad, bad, stage)[0]["outcome"], "failed")
        self.assertEqual(drv.gate_bc(good, [entry(TP, {"a": 1}, response={"status": "ok"})], stage)[0]["outcome"],
                         "failed")
        empty = [entry(TP, {"a": 1}, response=points())]
        row = drv.gate_bc(empty, list(empty), stage)[0]
        self.assertEqual(row["outcome"], "vacuous")
        self.assertEqual(drv.gate_counts([row]), {"exercised": 1, "passed": 0, "failed": 0, "vacuous": 1,
                                                  "downstream": 0, "recorded_drift": 0, "unexercised": 0})

    def test_gate_d_gates_ids_scores_totals_and_aggregates(self):
        chunk = {"id": "c1", "similarity": 0.5, "vector_similarity": 0.4, "term_similarity": 0.6, "content": "x"}
        answer = lambda chunks, total=1, aggs=None: {"http": 200, "body": {"code": 0, "data": {
            "chunks": chunks, "total": total, "doc_aggs": aggs or [{"doc_id": "d", "count": 1}]}}}
        self.assertTrue(drv.gate_d(answer([chunk]), answer([chunk]))["equal"])
        for other in (answer([dict(chunk, similarity=0.51)]), answer([dict(chunk, id="c2")]), answer([chunk], 2),
                      answer([chunk], aggs=[{"doc_id": "d", "count": 2}]), answer([dict(chunk, term_similarity=0)])):
            with self.subTest(other=other):
                self.assertFalse(drv.gate_d(answer([chunk]), other)["equal"])
        content = drv.gate_d(answer([chunk]), answer([dict(chunk, content="y")]))
        self.assertTrue(content["equal"])
        self.assertEqual(content["other_chunk_field_diffs"], {"content": 1})

    def test_rerank_transcripts_compare_keys_in_order(self):
        a = [entry("/score", {"q": 1}, klass="rerank"), entry("/score", {"q": 2}, klass="rerank")]
        self.assertTrue(drv.rerank_transcript(a, list(a))["equal"])
        self.assertFalse(drv.rerank_transcript(a, list(reversed(a)))["equal"])


class CompareTests(IsolatedRepo):
    """compare() over a synthetic run directory and store root."""

    def setUp(self):
        super().setUp()
        self.root, self.rundir = tempfile.mkdtemp(), repo_tmp()

    def tearDown(self):
        shutil.rmtree(self.root)
        shutil.rmtree(self.rundir, ignore_errors=True)
        super().tearDown()

    def store(self, name, case, entries):
        path = qc.store_path(self.root, name, case)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as stream:
            json.dump({"entries": entries}, stream)

    def write(self, rel, doc):
        drv.write_json(os.path.join(self.rundir, rel), doc)

    def cmp(self, cases, vectors_doc=None):
        return drv.compare(index_of("t", self.rundir, [c["id"] for c in cases]), cases, root=self.root,
                           vectors_doc=vectors_doc)

    def build(self, prod_failures=(), lab_model_failures=(), skip_end=None):
        k = "k1"
        vis = entry(VP, VISION_SPARSE, response=points(("v1", 2.0)))
        lab = [entry(TP, TEXT, response=points(("a", 0.9))), vis]
        self.store("L.t", k, lab)
        self.store("P.t", k, [entry(TP, TEXT, response=points(("a", 0.8))), vis])
        self.store("M.t", k, [entry("/embed", {"i": 1}, klass="embedding")])
        stages = drv.extract_stages(lab)
        self.assertEqual([s["stage"] for s in stages], ["text_dense", "text_sparse", "vision_sparse"])
        xl = {"text_dense": points(("a", 0.5)), "text_sparse": points(("b", 0.4)), "vision_sparse": points(("v1", 2.0))}
        xp = dict(xl, text_sparse=points(("b", 0.3)))
        self.store("XL.t", k, [entry(s["path"], s["body"], response=xl[s["stage"]]) for s in stages])
        self.store("XP.t", k, [entry(s["path"], s["body"], response=xp[s["stage"]]) for s in stages])
        hit = {"endpoint": "embed", "path": "/embed", "source": "replay:M.t", "status": 200, "key": "e"}
        self.write("p2/k1/end.host.json", {"summary": {"occurrences": [hit]}})
        self.write("p1/k1/end.proxy.json", {"summary": {"occurrences": []}})
        self.write("p2/k1/end.ro.json", {"summary": {"occurrences": []}})
        chunk = {"id": "c1", "similarity": 0.5, "vector_similarity": 0.4, "term_similarity": 0.6}
        resp = {"http": 200, "body": {"code": 0, "data": {"chunks": [chunk], "total": 1, "doc_aggs": []}}}
        self.write("p4/lab/k1/response.json", resp)
        self.write("p4/prod/k1/response.json", resp)
        ends = {"p4/prod/k1/end.ro.json": prod_failures, "p4/prod/k1/end.host.json": (),
                "p4/lab/k1/end.proxy.json": (), "p4/lab/k1/end.model.json": lab_model_failures}
        for rel, failures in ends.items():
            if rel != skip_end:
                self.write(rel, {"summary": {"failures": list(failures)}})
        return [{"id": k, "rerank": False}]

    def test_compare_reports_each_gate_with_exercised_and_unexercised_kept_apart(self):
        doc = self.cmp(self.build())
        s = doc["summary"]
        self.assertEqual((s["a_qdrant"]["passed"], s["a_encode"]["passed"], s["d"]["passed"]), (1, 1, 1))
        self.assertEqual((s["b"]["passed"], s["c"]["passed"]), (1, 1))
        self.assertEqual(s["b"]["failed"], 0)
        self.assertIn("vision_3stage_global", s["b"]["unexercised_structures"])
        self.assertEqual([r["outcome"] for r in doc["drift"]["exact_not_gated"]], ["failed"])   # text sparse: drift
        self.assertEqual(doc["drift"]["text_live"]["k1"][0]["top1_equal"], True)

    def test_a_production_replay_unknown_is_a_gate_d_mismatch(self):
        doc = self.cmp(self.build([{"failure": "unknown", "path": TP}]))
        self.assertEqual(doc["summary"]["d"]["failed"], 1)
        self.assertEqual(doc["gates"]["d"][0]["diffs"][0]["field"], "replay")

    def test_a_lab_model_replay_miss_or_a_missing_end_file_is_a_gate_d_mismatch(self):
        doc = self.cmp(self.build(lab_model_failures=[{"failure": "past_count", "path": "/embed"}]))
        self.assertEqual(doc["summary"]["d"]["failed"], 1)
        self.assertEqual(doc["gates"]["d"][0]["diffs"][0]["failures"][0]["server"], "lab/model")
        shutil.rmtree(self.rundir)
        os.makedirs(self.rundir)
        doc = self.cmp(self.build(skip_end="p4/prod/k1/end.host.json"))
        self.assertEqual(doc["summary"]["d"]["failed"], 1)

    def test_every_phase_ok_is_surfaced(self):
        cases = self.build()
        gate = {"before": [], "after": []}
        self.write("p2/result.p2.json", {"ok": True, "data_gate": gate})
        self.write("p3/result.p3.json", {"ok": False, "data_gate": gate})
        self.write("p4/result.p4.json", {"ok": True, "data_gate": gate})
        doc = self.cmp(cases)
        phases = doc["blocks"]["b"]["phases"]
        self.assertEqual(set(phases), {"p1", "lf", "probe", "p2", "p3", "p4"})
        self.assertEqual({k: v["ok"] for k, v in phases.items()},
                         {"p1": None, "lf": None, "probe": None, "p2": True, "p3": False, "p4": True})
        self.assertEqual({k: v["pass"] for k, v in phases.items()},            # no rerank-on case: no probe to pass
                         {"p1": False, "lf": False, "probe": True, "p2": True, "p3": False, "p4": True})
        self.assertEqual(phases["p1"]["aborted"], "result missing")
        self.assertIn("no rerank-on case", phases["probe"]["unexercised"])
        self.assertFalse(doc["blocks"]["b"]["phases_ok"])

    def test_the_gate_bc_rows_pair_stage_bodies_with_the_recorded_answers(self):
        doc = self.cmp(self.build())
        self.assertEqual(doc["gates"]["b"][0]["lab_points"], 1)
        self.assertAlmostEqual(doc["drift"]["exact_not_gated"][0]["overlap_max_abs_score_diff"], 0.1)


    def test_existing_empty_p3_stores_fail_their_stages_and_only_absent_ones_are_unexercised(self):   # N5
        cases = self.build()
        for name in ("XL.t", "XP.t"):
            os.remove(qc.store_path(self.root, name, "k1"))
        doc = self.cmp(cases)
        self.assertEqual({r["outcome"] for r in doc["gates"]["b"] + doc["gates"]["c"]}, {"unexercised"})
        self.store("XL.t", "k1", [])
        self.store("XP.t", "k1", [])
        doc = self.cmp(cases)
        self.assertEqual({r["outcome"] for r in doc["gates"]["b"] + doc["gates"]["c"]}, {"failed"})
        self.assertEqual(doc["summary"]["b"]["unexercised"], 0)

    def vectors(self, status="equal", run="t", stage="vision_sparse"):
        return {"run": run, "rows": [{"case": "k1", "stage": stage, "collection": "ragflow_t_kb_vision",
                                      "per_id": {"v1": "equal", "v2": status}}]}

    def test_gate_c_differences_are_recorded_drift_only_with_equal_stored_vectors(self):   # ruling (c)
        cases = self.build()
        stages = drv.extract_stages(drv.store_entries(self.root, "L.t", "k1"))
        vis = [s for s in stages if s["stage"] == "vision_sparse"][0]
        os.remove(qc.store_path(self.root, "XP.t", "k1"))
        xp = [entry(s["path"], s["body"], response=points(("v1", 2.5), ("v2", 1.0)) if s is vis else
                    points(("a", 0.5)) if s["stage"] == "text_dense" else points(("b", 0.3))) for s in stages]
        self.store("XP.t", "k1", xp)
        row = self.cmp(cases, vectors_doc=self.vectors())["gates"]["c"][0]
        self.assertEqual(row["outcome"], "recorded_drift", row)
        self.assertEqual(row["overlap_score_diffs"], {"v1": 0.5})
        self.assertEqual(row["vector_check"], {"ids": 2, "equal": 2})
        doc = self.cmp(cases, vectors_doc=self.vectors())
        self.assertEqual((doc["summary"]["c"]["recorded_drift"], doc["summary"]["c"]["failed"],
                          doc["summary"]["c"]["exercised"]), (1, 0, 1))
        for vectors in (None, self.vectors("differ"), self.vectors(run="other"), self.vectors(stage="other"),
                        {"run": "t", "rows": [{"case": "k1", "stage": "vision_sparse",
                                               "collection": "ragflow_t_kb_vision", "per_id": {"v1": "equal"}}]}):
            with self.subTest(vectors=vectors):
                row = self.cmp(cases, vectors_doc=vectors)["gates"]["c"][0]
                self.assertEqual(row["outcome"], "failed")

    def test_p4_bodies_are_gated_fully(self):
        cases = self.build()
        lab = drv.store_entries(self.root, "L.t", "k1")
        self.store("T4L.t", "k1", lab)
        self.store("T4P.t", "k1", lab)
        self.assertEqual(self.cmp(cases)["gates"]["a_qdrant_p4"][0]["outcome"],
                         "passed")
        os.remove(qc.store_path(self.root, "T4P.t", "k1"))
        self.store("T4P.t", "k1", [lab[0], entry(VP, dict(VISION_SPARSE, limit=23), response=points(("v1", 2.0)))])
        row = self.cmp(cases)["gates"]["a_qdrant_p4"][0]
        self.assertEqual(row["outcome"], "failed")
        self.assertTrue(row["differing_pairs"][0]["inputs_equal"])


SP = "/collections/ragflow_t/points/scroll"


def scroll(ids):
    return {"filter": {"must": [{"key": "id", "match": {"any": list(ids)}}, {"key": "kb_id", "match": {"any": ["kb"]}}]},
            "limit": 256, "with_payload": True}


def chunk_points(*ids, score=1.0):
    return {"result": {"points": [{"id": "p-" + i, "score": score, "payload": {"id": i}} for i in ids]}}


class GateAAttributionTests(unittest.TestCase):
    """Operator ruling (a): a body built from preceding live answers is gated only when those answers were equal."""

    def sides(self, lab_answer, prod_answer, lab_scroll, prod_scroll):
        lab = [entry(VP, VISION_SPARSE, response=lab_answer), entry(SP, lab_scroll, response={"result": {}})]
        prod = [entry(VP, VISION_SPARSE, response=prod_answer), entry(SP, prod_scroll, response={"result": {}})]
        return lab, prod

    def test_a_body_from_differing_answers_is_downstream(self):
        lab, prod = self.sides(chunk_points("a", "b"), chunk_points("a", "c"), scroll(["a", "b"]), scroll(["a", "c"]))
        row = drv.gate_a_qdrant(lab, prod)
        self.assertEqual(row["outcome"], "downstream", row)
        self.assertEqual(row["differing_pairs"][0]["attribution"], "downstream")
        lab, prod = self.sides(chunk_points("a", "b", score=1.0), chunk_points("b", "a", score=2.0),
                               scroll(["a", "b"]), scroll(["b", "a"]))     # order only, scores differ
        self.assertEqual(drv.gate_a_qdrant(lab, prod)["outcome"], "downstream")

    def test_a_body_difference_with_equal_inputs_fails(self):
        lab, prod = self.sides(chunk_points("a", "b"), chunk_points("a", "b"), scroll(["a", "b"]), scroll(["b", "a"]))
        row = drv.gate_a_qdrant(lab, prod)
        self.assertEqual(row["outcome"], "failed")
        self.assertTrue(row["differing_pairs"][0]["inputs_equal"])

    def test_a_difference_not_drawn_from_the_answers_fails(self):
        lab, prod = self.sides(chunk_points("a", "b"), chunk_points("a", "c"), scroll(["a", "b"]), scroll(["a", "z"]))
        self.assertEqual(drv.gate_a_qdrant(lab, prod)["outcome"], "failed")
        lab, prod = self.sides(chunk_points("a", "b"), chunk_points("a", "c"), scroll(["a", "b"]),
                               dict(scroll(["a", "c"]), limit=255))
        self.assertEqual(drv.gate_a_qdrant(lab, prod)["outcome"], "failed")
        lab, prod = self.sides(chunk_points("a"), chunk_points("b"), scroll(["a"]), scroll(["b"]))
        prod.append(entry(SP, scroll(["b"]), response={"result": {}}))                  # unpaired body
        self.assertEqual(drv.gate_a_qdrant(lab, prod)["outcome"], "failed")

    def test_a_type_change_inside_a_list_is_never_a_string_difference(self):      # F1
        lab, prod = self.sides(chunk_points("a", "b"), chunk_points("a", "c"), scroll(["a", "b"]), scroll(["a", "c"]))
        self.assertEqual(drv.gate_a_qdrant(lab, prod)["outcome"], "downstream")
        for lab_value, prod_value in ((False, 0), (True, 1), (1, 1.0)):
            with self.subTest(lab=lab_value, prod=prod_value):
                ls, ps = scroll(["a", "b"]), scroll(["a", "c"])
                ls["filter"]["must"].append({"key": "available_int", "match": {"value": lab_value}})
                ps["filter"]["must"].append({"key": "available_int", "match": {"value": prod_value}})
                lab, prod = self.sides(chunk_points("a", "b"), chunk_points("a", "c"), ls, ps)
                self.assertEqual(drv.gate_a_qdrant(lab, prod)["outcome"], "failed")
                self.assertIsNone(drv.body_difference({"l": [{"v": lab_value}]}, {"l": [{"v": prod_value}]}))
        self.assertTrue(drv.strict_equal([1, "a"], [1, "a"]))

    def test_a_value_not_unique_to_its_sides_answers_fails(self):                    # F2 (fix round 3 ruling)
        a = entry(VP, VISION_SPARSE, response=chunk_points("x1", "x2"))              # equal on both sides
        b_lab = entry(TP, TEXT, response=chunk_points("y1"))                        # differs (the (c) drift)
        b_prod = entry(TP, TEXT, response=chunk_points("y2"))
        lab = [a, b_lab, entry(SP, scroll(["x1"]), response={"result": {}})]
        prod = [a, b_prod, entry(SP, scroll(["x2"]), response={"result": {}})]
        row = drv.gate_a_qdrant(lab, prod)                                          # drawn from the equal answer
        self.assertEqual(row["outcome"], "failed", row)
        self.assertIn("unique preceding answers", row["differing_pairs"][0]["reason"])
        both = {"result": {"points": [{"id": "p1", "payload": {"kb_id": "KB_A"}}, {"id": "p2", "payload": {"kb_id": "KB_B"}}]}}
        both_p = {"result": {"points": [{"id": "p1", "payload": {"kb_id": "KB_A"}}, {"id": "p3", "payload": {"kb_id": "KB_B"}}]}}
        kb = lambda v: {"filter": {"must": [{"key": "kb_id", "match": {"value": v}}]}, "limit": 256}
        lab = [entry(VP, VISION_SPARSE, response=both), entry(SP, kb("KB_B"), response={"result": {}})]
        prod = [entry(VP, VISION_SPARSE, response=both_p), entry(SP, kb("KB_A"), response={"result": {}})]
        self.assertEqual(drv.gate_a_qdrant(lab, prod)["outcome"], "failed")         # values on both sides' answers
        lab, prod = self.sides(chunk_points("a", "b", score=1.0), chunk_points("a", "b", score=2.0),
                               scroll(["a"]), scroll(["a", "b"]))                   # a shared id dropped (trade-off)
        row = drv.gate_a_qdrant(lab, prod)
        self.assertEqual(row["outcome"], "failed", row)
        self.assertIn("other side's preceding answers", row["differing_pairs"][0]["reason"])
        lab, prod = self.sides(chunk_points("a", "b", "s"), chunk_points("a", "c", "s"),
                               scroll(["s", "a", "b"]), scroll(["a", "s", "c"]))    # shared members reordered: only b, c
        row = drv.gate_a_qdrant(lab, prod)
        self.assertEqual(row["outcome"], "downstream", row)
        self.assertEqual(row["differing_pairs"][0]["differing_values"], {"lab": 1, "prod": 1, "reordered": 0})

    def test_a_reordering_needs_unique_answers_on_both_sides(self):                 # F2
        lab = [entry(VP, VISION_SPARSE, response=chunk_points("a", "b")),
               entry(TP, TEXT, response=chunk_points("q")), entry(SP, scroll(["a", "b"]), response={"result": {}})]
        prod = [entry(VP, VISION_SPARSE, response=chunk_points("a", "b")), entry(SP, scroll(["b", "a"]),
                                                                                 response={"result": {}})]
        row = drv.gate_a_qdrant(lab, prod)                                          # only lab has a unique answer
        self.assertEqual(row["outcome"], "failed", row)
        scroll_row = [p for p in row["differing_pairs"] if p["path"] == SP]          # (the query itself is unpaired)
        self.assertIn("reordering", scroll_row[0]["reason"], row)

    def test_the_first_differing_query_has_no_inputs_and_fails(self):
        lab = [entry(TP, TEXT, response=points(("a", 1.0)))]
        prod = [entry(TP, dict(TEXT, limit=1023), response=points(("a", 1.0)))]
        row = drv.gate_a_qdrant(lab, prod)
        self.assertEqual(row["outcome"], "failed")
        self.assertTrue(row["differing_pairs"][0]["inputs_equal"])


class ProofTests(unittest.TestCase):
    """The production proof over fake read-only selects (no production access)."""

    def select(self, sql):
        self.sql.append(sql)
        if sql.startswith("SELECT COLUMN_NAME"):
            return [{"COLUMN_NAME": "id"}, {"COLUMN_NAME": "api_key"}]
        if sql.startswith("SELECT COUNT(*)"):
            return [{"n": str(len(self.rows)), "x": "123"}]
        if sql.startswith("SHOW KEYS"):
            return [{"Column_name": "id", "Seq_in_index": "1"}]
        raise AssertionError(sql)

    def select_raw(self, sql):
        self.sql.append(sql)
        return ("r\n" + "".join(r + "\n" for r in self.rows)).encode()

    def setUp(self):
        self.sql, self.rows = [], ['[1, "sk-1"]', '[2, "sk-2"]']

    def test_small_tables_get_the_ordered_digest_and_large_ones_the_first_form_only(self):
        small = drv.table_digest("tenant_llm", self.select, self.select_raw)
        self.assertEqual(small["ordered_rows"], 2)
        self.assertEqual(small["primary_key"], ["id"])
        self.assertNotIn("sk-1", json.dumps(small))
        self.assertIn("SELECT JSON_ARRAY(`id`, `api_key`) AS r FROM `tenant_llm` ORDER BY `id`", self.sql)
        changed = drv.table_digest("tenant_llm", self.select,
                                   lambda sql: b"r\n[1, \"sk-1\"]\n[2, \"sk-\xb0\"]\n")   # not UTF-8: bytes hashed
        self.assertNotEqual(small["ordered_sha256"], changed["ordered_sha256"])
        self.assertEqual(small["bit_xor_crc32"], changed["bit_xor_crc32"])    # the first form alone misses it
        large = drv.table_digest("document", self.select, self.select_raw)
        self.assertNotIn("ordered_sha256", large)
        self.assertEqual(set(drv.ORDERED_DIGEST_TABLES), {"tenant_llm", "knowledgebase", "dialog"})

    def test_an_ordered_row_count_unequal_to_count_aborts(self):
        with self.assertRaises(drv.DriverAbort):
            drv.table_digest("dialog", self.select, lambda sql: b"r\n[1]\n")

    def test_a_failed_redis_read_aborts_the_proof(self):
        self.assertEqual(drv.parse_redis_read(0, 0, "1\nstring\n")["exists"], "1")
        for args in ((0, 1, "1\nstring\n"), (1, 0, "1\nstring\n"), (0, 0, ""), (0, 0, "NOAUTH\n"),
                     (0, 0, "1\n")):
            with self.subTest(args=args), self.assertRaises(drv.DriverAbort):
                drv.parse_redis_read(*args)
        self.assertIn(" && ", drv.REDIS_READ)

    def test_cmd_proof_writes_compares_and_refuses_on_abort(self):
        tmp = tempfile.mkdtemp()
        try:
            args = type("A", (), {"rundir": tmp, "which": "before"})()
            idle = lambda out, label: (True, {"out": "idle"})
            doc = {"tables": {"t": {"count": 1}}, "qdrant_counts": {}, "redis_secret_key": {}}
            self.assertEqual(drv.cmd_proof(args, proof=lambda: doc, idle_check=idle), 0)
            args.which = "after"

            def abort():
                raise drv.DriverAbort("redis read failed")
            self.assertEqual(drv.cmd_proof(args, proof=abort, idle_check=idle), 4)
            self.assertFalse(os.path.exists(os.path.join(tmp, "proof_after.json")))
            self.assertEqual(drv.cmd_proof(args, proof=lambda: dict(doc, qdrant_counts={"c": 2}), idle_check=idle), 1)
        finally:
            shutil.rmtree(tmp)


class ProbeAndAcceptanceTests(unittest.TestCase):
    def probe_doc(self):
        results = {"%d/%s" % (p, v): "refused by guard: x" for p in drv.PROBE_PORTS for v in ("resolve", "connect")}
        results.update({"process/%s" % n: "refused by guard: x" for n in drv.PROBE_PROCESSES})
        counters = {"socket.denied_named": 8, "process.refused": len(drv.PROBE_PROCESSES)}
        counters.update({"socket.denied_named.%d" % p: 2 for p in drv.PROBE_PORTS})
        return {"probe_sockets": results, "counters": counters}

    def test_probe_ok_needs_every_socket_and_process_refusal(self):
        self.assertTrue(drv.probe_ok(0, self.probe_doc()))
        self.assertFalse(drv.probe_ok(1, self.probe_doc()))
        created = self.probe_doc()
        created["probe_sockets"]["process/fork"] = "CREATED"
        self.assertFalse(drv.probe_ok(0, created))
        uncounted = self.probe_doc()
        uncounted["counters"]["process.refused"] -= 1
        self.assertFalse(drv.probe_ok(0, uncounted))
        missing = self.probe_doc()
        del missing["probe_sockets"]["process/mp_spawn"]
        self.assertFalse(drv.probe_ok(0, missing))
        other = self.probe_doc()
        other["counters"]["socket.denied_other"] = 1
        self.assertFalse(drv.probe_ok(0, other))

    def rundir(self, usage=(), storage=None, socket_startup=0, process=0, ro_refused=0,
               sql=None, startup_counters=None, probe=None, guard=True, skip=(), aborted=None):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        stats = dict(storage or {"storage.get": 42, "storage.http.GET": 43})
        stats.update({"sql.admitted": 62, "sql.read_only_checked": 1}, **(sql or {}))
        if process:
            stats["process.refused"] = process
        gate = {"before": [], "after": []}            # every snapshotted phase result carries ok and its data gate
        # `ok` stays true on the aborted fixture: the aborted check must stand on its own, never behind `ok`
        harness = {"harness_stats": {"stats": stats, "logs": {"usage": [{"site": s} for s in usage]}},
                   "settle": {"ro": {"counts": {"counts": {"refused": ro_refused, "forwarded": 5}}}},
                   "aborted": aborted, "ok": True, "data_gate": gate}
        files = {"p2/result.p2.json": harness,
                 "p4/result.p4.json": {"prod": harness, "aborted": aborted, "ok": True, "data_gate": gate},
                 "p3/result.p3.json": {"prod": {"settle": {"ro": {"counts": {"counts": {"refused": 0}}}}},
                                       "ok": True, "data_gate": gate}}
        ready = {"counters": dict({"socket.denied_named": socket_startup}, **(startup_counters or {}))}
        if guard:
            ready["processes"] = [{"program": "uname", "count": 1}]
            ready["process_guard"] = [{"argv": ["uname", "-p"], "program": "/usr/bin/uname"}]
        elif guard is None:                                     # the fix-1 guard: an inventory, no process_guard
            ready["processes"] = [{"program": "uname", "count": 1}]
        files["p2/startup/ready.json"] = files["p4/prod/startup/ready.json"] = ready
        files["probes/sockets.json"] = {"rc": 0, "doc": probe or self.probe_doc(), "ok": True}
        for rel, doc in files.items():
            if rel not in skip:
                drv.write_json(os.path.join(tmp, rel), doc)
        return tmp

    def stores(self, entries, names=("P.t", "XP.t", "T4P.t"), cases=("k1",), startup=True):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        for name in names:
            for case in list(cases) + (["startup"] if startup and not name.startswith("XP") else []):
                path = qc.store_path(root, name, case)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as stream:
                    json.dump({"entries": entries if (name, case) == ("P.t", "k1") else []}, stream)
        return root

    def acc(self, rundir, root, cases=({"id": "k1"},)):
        return drv.acceptance_conditions(drv.block_layout(blk("t", rundir=rundir)), root, list(cases))

    def test_a_clean_run_passes_every_condition(self):
        root = self.stores([entry(TP, TEXT), entry("/collections/c/index", {}, method="PUT", source="canned")])
        acc = self.acc(self.rundir(), root)
        self.assertTrue(acc["all_pass"], acc)
        self.assertEqual(acc["zero_forwarded_writes"]["entries_checked"], 2)
        self.assertEqual(set(acc) - {"all_pass"}, {"usage_calls_zero", "zero_forwarded_writes",
                                                   "ro_refused_zero", "storage_get_head_only", "sql_refused_zero",
                                                   "socket_refusals_only_from_probes", "process_refusals_zero"})

    def test_each_violation_fails_its_condition(self):
        root = self.stores([entry(TP, TEXT)])
        for usage in (("llm_service.py:313",), ("llm_service.py:229",)):   # provider-instance path: 0 expected
            with self.subTest(usage=usage):
                acc = self.acc(self.rundir(usage=usage), root)
                self.assertEqual(acc["usage_calls_zero"]["status"], "fail")
                self.assertFalse(acc["all_pass"])
        self.assertEqual(self.acc(self.rundir(usage=()), root)["usage_calls_zero"]["status"], "pass")
        writes = self.stores([entry("/collections/c/points/delete", {"points": [1]})])
        self.assertFalse(self.acc(self.rundir(), writes)["zero_forwarded_writes"]["pass"])
        acc = self.acc(self.rundir(storage={"storage.get": 1, "storage.put": 1}), root)
        self.assertFalse(acc["storage_get_head_only"]["pass"])
        acc = self.acc(self.rundir(socket_startup=1), root)
        self.assertFalse(acc["socket_refusals_only_from_probes"]["pass"])
        acc = self.acc(self.rundir(process=1), root)
        self.assertFalse(acc["process_refusals_zero"]["pass"])
        acc = self.acc(self.rundir(ro_refused=1), root)
        self.assertFalse(acc["ro_refused_zero"]["pass"])

    def test_refused_statements_fail_their_own_condition(self):        # N3
        root = self.stores([entry(TP, TEXT)])
        for kwargs in ({"sql": {"sql.refused": 1}}, {"sql": {"sql.read_only_check_failed": 1}},
                       {"startup_counters": {"sql.refused": 1}}, {"startup_counters": {"sql.read_only_check_failed": 1}}):
            with self.subTest(**kwargs):
                acc = self.acc(self.rundir(**kwargs), root)
                self.assertEqual(acc["sql_refused_zero"]["status"], "fail")
                self.assertFalse(acc["all_pass"])
        self.assertEqual(self.acc(self.rundir(sql={"sql.admitted": 0}), root)["sql_refused_zero"]["status"], "vacuous")

    def test_missing_aborted_or_stale_evidence_is_never_a_pass(self):    # N2
        root = self.stores([entry(TP, TEXT)])
        harness_fields = ("usage_calls_zero", "storage_get_head_only", "sql_refused_zero",
                          "socket_refusals_only_from_probes", "process_refusals_zero")
        for kwargs in ({"skip": ("p4/result.p4.json",)}, {"skip": ("p2/startup/ready.json",)},
                       {"aborted": "DriverAbort: x"}):
            with self.subTest(**kwargs):
                acc = self.acc(self.rundir(**kwargs), root)
                self.assertEqual({f: acc[f]["status"] for f in harness_fields}, dict.fromkeys(harness_fields, "vacuous"))
                self.assertFalse(acc["all_pass"])
        no_stats = self.rundir()
        drv.write_json(os.path.join(no_stats, "p4", "result.p4.json"),
                       {"prod": {"aborted": None}, "ok": True, "data_gate": {"before": [], "after": []}})
        self.assertEqual(self.acc(no_stats, root)["process_refusals_zero"]["status"], "vacuous")
        acc = self.acc(self.rundir(guard=False), root)                   # the start-up predates the process guard
        self.assertEqual(acc["process_refusals_zero"]["status"], "vacuous")
        acc = self.acc(self.rundir(guard=None), root)                    # F5: the fix-1 guard (FX3's shape)
        self.assertEqual(acc["process_refusals_zero"]["status"], "vacuous")
        self.assertEqual(acc["storage_get_head_only"]["status"], "pass")
        stale = self.probe_doc()
        stale["probe_sockets"]["process/fork"] = "CREATED"                 # the stored `ok` (True) is not trusted
        self.assertEqual(self.acc(self.rundir(probe=stale), root)["socket_refusals_only_from_probes"]["status"],
                         "fail")
        old = self.probe_doc()
        del old["probe_sockets"]["process/uname_planted"]                   # a probe set from before the current guard
        acc = self.acc(self.rundir(probe=old), root)
        self.assertEqual(acc["socket_refusals_only_from_probes"]["status"], "vacuous")
        self.assertEqual(acc["socket_refusals_only_from_probes"]["probes_missing"], ["process/uname_planted"])
        acc = self.acc(self.rundir(skip=("p3/result.p3.json",)), root)
        self.assertEqual(acc["ro_refused_zero"]["status"], "vacuous")
        no_t4p = self.stores([entry(TP, TEXT)], names=("P.t", "XP.t"))
        acc = self.acc(self.rundir(), no_t4p)
        self.assertEqual(acc["zero_forwarded_writes"]["status"], "vacuous")
        self.assertIn("T4P.t/k1", acc["zero_forwarded_writes"]["missing"])
        self.assertFalse(acc["all_pass"])

    def test_a_prod_rerun_directory_is_evaluated(self):                  # N6
        root = self.stores([entry(TP, TEXT)], names=("PFX.t",))
        clean = self.rundir()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        os.makedirs(os.path.join(tmp, "p2_fx", "startup"))
        os.makedirs(os.path.join(tmp, "probes"))
        shutil.copy(os.path.join(clean, "p2", "result.p2.json"), os.path.join(tmp, "p2_fx", "result.p2.json"))
        shutil.copy(os.path.join(clean, "p2", "startup", "ready.json"), os.path.join(tmp, "p2_fx", "startup"))
        shutil.copy(os.path.join(clean, "probes", "sockets.json"), os.path.join(tmp, "probes"))
        b = blk("t", rundir=tmp, P="FX", R="FX", Pstartup="FX", T4P="FX", T4H="FX")
        layout = drv.block_layout(b, ("p2",))
        self.assertEqual(layout["stores"], [("PFX.t", True)])
        acc = drv.acceptance_conditions(layout, root, [{"id": "k1"}])
        self.assertTrue(acc["all_pass"], acc)
        p4 = drv.block_layout(b, ("p2", "p4"))
        self.assertEqual(p4["phases"]["p4"], {"result": os.path.join(tmp, "p4_fx", "prod", "result.p4.json"),
                                              "wrap": None,
                                              "startup": os.path.join(tmp, "p4_fx", "prod", "startup", "ready.json"),
                                              "windowed": os.path.join(tmp, "p4", "result.p4.json")})
        self.assertFalse(drv.acceptance_conditions(p4, root, [{"id": "k1"}])["all_pass"])


class OutputFileTests(IsolatedRepo):
    def test_compare_never_overwrites_its_output(self):       # F6
        rundir = repo_tmp()
        cases = os.path.join(rundir, "cases.json")
        with open(cases, "w") as stream:
            json.dump({"cases": [{"id": "k1"}]}, stream)
        index = os.path.join(rundir, "blocks.json")
        drv.write_json(index, index_of("t", rundir, ["k1"], drv.cases_binding(cases)))
        criteria = os.path.join(rundir, "criteria.json")
        drv.write_json(criteria, {"registered": "2026-10-13T00:00:00Z"})
        doc = {"summary": {}, "rerank_determinism": {"clean": True}, "gates": {"d": []}, "fq16": [], "fq16_drift": {},
               "drift": {}, "v3_flags": {}, "deviations": [], "blocks": {}, "rulings": {}, "runs": {},
               "coverage": {}, "gate_b_tie_order": "exact"}
        out = os.path.join(rundir, "compare")
        args = type("A", (), {"cases": cases, "index": index, "blocks": None, "out": out, "gate_c_vectors": None,
                              "criteria": [criteria], "step0": None, "label": None})()
        with mock.patch.object(drv, "compare", lambda *a, **k: dict(doc, summary={"first": True})), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(drv.cmd_compare(args), 0)
            self.assertTrue(drv.read_json(os.path.join(out, "summary.json"))["summary"]["first"])
            with self.assertRaises(SystemExit):
                drv.cmd_compare(args)
        self.assertTrue(drv.read_json(os.path.join(out, "summary.json"))["summary"]["first"])

    def test_write_json_takes_a_bare_file_name(self):                              # F7
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            drv.write_json("bare.json", {"a": 1})
        finally:
            os.chdir(cwd)
        self.assertEqual(drv.read_json(os.path.join(tmp, "bare.json")), {"a": 1})


class GateCVectorTests(unittest.TestCase):
    def test_vectors_are_compared_per_id_over_both_answers(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)

        def store(name, entries):
            path = qc.store_path(root, name, "k1")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as stream:
                json.dump({"entries": entries}, stream)
        lab = [entry(VP, VISION_SPARSE, response=points(("v1", 2.0)))]
        store("L.t", lab)
        stage = drv.extract_stages(lab)[0]
        store("XL.t", [entry(VP, stage["body"], response=points(("v1", 2.0), ("v2", 1.0)))])
        store("XP.t", [entry(VP, stage["body"], response=points(("v1", 2.1), ("v3", 1.0)))])

        def answer(vectors):
            return {"result": [{"id": i, "vector": {"sparse": v}} for i, v in vectors.items()]}
        prod_v = {"v1": {"indices": [1, 2], "values": [0.5, 0.25]}, "v2": {"indices": [3], "values": [1.0]},
                  "v3": {"indices": [4], "values": [1.0]}}
        lab_v = dict(prod_v, v2={"indices": [3], "values": [0.9]})
        lab_v["v1"] = {"indices": [2, 1], "values": [0.25, 0.5]}       # order-insensitive
        rows, totals = drv.gate_c_vector_rows(blk("t"), [{"id": "k1"}], root=root, prod=lambda c, b: answer(prod_v),
                                              lab=lambda reqs: [{"status": 200, "body": answer(lab_v)} for _ in reqs])
        self.assertEqual(totals, {"ids": 3, "equal": 2, "differ": 1, "missing": 0, "empty": 0})
        self.assertEqual(rows[0]["per_id"]["v2"], "differ")
        self.assertEqual((rows[0]["only_lab"], rows[0]["only_prod"]), (["v2"], ["v3"]))


class RerankDeterminismTests(unittest.TestCase):
    def test_two_answers_are_compared_by_scores_and_against_m(self):
        root = tempfile.mkdtemp()
        try:
            def write(store, entries):
                path = qc.store_path(root, store, "k")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as stream:
                    json.dump({"entries": entries}, stream)
            ans = lambda *s: json.dumps({"data": [{"index": i, "score": v} for i, v in enumerate(s)]})
            write("M.t", [{"class": "rerank", "response": ans(0.5, 0.25)}])
            write("D.t", [{"class": "rerank", "status": 200, "response": ans(0.5, 0.25)},
                          {"class": "rerank", "status": 200, "response": ans(0.5, 0.25)}])
            row = drv.rerank_determinism(root, "D.t", "M.t", ["k"])["k"]
            self.assertTrue(row["scores_equal"] and row["bytes_equal"] and row["equal_to_M"] and row["sent_twice"])
            os.remove(qc.store_path(root, "D.t", "k"))
            write("D.t", [{"class": "rerank", "status": 200, "response": ans(0.5, 0.25)},
                          {"class": "rerank", "status": 200, "response": ans(0.5, 0.2500001)}])
            row = drv.rerank_determinism(root, "D.t", "M.t", ["k"])["k"]
            self.assertFalse(row["scores_equal"])
            self.assertAlmostEqual(row["max_abs_diff"], 1e-7)
        finally:
            shutil.rmtree(root)


if __name__ == "__main__":
    unittest.main()
