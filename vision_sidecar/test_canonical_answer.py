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
import canonical_query as cq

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

    def test_vision_model_type_may_use_an_allowed_https_endpoint(self):
        # P-XLANG U1b: a chat row with the vision bit resolves as LLMType.VISION on the answer path (the dialog
        # model, the translation call); an allow-listed https host is admitted, the same host off the list is not.
        # Mutation: drop "vision" from HTTPS_MODEL_TYPES → the admitted cell is denied.
        paid = STEP0_ALLOW | {("openrouter.ai", 443)}
        self.assertEqual(ca.model_endpoint(config("vision", TCM_BASE), paid), ("openrouter.ai", 443))
        with self.assertRaisesRegex(c.SideEffectDenied, "^model_endpoint$"):
            ca.model_endpoint(config("vision", TCM_BASE), STEP0_ALLOW)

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

    def record(self, msg, args, func=cq.RERANK_FUNCTION, path=SEARCH):
        import logging
        return logging.LogRecord("root", logging.WARNING, path, 1, msg, args, None, func=func)

    def test_the_two_fallback_templates_are_recorded_with_their_error(self):
        recorder = cq.RerankFallbackRecorder(self.SEARCH)
        multimodal = next(m for m, k in cq.RERANK_FALLBACKS.items() if k == "multimodal")
        cross = next(m for m, k in cq.RERANK_FALLBACKS.items() if k == "cross_encoder")
        recorder.emit(self.record(multimodal, (RuntimeError("503"),)))
        recorder.emit(self.record(cross, (ValueError("timeout"),)))
        self.assertEqual(recorder.take(), [{"kind": "multimodal", "error": "503"},
                                           {"kind": "cross_encoder", "error": "timeout"}])
        self.assertEqual(recorder.take(), [])

    def test_other_warnings_of_the_function_and_other_files_do_not_match(self):
        recorder = cq.RerankFallbackRecorder(self.SEARCH)
        cross = next(m for m, k in cq.RERANK_FALLBACKS.items() if k == "cross_encoder")
        recorder.emit(self.record("Post-fusion rerank: nothing to score; keeping RRF order.", ()))
        recorder.emit(self.record(cross, ("x",), path="/sidecar/vendor/rag/nlp/other.py"))
        recorder.emit(self.record(cross, ("x",), func="retrieval"))
        self.assertEqual(recorder.take(), [])

    def test_reset_drops_a_previous_requests_records(self):
        recorder = cq.RerankFallbackRecorder(self.SEARCH)
        cross = next(m for m, k in cq.RERANK_FALLBACKS.items() if k == "cross_encoder")
        recorder.emit(self.record(cross, ("x",)))
        recorder.reset()
        self.assertEqual(recorder.take(), [])

    def test_the_templates_are_the_vendored_search_py_text(self):
        source = (HERE / "vendor" / "rag" / "nlp" / "search.py").read_text(encoding="utf-8")
        flat = source.replace('"\n                    "', "")
        for template in cq.RERANK_FALLBACKS:
            with self.subTest(kind=cq.RERANK_FALLBACKS[template]):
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
# The lab's column gaps against the fork models (information_schema of ragflow_go, read 2026-10-19; re-read
# 2026-11-03 on a migrated copy: Go's entity.Document has carried artifact_enrichment_version since 2026-10-31;
# re-read 2026-11-08 after the v1.0.0 migrate, which adds chat_channel.agent_id; re-read 2026-12-10 after the
# v1.1.0 migrate, whose migrateAgentSessionVersions drops api_4_conversation.dsl and version_title).
LAB_GAPS = {"api_4_conversation": {"dsl", "message", "reference", "version_title"},
            "conversation": {"message", "reference"}, "document": {"run"},
            "knowledgebase": {"structure_task_finish_at", "structure_task_id", "visual_graph_task_id"},
            "task": {"chunk_credit"},
            # rc3's migrateTenantDefaultModels dropped the 14 default-model columns (D15 option A).
            "tenant": {"tenant_vision_rerank_id", "tenant_vision_retrieval_id", "vision_rerank_id",
                       "vision_retrieval_id", "llm_id", "tenant_llm_id", "embd_id", "tenant_embd_id", "asr_id",
                       "tenant_asr_id", "img2txt_id", "tenant_img2txt_id", "rerank_id", "tenant_rerank_id", "tts_id",
                       "tenant_tts_id", "ocr_id", "tenant_ocr_id"},
            "tenant_llm": {"profile", "runtime_model_name"}}
EXPECTED_MASKED = {table: sorted(columns | ({"parser_config"} if table in ("document", "knowledgebase") else set()))
                   for table, columns in LAB_GAPS.items()}
# canonical_answer.DROPPED_TABLES (upstream rc2 dropped them, D14): masked whole.
EXPECTED_MASKED.update({
    "tenant_model_group": ["create_date", "create_time", "group_type", "id", "model_name", "strategy", "update_date",
                           "update_time"],
    "tenant_model_group_mapping": ["create_date", "create_time", "group_id", "instance_id", "model_id", "provider_id",
                                   "status", "update_date", "update_time", "weight"]})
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
if cell in ("dropped_tables", "stale_dropped"):
    lab.pop("tenant_model_group")
    lab.pop("tenant_model_group_mapping")
if cell == "stale_dropped":
    ca.DROPPED_TABLES = ca.DROPPED_TABLES + ("no_such_table",)
if cell == "published_masked":
    lab["knowledgebase"].discard("structure_published")
before = {model: set(model._meta.fields) for model in models}
before_fields = {model: list(model._meta.sorted_fields) for model in models}
try:
    masked = ca.narrow_models(models, lab)
except c.BoundaryError as error:
    print(json.dumps({"boundary": str(error),
                      "unchanged": all(set(model._meta.fields) == before[model] for model in models)}))
    raise SystemExit(0)
if cell in ("published", "published_masked"):
    # inv-230 (r36, O2 option A): the fork's KB-wide compiled expansion reads the published structure set; the
    # fork catches `Exception` only, so a masked column (SideEffectDenied, a BaseException) fails the turn.
    import asyncio
    from peewee import SqliteDatabase
    from rag.advanced_rag.harness.tools import compiled_expansion as ce
    # The KB rows in a scratch SQLite file (the two columns the read selects; a file, because the read runs on a
    # pool thread and an in-memory database is per connection); the fork's pooled DB is not opened.
    import tempfile
    lite = SqliteDatabase(os.path.join(tempfile.mkdtemp(), "kb.sqlite"))
    lite.execute_sql("CREATE TABLE knowledgebase (id TEXT, structure_published TEXT)")
    lite.execute_sql("INSERT INTO knowledgebase VALUES ('kb1', NULL), ('kb2', ?)",
                     ('[{"template_id": "t1", "compile_kwd": "tree", "kind": "tree"}]',))
    m.Knowledgebase._meta.set_database(lite)
    m.DB.is_closed = lambda: False
    m.DB.close = lambda: True
    try:
        print(json.dumps({"published": asyncio.run(ce._published_template_ids("kb1")),
                          "published_kb2": asyncio.run(ce._published_template_ids("kb2"))}))
    except BaseException as error:
        print(json.dumps({"published": "%s:%s" % (type(error).__name__, error)}))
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
tenant = {}
with ca.turn_tenant_defaults({"tenant_id": "t1", "values": {"llm_id": "m@i@p"}}):
    tenant["turn"] = m.Tenant(id="t1").llm_id
    tenant["unset"] = m.Tenant(id="t1").tts_id
    try:
        m.Tenant(id="t2").llm_id
    except c.SideEffectDenied as error:
        tenant["other"] = str(error)
try:
    m.Tenant(id="t1").llm_id
except c.SideEffectDenied as error:
    tenant["after"] = str(error)
out["tenant_defaults"] = tenant
if cell == "dropped_tables":
    out["dropped_columns"] = {model._meta.table_name: sorted(f.column_name for f in before_fields[model])
                              for model in (m.TenantModelGroup, m.TenantModelGroupMapping)}
    attempt("TenantModelGroup.id:class", lambda: list(m.TenantModelGroup.select(m.TenantModelGroup.id)))
    attempt("TenantModelGroupMapping.read", lambda: m.TenantModelGroupMapping().group_id)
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

    def test_the_tenant_default_columns_answer_the_turns_tenant_only(self):
        # D15 option A on the real fork Tenant model: rc3 dropped the columns; the turn's tenant reads its values.
        result = self.probe("narrow")
        self.assertEqual(result["tenant_defaults"], {"turn": "m@i@p", "unset": None,
                                                     "other": "schema_divergent:tenant.llm_id",
                                                     "after": "schema_divergent:tenant.llm_id"})

    def test_a_stale_relocated_entry_fails_start_up_before_any_narrowing(self):
        result = self.probe("stale_relocated")
        self.assertEqual(result["boundary"], "schema_unclassified")
        self.assertTrue(result["unchanged"])

    def test_a_fork_table_missing_from_the_lab_fails_start_up_before_any_narrowing(self):
        result = self.probe("missing_table")
        self.assertEqual(result["boundary"], "schema_unclassified")
        self.assertTrue(result["unchanged"])

    def test_upstream_dropped_tables_are_masked_whole_not_refused(self):
        # rc2's dropModelGroupTables (D14): the two tables are gone from the lab; start-up succeeds and every
        # column of both models is masked, so column access raises schema_divergent instead of querying.
        result = self.probe("dropped_tables")
        for table, columns in result["dropped_columns"].items():
            self.assertEqual(result["masked"][table], columns)
        self.assertEqual(result["cases"]["TenantModelGroup.id:class"], "schema_divergent:tenant_model_group.id")
        self.assertEqual(result["cases"]["TenantModelGroupMapping.read"],
                         "schema_divergent:tenant_model_group_mapping.group_id")

    def test_the_published_structure_set_reads_as_none_published(self):
        # A1 (inv-230, r36, O2 option A): Go's nullable knowledgebase.structure_published is in the lab schema, so
        # the narrowing leaves it unmasked: the lab's NULL reads as no published template (document rows only), a
        # stored set is read as such. LAB_GAPS holds no such gap.
        self.assertNotIn("structure_published", LAB_GAPS["knowledgebase"])
        self.assertEqual(self.probe("published"), {"published": [], "published_kb2": ["t1"]})

    def test_a_masked_published_structure_set_fails_the_turn(self):
        # A2: without the column the masked read raises SideEffectDenied, a BaseException the fork's
        # `except Exception` does not catch (the reason for option A).
        self.assertEqual(self.probe("published_masked"),
                         {"published": "SideEffectDenied:schema_divergent:knowledgebase.structure_published"})

    def test_a_stale_dropped_entry_fails_start_up_before_any_narrowing(self):
        result = self.probe("stale_dropped")
        self.assertEqual(result["boundary"], "schema_unclassified")
        self.assertTrue(result["unchanged"])


