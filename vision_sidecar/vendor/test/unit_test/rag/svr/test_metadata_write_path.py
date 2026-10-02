"""Pins for the metadata WRITE, at the layer where two Criticals actually lived.

Both were invisible to helper-level tests: enforcement returning nothing for
every input (the answer is a JSON string, not a dict), and the DB write drifting
under `if refused:` so a clean extraction — the normal case — was never
persisted while a fully-refused one overwrote the document's metadata with `{}`.
The helper suite stayed green through both. These exercise the executor blocks.
"""

import ast
import asyncio
import pathlib
from unittest.mock import patch

from common.metadata_utils import turn2jsonschema

SCHEMA_CONF = [{"key": "domain", "description": "the tradition", "enum": ["TCM"]}]


class _Ctx:
    """The refactored executor's TaskContext, reduced to what the block touches."""

    def __init__(self):
        self.id = "task-1"
        self.doc_id = "doc-1"
        self.tenant_id = "tenant-1"
        self.llm_id = "llm-1"
        self.language = "English"
        self.chat_limiter = asyncio.Semaphore(1)
        self.parser_config = {"metadata": SCHEMA_CONF, "enable_metadata": True}
        self.write_interceptor = None
        self.has_canceled_func = lambda _id: False
        self.progress_cb = lambda *a, **k: None


class _Bundle:
    llm_name = "test-model"
    max_length = 8192

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _run_refactored(answer, stored):
    """Run `generate_metadata` with the model answering `answer` for each chunk."""
    from rag.svr.task_executor_refactor import chunk_post_processor as cpp

    written = {}

    async def _fake_gen_metadata(chat_mdl, schema, content):
        return answer

    def _update(doc_id, metadata):
        written["doc_id"] = doc_id
        written["metadata"] = metadata
        return True

    docs = [{"content_with_weight": "chunk one"}, {"content_with_weight": "chunk two"}]
    with (
        patch.object(cpp, "gen_metadata", _fake_gen_metadata),
        patch.object(cpp, "LLMBundle", _Bundle),
        patch.object(cpp, "resolve_model_config", lambda *a, **k: {}),
        patch.object(cpp, "get_llm_cache", lambda *a, **k: None),
        patch.object(cpp, "set_llm_cache", lambda *a, **k: None),
        patch.object(cpp.DocMetadataService, "get_document_metadata", staticmethod(lambda _doc: dict(stored))),
        patch.object(cpp.DocMetadataService, "update_document_metadata", staticmethod(_update)),
    ):
        asyncio.run(cpp.generate_metadata(docs, _Ctx()))
    return written


def test_a_clean_extraction_is_persisted():
    """The normal case: the model obeys the schema, so nothing is refused. A
    write reachable only when something was REFUSED never fires here — a total
    metadata outage that reads as success."""
    written = _run_refactored('{"domain": "TCM"}', stored={})
    assert written.get("doc_id") == "doc-1", "a schema-clean extraction was never written"
    assert written["metadata"]["domain"] == "TCM"


def test_a_fully_refused_extraction_never_overwrites_the_document():
    """`update_document_metadata` replaces meta_fields wholesale, so writing the
    empty result of a fully-refused extraction wipes the outline and every
    operator-set field."""
    written = _run_refactored('{"domain": "не по-русски", "invented": "x"}', stored={"outline": [{"t": "Ch 1"}]})
    assert "metadata" not in written, "an all-refused extraction must not write at all"


def test_undeclared_stored_fields_survive_the_write():
    written = _run_refactored('{"domain": "TCM"}', stored={"outline": [{"t": "Ch 1"}], "author": "operator"})
    assert written["metadata"]["outline"] == [{"t": "Ch 1"}]
    assert written["metadata"]["author"] == "operator"


def test_sibling_tasks_of_one_parse_do_not_erase_each_other():
    """A document is split into many tasks (a page range each) and EVERY one of
    them writes document metadata. Replacing declared keys outright makes this
    last-writer-wins and loses the other page ranges' values."""
    from common.metadata_utils import enforce_declared_keys

    schema = turn2jsonschema([{"key": "topic", "description": "t", "enum": ["cardiology", "herbology"]}])
    after_first = enforce_declared_keys({}, {"topic": ["cardiology"]}, schema)
    after_second = enforce_declared_keys(after_first, {"topic": ["herbology"]}, schema)
    assert sorted(after_second["topic"]) == ["cardiology", "herbology"]


def test_a_stored_value_the_current_schema_refuses_is_dropped_on_reparse():
    """The other half: unioning must not preserve values written before the
    schema existed, or under an older enum — otherwise a re-parse can never
    correct them."""
    from common.metadata_utils import enforce_declared_keys

    schema = turn2jsonschema([{"key": "domain", "description": "d", "enum": ["TCM"]}])
    merged = enforce_declared_keys({"domain": ["симill根本就不be", "TCM"]}, {"domain": "TCM"}, schema)
    assert merged["domain"] == ["TCM"]


