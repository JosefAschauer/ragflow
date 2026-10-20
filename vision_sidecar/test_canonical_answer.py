"""Answer mode (W2a step 0 slice): isolate("answer"), the operator symbol maps (D13), the loader's endpoint check.

Host-runnable pins use the pure helpers; the isolation pins run a real isolate() in a child of the lab runtime.
The lab-runtime suite mounts the operator maps read-only at /config/symbol_maps (vision_sidecar/README.md).
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import canonical as c
import canonical_answer as ca
import canonical_bootstrap as b

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()


def mountinfo(point, options):
    """One /proc/self/mountinfo line for `point` with mount `options`, plus an unrelated root line."""
    return ("21 1 0:20 / / ro,relatime - overlay overlay rw\n"
            "36 21 98:0 /maps %s %s master:1 - ext4 /dev/sda1 rw\n" % (point, options))


def as_mounted(reads):
    """The same file names under the real maps root, which is outside every root the hook admits."""
    return frozenset(b.SYMBOL_MAPS / path.name for path in reads)


class SymbolMapReadsTests(unittest.TestCase):
    """One pin per cell of _symbol_map_reads(mountinfo_text, root) (d13_bootstrap_design.md, review r1 #4, #6)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "symbol_maps"
        self.root.mkdir()

    def write(self, name, text="{}"):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_mount_absent_gives_no_env_and_no_reads(self):
        self.write("tcm.json")
        self.assertEqual(b._symbol_map_reads(mountinfo("/elsewhere", "ro"), self.root), ({}, frozenset()))
        self.assertEqual(b._symbol_map_reads("", self.root), ({}, frozenset()))

    def test_read_only_mount_admits_each_json_and_names_the_directory(self):
        tcm, music = self.write("tcm.json"), self.write("music.json")
        env, reads = b._symbol_map_reads(mountinfo(self.root, "ro,nosuid,relatime"), self.root)
        self.assertEqual(env, {"RAGFLOW_SYMBOL_MAP_PATHS": str(self.root)})
        self.assertEqual(reads, frozenset({tcm.resolve(), music.resolve()}))

    def test_read_only_mount_without_json_names_the_directory_and_admits_nothing(self):
        self.write("README.txt")
        env, reads = b._symbol_map_reads(mountinfo(self.root, "ro"), self.root)
        self.assertEqual((env, reads), ({"RAGFLOW_SYMBOL_MAP_PATHS": str(self.root)}, frozenset()))

    def test_writable_mount_is_refused(self):
        self.write("tcm.json")
        with self.assertRaisesRegex(c.BoundaryError, "^readonly_mounts_required$"):
            b._symbol_map_reads(mountinfo(self.root, "rw,relatime"), self.root)

    def test_last_mount_on_the_point_decides(self):
        self.write("tcm.json")
        text = mountinfo(self.root, "ro") + "37 36 98:0 /x %s rw - ext4 /dev/sda1 rw\n" % self.root
        with self.assertRaisesRegex(c.BoundaryError, "^readonly_mounts_required$"):
            b._symbol_map_reads(text, self.root)

    def test_escaped_mount_point_matches(self):
        root = self.tmp / "symbol maps"
        root.mkdir()
        (root / "tcm.json").write_text("{}", encoding="utf-8")
        env, reads = b._symbol_map_reads(mountinfo(str(root).replace(" ", "\\040"), "ro"), root)
        self.assertEqual(env, {"RAGFLOW_SYMBOL_MAP_PATHS": str(root)})
        self.assertEqual(reads, frozenset({(root / "tcm.json").resolve()}))

    def test_bak_neighbour_is_not_admitted_and_its_open_is_denied(self):
        tcm = self.write("tcm.json")
        bak = self.write("tcm.json.bak")
        _, reads = b._symbol_map_reads(mountinfo(self.root, "ro"), self.root)
        self.assertEqual(reads, frozenset({tcm.resolve()}))
        # The hook over the real maps path (the temporary root sits under /tmp, which the hook admits anyway).
        with patch.object(b, "_MODE_READS", b.ANSWER_READS | as_mounted(reads)):
            b.audit("open", (str(b.SYMBOL_MAPS / tcm.name), "r", 0))
            with self.assertRaisesRegex(c.SideEffectDenied, "^file_read_denied$"):
                b.audit("open", (str(b.SYMBOL_MAPS / bak.name), "r", 0))

    def test_symlinked_entry_is_refused(self):
        outside = self.tmp / "outside.json"
        outside.write_text("{}", encoding="utf-8")
        (self.root / "tcm.json").symlink_to(outside)
        with self.assertRaisesRegex(c.BoundaryError, "^symbol_map_entry$"):
            b._symbol_map_reads(mountinfo(self.root, "ro"), self.root)

    def test_symlink_to_an_entry_inside_the_root_is_refused(self):
        self.write("tcm.json")
        (self.root / "alias.json").symlink_to(self.root / "tcm.json")
        with self.assertRaisesRegex(c.BoundaryError, "^symbol_map_entry$"):
            b._symbol_map_reads(mountinfo(self.root, "ro"), self.root)

    def test_non_regular_entry_is_refused(self):
        (self.root / "nested.json").mkdir()
        with self.assertRaisesRegex(c.BoundaryError, "^symbol_map_entry$"):
            b._symbol_map_reads(mountinfo(self.root, "ro"), self.root)

    def test_a_file_added_after_the_reads_were_taken_is_denied(self):
        tcm = self.write("tcm.json")
        _, reads = b._symbol_map_reads(mountinfo(self.root, "ro"), self.root)
        late = self.write("late.json")
        self.assertNotIn(late.resolve(), reads)
        with patch.object(b, "_MODE_READS", b.ANSWER_READS | as_mounted(reads)):
            b.audit("open", (str(b.SYMBOL_MAPS / tcm.name), "r", 0))
            with self.assertRaisesRegex(c.SideEffectDenied, "^file_read_denied$"):
                b.audit("open", (str(b.SYMBOL_MAPS / late.name), "r", 0))


class AnswerReadsTests(unittest.TestCase):
    def test_the_answer_password_is_admitted_in_answer_reads_only(self):
        password = str(b.ANSWER_DB_PASSWORD)
        with self.assertRaisesRegex(c.SideEffectDenied, "^file_read_denied$"):
            b.audit("open", (password, "r", 0))
        with patch.object(b, "_MODE_READS", b.QUERY_READS):
            with self.assertRaisesRegex(c.SideEffectDenied, "^file_read_denied$"):
                b.audit("open", (password, "r", 0))
        with patch.object(b, "_MODE_READS", b.ANSWER_READS):
            b.audit("open", (password, "r", 0))
            with self.assertRaisesRegex(c.SideEffectDenied, "^file_write_denied$"):
                b.audit("open", (password, "w", 0))
            with self.assertRaisesRegex(c.SideEffectDenied, "^file_read_denied$"):
                b.audit("open", ("/run/secrets/rerank-model-api-key", "r", 0))

    def test_answer_mode_is_long_lived(self):
        self.assertIn(b.ANSWER_MODE, b.LONG_LIVED_MODES)
        self.assertNotIn(b.ANSWER_MODE, b.BUDGETS)

    def test_the_database_endpoint_is_admitted_in_answer_mode_only(self):
        for mode in (None, b.QUERY_MODE, b.VALIDATE_MODE, b.ADMIT_MODE, "index"):
            with self.subTest(mode=mode), patch.object(b, "_MODE", mode), \
                    self.assertRaisesRegex(c.BoundaryError, "^database_endpoint$"):
                b.allow_database("127.0.0.1", 3306)
        with patch.object(b, "_MODE", b.ANSWER_MODE), patch.object(b, "_RESOLVE_ALLOW", set()), \
                patch.object(b, "_CONNECT_ALLOW", set()):
            self.assertEqual(b.allow_database("127.0.0.1", 3306), ["127.0.0.1"])
            self.assertIn(("127.0.0.1", 3306), b._CONNECT_ALLOW)


ISOLATION_PROBE = r"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_bootstrap as b
mode, maps = sys.argv[1], sys.argv[2]
if maps != "mounted":
    # The without-mount cell: the maps directory the probe asks about is not a mount point.
    b.SYMBOL_MAPS = Path(maps)
b.arm_input_deadline()
b.isolate(mode)
def opened(path):
    try:
        open(path, "rb").close()
        return "ok"
    except FileNotFoundError:
        return "admitted_missing"
    except c.SideEffectDenied as error:
        return str(error)
maps_dir = Path("/config/symbol_maps")
files = sorted(str(p) for p in maps_dir.glob("*.json")) if maps == "mounted" else []
print(json.dumps({
    "env": os.environ.get("RAGFLOW_SYMBOL_MAP_PATHS"),
    "reads": sorted(str(p) for p in b._MODE_READS),
    "maps": {p: opened(p) for p in files},
    "password": opened("/run/secrets/answer-db-password"),
    "rerank": opened("/run/secrets/rerank-model-api-key"),
    "long_lived": mode in b.LONG_LIVED_MODES,
}))
"""


def maps_mounted():
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        parts = line.split()
        if len(parts) > 5 and parts[4] == "/config/symbol_maps":
            return True
    return False


@unittest.skipUnless(LAB_RUNTIME, "needs the lab runtime (isolate() checks the interpreter and mounts)")
class IsolationTests(unittest.TestCase):
    """A real isolate() per mode set (review r1 #4): the real os.environ and _MODE_READS afterwards."""

    def probe(self, mode, maps):
        done = subprocess.run([sys.executable, "-B", "-c", ISOLATION_PROBE, mode, maps], capture_output=True,
                              timeout=120, cwd=str(HERE), env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-2000:])
        return json.loads(done.stdout)

    def test_answer_mode_with_the_maps_mounted(self):
        self.assertTrue(maps_mounted(), "the lab-runtime suite mounts the operator maps at /config/symbol_maps:ro")
        files = sorted(str(p) for p in Path("/config/symbol_maps").glob("*.json"))
        self.assertTrue(files)
        result = self.probe("answer", "mounted")
        self.assertEqual(result["env"], "/config/symbol_maps")
        self.assertEqual(result["reads"], sorted(files + ["/run/secrets/answer-db-password"]))
        self.assertEqual(result["maps"], {p: "ok" for p in files})
        self.assertEqual((result["password"], result["rerank"]), ("admitted_missing", "file_read_denied"))
        self.assertTrue(result["long_lived"])

    def test_answer_mode_without_the_maps(self):
        result = self.probe("answer", "/tmp/no-symbol-maps")
        self.assertIsNone(result["env"])
        self.assertEqual(result["reads"], ["/run/secrets/answer-db-password"])
        self.assertEqual((result["password"], result["rerank"]), ("admitted_missing", "file_read_denied"))

    def test_query_mode_is_unchanged_with_the_maps_mounted(self):
        self.assertTrue(maps_mounted(), "the lab-runtime suite mounts the operator maps at /config/symbol_maps:ro")
        result = self.probe("query", "mounted")
        self.assertIsNone(result["env"])
        self.assertEqual(result["reads"], ["/run/secrets/rerank-model-api-key"])
        self.assertTrue(result["maps"])
        self.assertEqual(set(result["maps"].values()), {"file_read_denied"})
        self.assertEqual((result["password"], result["rerank"]), ("file_read_denied", "admitted_missing"))


# ---------------------------------------------------------------- endpoint check (W0 §2.3 step 8, P5; w2a item 2)
TCM_BASE = "https://openrouter.ai/api/v1"
STUB = "http://127.0.0.1:18091/v1"
STEP0_ALLOW = {("127.0.0.1", 18091), ("model-egress", 18080), ("jina-reranker-m0", 8000)}


def config(model_type, api_base, **extra):
    return dict({"llm_factory": "OpenAI-API-Compatible", "llm_name": "m", "model_type": model_type,
                 "api_base": api_base, "api_key": "real-key", "max_tokens": 8192}, **extra)


class FakeService:
    """TenantLLMService's shape for the check: model_instance is a classmethod that records what it got."""
    built: list = []

    @classmethod
    def model_instance(cls, model_config, lang="Chinese", **kwargs):
        cls.built.append(model_config)
        return object()


class EndpointCheckTests(unittest.TestCase):
    def test_allowed_endpoints_pass(self):
        self.assertEqual(ca.model_endpoint(config("embedding", "http://model-egress:18080"), STEP0_ALLOW),
                         ("model-egress", 18080))
        self.assertEqual(ca.model_endpoint(config("rerank", "http://jina-reranker-m0:8000"), STEP0_ALLOW),
                         ("jina-reranker-m0", 8000))
        paid = STEP0_ALLOW | {("openrouter.ai", 443)}
        self.assertEqual(ca.model_endpoint(config("chat", TCM_BASE), paid), ("openrouter.ai", 443))
        self.assertEqual(ca.model_endpoint(config("image2text", TCM_BASE), paid), ("openrouter.ai", 443))

    def test_denials_are_side_effect_denied_never_an_exception(self):
        cells = (config("embedding", "ftp://model-egress:18080"),            # allowed host, wrong scheme
                 config("embedding", "https://model-egress:18080"),          # https on an embedding config
                 config("vision_retrieval", "http://api.jina.ai:80"),        # outside the allow list
                 config("chat", TCM_BASE),                                   # step 0: openrouter not allowed
                 config("chat", ""),                                         # factory default endpoint
                 config("rerank", "http://model-egress:notaport"),
                 {"model_type": "chat"})
        for cell in cells:
            with self.subTest(cell=cell.get("api_base")), self.assertRaisesRegex(c.SideEffectDenied, "^model_endpoint$"):
                ca.model_endpoint(cell, STEP0_ALLOW)
        self.assertFalse(issubclass(c.SideEffectDenied, Exception))

    def test_enum_model_types_are_read_by_value(self):
        class Kind:
            value = "chat"
        paid = STEP0_ALLOW | {("openrouter.ai", 443)}
        self.assertEqual(ca.model_endpoint(config(Kind(), TCM_BASE), paid), ("openrouter.ai", 443))

    def test_the_stub_rewrite_applies_to_the_tcm_base_only_and_runs_before_the_check(self):
        class Service(FakeService):
            built = []
        ca.install_endpoint_check(Service, STEP0_ALLOW, ca.stub_rewrite(TCM_BASE, STUB))
        tcm = config("chat", TCM_BASE, api_key_payload={"k": 1}, runtime_model_name="qwen")
        Service.model_instance(tcm)
        rewritten = Service.built[-1]
        self.assertEqual((rewritten["api_base"], rewritten["api_key"]), (STUB, "w2a-step0-stub"))
        self.assertNotIn("api_key_payload", rewritten)
        self.assertEqual({k: v for k, v in rewritten.items() if k not in ("api_base", "api_key")},
                         {k: v for k, v in tcm.items() if k not in ("api_base", "api_key", "api_key_payload")})
        self.assertEqual(tcm["api_base"], TCM_BASE)
        embedding = config("embedding", "http://model-egress:18080")
        Service.model_instance(embedding)
        self.assertIs(Service.built[-1], embedding)
        with self.assertRaisesRegex(c.SideEffectDenied, "^model_endpoint$"):
            Service.model_instance(config("chat", "https://openrouter.ai/api/v2"))
        self.assertEqual(len(Service.built), 2)

    def test_without_the_rewrite_the_tcm_config_is_denied_in_step_0(self):
        class Service(FakeService):
            built = []
        ca.install_endpoint_check(Service, STEP0_ALLOW)
        with self.assertRaisesRegex(c.SideEffectDenied, "^model_endpoint$"):
            Service.model_instance(config("chat", TCM_BASE))
        self.assertEqual(Service.built, [])


# ---------------------------------------------------------------- RC-21 recorder (W0 §7, S26)
class RerankFallbackRecorderTests(unittest.TestCase):
    SEARCH = "/sidecar/vendor/rag/nlp/search.py"

    def record(self, msg, args, func=ca.RERANK_FUNCTION, path=SEARCH):
        import logging
        return logging.LogRecord("root", logging.WARNING, path, 1, msg, args, None, func=func)

    def test_the_two_fallback_templates_are_recorded_with_their_error(self):
        recorder = ca.RerankFallbackRecorder(self.SEARCH)
        multimodal = next(m for m, k in ca.RERANK_FALLBACKS.items() if k == "multimodal")
        cross = next(m for m, k in ca.RERANK_FALLBACKS.items() if k == "cross_encoder")
        recorder.emit(self.record(multimodal, (RuntimeError("503"),)))
        recorder.emit(self.record(cross, (ValueError("timeout"),)))
        self.assertEqual(recorder.take(), [{"kind": "multimodal", "error": "503"},
                                           {"kind": "cross_encoder", "error": "timeout"}])
        self.assertEqual(recorder.take(), [])

    def test_other_warnings_of_the_function_and_other_files_do_not_match(self):
        recorder = ca.RerankFallbackRecorder(self.SEARCH)
        cross = next(m for m, k in ca.RERANK_FALLBACKS.items() if k == "cross_encoder")
        recorder.emit(self.record("Post-fusion rerank: nothing to score; keeping RRF order.", ()))
        recorder.emit(self.record(cross, ("x",), path="/sidecar/vendor/rag/nlp/other.py"))
        recorder.emit(self.record(cross, ("x",), func="retrieval"))
        self.assertEqual(recorder.take(), [])

    def test_reset_drops_a_previous_requests_records(self):
        recorder = ca.RerankFallbackRecorder(self.SEARCH)
        cross = next(m for m, k in ca.RERANK_FALLBACKS.items() if k == "cross_encoder")
        recorder.emit(self.record(cross, ("x",)))
        recorder.reset()
        self.assertEqual(recorder.take(), [])

    def test_the_templates_are_the_vendored_search_py_text(self):
        source = (HERE / "vendor" / "rag" / "nlp" / "search.py").read_text(encoding="utf-8")
        flat = source.replace('"\n                    "', "")
        for template in ca.RERANK_FALLBACKS:
            with self.subTest(kind=ca.RERANK_FALLBACKS[template]):
                self.assertIn('"%s"' % template, flat)


# ---------------------------------------------------------------- route copy pieces (W0 §3.3)
class RouteCopyTests(unittest.TestCase):
    def test_bool_flag_rule_and_alias(self):
        for value, expected in (("on", True), ("no", False), (" TRUE ", True), (1, True), (0, False), ("", False)):
            with self.subTest(value=value):
                req = {"pass_all_history": value}
                self.assertIs(ca._get_bool_request_flag(req, "pass_all_history_messages", "pass_all_history"), expected)
                self.assertEqual(req, {})
        self.assertIs(ca._get_bool_request_flag({}, "store_history_messages", default=True), True)

    def test_sanitize_json_floats(self):
        self.assertEqual(ca._sanitize_json_floats({"a": [float("nan"), 1.5, (float("inf"),)], "b": "x"}),
                         {"a": [None, 1.5, (None,)], "b": "x"})

    def test_persist_is_the_last_assistant_message_and_reference(self):
        conv = ca.shadow_conversation({"id": "s", "dialog_id": "d", "name": "n", "user_id": "u",
                                       "message": [{"role": "user", "content": "q"}], "reference": []})
        self.assertIsNone(ca.persist_of(conv))
        conv.message.append({"role": "assistant", "content": "a"})
        conv.reference.append({"chunks": [1]})
        self.assertEqual(ca.persist_of(conv), {"message": {"role": "assistant", "content": "a"},
                                               "reference": {"chunks": [1]}})

    def test_database_frame(self):
        good = {"host": "mysql-go", "port": 3306, "name": "ragflow_go", "user": "golab_answer", "max_connections": 4}
        self.assertEqual(ca.read_database(good), good)
        for key, value in (("port", "3306"), ("host", "bad host"), ("max_connections", 0), ("user", "")):
            with self.subTest(key=key), self.assertRaises(c.BoundaryError):
                ca.read_database(dict(good, **{key: value}))
        with self.assertRaises(c.BoundaryError):
            ca.read_database(dict(good, password="x"))


# ---------------------------------------------------------------- narrowing and loader (W0 P2, P7, P8, P9)
# The lab's column gaps against the fork models (information_schema of ragflow_go, read 2026-10-19).
LAB_GAPS = {"api_4_conversation": {"message", "reference"}, "chat_channel": {"agent_id"},
            "conversation": {"message", "reference"}, "document": {"artifact_enrichment_version", "run"},
            "knowledgebase": {"structure_task_finish_at", "structure_task_id", "visual_graph_task_id"},
            "task": {"chunk_credit"},
            "tenant": {"tenant_vision_rerank_id", "tenant_vision_retrieval_id", "vision_rerank_id",
                       "vision_retrieval_id"},
            "tenant_llm": {"profile", "runtime_model_name"}}
EXPECTED_MASKED = {table: sorted(columns | ({"parser_config"} if table in ("document", "knowledgebase") else set()))
                   for table, columns in LAB_GAPS.items()}
GAPS_ARG = json.dumps({table: sorted(columns) for table, columns in LAB_GAPS.items()})

NARROW_PROBE = r"""
import json, os, sys
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_answer as ca, canonical_bootstrap as b
b.write_inert_config()
from lab_imports import activate
activate(resource_base="/lab-assets")
os.chdir("/sidecar/vendor")
from api.db import db_models as m
gaps = json.loads(sys.argv[2])
models = ca.fork_models(m)
lab = {model._meta.table_name: {f.column_name for f in model._meta.sorted_fields} - set(gaps.get(model._meta.table_name, []))
       for model in models}
cell = sys.argv[1]
if cell == "stale_relocated":
    ca.RELOCATED_COLUMNS = ca.RELOCATED_COLUMNS + (("document", "no_such_column"),)
if cell == "missing_table":
    lab.pop("dialog")
before = {model: set(model._meta.fields) for model in models}
try:
    masked = ca.narrow_models(models, lab)
except c.BoundaryError as error:
    print(json.dumps({"boundary": str(error),
                      "unchanged": all(set(model._meta.fields) == before[model] for model in models)}))
    raise SystemExit(0)
out = {"masked": masked, "cases": {}}
def attempt(name, action):
    try:
        action()
        out["cases"][name] = "passed"
    except c.SideEffectDenied as error:
        out["cases"][name] = str(error)
for model, field in ((m.Tenant, "vision_rerank_id"), (m.TenantLLM, "profile"), (m.Knowledgebase, "parser_config"),
                     (m.Document, "parser_config"), (m.Conversation, "message")):
    key = model.__name__ + "." + field
    attempt(key + ":class", lambda: getattr(model, field))
    attempt(key + ":hasattr", lambda: hasattr(model, field))
    attempt(key + ":read", lambda: getattr(model(), field))
    attempt(key + ":write", lambda: setattr(model(), field, "x"))
    attempt(key + ":kwarg", lambda: model(**{field: "x"}))
    out["cases"][key + ":selected"] = field in {f.name for f in model._meta.sorted_fields}
attempt("TenantLLM.query(profile=None)", lambda: m.TenantLLM.query(profile=None))
attempt("TenantLLM.query(profile=x)", lambda: m.TenantLLM.query(profile="x"))
attempt("Knowledgebase.tenant_id:class", lambda: m.Knowledgebase.tenant_id)
attempt("Conversation.name:read", lambda: m.Conversation(name="n").name)
print(json.dumps(out))
"""


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class NarrowingTests(unittest.TestCase):
    """P2 and P7 on the real fork models, each cell in its own child (narrowing changes the classes)."""

    def probe(self, cell):
        done = subprocess.run([sys.executable, "-B", "-c", NARROW_PROBE, cell, GAPS_ARG], capture_output=True,
                              timeout=300, cwd=str(HERE), env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-3000:])
        return json.loads(done.stdout.decode().splitlines()[-1])

    def test_masked_columns_raise_on_every_access(self):
        result = self.probe("narrow")
        self.assertEqual(result["masked"], EXPECTED_MASKED)
        tables = {"Tenant": "tenant", "TenantLLM": "tenant_llm", "Knowledgebase": "knowledgebase",
                  "Document": "document", "Conversation": "conversation"}
        for name, outcome in result["cases"].items():
            with self.subTest(name=name):
                if name in ("Knowledgebase.tenant_id:class", "Conversation.name:read"):
                    self.assertEqual(outcome, "passed")
                elif name.startswith("TenantLLM.query"):
                    self.assertEqual(outcome, "schema_divergent:tenant_llm.profile")
                elif name.endswith(":selected"):
                    self.assertIs(outcome, False)
                else:
                    model, field = name.split(":")[0].split(".")
                    self.assertEqual(outcome, "schema_divergent:%s.%s" % (tables[model], field))

    def test_a_stale_relocated_entry_fails_start_up_before_any_narrowing(self):
        result = self.probe("stale_relocated")
        self.assertEqual(result["boundary"], "schema_unclassified")
        self.assertTrue(result["unchanged"])

    def test_a_fork_table_missing_from_the_lab_fails_start_up_before_any_narrowing(self):
        result = self.probe("missing_table")
        self.assertEqual(result["boundary"], "schema_unclassified")
        self.assertTrue(result["unchanged"])