LOADER_PROBE = r"""
import json, logging, os, sys
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_answer as ca, canonical_bootstrap as b, canonical_query as cq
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
       "rc21": any(isinstance(h, cq.RerankFallbackRecorder) for h in logging.getLogger().handlers),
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
import canonical as c, canonical_answer as ca, canonical_bootstrap as b, canonical_query as cq
b.write_inert_config()
from lab_imports import activate, VENDOR
activate(resource_base="/lab-assets")
os.chdir("/sidecar/vendor")
from api.db.services import conversation_service, dialog_service as real
from api.db import db_models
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
        # The fresh row differs from the frame's dialog_columns in every column the frame carries.
        return True, SimpleNamespace(id=pid, llm_id="" if cell.startswith("empty_llm") else "m@i@p",
                                     tenant_id="t", llm_setting={"temperature": 0.1, "vision_rerank_id": "vr@x"},
                                     prompt_config={"tts": True}, kb_ids=[], meta_data_filter={"method": "auto"})

def columns_of(dia):
    return {"prompt_config": dia.prompt_config, "llm_setting": dia.llm_setting,
            "meta_data_filter": dia.meta_data_filter, "kb_ids": dia.kb_ids}

async def async_chat(dia, msg, stream, **kwargs):
    seen.update(msg=msg, stream=stream, kwargs=sorted(kwargs), prior=kwargs.get("prior_reference"),
                llm_setting=dia.llm_setting, llm_id=dia.llm_id, async_chat_columns=columns_of(dia))
    if cell == "error_before_yield":
        raise RuntimeError("boom")
    yield {"answer": "Part one ", "reference": {}, "final": False}
    if cell == "error_after_yield":
        raise RuntimeError("boom")
    yield {"answer": "Part one <think>hidden</think>answer [ID:0]", "reference": dict(FINAL_REF), "final": True}

async def rag_agent(dia, msg, stream, **kwargs):
    seen.update(rag_agent=True, rag_agent_columns=columns_of(dia))
    async for ans in async_chat(dia, msg, stream, **kwargs):
        yield ans

class Tenants:
    @staticmethod
    def get_by_id(tid):
        return (True, SimpleNamespace(llm_id="tenant-default@x@y")) if cell == "empty_llm" else (True, None)

fake = SimpleNamespace(DialogService=Dialogs, async_chat=async_chat, rag_agent=rag_agent,
                       _extract_visible_answer=real._extract_visible_answer)
recorder = cq.RerankFallbackRecorder("/sidecar/vendor/rag/nlp/search.py")
modules = {"dialog_service": fake, "conversation_service": conversation_service, "generation_params": gp,
           "user_service": SimpleNamespace(TenantService=Tenants), "rerank_fallback": recorder, "db_models": db_models}
def run(name):
    global cell
    cell = name
    seen.clear()
    history = [{"role": "assistant", "content": "Hi"}]
    reference = []
    if cell == "follow_up":
        history += [{"role": "user", "content": "q0", "id": "u0"}, {"role": "assistant", "content": "a0", "id": "u0"}]
        reference = [{}, {"chunks": [{"chunk_id": "p"}], "doc_aggs": []}]
    request = {"question": "q1", "session_id": "s", "stream": cell not in ("non_stream", "columns_non_stream")}
    columns = {"prompt_config": None, "llm_setting": '{"temperature": 0.1}', "meta_data_filter": None, "kb_ids": None}
    if cell in ("columns", "columns_non_stream"):
        # Go's checked texts: tts off, no vision rerank, no metadata filter (NULL), one dataset.
        columns = {"prompt_config": '{"tts": false}', "llm_setting": '{"temperature": 0.1, "max_tokens": 512}',
                   "meta_data_filter": None, "kb_ids": '["kb1"]'}
        request.update(temperature=0.7)
    if cell == "columns_undecodable":
        columns = dict(columns, prompt_config=" ")
    if cell == "generation":
        request.update(temperature=0.7, top_p=0.5, top_p_enabled=False)
    if cell == "legacy":
        request["legacy"] = "true"
    if cell in ("pass_all", "no_store", "llm_override", "client_tools", "client_session", "client_tools_first"):
        request.update({"pass_all": {"pass_all_history": "on"}, "no_store": {"store_history": "no"},
                        "llm_override": {"llm_id": "other"}, "client_tools": {"tools": []},
                        "client_session": {"toolcall_session": None},
                        # the fork refuses client tools before every other request check (chat_api.py:1703-1706)
                        "client_tools_first": {"tools": [], "pass_all_history": "on", "llm_id": "other"}}[cell])
    turn = {"chat_id": "d", "session_id": "s", "message_id": "m1", "request": request, "dialog_columns": columns,
            "conversation": {"id": "s", "dialog_id": "d", "name": "n", "user_id": "u",
                             "message": history + [{"role": "user", "content": "q1", "id": "m1"}], "reference": reference}}
    events = []
    out = {}
    try:
        result = asyncio.new_event_loop().run_until_complete(ca.run_turn(modules, turn, events.append))
        out.update(ok=True, data=result["data"], persist=result["persist"])
    except ca.TurnError as error:
        out.update(ok=False, phase=error.phase, error=type(error.error).__name__, text=str(error.error), persist=error.persist)
    except ca.SetupAnswer as error:
        out.update(ok=False, setup_answer=error.body)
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
             "error_after_yield", "empty_llm", "empty_llm_missing", "pass_all", "no_store", "llm_override",
             "client_tools", "client_session", "client_tools_first",
             "columns", "columns_non_stream", "columns_undecodable")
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
        # The route answers "Chat not found!" without an exception (chat_api.py:1632-1633).
        self.assertEqual(missing["setup_answer"], {"code": 102, "message": "Chat not found!"})
        self.assertNotIn("phase", missing)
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
                           ("llm_override", "chat_model_override"), ("client_tools", "client_tools"),
                           ("client_session", "client_tools"), ("client_tools_first", "client_tools")):
            with self.subTest(cell=cell):
                result = self.run_cell(cell)
                self.assertEqual(result["boundary"], code)
                self.assertEqual(result["seen"], {})

    # RC-250 P4-P7: the entry each mode calls (stream: async_chat; non-stream: rag_agent) receives the dialog with
    # the frame's dialog_columns, decoded, where the fresh row holds other values.
    ENTRIES = (("columns", "async_chat_columns"), ("columns_non_stream", "rag_agent_columns"))

    def entry_columns(self):
        for cell, key in self.ENTRIES:
            result = self.run_cell(cell)
            self.assertTrue(result["ok"], result)
            yield cell, result["seen"][key]

    def test_p4_prompt_config_is_the_frames(self):
        for cell, columns in self.entry_columns():
            with self.subTest(cell=cell):
                self.assertEqual(columns["prompt_config"], {"tts": False})

    def test_p5_llm_setting_is_the_frames_merged_with_the_bodys_generation_config(self):
        for cell, columns in self.entry_columns():
            with self.subTest(cell=cell):
                self.assertEqual(columns["llm_setting"], {"temperature": 0.7, "max_tokens": 512})

    def test_p6_kb_ids_are_the_frames(self):
        for cell, columns in self.entry_columns():
            with self.subTest(cell=cell):
                self.assertEqual(columns["kb_ids"], ["kb1"])

    def test_p7_a_null_meta_data_filter_is_the_field_default(self):
        for cell, columns in self.entry_columns():
            with self.subTest(cell=cell):
                self.assertEqual(columns["meta_data_filter"], {})

    def test_an_undecodable_column_text_is_a_setup_error(self):
        result = self.run_cell("columns_undecodable")
        self.assertEqual((result["phase"], result["error"], result["persist"]), ("setup", "JSONDecodeError", None))
        self.assertEqual(result["seen"], {})


# ---------------------------------------------------------------- answer frames (w2b_design.md §4, host pins)
TOKEN = "answer-token-0123456789"
TOKEN2 = "answer-token-second-0123"
KB = {"id": "kb1", "tenant_id": "t1", "status": "1", "embd_id": "e@x", "tenant_embd_id": None, "permission": "me",
      "parser_config": {}, "name": "kb", "language": "English", "pagerank": 0, "vision_generation": 0}
START = {"type": "start", "gateway_url": "http://127.0.0.1:9", "allow": [["127.0.0.1", 9]],
         "settings": {"qdrant": dict(b.QDRANT_TEXT_SPARSE)},
         "database": {"host": "127.0.0.1", "port": 3306, "name": "ragflow_go", "user": "golab_answer",
                      "max_connections": 4}}


def answer_frame(rid, request, chat_id="d", session_id="s", message_id="m1", **changes):
    frame = {"type": "answer", "request_id": rid, "token": TOKEN, "chat_id": chat_id, "session_id": session_id,
             "message_id": message_id, "tenant_ids": ["t1"], "kbs": [dict(KB)],
             "conversation": {"id": session_id, "dialog_id": chat_id, "name": "n", "user_id": "u",
                              "message": [{"role": "assistant", "content": "Hi"},
                                          {"role": "user", "content": "q1", "id": message_id}],
                              "reference": []},
             "request": request, "tenant_defaults": {"tenant_id": "t1", "values": {"llm_id": "chat@factory"}},
             "dialog_columns": dialog_columns()}
    frame.update(changes)
    return frame


def dialog_columns(llm_setting='{"temperature": 0.1}'):
    """An answer frame's dialog_columns: the dialog's llm_setting text, the other columns NULL."""
    return {"prompt_config": None, "llm_setting": llm_setting, "meta_data_filter": None, "kb_ids": None}


def read_frames(fd):
    """Every frame written to a pipe's read end (the write end already closed)."""
    import canonical_query as cq
    out = []
    while True:
        frame = cq.read_frame(fd, limit=c.MAX_OUTPUT)
        if frame is None:
            return out
        out.append(frame)


class StartFrameTests(unittest.TestCase):
    def test_exact_keys_and_type(self):
        self.assertEqual(ca.read_answer_start(START), {k: v for k, v in START.items() if k != "type"})
        for frame, code in ((dict(START, documents=None), "envelope_fields"),
                            ({k: v for k, v in START.items() if k != "database"}, "envelope_fields"),
                            (dict(START, type="begin"), "start_frame")):
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                ca.read_answer_start(frame)


class AnswerFrameTests(unittest.TestCase):
    """A16 (host): the answer frame validator, one cell per refusal."""

    def test_valid_frame(self):
        turn, binding = ca.read_answer(answer_frame("a-1", {"question": "q1"}))
        self.assertEqual(sorted(turn), ["chat_id", "conversation", "dialog_columns", "message_id", "request",
                                        "session_id", "tenant_defaults"])
        self.assertEqual(turn["tenant_defaults"], {"tenant_id": "t1", "values": {"llm_id": "chat@factory"}})
        self.assertEqual(turn["dialog_columns"], {"prompt_config": None, "llm_setting": '{"temperature": 0.1}',
                                                  "meta_data_filter": None, "kb_ids": None})
        self.assertEqual((binding.binding.token, binding.binding.tenant_ids), (TOKEN, ["t1"]))

    def test_refusals(self):
        good = answer_frame("a-1", {"question": "q1"})
        conversation = good["conversation"]
        cells = (
            ({k: v for k, v in good.items() if k != "message_id"}, "envelope_fields"),
            (dict(good, documents=["doc1"]), "envelope_fields"),
            (dict(good, token="short"), "token"),
            (dict(good, chat_id="bad id"), "identifier"),
            (dict(good, tenant_ids=[]), "tenant_ids"),
            (dict(good, tenant_ids=["t2", "t1"]), "tenant_ids"),
            (dict(good, tenant_ids=["bad tenant"]), "identifier"),
            (dict(good, kbs=[dict(KB, status="0")]), "kb_status"),
            (dict(good, conversation=dict(conversation, id="other")), "conversation"),
            (dict(good, conversation=dict(conversation, dialog_id="other")), "conversation"),
            (dict(good, conversation=dict(conversation, message={})), "conversation"),
            (dict(good, request=["question"]), "request"),
            ({k: v for k, v in good.items() if k != "tenant_defaults"}, "envelope_fields"),
            (dict(good, tenant_defaults={"tenant_id": "t1"}), "envelope_fields"),
            (dict(good, tenant_defaults={"tenant_id": "bad tenant", "values": {}}), "identifier"),
            (dict(good, tenant_defaults={"tenant_id": "t1", "values": {"vision_rerank_id": "x"}}), "tenant_defaults"),
            (dict(good, tenant_defaults={"tenant_id": "t1", "values": {"llm_id": 7}}), "tenant_defaults"),
            (dict(good, tenant_defaults={"tenant_id": "t1", "values": []}), "tenant_defaults"),
            # RC-250 P8: dialog_columns is required, its keys exact, each value a string or null.
            ({k: v for k, v in good.items() if k != "dialog_columns"}, "envelope_fields"),
            (dict(good, dialog_columns=dict(good["dialog_columns"], top_n="6")), "envelope_fields"),
            (dict(good, dialog_columns={k: v for k, v in good["dialog_columns"].items() if k != "kb_ids"}),
             "envelope_fields"),
            (dict(good, dialog_columns=["prompt_config"]), "envelope_fields"),
            (dict(good, dialog_columns=dict(good["dialog_columns"], kb_ids=7)), "dialog_columns"),
            (dict(good, dialog_columns=dict(good["dialog_columns"], prompt_config={"tts": False})), "dialog_columns"),
        )
        for frame, code in cells:
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                ca.read_answer(frame)