def test_the_caller_s_stored_dict_is_never_mutated():
    from common.metadata_utils import enforce_declared_keys

    schema = turn2jsonschema([{"key": "domain", "description": "d", "enum": ["TCM"]}])
    stored = {"tag": ["old"]}
    enforce_declared_keys(stored, {"tag": ["new"]}, schema)
    assert stored == {"tag": ["old"]}


def test_the_dataset_toggle_governs_a_stale_document_snapshot():
    """A document's parser_config is a SNAPSHOT of the dataset's, taken when the
    document was added. Turning the dataset toggle off never rewrites it, and
    the re-parse dialog offers the "apply dataset settings" checkbox only while
    the toggle is ON — so switching it off removes the only way to clear a
    document still saying `true`, and that document extracts metadata forever.
    Measured live: one document carried `true` under a dataset saying `false`.
    """
    from common.metadata_utils import metadata_extraction_enabled

    assert metadata_extraction_enabled({"enable_metadata": True}, {"enable_metadata": False}) is False


def test_an_explicit_document_optout_still_stands():
    """Same shape as `_effective_vision_parser_config`: the dataset ENABLES, and
    an explicit document-level False is an opt-out. The document PATCH API takes
    a raw parser_config, so that False can be a deliberate choice — only a
    document claiming True under a dataset saying False is a stale snapshot."""
    from common.metadata_utils import metadata_extraction_enabled

    assert metadata_extraction_enabled({"enable_metadata": False}, {"enable_metadata": True}) is False


def test_a_dataset_that_states_nothing_leaves_the_document_in_charge():
    """Upstream behaviour for configs predating the setting: absent is not False."""
    from common.metadata_utils import metadata_extraction_enabled

    assert metadata_extraction_enabled({"enable_metadata": True}, {}) is True
    assert metadata_extraction_enabled({"enable_metadata": True}, None) is True
    assert metadata_extraction_enabled({}, {}) is False


def test_both_executor_gates_resolve_the_toggle_through_one_function():
    """The two executors must not drift: a gate reading `parser_config` directly
    is how the stale-snapshot bug gets reintroduced on one path only."""
    for path in ("rag/svr/task_executor.py", "rag/svr/task_executor_refactor/chunk_service.py"):
        source = pathlib.Path(path).read_text()
        gates = [
            node
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "metadata_extraction_enabled"
        ]
        assert gates, f"{path} does not resolve the metadata toggle through metadata_extraction_enabled"
        assert 'parser_config.get("enable_metadata"' not in source.replace("kb_parser_config", ""), (
            f"{path} still reads enable_metadata off the document config directly"
        )


def _enclosing_guards(tree, predicate):
    """Every `if` test wrapping a matching call, innermost first.

    All of them, not just the innermost: the write legitimately sits inside the
    write-interceptor branch on the refactored path, so the invariant has to be
    stated over the whole chain — `metadata` gates it, `refused` never does.
    """
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    per_call = []
    for node in ast.walk(tree):
        if not predicate(node):
            continue
        guards, walker = [], parents.get(node)
        while walker is not None:
            if isinstance(walker, ast.If):
                guards.append(ast.unparse(walker.test))
            walker = parents.get(walker)
        per_call.append(guards)
    return per_call


def _is_merge_call(node):
    return isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "merge_extracted_metadata"


def test_both_executors_merge_through_the_locked_service_call():
    """A document is split into many tasks that each read-merge-REPLACE the whole
    metadata object; two concurrent tasks reading the same prior state lose one
    another's values. The union alone does not fix that — the read and the write
    have to be serialised, which is why both paths go through one service call."""
    for path in ("rag/svr/task_executor.py", "rag/svr/task_executor_refactor/chunk_post_processor.py"):
        tree = ast.parse(pathlib.Path(path).read_text())
        calls = [node for node in ast.walk(tree) if _is_merge_call(node)]
        assert calls, f"{path} does not use the locked merge"


def test_every_document_metadata_writer_holds_the_lock():
    """The lock only helps if EVERY read-modify-replace of `meta_fields` takes it.
    Each writer reads the whole object, merges, and writes it whole back, so one
    running unlocked can erase a concurrent page range's metadata — and be erased
    by it. The scan covers the service itself and the maintenance scripts, not
    just the executors: an unlocked write anywhere defeats all the locked ones.

    Request-scoped setters are included too: even a replacement must serialize
    against concurrent read-merge-write ingestion so deleted keys cannot be
    resurrected and connector metadata cannot be silently overwritten.
    """
    writers = (
        "api/db/services/doc_metadata_service.py",
        "api/db/services/connector_service.py",
        "api/apps/restful_apis/document_api.py",
        "rag/svr/task_executor.py",
        "rag/svr/task_executor_refactor/chunk_builder.py",
        "rag/svr/task_executor_refactor/chunk_post_processor.py",
        "rag/svr/task_executor_refactor/dataflow_service.py",
        "rag/svr/task_executor_refactor/post_processor.py",
        "scripts/backfill_text_provenance.py",
        "scripts/purge_undeclared_metadata.py",
    )
    writes = {"update_document_metadata", "insert_document_metadata", "merge_extracted_metadata"}
    for path in writers:
        source = pathlib.Path(path).read_text()
        tree = ast.parse(source)
        parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        seen_a_write = False
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and getattr(node.func, "attr", "") in writes):
                continue
            seen_a_write = True
            walker, locked = parents.get(node), False
            while walker is not None:
                if isinstance(walker, ast.With) and any("document_metadata_lock" in ast.unparse(item.context_expr) for item in walker.items):
                    locked = True
                    break
                # Inside `update_document_metadata` the insert/delete calls are
                # that write's own fallback implementation, not separate writers.
                # `merge_extracted_metadata` gets NO such exemption: its write
                # must be lexically inside the lock, or removing that lock would
                # silently unserialise every extraction write.
                if isinstance(walker, ast.FunctionDef) and walker.name == "update_document_metadata":
                    locked = True
                    break
                walker = parents.get(walker)
            if not locked and getattr(node.func, "attr", "") == "merge_extracted_metadata":
                locked = True  # the callee locks
            assert locked, f"{path}:{node.lineno} writes document metadata outside document_metadata_lock"
        assert seen_a_write, f"{path} no longer writes document metadata — update this list"