LOADER_PROBE = r"""
import json, logging, os, sys
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_answer as ca, canonical_bootstrap as b
b.arm_input_deadline()
b.isolate("answer")
gaps = {t: set(v) for t, v in json.loads(sys.argv[1]).items()}
statements = []
def lab_schema(db, name):
    # The schema SELECT needs the lab database; the fixture is the fork's own columns minus the lab's gaps.
    assert name == "ragflow_go"
    from api.db import db_models as m
    return {model._meta.table_name: {f.column_name for f in model._meta.sorted_fields} - gaps.get(model._meta.table_name, set())
            for model in ca.fork_models(m)}
ca.lab_schema = lab_schema
database = {"host": "mysql-go", "port": 3306, "name": "ragflow_go", "user": "golab_answer", "max_connections": 4}
allow = {("127.0.0.1", 18091), ("model-egress", 18080), ("jina-reranker-m0", 8000)}
modules = ca.load_answer_modules(database, "not-a-password", allow,
                                 ca.stub_rewrite("https://openrouter.ai/api/v1", "http://127.0.0.1:18091/v1"),
                                 lambda sql, params: statements.append(sql))
db = modules["db_models"].DB
settings = modules["settings"]
out = {"database": db.database, "host": db.connect_params.get("host"), "user": db.connect_params.get("user"),
       "port": db.connect_params.get("port"), "password_set": db.connect_params.get("password") == "not-a-password",
       "settings_database": {k: v for k, v in settings.DATABASE.items() if k != "password"},
       "api_apps": sorted(n for n in sys.modules if n == "api.apps" or n.startswith("api.apps.")),
       "factory_infos": len(settings.FACTORY_LLM_INFOS or []),
       "split": list(modules["tenant_llm_service"].TenantLLMService.split_model_name_and_factory(
           "qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible")),
       "masked": modules["masked"], "symbol_maps": modules["provenance"]["symbol_maps"],
       "rc21": any(isinstance(h, ca.RerankFallbackRecorder) for h in logging.getLogger().handlers),
       "generation_params": modules["generation_params"].__name__, "denied": {}}
bundle = modules["llm_service"].LLMBundle
for name, cfg in (("https_embedding", {"llm_factory": "VLLM", "llm_name": "e", "model_type": "embedding",
                                        "api_base": "https://model-egress:18080", "api_key": "", "max_tokens": 1}),
                  ("ftp_embedding", {"llm_factory": "VLLM", "llm_name": "e", "model_type": "embedding",
                                      "api_base": "ftp://model-egress:18080", "api_key": "", "max_tokens": 1}),
                  ("vision_outside", {"llm_factory": "VLLM", "llm_name": "v", "model_type": "vision_retrieval",
                                       "api_base": "http://api.jina.ai", "api_key": "", "max_tokens": 1}),
                  ("chat_unrewritten", {"llm_factory": "OpenAI-API-Compatible", "llm_name": "q", "model_type": "chat",
                                         "api_base": "https://openrouter.ai/api/v2", "api_key": "k", "max_tokens": 1})):
    try:
        bundle("18ae692a25c011f0b40b0242ac140007", cfg)
        out["denied"][name] = "built"
    except c.SideEffectDenied as error:
        out["denied"][name] = str(error)
    except Exception as error:
        out["denied"][name] = "exception:" + type(error).__name__
out["statements"] = statements
print(json.dumps(out))
"""


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LoaderTests(unittest.TestCase):
    """P8, P9 and the endpoint check on the real construction path, under a real isolate("answer")."""

    def test_loader_order_identity_catalogue_masks_and_endpoint_check(self):
        done = subprocess.run([sys.executable, "-B", "-c", LOADER_PROBE, GAPS_ARG], capture_output=True,
                              timeout=600, cwd=str(HERE), env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-3000:])
        result = json.loads(done.stdout.decode().splitlines()[-1])
        self.assertEqual((result["database"], result["host"], result["user"], result["port"]),
                         ("ragflow_go", "mysql-go", "golab_answer", 3306))
        self.assertTrue(result["password_set"])
        self.assertEqual(result["settings_database"], {"name": "ragflow_go", "user": "golab_answer", "host": "mysql-go",
                                                       "port": 3306, "max_connections": 4})
        self.assertEqual(result["api_apps"], [])
        self.assertGreater(result["factory_infos"], 0)
        self.assertEqual(result["split"], ["qwen/qwen3-vl-235b-a22b-instruct", "OpenAI-API-Compatible"])
        self.assertEqual(result["masked"], EXPECTED_MASKED)
        self.assertTrue(result["rc21"])
        self.assertEqual(result["generation_params"], "canonical_answer_generation_params")
        self.assertEqual(result["denied"], {name: "model_endpoint" for name in
                                            ("https_embedding", "ftp_embedding", "vision_outside", "chat_unrewritten")})
        self.assertEqual(result["statements"], [])
        import hashlib
        expected = [{"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                    for p in sorted(Path("/config/symbol_maps").glob("*.json"))] if maps_mounted() else []
        self.assertEqual(result["symbol_maps"], expected)


# ---------------------------------------------------------------- the route copy end to end (W0 §3.3, P6 cells)
RUN_TURN_PROBE = r"""
import asyncio, importlib.util, json, os, sys
from types import SimpleNamespace
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_answer as ca, canonical_bootstrap as b
b.write_inert_config()
from lab_imports import activate, VENDOR
activate(resource_base="/lab-assets")
os.chdir("/sidecar/vendor")
from api.db.services import conversation_service, dialog_service as real
spec = importlib.util.spec_from_file_location("gp", VENDOR / ca.GENERATION_PARAMS)
gp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gp)
cell = None
seen = {}
FINAL_REF = {"chunks": [{"chunk_id": "c0", "content_with_weight": "x"}], "doc_aggs": [{"doc_id": "d"}],
             "faithfulness_verdict": {"passed": True, "skipped": False}}

class Dialogs:
    @staticmethod
    def get_by_id(pid):
        if cell == "dialog_missing":
            return False, None
        return True, SimpleNamespace(id=pid, llm_id="" if cell.startswith("empty_llm") else "m@i@p",
                                     tenant_id="t", llm_setting={"temperature": 0.1})

async def async_chat(dia, msg, stream, **kwargs):
    seen.update(msg=msg, stream=stream, kwargs=sorted(kwargs), prior=kwargs.get("prior_reference"),
                llm_setting=dia.llm_setting, llm_id=dia.llm_id)
    if cell == "error_before_yield":
        raise RuntimeError("boom")
    yield {"answer": "Part one ", "reference": {}, "final": False}
    if cell == "error_after_yield":
        raise RuntimeError("boom")
    yield {"answer": "Part one <think>hidden</think>answer [ID:0]", "reference": dict(FINAL_REF), "final": True}

async def rag_agent(dia, msg, stream, **kwargs):
    seen.update(rag_agent=True)
    async for ans in async_chat(dia, msg, stream, **kwargs):
        yield ans

class Tenants:
    @staticmethod
    def get_by_id(tid):
        return (True, SimpleNamespace(llm_id="tenant-default@x@y")) if cell == "empty_llm" else (True, None)

fake = SimpleNamespace(DialogService=Dialogs, async_chat=async_chat, rag_agent=rag_agent,
                       _extract_visible_answer=real._extract_visible_answer)
recorder = ca.RerankFallbackRecorder("/sidecar/vendor/rag/nlp/search.py")
modules = {"dialog_service": fake, "conversation_service": conversation_service, "generation_params": gp,
           "user_service": SimpleNamespace(TenantService=Tenants), "rerank_fallback": recorder}
def run(name):
    global cell
    cell = name
    seen.clear()
    history = [{"role": "assistant", "content": "Hi"}]
    reference = []
    if cell == "follow_up":
        history += [{"role": "user", "content": "q0", "id": "u0"}, {"role": "assistant", "content": "a0", "id": "u0"}]
        reference = [{}, {"chunks": [{"chunk_id": "p"}], "doc_aggs": []}]
    request = {"question": "q1", "session_id": "s", "stream": cell != "non_stream"}
    if cell == "generation":
        request.update(temperature=0.7, top_p=0.5, top_p_enabled=False)
    if cell == "legacy":
        request["legacy"] = "true"
    if cell in ("pass_all", "no_store", "llm_override"):
        request.update({"pass_all": {"pass_all_history": "on"}, "no_store": {"store_history": "no"},
                        "llm_override": {"llm_id": "other"}}[cell])
    turn = {"chat_id": "d", "session_id": "s", "message_id": "m1", "request": request,
            "conversation": {"id": "s", "dialog_id": "d", "name": "n", "user_id": "u",
                             "message": history + [{"role": "user", "content": "q1", "id": "m1"}], "reference": reference}}
    events = []
    out = {}
    try:
        result = asyncio.new_event_loop().run_until_complete(ca.run_turn(modules, turn, events.append))
        out.update(ok=True, data=result["data"], persist=result["persist"])
    except ca.TurnError as error:
        out.update(ok=False, phase=error.phase, error=type(error.error).__name__, text=str(error.error), persist=error.persist)
    except c.BoundaryError as error:
        out.update(ok=False, boundary=str(error))
    out.update(events=events, seen=dict(seen),
               visible=real._extract_visible_answer("Part one <think>hidden</think>answer [ID:0]"))
    return out


print(json.dumps({name: run(name) for name in json.loads(sys.argv[1])}, default=str))
"""


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class RunTurnTests(unittest.TestCase):
    """run_turn with the real structure_answer, _generation_params and _extract_visible_answer around a scripted
    async_chat, one cell per route branch §3.3 serves."""

    CELLS = ("stream", "follow_up", "non_stream", "generation", "legacy", "dialog_missing", "error_before_yield",
             "error_after_yield", "empty_llm", "empty_llm_missing", "pass_all", "no_store", "llm_override")
    results: dict = {}

    @classmethod
    def setUpClass(cls):
        done = subprocess.run([sys.executable, "-B", "-c", RUN_TURN_PROBE, json.dumps(cls.CELLS)], capture_output=True,
                              timeout=300, cwd=str(HERE), env={"PATH": "/usr/bin:/bin"})
        if done.returncode != 0:
            raise AssertionError(done.stderr.decode()[-3000:])
        cls.results = json.loads(done.stdout.decode().splitlines()[-1])

    def run_cell(self, cell):
        return self.results[cell]

    def test_stream_first_turn(self):
        result = self.run_cell("stream")
        self.assertTrue(result["ok"], result)
        self.assertEqual([m["content"] for m in result["seen"]["msg"]], ["q1"])
        self.assertIsNone(result["seen"]["prior"])
        self.assertNotIn("question", result["seen"]["kwargs"])
        self.assertEqual(result["seen"]["kwargs"], ["session_id"])
        self.assertEqual(len(result["events"]), 2)
        final = result["events"][-1]
        self.assertEqual((final["id"], final["session_id"], final["chat_id"]), ("m1", "s", "d"))
        # The route stores and sends the fork's visible answer (chat_api.py:1745-1747).
        self.assertNotEqual(result["visible"], "Part one <think>hidden</think>answer [ID:0]")
        self.assertEqual(final["answer"], result["visible"])
        self.assertEqual(result["persist"]["message"]["content"], result["visible"])
        self.assertEqual(result["persist"]["reference"]["doc_aggs"], [{"doc_id": "d"}])
        self.assertIsNone(result["data"])

    def test_follow_up_sets_prior_reference_and_keeps_history(self):
        result = self.run_cell("follow_up")
        self.assertEqual(result["seen"]["prior"], {"chunks": [{"chunk_id": "p"}], "doc_aggs": []})
        self.assertEqual([m["content"] for m in result["seen"]["msg"]], ["q0", "a0", "q1"])
        self.assertEqual(result["seen"]["kwargs"], ["prior_reference", "session_id"])

    def test_non_stream_answers_the_first_yield(self):
        result = self.run_cell("non_stream")
        self.assertTrue(result["seen"]["rag_agent"])
        self.assertIs(result["seen"]["stream"], False)
        self.assertEqual(result["data"]["answer"], "Part one ")
        self.assertEqual(result["events"], [])
        self.assertEqual(result["persist"]["message"]["content"], "Part one ")

    def test_generation_keys_and_their_enabled_flags(self):
        result = self.run_cell("generation")
        self.assertEqual(result["seen"]["llm_setting"], {"temperature": 0.7})
        self.assertNotIn("top_p", result["seen"]["kwargs"])

    def test_legacy_stream_accumulates(self):
        result = self.run_cell("legacy")
        self.assertEqual([e["answer"] for e in result["events"]], ["Part one ", result["visible"]])

    def test_setup_and_generate_errors_carry_their_phase_and_shadow_state(self):
        missing = self.run_cell("dialog_missing")
        self.assertEqual((missing["phase"], missing["error"], missing["persist"]), ("setup", "LookupError", None))
        before = self.run_cell("error_before_yield")
        self.assertEqual((before["phase"], before["persist"]), ("generate", None))
        after = self.run_cell("error_after_yield")
        self.assertEqual(after["phase"], "generate")
        self.assertEqual(after["persist"]["message"]["content"], "Part one ")
        self.assertEqual(after["persist"]["reference"], {"chunks": [], "doc_aggs": []})

    def test_the_empty_llm_id_default(self):
        self.assertEqual(self.run_cell("empty_llm")["seen"]["llm_id"], "tenant-default@x@y")
        missing = self.run_cell("empty_llm_missing")
        self.assertEqual((missing["phase"], missing["text"]), ("setup", "No default chat model for tenant."))

    def test_refused_shapes_never_run(self):
        for cell, code in (("pass_all", "pass_all_history"), ("no_store", "no_store_history"),
                           ("llm_override", "chat_model_override")):
            with self.subTest(cell=cell):
                result = self.run_cell(cell)
                self.assertEqual(result["boundary"], code)
                self.assertEqual(result["seen"], {})


class RouteCopyDriftTests(unittest.TestCase):
    """canonical_answer.run_turn, _get_bool_request_flag and _sanitize_json_floats are reviewed copies of the vendored
    route (W0 §3.3). The copy lives outside the vendor tree, so the manifest's lab_change record (vendored files only)
    cannot hold it; these digests are its record. A re-vendor that changes any copied function fails here: re-review
    the copy against the new source, then update the digest. Digest = sha256 of ast.get_source_segment (the def
    through its last line, decorators excluded: the route's decorators are not copied)."""

    ROUTE = HERE / "vendor/api/apps/restful_apis/chat_api.py"
    REVIEWED = {
        # chat_api.py:1599-1815 (decorators :1597-1598); run_turn, with _format_answer and _iter_sse_payloads inside it
        "session_completion": "2c32defeca7744b0c4edecae10915df179df2c8d0624b679c1071fa699e92058",
        # chat_api.py:422-430
        "_get_bool_request_flag": "858be4b0e3133b2700aa4fd844ab08e1711a98268762e242ea3c04a348a65db5",
        # chat_api.py:65-94
        "_sanitize_json_floats": "80b5c43a7f0a6088e057440f1a4cca8147b3604e53f5a9f80baa87a615966885",
    }

    def test_the_copied_route_functions_are_the_reviewed_ones(self):
        import ast
        import hashlib
        source = self.ROUTE.read_text(encoding="utf-8")
        found = {}
        for node in ast.parse(source).body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in self.REVIEWED:
                segment = ast.get_source_segment(source, node)
                assert segment is not None
                found[node.name] = hashlib.sha256(segment.encode()).hexdigest()
        self.assertEqual(found, self.REVIEWED)


if __name__ == "__main__":
    unittest.main()