DIALOG_COLUMNS_GOLDEN = HERE / "testdata" / "answer_dialog_columns.json"

DIALOG_COLUMNS_PROBE = r"""
import json, os, sys
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_answer as ca, canonical_bootstrap as b
b.write_inert_config()
from lab_imports import activate
activate(resource_base="/lab-assets")
os.chdir("/sidecar/vendor")
from api.db import db_models
out = {}
for case in json.loads(sys.argv[1])["cases"]:
    # A fork Dialog instance (as get_by_id returns) whose fresh values differ from every golden value.
    dia = db_models.Dialog(prompt_config={"fresh": True}, llm_setting={"fresh": True},
                           meta_data_filter={"fresh": True}, kb_ids=["fresh"])
    ca.apply_dialog_columns(db_models.Dialog, dia, ca.read_dialog_columns(case["dialog_columns"]))
    out[case["name"]] = {name: [getattr(dia, name), type(getattr(dia, name)).__name__] for name in ca.DIALOG_COLUMNS}
    out[case["name"] + ":t"] = type(getattr(dia, "prompt_config").get("t")).__name__
try:
    ca.apply_dialog_columns(db_models.Dialog, db_models.Dialog(),
                            {"prompt_config": " ", "llm_setting": None, "meta_data_filter": None, "kb_ids": None})
    out["whitespace"] = "decoded"
except Exception as error:
    out["whitespace"] = type(error).__name__
print(json.dumps(out))
"""


class DialogColumnsTests(unittest.TestCase):
    """RC-250 P9 (host): the shared golden (Go's TestDialogColumnsGolden encodes the same frame value) is a valid
    frame value over DIALOG_COLUMNS."""

    def setUp(self):
        with open(DIALOG_COLUMNS_GOLDEN) as stream:
            self.cases = json.load(stream)["cases"]

    def test_the_golden_is_a_valid_frame_value(self):
        self.assertEqual([case["name"] for case in self.cases], ["values", "empty"])
        for case in self.cases:
            with self.subTest(case=case["name"]):
                self.assertEqual(tuple(case["dialog_columns"]), ca.DIALOG_COLUMNS)
                self.assertEqual(ca.read_dialog_columns(case["dialog_columns"]), case["dialog_columns"])


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class DialogColumnsDecodeTests(unittest.TestCase):
    """RC-250 P9 (lab runtime): apply_dialog_columns decodes the golden's texts with the fork Dialog model's own
    JSONField: floats stay floats, integers above 2^53 exact, a JSON-encoded string stays a str, null and "" give the
    field default {}, a duplicate kb id stays; whitespace-only text is a decode error."""

    @classmethod
    def setUpClass(cls):
        done = subprocess.run([sys.executable, "-B", "-c", DIALOG_COLUMNS_PROBE, DIALOG_COLUMNS_GOLDEN.read_text()],
                              capture_output=True, timeout=300, cwd=str(HERE), env={"PATH": "/usr/bin:/bin"})
        if done.returncode != 0:
            raise AssertionError(done.stderr.decode()[-3000:])
        cls.results = json.loads(done.stdout.decode().splitlines()[-1])
        cls.cases = json.loads(DIALOG_COLUMNS_GOLDEN.read_text())["cases"]

    def test_the_decode_is_the_goldens(self):
        for case in self.cases:
            with self.subTest(case=case["name"]):
                decoded = {name: value for name, (value, _) in self.results[case["name"]].items()}
                self.assertEqual(decoded, case["decoded"])

    def test_the_decoded_types(self):
        values = self.results["values"]
        self.assertEqual(self.results["values:t"], "float")
        self.assertEqual(values["prompt_config"][0]["n"], 9007199254740993)
        self.assertEqual(values["llm_setting"], ['{"temperature": 0.1}', "str"])
        self.assertEqual(values["meta_data_filter"], [{}, "dict"])
        self.assertEqual(self.results["empty"]["prompt_config"], [{}, "dict"])

    def test_whitespace_only_text_is_a_decode_error(self):
        self.assertEqual(self.results["whitespace"], "JSONDecodeError")


class TenantDefaultsTests(unittest.TestCase):
    """D15 option A (host): the shared golden (Go's TestTenantDefaultsGolden encodes the same value) and the column
    adapter: the turn's tenant row answers its values; another row, class access, writes and reads outside a turn
    raise as a masked column does; the values end with the turn."""

    def setUp(self):
        with open(HERE / "testdata" / "answer_tenant_defaults.json") as stream:
            self.golden = json.load(stream)["tenant_defaults"]

        class Row:
            def __init__(self, row_id):
                self.__data__ = {"id": row_id}
        for column in ca.TENANT_DEFAULT_COLUMNS:
            setattr(Row, column, ca.TenantDefaultColumn("tenant", column))
        self.Row = Row

    def test_the_golden_is_a_valid_frame_value_over_the_fork_columns(self):
        self.assertEqual(sorted(self.golden["values"]), sorted(ca.TENANT_DEFAULT_COLUMNS))
        self.assertEqual(ca.read_tenant_defaults(self.golden), self.golden)

    def test_the_turns_tenant_reads_its_values(self):
        with ca.turn_tenant_defaults(ca.read_tenant_defaults(self.golden)):
            row = self.Row(self.golden["tenant_id"])
            for column, value in self.golden["values"].items():
                self.assertEqual(getattr(row, column), value)
            # the fork's own guarded read (dialog_service._resolve_dialog_chat_model_types)
            self.assertEqual(getattr(row, "tenant_llm_id", "") or getattr(row, "llm_id", ""), "tm-chat")

    def test_an_absent_value_is_null(self):
        with ca.turn_tenant_defaults({"tenant_id": "t1", "values": {"llm_id": "m"}}):
            self.assertIsNone(getattr(self.Row("t1"), "rerank_id"))

    def test_every_other_access_raises(self):
        code = "schema_divergent:tenant.llm_id"
        with ca.turn_tenant_defaults({"tenant_id": "t1", "values": {"llm_id": "m"}}):
            for name, action in (("other tenant", lambda: getattr(self.Row("t2"), "llm_id")),
                                 ("class", lambda: getattr(self.Row, "llm_id")),
                                 ("write", lambda: setattr(self.Row("t1"), "llm_id", "x"))):
                with self.subTest(name), self.assertRaisesRegex(c.SideEffectDenied, "^%s$" % code):
                    action()
        with self.assertRaisesRegex(c.SideEffectDenied, "^%s$" % code):
            getattr(self.Row("t1"), "llm_id")

    def test_the_values_end_with_the_turn(self):
        with self.assertRaises(RuntimeError):
            with ca.turn_tenant_defaults({"tenant_id": "t1", "values": {"llm_id": "m"}}):
                raise RuntimeError("turn failed")
        with self.assertRaises(c.SideEffectDenied):
            getattr(self.Row("t1"), "llm_id")


class HandleValidationTests(unittest.TestCase):
    """A16/A17 (host): handle answers request errors with a boundary frame and stays; protocol errors raise."""

    def handle(self, frame):
        worker = object.__new__(ca.AnswerWorker)
        read_fd, write_fd = os.pipe()
        try:
            worker.handle(frame, None, write_fd, write_fd)
        finally:
            os.close(write_fd)
        frames = read_frames(read_fd)
        os.close(read_fd)
        return frames

    def test_request_errors_answer_boundary(self):
        good = answer_frame("a-1", {"question": "q1"})
        no_columns = {k: v for k, v in good.items() if k != "dialog_columns"}
        for frame, code in ((dict(good, documents=None), "envelope_fields"), (dict(good, token="short"), "token"),
                            (dict(good, request="x"), "request"), (no_columns, "envelope_fields"),
                            (dict(good, dialog_columns=dict(good["dialog_columns"], kb_ids=7)), "dialog_columns")):
            with self.subTest(code=code):
                self.assertEqual(self.handle(frame), [{"type": "boundary", "request_id": "a-1", "seq": 1,
                                                       "code": code, "retire": False}])

    def test_an_unexpected_validation_failure_is_request_invalid(self):
        with patch.object(ca, "read_answer", side_effect=ValueError("x")):
            self.assertEqual(self.handle(answer_frame("a-1", {})),
                             [{"type": "boundary", "request_id": "a-1", "seq": 1, "code": "request_invalid",
                               "retire": False}])

    def test_protocol_errors_raise(self):
        for frame, code in (({"type": "retrieve", "request_id": "a-1"}, "frame_type"),
                            (answer_frame("bad id", {}), "identifier")):
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                self.handle(frame)


class ErrorBodyTests(unittest.TestCase):
    """A7 (host): server_error_response's branch choice, body and HTTP status (api_utils.py:138-156)."""

    def test_branches(self):
        class Coded(Exception):
            code = 401

        class RaisingCode(Exception):
            @property
            def code(self):
                raise RuntimeError("no code")

        class RaisingRepr(Exception):
            def __repr__(self):
                raise RuntimeError("no repr")

        cells = (
            (RuntimeError("boom"), {"code": 100, "message": "RuntimeError('boom')", "data": None}, 200),
            (Coded("denied"), {"code": 401, "message": "Unauthorized", "data": None}, 401),
            # inv-177: a message naming 401 or Unauthorized is no session failure.
            (RuntimeError("Unauthorized key"), {"code": 100, "message": "RuntimeError('Unauthorized key')", "data": None}, 200),
            (RuntimeError("HTTP 401"), {"code": 100, "message": "RuntimeError('HTTP 401')", "data": None}, 200),
            (RuntimeError("index_not_found_exception: x"),
             {"code": 100, "message": "No chunk found, please upload file and parse it.", "data": None}, 200),
            (RuntimeError("resource not_found"),
             {"code": 102, "message": "No chunk found! Check the chunk status please!"}, 200),
            (RaisingRepr("plain"), {"code": 100, "message": "<unrepresentable>", "data": None}, 200),
        )
        for error, body, status in cells:
            with self.subTest(error=type(error).__name__ + str(error)):
                self.assertEqual(ca.error_body(error), (body, status))
        # The fork's check is no longer guarded (api_utils.py:144): a `code` that raises raises out of the handler.
        with self.assertRaisesRegex(RuntimeError, "no code"):
            ca.error_body(RaisingCode("plain"))

    def test_stream_payload_and_route_bodies(self):
        self.assertEqual(ca.stream_error_body(RuntimeError("boom")),
                         {"code": 500, "message": "boom", "data": {"answer": "**ERROR**: boom", "reference": []}})
        self.assertEqual(ca.get_data_error_result(message="Chat not found!"),
                         {"code": 102, "message": "Chat not found!"})


class AnswerBoundaryTests(unittest.TestCase):
    def test_schema_divergent_names_its_column_only(self):
        self.assertEqual(ca.answer_boundary(c.SideEffectDenied("schema_divergent:tenant.vision_rerank_id")),
                         ("schema_divergent", "tenant.vision_rerank_id"))
        self.assertEqual(ca.answer_boundary(c.SideEffectDenied("schema_divergent:Tenant.x")),
                         ("boundary_failure", None))
        self.assertEqual(ca.answer_boundary(c.BoundaryError("token")), ("token", None))
        self.assertEqual(ca.answer_boundary(c.SideEffectDenied("model_endpoint")), ("model_endpoint", None))