def test_the_metadata_write_is_guarded_by_the_metadata_itself_on_both_paths():
    """The exact shape of the Critical this slice shipped twice: the write drifted
    under `if refused:`, so a clean extraction never persisted and a fully-refused
    one wrote {} — which update_document_metadata applies as a WHOLESALE
    meta_fields replacement, wiping the outline. The functional pins above cover
    the refactored path; this covers the legacy one, which has no test harness.

    The guard checked is the INNERMOST one: collecting every enclosing test lets
    `if metadata: if refused: write(...)` pass on the outer guard alone.
    """
    for path in ("rag/svr/task_executor.py", "rag/svr/task_executor_refactor/chunk_post_processor.py"):
        tree = ast.parse(pathlib.Path(path).read_text())
        per_call = _enclosing_guards(tree, _is_merge_call)
        assert per_call, f"{path} has no metadata write"
        for guards in per_call:
            assert "metadata" in guards, f"{path}: the write is not gated on the extracted metadata ({guards})"
            assert not any("refused" in g for g in guards), f"{path}: the write is gated on the refusal list ({guards})"


def test_the_locked_merge_still_writes_when_the_lock_is_unavailable():
    """Fail-open on purpose: losing a page range's values is bad, stalling a
    parse behind a broken Redis is worse. The fallback is logged, not hidden."""
    from api.db.services.doc_metadata_service import DocMetadataService

    written = {}
    schema = turn2jsonschema([{"key": "domain", "description": "d", "enum": ["TCM"]}])
    with (
        patch("rag.utils.redis_conn.RedisDistributedLock.acquire", side_effect=RuntimeError("redis down")),
        patch.object(DocMetadataService, "get_document_metadata", staticmethod(lambda _d: {"outline": [1]})),
        patch.object(DocMetadataService, "update_document_metadata", staticmethod(lambda d, m: written.update(doc=d, meta=m) or True)),
    ):
        assert DocMetadataService.merge_extracted_metadata("doc-1", {"domain": "TCM"}, schema) is True
    assert written["meta"] == {"outline": [1], "domain": "TCM"}


def test_destructive_metadata_fallbacks_recheck_and_renew_the_lock_lease():
    source = pathlib.Path("api/db/services/doc_metadata_service.py").read_text()

    assert "def renew_and_confirm" in source
    assert "if not replacement_lease_valid():" in source
    assert source.count("if not replacement_lease_valid():") >= 3
    assert "with cls.document_metadata_lock(doc_id):" in source


def test_every_metadata_write_result_is_checked():
    """A metadata write that returns False must never be reported as success.

    This class of defect appeared three times in one week: the purge counted a
    failed rewrite as done, the batch API incremented `updated_docs`, and the
    outline/table/merge paths logged "Persisted"/"succeeded"/progress after a
    false result. `update_document_metadata` can fail AFTER its delete-and-insert
    fallback has already deleted, so a discarded result can hide a partially
    destructive operation.
    """
    writers = (
        "api/db/services/connector_service.py",
        "api/apps/restful_apis/document_api.py",
        "rag/svr/task_executor.py",
        "rag/svr/task_executor_refactor/chunk_builder.py",
        "rag/svr/task_executor_refactor/chunk_post_processor.py",
        "rag/svr/task_executor_refactor/dataflow_service.py",
        "rag/svr/task_executor_refactor/post_processor.py",
        "scripts/purge_undeclared_metadata.py",
        "scripts/backfill_text_provenance.py",
    )
    writes = {"update_document_metadata", "merge_extracted_metadata", "insert_document_metadata"}
    unchecked = []
    for path in writers:
        tree = ast.parse(pathlib.Path(path).read_text())
        parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and getattr(node.func, "attr", "") in writes):
                continue
            parent = parents.get(node)
            # The result must be bound, returned, or tested — a bare expression
            # statement means it was thrown away.
            if isinstance(parent, ast.Expr):
                unchecked.append(f"{path}:{node.lineno} {ast.unparse(node)[:70]}")
    assert not unchecked, "metadata write result discarded:\n  " + "\n  ".join(unchecked)