class FrameStreamTests(unittest.TestCase):
    """§4.3/§4.4 (host): seq counts written frames only; encode failures never consume a seq."""

    def stream(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        return ca.Frames("a-1", write_fd, write_fd), read_fd, write_fd

    def test_event_limits_and_seq(self):
        frames, read_fd, write_fd = self.stream()
        frames.event({"answer": "a"})
        for data, code in (({"answer": "x" * (ca.MAX_EVENT + 1)}, "output_limit"),
                           ({"answer": "\ud800"}, "output_encoding"), ({"answer": float("nan")}, "output_nonfinite")):
            with self.subTest(code=code), self.assertRaisesRegex(c.SideEffectDenied, "^%s$" % code):
                frames.event(data)
        self.assertEqual(frames.terminal("boundary", {"code": "output_limit"}, True), "output_limit")
        os.close(write_fd)
        self.assertEqual(read_frames(read_fd), [
            {"type": "event", "request_id": "a-1", "seq": 1, "data": {"answer": "a"}},
            {"type": "boundary", "request_id": "a-1", "seq": 2, "code": "output_limit", "retire": True}])

    def test_alive_is_throttled_dropped_when_the_lock_is_held_and_after_close(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        now = [100.0]
        frames = ca.Frames("a-1", write_fd, write_fd, clock=lambda: now[0])
        frames.alive()
        now[0] = 100.5
        frames.alive()  # within the throttle interval
        now[0] = 101.0
        with frames.lock:
            frames.alive()  # the lock is held: dropped, and the throttle does not advance
        frames.alive()
        frames.draining("final", {"data": None, "persist": None, "rerank_fallback": []})
        now[0] = 200.0
        frames.alive()  # closed
        frames.terminal("final", {"data": None, "persist": None, "rerank_fallback": []}, False)
        os.close(write_fd)
        self.assertEqual(read_frames(read_fd), [
            {"type": "alive", "request_id": "a-1", "seq": 1},
            {"type": "alive", "request_id": "a-1", "seq": 2},
            {"type": "draining", "request_id": "a-1", "seq": 3, "kind": "final", "data": None, "persist": None,
             "rerank_fallback": []},
            {"type": "final", "request_id": "a-1", "seq": 4, "data": None, "persist": None, "rerank_fallback": [],
             "retire": False}])

    def test_a_draining_frame_that_does_not_encode_becomes_boundary(self):
        frames, read_fd, write_fd = self.stream()
        frames.draining("final", {"data": {"answer": "\ud800"}, "persist": None, "rerank_fallback": []})
        self.assertTrue(frames.closed)
        os.close(write_fd)
        self.assertEqual(read_frames(read_fd), [{"type": "draining", "request_id": "a-1", "seq": 1,
                                                 "kind": "boundary", "code": "output_encoding"}])

    def test_a_terminal_that_does_not_encode_becomes_boundary_keeping_retire(self):
        frames, read_fd, write_fd = self.stream()
        self.assertEqual(frames.terminal("final", {"data": {"answer": "\ud800"}, "persist": None,
                                                   "rerank_fallback": []}, False), "output_encoding")
        os.close(write_fd)
        self.assertEqual(read_frames(read_fd), [{"type": "boundary", "request_id": "a-1", "seq": 1,
                                                 "code": "output_encoding", "retire": False}])

    def test_the_boundary_replacement_keeps_retire_true(self):
        frames, read_fd, write_fd = self.stream()
        self.assertEqual(frames.terminal("final", {"data": {"answer": "\ud800"}, "persist": None,
                                                   "rerank_fallback": []}, True), "output_encoding")
        os.close(write_fd)
        self.assertEqual(read_frames(read_fd), [{"type": "boundary", "request_id": "a-1", "seq": 1,
                                                 "code": "output_encoding", "retire": True}])


class RecorderRefusalTests(unittest.TestCase):
    """A14 (host): the image refusal WARNING of the same function and file is not a fallback."""

    def test_image_refusal_warning_is_not_recorded(self):
        import logging
        source = (HERE / "vendor" / "rag" / "nlp" / "search.py").read_text(encoding="utf-8")
        refusal = ("Post-fusion rerank: image %s of candidate %d refused by the Qwen2-VL smart_resize "
                   "contract (%s)")
        self.assertIn('"Post-fusion rerank: image %s of candidate %d refused by the Qwen2-VL smart_resize "', source)
        search = "/sidecar/vendor/rag/nlp/search.py"
        recorder = cq.RerankFallbackRecorder(search)
        recorder.emit(logging.LogRecord("root", logging.WARNING, search, 2113, refusal, ("img", 0, "too wide"), None,
                                        func=cq.RERANK_FUNCTION))
        self.assertEqual(recorder.take(), [])


# ---------------------------------------------------------------- the answer worker end to end (w2b_design.md §6, L)
ANSWER_LAUNCHER = r"""
import asyncio, json, logging, sys, threading, time
from types import SimpleNamespace
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_answer as ca, canonical_query as cq
GAPS = {t: set(v) for t, v in json.loads(sys.argv[1]).items()}
STATE = {"agent_closed": None, "sibling": None}
FINAL_REF = {"chunks": [{"chunk_id": "c0", "content_with_weight": "x"}], "doc_aggs": [{"doc_id": "d"}]}


def lab_schema(db, name):
    # Test launcher: the schema SELECT needs the lab database (LabDatabaseTests run the real one); here the fork's own
    # columns minus the lab's gaps. Everything else is the worker as Go starts it, with a scripted async_chat.
    from api.db import db_models as m
    return {model._meta.table_name: {f.column_name for f in model._meta.sorted_fields}
            - GAPS.get(model._meta.table_name, set()) for model in ca.fork_models(m)}


def install_script(modules):
    from lab_imports import VENDOR
    from common.misc_utils import thread_pool_exec
    real = modules["dialog_service"]
    # A function with the vendored search.py's path and Dealer method name, so the WARNING is the fork's own shape.
    scope = {"logging": logging}
    exec(compile("def _rerank_candidates_post_fusion(template, error):\n    logging.warning(template, error)\n",
                 str((VENDOR / "rag/nlp/search.py").resolve()), "exec"), scope)
    log_fallback = scope["_rerank_candidates_post_fusion"]

    def fallbacks():
        for template, kind in cq.RERANK_FALLBACKS.items():
            log_fallback(template, RuntimeError(kind + " down"))

    class Coded(Exception):
        code = 401

    class Dialogs:
        @staticmethod
        def get_by_id(chat_id):
            if chat_id == "missing":
                return False, None
            if chat_id == "setup-401":
                raise Coded("denied")
            if chat_id == "setup-fallback":
                fallbacks()
                raise RuntimeError("after a fallback")
            # llm_setting and the other dialog_columns come from the frame (run_turn sets them).
            return True, SimpleNamespace(id=chat_id, llm_id="" if chat_id == "no-llm" else "m@i@p", tenant_id="t1")

    class Tenants:
        @staticmethod
        def get_by_id(tenant_id):
            return True, None

    async def sibling(seconds, outcome):
        await asyncio.sleep(seconds)
        if outcome == "denied":
            raise c.SideEffectDenied("late")
        STATE["sibling"] = cq.current().token

    async def fails_at_once():
        raise c.SideEffectDenied("fast")

    async def after_turn(turn):
        # Handshake, no wall clock: the turn task is done, then two more steps, so this task runs on inside the
        # drain (the loop that ran the turn stops at the end of the pass in which the turn finished).
        while not turn.done():
            await asyncio.sleep(0)
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    async def spawned():
        # More loop steps than the drain's gather needs to finish (step counting, no wall clock): a single drain
        # pass returns while this task is still pending.
        for _ in range(20):
            await asyncio.sleep(0)
        STATE["sibling"] = cq.current().token

    async def chain(turn):
        await after_turn(turn)
        # Outlast the drain's first loop pass, so this task is pending when the drain takes its snapshot and the
        # spawned task appears only while that pass's gather runs.
        for _ in range(20):
            await asyncio.sleep(0)
        asyncio.get_running_loop().create_task(spawned())

    async def fails_plain():
        raise RuntimeError("child")

    async def fails_after_turn(turn):
        await after_turn(turn)
        raise RuntimeError("late child")

    generation = modules["generation_params"]
    pop_generation_config = generation.pop_generation_config

    def scripted_pop(req):
        # An ordinary exception on run_turn's lines before its `try` (no JSON value reaches one today).
        if req.get("script") == "pre_try":
            raise RuntimeError("pre-try")
        return pop_generation_config(req)
    generation.pop_generation_config = scripted_pop

    def late_fallback():
        time.sleep(0.5)
        log_fallback(next(iter(cq.RERANK_FALLBACKS)), RuntimeError("late"))

    def in_turn_thread(target):
        # A worker thread that carries the turn's context, as thread_pool_exec starts one.
        import contextvars
        thread = threading.Thread(target=contextvars.copy_context().run, args=(target,), daemon=True)
        thread.start()
        return thread

    def report_late():
        from common.liveness import report_liveness
        time.sleep(0.5)
        report_liveness()

    def report_burst():
        from common.liveness import report_liveness
        for _ in range(50):
            report_liveness()

    async def drain_sibling(outcome):
        from common.liveness import report_liveness
        await asyncio.sleep(0.2)
        if outcome == "report":
            report_liveness()
        else:
            log_fallback(next(iter(cq.RERANK_FALLBACKS)), RuntimeError("drain"))

    async def async_chat(dia, msg, stream, **kwargs):
        script = kwargs.get("script", "plain")
        if script == "report":
            temperature = dia.llm_setting.get("temperature")
            report = {"kwargs": {k: [type(v).__name__, repr(v)] for k, v in kwargs.items()},
                      "temperature": [type(temperature).__name__, repr(temperature)], "state": dict(STATE)}
            STATE.update(agent_closed=None, sibling=None)
            yield {"answer": "REPORT:" + json.dumps(report), "reference": {}, "final": False}
        elif script in ("fallback", "fallback_error"):
            fallbacks()
            if script == "fallback_error":
                raise RuntimeError("boom")
        elif script == "error_before":
            raise RuntimeError("boom")
        elif script == "late_fallback":
            threading.Thread(target=late_fallback, daemon=True).start()
        elif script == "alive_thread":
            # The loop is blocked in synchronous code while a worker thread reports.
            from common.liveness import report_liveness
            in_turn_thread(report_liveness)
            time.sleep(0.3)
        elif script == "alive_burst":
            in_turn_thread(report_burst).join()
        elif script == "alive_late":
            in_turn_thread(report_late)
        elif script in ("alive_in_drain", "drain_fallback"):
            asyncio.get_running_loop().create_task(drain_sibling("report" if script == "alive_in_drain" else "log"))
        elif script == "sibling_clean":
            asyncio.get_running_loop().create_task(sibling(0.5, "clean"))
        elif script == "sibling_denied":
            asyncio.get_running_loop().create_task(sibling(0.2, "denied"))
        elif script == "sibling_fast":
            asyncio.get_running_loop().create_task(fails_at_once())
        elif script == "sibling_chain":
            asyncio.get_running_loop().create_task(chain(asyncio.current_task()))
        elif script == "handled_child":
            # A gathered child the route awaits and handles (dialog_service's grounding batches, :2746/:2780).
            try:
                await asyncio.gather(fails_plain(), asyncio.sleep(0))
            except Exception:
                pass
        elif script == "sibling_fast_plain":
            # A fire-and-forget child whose ordinary exception ends before the turn returns.
            await asyncio.wait([asyncio.get_running_loop().create_task(fails_plain())])
        elif script == "sibling_late_plain":
            asyncio.get_running_loop().create_task(fails_after_turn(asyncio.current_task()))
        elif script == "refused_blocked":
            # A grounding-batch sibling blocked inside a thread_pool_exec call (an executor thread that never ends).
            asyncio.ensure_future(thread_pool_exec(threading.Event().wait))
            await asyncio.sleep(0.2)
            raise cq.GatewayRefused("doc_scope")
        elif script == "big_event":
            yield {"answer": "x" * (17 * 1024 * 1024), "reference": {}, "final": False}
        elif script == "huge_final":
            yield {"answer": "x" * (65 * 1024 * 1024), "reference": {}, "final": True}
            return
        elif script == "think":
            for part in ({"answer": "", "start_to_think": True}, {"answer": "hidden"},
                         {"answer": "", "end_to_think": True}, {"answer": "visible"}):
                yield dict(part, reference={}, final=False)
            yield {"answer": "", "reference": dict(FINAL_REF), "final": True}
            return
        elif script == "deltas":
            yield {"answer": "Part ", "reference": {}, "final": False}
            yield {"answer": "one ", "reference": {}, "final": False}
            yield {"answer": "Part one <think>hidden</think>answer [ID:0]", "reference": dict(FINAL_REF), "final": True}
            return
        yield {"answer": "Part one ", "reference": {}, "final": False}
        if script == "error_after":
            raise RuntimeError("boom")
        if script == "refused":
            raise cq.GatewayRefused("doc_scope")
        if script == "schema":
            raise c.SideEffectDenied("schema_divergent:tenant.vision_rerank_id")
        if script == "surrogate":
            yield {"answer": "\ud800", "reference": {}, "final": False}
        yield {"answer": "Part one <think>hidden</think>answer [ID:0]", "reference": dict(FINAL_REF), "final": True}

    async def rag_agent(dia, msg, stream, **kwargs):
        try:
            async for ans in async_chat(dia, msg, stream, **kwargs):
                yield ans
        finally:
            # The route's `break` leaves this generator to the loop's aclose task: the drain awaits it.
            if kwargs.get("script") == "aclose_raises":
                raise c.SideEffectDenied("aclose")
            await asyncio.sleep(0.5)
            STATE["agent_closed"] = True

    modules["dialog_service"] = SimpleNamespace(DialogService=Dialogs, async_chat=async_chat, rag_agent=rag_agent,
                                                _extract_visible_answer=real._extract_visible_answer)
    modules["user_service"] = SimpleNamespace(TenantService=Tenants)


load = ca.load_answer_modules


def scripted(*args, **kwargs):
    modules = load(*args, **kwargs)
    install_script(modules)
    return modules


ca.lab_schema = lab_schema
ca.read_database_password = lambda: "not-a-password"
ca.load_answer_modules = scripted
raise SystemExit(ca.main())
"""
TERMINAL = ("final", "error", "refused", "boundary", "fatal")
VISIBLE = "<think>Part one hidden</think>\n\nanswer [ID:0]"  # dialog_service._extract_visible_answer


class AnswerProcess:
    """The answer worker as a child process, driven by frames."""

    def __init__(self, command):
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        cwd=str(HERE), env={"PATH": "/usr/bin:/bin"})
        assert self.process.stdin and self.process.stdout and self.process.stderr
        self.stdin, self.stdout, self.stderr = self.process.stdin, self.process.stdout, self.process.stderr
        self.out = self.stdout.fileno()

    @classmethod
    def scripted(cls):
        return cls([sys.executable, "-B", "-c", ANSWER_LAUNCHER, GAPS_ARG])

    def send_raw(self, blob):
        self.stdin.write(blob)
        self.stdin.flush()

    def send(self, value):
        import canonical_query as cq
        self.send_raw(cq.encode_frame(value))

    def _read(self, size, deadline):
        import select
        import time
        data = b""
        while len(data) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.out], [], [], remaining)[0]:
                raise TimeoutError("no frame from the worker")
            chunk = os.read(self.out, min(size - len(data), 1 << 20))
            if not chunk:
                raise EOFError("worker closed its output")
            data += chunk
        return data

    def recv(self, timeout=120):
        import time
        deadline = time.monotonic() + timeout
        size = int.from_bytes(self._read(4, deadline), "big")
        return json.loads(self._read(size, deadline))

    def start(self, frame=None):
        self.send(frame or START)
        return self.recv(timeout=600)

    def ask(self, frame, raw=None):
        """Every frame of one answer, through its terminal frame."""
        if raw is not None:
            self.send_raw(raw)
        else:
            self.send(frame)
        frames = []
        while not frames or frames[-1]["type"] not in TERMINAL:
            frames.append(self.recv())
        return frames

    def exit_code(self, timeout):
        try:
            return self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None

    def close(self):
        if self.process.poll() is None:
            self.stdin.close()
            try:
                self.process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        else:
            self.stdin.close()
        stderr = self.stderr.read().decode(errors="replace")
        if not self.stdout.closed:
            self.stdout.close()
        self.stderr.close()
        return self.process.returncode, stderr


LIVENESS = ("bound", "alive", "draining")
BOUND_KEYS = {"type", "request_id", "seq", "idle_timeout", "keepalive_interval"}


def split_liveness(test, frames):
    """The turn's frames without its inv-199a frames, which are checked here (ANSWER.md "bound", "alive",
    "draining"): at most one `bound`, before any event or `alive`; `alive` carries no values; at most one `draining`,
    right before the terminal, whose kind is the terminal's (or `boundary` when that is what the terminal became).
    Returns (frames, liveness)."""
    liveness = [frame for frame in frames if frame["type"] in LIVENESS]
    kinds = [frame["type"] for frame in frames]
    if "bound" in kinds:
        test.assertEqual(kinds.count("bound"), 1, kinds)
        first = kinds.index("bound")
        test.assertNotIn("event", kinds[:first], kinds)
        test.assertNotIn("alive", kinds[:first], kinds)
        test.assertEqual(set(frames[first]), BOUND_KEYS)
    else:
        test.assertNotIn("alive", kinds, kinds)
    for frame in liveness:
        if frame["type"] == "alive":
            test.assertEqual(set(frame), {"type", "request_id", "seq"})
    if "draining" in kinds:
        test.assertEqual(kinds.count("draining"), 1, kinds)
        test.assertEqual(kinds.index("draining"), len(kinds) - 2, kinds)
        draining, terminal = frames[-2], frames[-1]
        test.assertIn(draining["kind"], (terminal["type"], "boundary"), (draining, terminal))
    return [frame for frame in frames if frame["type"] not in LIVENESS], liveness


def report(frames):
    """The scripted async_chat's report of what it received (the first event, or the non-stream answer)."""
    first = next(frame for frame in frames if frame["type"] in ("event", "final"))["data"]
    assert first["answer"].startswith("REPORT:"), first
    return json.loads(first["answer"][len("REPORT:"):])


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class AnswerWorkerTests(unittest.TestCase):
    """One worker for every cell that does not retire: each answers and the worker serves the next frame."""

    worker: AnswerProcess
    counter = 0

    @classmethod
    def setUpClass(cls):
        cls.worker = AnswerProcess.scripted()
        ready = cls.worker.start()
        if ready.get("type") != "ready":
            raise AssertionError((ready, cls.worker.close()))

    @classmethod
    def tearDownClass(cls):
        code, stderr = cls.worker.close()
        assert code == 0, (code, stderr)

    def rid(self):
        type(self).counter += 1
        return "a-%d" % self.counter

    def ask(self, request, **changes):
        """The turn's frames without its liveness frames (checked by split_liveness, kept in self.liveness)."""
        rid = self.rid()
        frames = self.worker.ask(answer_frame(rid, request, **changes))
        for seq, frame in enumerate(frames, 1):
            self.assertEqual((frame["request_id"], frame["seq"]), (rid, seq), frame)
        frames, self.liveness = split_liveness(self, frames)
        return frames

    def assert_final(self, frames):
        final = frames[-1]
        self.assertEqual(final["type"], "final", final)
        self.assertIs(final["retire"], False)
        return final

    def test_a1_stream_events_then_final(self):
        frames = self.ask({"question": "q1", "script": "plain"})
        events, final = frames[:-1], self.assert_final(frames)
        self.assertEqual([e["type"] for e in events], ["event", "event"])
        for event in events:
            self.assertEqual((event["data"]["id"], event["data"]["session_id"], event["data"]["chat_id"]),
                             ("m1", "s", "d"))
        self.assertEqual([e["data"]["answer"] for e in events], ["Part one ", VISIBLE])
        self.assertIsNone(final["data"])
        self.assertEqual(final["persist"]["message"]["content"], VISIBLE)
        self.assertEqual(final["persist"]["reference"]["doc_aggs"], [{"doc_id": "d"}])
        self.assertEqual(final["rerank_fallback"], [])

    def test_a2_legacy_stream_accumulates(self):
        frames = self.ask({"question": "q1", "script": "deltas", "legacy": "true"})
        final = self.assert_final(frames)
        self.assertEqual([e["data"]["answer"] for e in frames[:-1]], ["Part ", "Part one ", VISIBLE])
        # The legacy branch formats the final answer before extracting the visible part (chat_api.py legacy loop):
        # the shadow state keeps the model's full final text.
        self.assertEqual(final["persist"]["message"]["content"], "Part one <think>hidden</think>answer [ID:0]")

    def test_a3_non_stream_answers_the_first_yield_and_drains_the_closed_generator(self):
        frames = self.ask({"question": "q1", "script": "plain", "stream": False})
        self.assertEqual(len(frames), 1)
        final = self.assert_final(frames)
        self.assertEqual(final["data"]["answer"], "Part one ")
        self.assertEqual(final["persist"]["message"]["content"], "Part one ")
        # The rag_agent generator's aclose ran before the terminal frame (drained), not during the next turn.
        self.assertIs(report(self.ask({"question": "q2", "script": "report"}))["state"]["agent_closed"], True)

    def test_a4_final_with_an_empty_answer_keeps_the_shadow_content(self):
        frames = self.ask({"question": "q1", "script": "think"})
        self.assertEqual(self.assert_final(frames)["persist"]["message"]["content"], "<think>hidden</think>visible")

    def test_a8_setup_errors_in_both_modes(self):
        cells = (("no-llm", {"code": 100, "message": "LookupError('No default chat model for tenant.')", "data": None},
                  200),
                 ("missing", {"code": 102, "message": "Chat not found!"}, 200),
                 ("setup-401", {"code": 401, "message": "Unauthorized", "data": None}, 401))
        for chat_id, body, status in cells:
            for stream in (True, False):
                with self.subTest(chat_id=chat_id, stream=stream):
                    frames = self.ask({"question": "q1", "stream": stream}, chat_id=chat_id)
                    self.assertEqual(frames, [{"type": "error", "request_id": frames[0]["request_id"], "seq": 2,
                                               "phase": "setup", "data": body, "http_status": status, "persist": None,
                                               "rerank_fallback": [], "retire": False}])

    def test_a9_request_values_reach_the_fork_exactly(self):
        rid = self.rid()
        import canonical_query as cq
        frame = answer_frame(rid, {"question": "q1", "script": "report", "custom_param": 9007199254740993,
                                   "temperature": "TEMPERATURE", "thinking": "enabled"})
        raw = cq.encode_frame(frame)[4:].replace(b'"TEMPERATURE"', b"0.70")
        frames = self.worker.ask(None, raw=len(raw).to_bytes(4, "big") + raw)
        seen = report(frames)
        self.assertEqual(seen["kwargs"]["custom_param"], ["int", "9007199254740993"])
        self.assertEqual(seen["kwargs"]["thinking"], ["str", "'enabled'"])
        self.assertNotIn("temperature", seen["kwargs"])
        self.assertEqual(seen["temperature"], ["float", "0.7"])

    def test_a10_quote_parameters_and_enabled_flags_forward_as_the_fork(self):
        seen = report(self.ask({"question": "q1", "script": "report", "quote": False, "knowledge_extra": "v",
                                "temperature": 0.9, "temperature_enabled": False}))
        self.assertEqual(seen["kwargs"]["quote"], ["bool", "False"])
        self.assertEqual(seen["kwargs"]["knowledge_extra"], ["str", "'v'"])
        self.assertNotIn("temperature_enabled", seen["kwargs"])
        # temperature_enabled false drops the request's temperature: the dialog's own setting stays.
        self.assertEqual(seen["temperature"], ["float", "0.1"])

    def test_a11_doc_ids_absent_stays_absent_and_a_string_passes(self):
        self.assertNotIn("doc_ids", report(self.ask({"question": "q1", "script": "report"}))["kwargs"])
        seen = report(self.ask({"question": "q1", "script": "report", "doc_ids": "a,b"}))
        self.assertEqual(seen["kwargs"]["doc_ids"], ["str", "'a,b'"])

    def test_a12_session_id_comes_from_the_frame(self):
        frames = self.ask({"question": "q1", "script": "report"}, session_id="s-frame")
        self.assertEqual(report(frames)["kwargs"]["session_id"], ["str", "'s-frame'"])
        self.assertEqual({f["data"]["session_id"] for f in frames if f["type"] == "event"}, {"s-frame"})

    def test_a13_fallback_records_on_final(self):
        final = self.assert_final(self.ask({"question": "q1", "script": "fallback"}))
        self.assertEqual(final["rerank_fallback"], [{"kind": "multimodal", "error": "multimodal down"},
                                                    {"kind": "cross_encoder", "error": "cross_encoder down"}])

    def test_a14_an_untaken_record_never_reaches_the_next_turn(self):
        import time
        self.assertEqual(self.assert_final(self.ask({"question": "q1", "script": "late_fallback"}))["rerank_fallback"],
                         [])
        time.sleep(1.5)  # the record lands after the turn's terminal frame
        boundary = self.ask({"question": "q1", "pass_all_history": True})
        self.assertEqual((boundary[-1]["type"], boundary[-1]["code"]), ("boundary", "pass_all_history"))
        self.assertEqual(self.assert_final(self.ask({"question": "q1", "script": "plain"}))["rerank_fallback"], [])

    def test_a16_request_errors_answer_boundary_and_the_worker_stays(self):
        good = answer_frame("x", {"question": "q1"})
        for changes, code in (({"documents": ["doc1"]}, "envelope_fields"), ({"token": "short"}, "token"),
                              ({"conversation": dict(good["conversation"], id="other")}, "conversation"),
                              ({"request": ["q1"]}, "request")):
            with self.subTest(code=code):
                rid = self.rid()
                self.assertEqual(self.worker.ask(dict(answer_frame(rid, {"question": "q1"}), **changes)),
                                 [{"type": "boundary", "request_id": rid, "seq": 1, "code": code, "retire": False}])
        self.assert_final(self.ask({"question": "q1", "script": "plain"}))

    def test_a19b_clean_outcomes_drain_and_stay(self):
        # A stream final with a sibling task still running: drained, still bound, before the terminal frame.
        self.assert_final(self.ask({"question": "q1", "script": "sibling_clean"}))
        self.assertEqual(report(self.ask({"question": "q2", "script": "report"}))["state"]["sibling"], TOKEN)
        # A setup error and a pre-await boundary: the worker answers the next frame.
        self.assertEqual(self.ask({"question": "q1"}, chat_id="missing")[-1]["retire"], False)
        refused = self.ask({"question": "q1", "pass_all_history": "on"})
        self.assertEqual(refused, [{"type": "boundary", "request_id": refused[0]["request_id"], "seq": 2,
                                    "code": "pass_all_history", "retire": False}])
        self.assert_final(self.ask({"question": "q1", "script": "plain"}))

    def test_a19b_a_task_spawned_while_draining_is_drained_in_a_second_pass(self):
        self.assert_final(self.ask({"question": "q1", "script": "sibling_chain"}))
        # The report turn has its own token: a task left over into it would record that token, or none yet.
        self.assertEqual(report(self.ask({"question": "q2", "script": "report"}, token=TOKEN2))["state"]["sibling"],
                         TOKEN)

    def test_a19b_a_handled_child_failure_does_not_retire(self):
        self.assert_final(self.ask({"question": "q1", "script": "handled_child"}))
        self.assert_final(self.ask({"question": "q1", "script": "plain"}))

    def test_a19b_an_ordinary_failure_before_the_turn_returned_does_not_retire(self):
        # Accepted trade-off: a fire-and-forget child's ordinary exception that ends during the turn is not judged.
        self.assert_final(self.ask({"question": "q1", "script": "sibling_fast_plain"}))
        self.assert_final(self.ask({"question": "q1", "script": "plain"}))

    def test_an_exception_before_run_turns_try_is_a_setup_error_and_the_worker_stays(self):
        frames = self.ask({"question": "q1", "script": "pre_try"})
        self.assertEqual(frames, [{"type": "error", "request_id": frames[0]["request_id"], "seq": 2, "phase": "setup",
                                   "data": {"code": 100, "message": "RuntimeError('pre-try')", "data": None},
                                   "http_status": 200, "persist": None, "rerank_fallback": [], "retire": False}])
        self.assert_final(self.ask({"question": "q1", "script": "plain"}))

    def test_a_terminal_over_the_output_limit_becomes_boundary_and_the_worker_stays(self):
        frames = self.ask({"question": "q1", "script": "huge_final", "stream": False})
        self.assertEqual([(f["type"], f.get("code"), f.get("retire")) for f in frames],
                         [("boundary", "output_limit", False)])
        # The draining frame downgrades as the terminal does (inv-199a).
        self.assertEqual([(f["type"], f["kind"], f["code"]) for f in self.liveness],
                         [("draining", "boundary", "output_limit")])
        self.assert_final(self.ask({"question": "q1", "script": "plain"}))

    # ------------------------------------------------------------ inv-199a: bound, alive, draining
    def kinds(self):
        return [frame["type"] for frame in self.liveness]

    def test_inv199a_a_stream_turn_announces_its_bound_and_a_non_stream_turn_none(self):
        self.assert_final(self.ask({"question": "q1", "script": "plain"}))
        self.assertEqual(self.kinds(), ["bound", "draining"])
        # The fork's default: max(LLM_TIMEOUT_SECONDS 600, grounding 600) + the keepalive interval.
        self.assertEqual((self.liveness[0]["idle_timeout"], self.liveness[0]["keepalive_interval"]), (615, 15))
        # L4: a dialog whose grounding timeout is 0 has no bound.
        grounding_off = dialog_columns('{"temperature": 0.1, "vision_grounding_request_timeout_seconds": 0}')
        self.assert_final(self.ask({"question": "q1", "script": "plain"}, dialog_columns=grounding_off))
        self.assertEqual(self.liveness[0]["idle_timeout"], 0)
        self.assert_final(self.ask({"question": "q1", "script": "plain", "stream": False}))
        self.assertEqual(self.kinds(), ["draining"])

    def test_inv199a_draining_carries_the_terminal_values_as_of_the_drain(self):
        final = self.assert_final(self.ask({"question": "q1", "script": "fallback"}))
        draining = self.liveness[-1]
        self.assertEqual(draining["kind"], "final")
        self.assertEqual({k: v for k, v in draining.items() if k not in ("type", "request_id", "seq", "kind")},
                         {k: v for k, v in final.items() if k not in ("type", "request_id", "seq", "retire")})
        self.assertEqual(len(draining["rerank_fallback"]), 2)
        # A record the drain makes joins the terminal only.
        final = self.assert_final(self.ask({"question": "q1", "script": "drain_fallback"}))
        self.assertEqual((self.liveness[-1]["rerank_fallback"], len(final["rerank_fallback"])), ([], 1))

    def test_inv199a_setup_errors_and_bare_boundaries_drain_with_their_values(self):
        error = self.ask({"question": "q1"}, chat_id="missing")[-1]
        self.assertEqual(self.kinds(), ["draining"])
        self.assertEqual((self.liveness[0]["kind"], self.liveness[0]["phase"], self.liveness[0]["data"]),
                         ("error", "setup", error["data"]))
        self.ask({"question": "q1", "pass_all_history": "on"})
        self.assertEqual([(f["type"], f["kind"], f["code"]) for f in self.liveness],
                         [("draining", "boundary", "pass_all_history")])
        # An error turn's records are still in the recorder when it drains: the draining frame takes them.
        error = self.ask({"question": "q1"}, chat_id="setup-fallback")[-1]
        self.assertEqual((error["phase"], len(error["rerank_fallback"])), ("setup", 2))
        self.assertEqual(self.liveness[0]["rerank_fallback"], error["rerank_fallback"])

    def test_inv199a_a_report_from_a_thread_while_the_loop_is_blocked_reaches_go(self):
        self.assert_final(self.ask({"question": "q1", "script": "alive_thread"}))
        self.assertEqual(self.kinds(), ["bound", "alive", "draining"])

    def test_inv199a_l6_reports_are_throttled(self):
        self.assert_final(self.ask({"question": "q1", "script": "alive_burst"}))
        self.assertEqual(self.kinds(), ["bound", "alive", "draining"])

    def test_inv199a_l7_a_report_after_the_terminal_writes_nothing(self):
        import time
        self.assert_final(self.ask({"question": "q1", "script": "alive_late"}))
        time.sleep(1.0)  # the thread reports 0.5 s after the turn's terminal frame
        # A stray frame would be the next turn's first (ask checks request_id and seq of every frame).
        self.assert_final(self.ask({"question": "q1", "script": "plain"}))
        self.assertEqual(self.kinds(), ["bound", "draining"])

    def test_inv199a_no_report_after_draining(self):
        self.assert_final(self.ask({"question": "q1", "script": "alive_in_drain"}))
        self.assertEqual(self.kinds(), ["bound", "draining"])


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class AnswerRetireTests(unittest.TestCase):
    """Each cell ends its worker: retirement (exit 0 right after the terminal frame), a protocol error or a broken
    frame stream (exit 1)."""

    def worker(self):
        worker = AnswerProcess.scripted()
        self.addCleanup(lambda: worker.close() if worker.process.returncode is None else None)
        try:
            ready = worker.start()
        except (EOFError, TimeoutError) as error:
            raise AssertionError((error, worker.close())) from error
        self.assertEqual(ready["type"], "ready", ready)
        return worker

    def retire(self, request, expected_code, **changes):
        """The turn's frames; the worker exits 0 within 10 s of the request and names the retirement on stderr."""
        import time
        worker = self.worker()
        began = time.monotonic()
        frames = worker.ask(answer_frame("r-1", request, **changes))
        self.assertEqual([f["seq"] for f in frames], list(range(1, len(frames) + 1)))
        frames, self.liveness = split_liveness(self, frames)
        self.assertIs(frames[-1]["retire"], True, frames[-1])
        self.assertEqual(worker.exit_code(timeout=10), 0)
        self.assertLess(time.monotonic() - began, 10)
        code, stderr = worker.close()
        self.assertEqual(code, 0)
        self.assertTrue(stderr.endswith("canonical-answer: retired %s\n" % expected_code), stderr)
        return frames

    def test_a5_stream_error_after_a_yield(self):
        frames = self.retire({"question": "q1", "script": "error_after"}, "error")
        self.assertEqual([f["type"] for f in frames], ["event", "error"])
        error = frames[-1]
        self.assertEqual((error["phase"], error["http_status"]), ("generate", None))
        self.assertEqual(error["data"], {"code": 500, "message": "boom",
                                         "data": {"answer": "**ERROR**: boom", "reference": []}})
        self.assertEqual(error["persist"]["message"]["content"], "Part one ")
        self.assertEqual(error["rerank_fallback"], [])

    def test_a6_a13_stream_error_before_a_yield_carries_the_fallbacks(self):
        frames = self.retire({"question": "q1", "script": "fallback_error"}, "error")
        self.assertEqual(len(frames), 1)
        error = frames[0]
        self.assertEqual((error["type"], error["phase"], error["http_status"], error["persist"]),
                         ("error", "generate", None, None))
        self.assertEqual(error["data"]["code"], 500)
        self.assertEqual(error["rerank_fallback"], [{"kind": "multimodal", "error": "multimodal down"},
                                                    {"kind": "cross_encoder", "error": "cross_encoder down"}])

    def test_a7_non_stream_generate_error_is_the_server_error_body(self):
        frames = self.retire({"question": "q1", "script": "error_before", "stream": False}, "error")
        self.assertEqual(frames, [{"type": "error", "request_id": "r-1", "seq": 1, "phase": "generate",
                                   "data": {"code": 100, "message": "RuntimeError('boom')", "data": None},
                                   "http_status": 200, "persist": None, "rerank_fallback": [], "retire": True}])

    def test_a18_an_event_over_the_limit(self):
        frames = self.retire({"question": "q1", "script": "big_event"}, "output_limit")
        self.assertEqual(frames, [{"type": "boundary", "request_id": "r-1", "seq": 2, "code": "output_limit",
                                   "retire": True}])

    def test_a18_an_event_with_a_lone_surrogate(self):
        frames = self.retire({"question": "q1", "script": "surrogate"}, "output_encoding")
        self.assertEqual([(f["type"], f["seq"], f.get("code")) for f in frames],
                         [("event", 2, None), ("boundary", 3, "output_encoding")])

    def test_a19_refused_mid_turn(self):
        frames = self.retire({"question": "q1", "script": "refused"}, "refused")
        self.assertEqual(frames[-1], {"type": "refused", "request_id": "r-1", "seq": 3, "retire": True})

    def test_a19_schema_divergent_names_the_column(self):
        frames = self.retire({"question": "q1", "script": "schema"}, "schema_divergent")
        self.assertEqual(frames[-1], {"type": "boundary", "request_id": "r-1", "seq": 3, "code": "schema_divergent",
                                      "detail": "tenant.vision_rerank_id", "retire": True})

    def test_a19b_a_sibling_blocked_in_a_thread_does_not_hold_the_exit(self):
        frames = self.retire({"question": "q1", "script": "refused_blocked"}, "refused")
        self.assertEqual(frames[-1]["type"], "refused")

    def test_a19b_a_drained_sibling_that_raises_a_base_exception_retires(self):
        frames = self.retire({"question": "q1", "script": "sibling_denied"}, "final")
        self.assertEqual(frames[-1]["type"], "final")

    def test_a19b_a_sibling_that_fails_at_once_retires(self):
        frames = self.retire({"question": "q1", "script": "sibling_fast"}, "final")
        self.assertEqual(frames[-1]["type"], "final")

    def test_a19b_a_drained_task_ending_in_an_ordinary_exception_retires(self):
        frames = self.retire({"question": "q1", "script": "sibling_late_plain"}, "final")
        self.assertEqual(frames[-1]["type"], "final")

    def test_a19b_an_aclose_whose_finally_raises_retires(self):
        frames = self.retire({"question": "q1", "script": "aclose_raises", "stream": False}, "final")
        self.assertEqual([(f["type"], f["data"]["answer"]) for f in frames], [("final", "Part one ")])

    def test_an_invalid_start_frame_is_fatal(self):
        worker = AnswerProcess.scripted()
        self.addCleanup(lambda: worker.close() if worker.process.returncode is None else None)
        self.assertEqual(worker.start(dict(START, documents=None)), {"type": "fatal", "code": "envelope_fields"})
        self.assertEqual(worker.close(), (1, "canonical-answer: envelope_fields\n"))

    def test_a17_protocol_errors_are_fatal(self):
        for frame, code in (({"type": "retrieve", "request_id": "r-1"}, "frame_type"),
                            (answer_frame("bad id", {"question": "q1"}), "identifier")):
            with self.subTest(code=code):
                worker = self.worker()
                self.assertEqual(worker.ask(frame), [{"type": "fatal", "code": code}])
                exit_code, stderr = worker.close()
                self.assertEqual(exit_code, 1)
                self.assertTrue(stderr.endswith("canonical-answer: %s\n" % code), stderr)

    def test_a_broken_frame_stream_ends_the_worker_with_exit_1(self):
        # Stream mode fails on the first event; non-stream on the terminal frame (no events precede it).
        for stream in (True, False):
            with self.subTest(stream=stream):
                worker = self.worker()
                worker.stdout.close()
                worker.send(answer_frame("r-1", {"question": "q1", "script": "plain", "stream": stream}))
                self.assertEqual(worker.exit_code(timeout=30), 1)
                self.assertTrue(worker.close()[1].endswith("canonical-answer: frame_write\n"))


# ---------------------------------------------------------------- against the lab database (A12a, A20)
ANSWER_DB_PASSWORD = Path("/run/secrets/answer-db-password")
LAB_DATABASE = {"host": "mysql-go", "port": 3306, "name": "ragflow_go", "user": "golab_answer", "max_connections": 4}

CONVERSATION_PROBE = r"""
import json, sys
sys.path.insert(0, "/sidecar")
import canonical_answer as ca, canonical_bootstrap as b
b.arm_input_deadline()
b.isolate("answer")
database = json.loads(sys.argv[1])
b.allow_database(database["host"], database["port"])
modules = ca.load_answer_modules(database, ca.read_database_password(), set())
db = modules["db_models"].DB
row = db.execute_sql("SELECT id, dialog_id, name FROM conversation ORDER BY create_time DESC LIMIT 1").fetchone()
out = {"row": list(row) if row else None}
# MySQL resolves the selected columns before it matches rows: an id that matches nothing still answers 1054 for an
# unmasked column the lab lacks.
cells = {"unmatched": ("w2b-no-such-session", "x")}
if row:
    cells["latest"] = (row[0], row[1])
for key, (pid, dialog_id) in cells.items():
    try:
        found = list(modules["conversation_service"].ConversationService.query(id=pid, dialog_id=dialog_id))
        out[key] = [conversation.name for conversation in found]
    except Exception as error:
        out["error"] = type(error).__name__ + ": " + str(error)[:300]
print(json.dumps(out))
"""

# D15 §8.7: the fork's default-model readers on a database rc3's migrate converted, each through the real function.
# tenant_defaults is the owner user_tenant row read with Go's rule (dao.TenantDefaultModels: role owner, else
# user_id = tenant_id; status 1), keyed by TENANT_DEFAULT_COLUMNS as Go sends it.
TENANT_DEFAULTS_PROBE = r"""
import asyncio, json, sys
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_answer as ca, canonical_bootstrap as b
b.arm_input_deadline()
b.isolate("answer")
database = json.loads(sys.argv[1])
b.allow_database(database["host"], database["port"])
modules = ca.load_answer_modules(database, ca.read_database_password(), set())
db = modules["db_models"].DB
vp, ds = modules["vision_pipeline"], modules["dialog_service"]
tms = sys.modules["api.db.joint_services.tenant_model_service"]
LLMType = vp.LLMType
columns = ", ".join(ca.TENANT_DEFAULT_COLUMNS)
def owner_values(tenant_id):
    for rule in ("role = 'owner'", "user_id = tenant_id"):
        row = db.execute_sql("SELECT %s FROM user_tenant WHERE tenant_id = %%s AND %s AND status = '1' LIMIT 1"
                             % (columns, rule), (tenant_id,)).fetchone()
        if row:
            return {k: v for k, v in zip(ca.TENANT_DEFAULT_COLUMNS, row) if v is not None}
    return {}
tenants = [r[0] for r in db.execute_sql("SELECT id FROM tenant ORDER BY id").fetchall()]
chosen = [t for t in tenants if owner_values(t).get("llm_id")]
tenant, other = chosen[0], [t for t in tenants if t != chosen[0]][0]
values = owner_values(tenant)
out = {"owner": values}
def attempt(name, action):
    try:
        out[name] = action()
    except c.SideEffectDenied as error:
        out[name] = "denied:" + str(error)
    except Exception as error:
        out[name] = "error:" + type(error).__name__ + ":" + str(error)[:200]
dialog = ds.Dialog(tenant_id=tenant, llm_id="", tenant_llm_id=None, llm_setting={})
hit = [{"image_id": "img", "modality": "vision", "content_with_weight": "x"}]
def reads():
    attempt("tenant.llm_id", lambda: ds.TenantService.get_by_id(tenant)[1].llm_id)
    attempt("chat_default", lambda: tms.get_tenant_default_model_by_type(tenant, LLMType.CHAT)["llm_name"])
    attempt("chat_model_types", lambda: ds._resolve_dialog_chat_model_types(dialog))
    attempt("image2text_default", lambda: tms.get_tenant_default_model_by_type(tenant, LLMType.IMAGE2TEXT))
    attempt("grounder", lambda: vp._resolve_grounder_model(dialog, None))
    attempt("expand_vision_hits", lambda: asyncio.run(vp.expand_vision_hits("q", hit, tenant)))
turn = ca.read_tenant_defaults({"tenant_id": tenant, "values": values})
with ca.turn_tenant_defaults(turn):
    reads()
    out["in_turn"] = {k: out.pop(k) for k in list(out) if k != "owner"}
    attempt("other_tenant", lambda: tms.get_tenant_default_model_by_type(other, LLMType.CHAT))
    attempt("vision_retrieval", lambda: tms.get_tenant_default_model_by_type(tenant, LLMType.VISION_RETRIEVAL))
    attempt("expected_chat_types", lambda: tms.resolve_model_type(tenant, values["llm_id"]))
reads()
out["after_turn"] = {k: out.pop(k) for k in ("tenant.llm_id", "chat_default", "chat_model_types",
                                               "image2text_default", "grounder", "expand_vision_hits")}
print(json.dumps(out, default=str))
"""


@unittest.skipUnless(LAB_RUNTIME and ANSWER_DB_PASSWORD.exists(),
                     "needs the lab runtime on the lab database network with the golab_answer secret")
class LabTenantDefaultsTests(unittest.TestCase):
    """D15 §8.7 (option A) on a database rc3's migrate converted, read-only: the chat default, the vision-capability
    check, the grounder IMAGE2TEXT fallback and expand_vision_hits read the dialog tenant's owner row through the
    turn's tenant_defaults; another tenant, an unrelated masked column and every read after the turn raise."""

    def test_the_fork_default_model_readers_answer_the_owner_row(self):
        done = subprocess.run([sys.executable, "-B", "-c", TENANT_DEFAULTS_PROBE, json.dumps(LAB_DATABASE)],
                              capture_output=True, timeout=600, cwd=str(HERE), env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-3000:])
        result = json.loads(done.stdout.decode().splitlines()[-1])
        owner, turn, after = result["owner"], result["in_turn"], result["after_turn"]
        self.assertEqual(turn["tenant.llm_id"], owner["llm_id"])
        self.assertEqual(turn["chat_default"], owner["llm_id"].split("@")[0])
        self.assertIn("chat", turn["chat_model_types"])
        self.assertEqual(turn["chat_model_types"], result["expected_chat_types"])
        if owner.get("img2txt_id"):
            self.assertIsInstance(turn["image2text_default"], dict)
        else:
            # No IMAGE2TEXT default on the owner row: the fork's own "not set" outcome, which the callers catch.
            self.assertRegex(turn["image2text_default"], r"^error:Exception:No default .* model is set\.$")
            self.assertIsNone(turn["grounder"])
            self.assertIsNone(turn["expand_vision_hits"])
        self.assertRegex(result["other_tenant"], r"^denied:schema_divergent:tenant\.(tenant_)?llm_id$")
        self.assertEqual(result["vision_retrieval"], "denied:schema_divergent:tenant.vision_retrieval_id")
        # Outside a turn every reader reaches the masked column; except Exception in the callers does not catch it.
        for name, outcome in after.items():
            with self.subTest(name=name):
                self.assertRegex(outcome, r"^denied:schema_divergent:tenant\.")


@unittest.skipUnless(LAB_RUNTIME and ANSWER_DB_PASSWORD.exists(),
                     "needs the lab runtime on the lab database network with the golab_answer secret")
class LabDatabaseTests(unittest.TestCase):
    """Read-only (SELECT-only user) against the lab database: the narrowed ORM on a row Go wrote (A12a) and the real
    main() up to ready (A20)."""

    def test_a12a_conversation_query_on_the_narrowed_orm(self):
        done = subprocess.run([sys.executable, "-B", "-c", CONVERSATION_PROBE, json.dumps(LAB_DATABASE)],
                              capture_output=True, timeout=600, cwd=str(HERE), env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-3000:])
        result = json.loads(done.stdout.decode().splitlines()[-1])
        self.assertNotIn("error", result)
        self.assertEqual(result["unmatched"], [])
        if result["row"] is not None:
            self.assertEqual(result["latest"], [result["row"][2]])

    def test_a20_real_main_reaches_ready_and_ends_cleanly_at_eof(self):
        worker = AnswerProcess([sys.executable, "-B", str(HERE / "canonical_answer.py")])
        self.addCleanup(lambda: worker.close() if worker.process.returncode is None else None)
        ready = worker.start(dict(START, database=dict(LAB_DATABASE)))
        self.assertEqual(ready["type"], "ready", ready)
        self.assertEqual(ready["protocol"], "fork-answer.v1")
        self.assertEqual(ready["masked"], EXPECTED_MASKED)
        self.assertEqual(sorted(ready["provenance"]), ["fork_commit", "manifest_sha256", "symbol_maps"])
        self.assertGreater(ready["import_seconds"], 0)
        code, stderr = worker.close()
        self.assertEqual(code, 0, stderr)
        self.assertTrue(stderr.startswith("canonical-answer: ready import_seconds="), stderr)


# ---------------------------------------------------------------- P-RC267 U5 (u5_design.md §4 P8w, P13, P14; §8 R2-2)
# The real answer worker (canonical_answer.main(): the loader on the lab database with its schema and narrowing, the
# answer binding from the frame's kbs, the kb adapters, Dealer and QdrantConnection on START's gateway_url) over the
# fake gateway of test_canonical_query. Scripted, because the fake world has no rows in the lab database and the
# answer frame carries no models: model construction (the golden generator's stubs), the vision model lookup by name,
# the sparse model, document existence (the gateway's reader, as query mode reads it), the dialog lookup, and the
# turn body, which calls the vendored retrieval with dialog_service.async_chat's arguments (dialog_service.py:1636)
# and then the answer path's vision readers _hydrate_group_members and _fetch_page_frames.
ANSWER_U5_LAUNCHER = r"""
import json, sys
from types import SimpleNamespace
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_answer as ca, canonical_query as cq

PORT = int(sys.argv[1])
GATEWAY = "http://127.0.0.1:%d" % PORT
load = ca.load_answer_modules


def scripted(*args, **kwargs):
    modules = load(*args, **kwargs)
    import numpy as np
    from rag.app.tag import label_question
    from rag.llm.embedding_model import Base as EmbeddingBase
    from rag.utils.sparse_vector import SparseVector
    from harness.q1_fake_gateway import model_stubs
    from test_canonical_query import embedding_config, vision_config
    stubs = model_stubs(EmbeddingBase, SparseVector, np, c.SideEffectDenied)
    real = modules["dialog_service"]

    def model_instance(cls, config, lang="Chinese", **kw):
        return stubs[getattr(config["model_type"], "value", config["model_type"])]()
    modules["tenant_llm_service"].TenantLLMService.model_instance = classmethod(model_instance)

    def vision_by_name(tenant_id, model_type, model_name):
        config = {k: v for k, v in vision_config(PORT).items() if k != "ref"}
        return dict(config, api_key="", model_type="vision_retrieval")
    modules["tenant_model_service"].get_vision_model_config_by_name = vision_by_name
    modules["search"].get_vision_sparse_model = lambda mode, model_name=None: stubs["splade"]()

    reads = cq.GatewayReads(GATEWAY, cq.make_transport())

    def document_get_by_ids(pids, cols=None):
        ids = list(dict.fromkeys(pids))
        return cq.Rows({"id": doc_id} for doc_id in reads.existing(ids)) if ids else cq.Rows()
    modules["document_service"].DocumentService.get_by_ids = staticmethod(document_get_by_ids)

    class Dialogs:
        @staticmethod
        def get_by_id(chat_id):
            return True, SimpleNamespace(id=chat_id, llm_id="m@i@p", tenant_id=cq.current().tenant_ids[0])

    async def async_chat(dia, msg, stream, **kwargs):
        settings, vp = modules["settings"], modules["vision_pipeline"]
        tenant_ids = list(cq.current().tenant_ids)
        kbs = modules["knowledgebase_service"].KnowledgebaseService.get_by_ids(dia.kb_ids)
        embd_mdl = modules["llm_service"].LLMBundle(dia.tenant_id, dict(embedding_config(PORT), api_key=""))
        question = msg[-1]["content"]
        # dialog_service.py:1636 with a dialog's defaults (top_n 6, similarity 0.2, weight 0.3, top_k 1024) and an
        # empty llm_setting.
        kbinfos = await settings.retriever.retrieval(
            question, embd_mdl, tenant_ids, dia.kb_ids, 1, 6, 0.2, 0.3, doc_ids=None, top=1024,
            rerank_candidates_count=None, aggs=True, rerank_mdl=None, rerank_window=None, rerank_blend_alpha=None,
            rank_feature=label_question(question, kbs), symbol_domains=None, vision_rrf_weights=None, vision_rrf_k=None,
            vision_topk=None, vision_sparse_topk=None, vision_candidate_k=None, vision_rerank_mdl=None,
            vision_rerank_min_relative=None, prefer_vision_regions=False, vision_grounding_enabled=None,
            vision_grounding_topk=None)
        chunks = kbinfos["chunks"]
        await vp._hydrate_group_members(chunks, tenant_ids, dia.kb_ids)
        await vp._fetch_page_frames(chunks, None, tenant_ids=tenant_ids, kb_ids=dia.kb_ids)
        report = {"chunks": [{"chunk_id": ch.get("chunk_id"), "kb_id": ch.get("kb_id"), "image_id": ch.get("image_id")}
                             for ch in chunks]}
        yield {"answer": "REPORT:" + json.dumps(report), "reference": {}, "final": False}

    modules["dialog_service"] = SimpleNamespace(DialogService=Dialogs, async_chat=async_chat,
                                                _extract_visible_answer=real._extract_visible_answer)
    return modules


ca.load_answer_modules = scripted
raise SystemExit(ca.main())
"""


@unittest.skipUnless(LAB_RUNTIME and ANSWER_DB_PASSWORD.exists(),
                     "needs the lab runtime on the lab database network with the golab_answer secret")
class VisionGenerationAnswerWorkerTests(unittest.TestCase):
    """P-RC267 U5 P8w (answer), P13, P14: test_canonical_query's worlds through the answer worker."""

    @classmethod
    def setUpClass(cls):
        from harness import q1_fake_gateway as fg
        cls.fg = fg
        cls.gateway = fg.FakeGateway()
        cls.worker = AnswerProcess([sys.executable, "-B", "-c", ANSWER_U5_LAUNCHER, str(cls.gateway.port)])
        ready = cls.worker.start(dict(START, gateway_url=cls.gateway.url, allow=[["127.0.0.1", cls.gateway.port]],
                                      database=dict(LAB_DATABASE)))
        if ready.get("type") != "ready":
            raise AssertionError((ready, cls.worker.close()))
        cls.counter = 0

    @classmethod
    def tearDownClass(cls):
        code, stderr = cls.worker.close()
        cls.gateway.close()
        assert code == 0, (code, stderr[-3000:])

    def ask(self, kbs, generations, cfg, build):
        fg = self.fg
        type(self).counter += 1
        rows = [fg.kb_row(kb, dict(cfg, vision_generations=generations)) for kb in kbs]
        frame = answer_frame("u5-%d" % self.counter, {"question": fg.QUESTION}, tenant_ids=[fg.TA], kbs=rows,
                             tenant_defaults={"tenant_id": fg.TA, "values": {"llm_id": "chat@factory"}},
                             dialog_columns=dict(dialog_columns(), kb_ids=json.dumps(kbs)))
        frame["conversation"]["message"][-1]["content"] = fg.QUESTION
        self.gateway.configure(TOKEN, (), **cfg)
        built = build(self.gateway)
        frames, _ = split_liveness(self, self.worker.ask(frame))
        self.assertEqual(frames[-1]["type"], "final", frames[-1])
        return report(frames)["chunks"], built

    def test_p8w_each_dataset_is_searched_at_its_rows_generation(self):
        from test_canonical_query import GEN_M, GEN_N, assert_mixed_generations, mixed_world
        fg = self.fg
        chunks, seeded = self.ask([fg.KBV, fg.KBV3], {fg.KBV: GEN_N, fg.KBV3: GEN_M}, {"vision": True}, mixed_world)
        assert_mixed_generations(self, True, chunks, self.gateway.recorded(), seeded)

    # The retrieval's four name sites plus _fetch_page_frames (its by-id read of the chunks' canonical page points).
    # _hydrate_group_members sends nothing here: the world returns no GROUP chunk with region ids.
    SITES = 5

    def test_p13_bump_window_absent_collection(self):
        from test_canonical_query import GEN_M, U5_VG, assert_bump_window, bump_world
        chunks, _ = self.ask([self.fg.KBV], {self.fg.KBV: GEN_M}, U5_VG, lambda gateway: bump_world(gateway, empty=False))
        assert_bump_window(self, True, chunks, self.gateway.recorded(), empty=False, sites=self.SITES)

    def test_p14_bump_window_empty_collection(self):
        from test_canonical_query import GEN_M, U5_VG, assert_bump_window, bump_world
        chunks, _ = self.ask([self.fg.KBV], {self.fg.KBV: GEN_M}, U5_VG, lambda gateway: bump_world(gateway, empty=True))
        assert_bump_window(self, True, chunks, self.gateway.recorded(), empty=True, sites=self.SITES,
                           payload_reads=2)


class RouteCopyDriftTests(unittest.TestCase):
    """canonical_answer.run_turn, _get_bool_request_flag, _sanitize_json_floats, _default_sse_idle_timeout and
    _sse_idle_timeout_for are reviewed copies of the vendored route (W0 §3.3, inv-199a); error_body, get_json_result,
    get_error_data_result and get_data_error_result of the vendored api_utils (w2b_design.md §4.5). The copies live outside the vendor tree, so the manifest's lab_change record
    (vendored files only) cannot hold them; these digests are their record. A re-vendor that changes any copied
    function fails here: re-review the copy against the new source, then update the digest. Digest = sha256 of
    ast.get_source_segment (the def through its last line, decorators excluded: the route's decorators are not
    copied)."""

    ROUTE = "api/apps/restful_apis/chat_api.py"
    API_UTILS = "api/utils/api_utils.py"
    REVIEWED = {
        # chat_api.py:1700-1926 (decorators :1698-1699); run_turn, with _format_answer and _iter_sse_payloads inside it.
        # inv-199a: the producer's liveness_reporter and the relay's per-dialog idle bound are the lab lines around
        # run_turn's stream branch (Frames.reporting writes `bound` and installs the reporter); Go's forkRelay is the
        # relay (silence check on its keepalive clock).
        (ROUTE, "session_completion"): "fc38f32dc5d1bf0b4730d903948c934cb754ab28a918f2d25fc4a83d036d7106",
        # chat_api.py:111-141 and :144-148 -> canonical_answer's copies (inv-199a)
        (ROUTE, "_default_sse_idle_timeout"): "ddf6f16d53a33f0bbec8b54aa36b21b86b28d0461d269f342d1af4931938a943",
        (ROUTE, "_sse_idle_timeout_for"): "4076885990e2180ac75795f2399c30cec49dea4260bb81d121bec1f84c8959f7",
        # chat_api.py:476-484
        (ROUTE, "_get_bool_request_flag"): "858be4b0e3133b2700aa4fd844ab08e1711a98268762e242ea3c04a348a65db5",
        # chat_api.py:68-97
        (ROUTE, "_sanitize_json_floats"): "80b5c43a7f0a6088e057440f1a4cca8147b3604e53f5a9f80baa87a615966885",
        # api_utils.py:138-155 -> canonical_answer.error_body (inv-177: structured 401 only)
        (API_UTILS, "server_error_response"): "e7d5d15f0a7a3589d77fd7c5c7a5d6331eb41efc0458acb7a50f3d20f76de4d2",
        # api_utils.py:255-257
        (API_UTILS, "get_json_result"): "d03960a4ffad8550cc3698ea4f4c1e179d0761463e4ce0b52a260d16840e7f37",
        # api_utils.py:410-421
        (API_UTILS, "get_error_data_result"): "8b274cc24840c98bdc2b677e404faa203edca67c6dad7efc72b44471cadbc673",
        # api_utils.py:123-135
        (API_UTILS, "get_data_error_result"): "86787437f5eddd84ae0cad7853de2c20f31206967b6710b0184d9e51ee01c115",
    }

    def test_the_copied_route_functions_are_the_reviewed_ones(self):
        import ast
        import hashlib
        found = {}
        for path in sorted({path for path, _ in self.REVIEWED}):
            source = (HERE / "vendor" / path).read_text(encoding="utf-8")
            names = {name for copied, name in self.REVIEWED if copied == path}
            for node in ast.parse(source).body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
                    segment = ast.get_source_segment(source, node)
                    assert segment is not None
                    found[(path, node.name)] = hashlib.sha256(segment.encode()).hexdigest()
        self.assertEqual(found, self.REVIEWED)


if __name__ == "__main__":
    unittest.main()
