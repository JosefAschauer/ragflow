"""F-Q-21 remedy B (production bug register PB-3): the writers of text similarity vectors (fq21_remedy_b_plan.md §4
pins B2-B4, B8-B14; Q1 writer table; C0 audit `fq21_remedy_b_c0_audit.md`).

Every writer decides by `has_evidence_text` (common/string_utils.py) alone: a chunk without evidence text is not
encoded and carries no dense or sparse vector, and a batch holding such a row still inserts (the vendored
QdrantConnection of test_prodbug_qdrant_write, on a fake client). Readers never fabricate a vector for it
(retrieval_by_toc / retrieval_by_children), and it stays citable by its text.

The vendored fork runs in the lab runtime with stand-ins for the models and the store (no network). Lab runtime only;
the class (b) construction pins run anywhere the vendor tree is importable."""
import ast
import asyncio
import contextlib
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import numpy as np

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
_FORK = None
NLTK_DATA = "/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data"


def fork():
    global _FORK
    if _FORK is None:
        cwd, home = os.getcwd(), os.environ.get("HOME")
        sys.path.insert(0, str(HERE))
        # an import of the executor writes under $HOME (crawl4ai); the container's / is read-only
        os.environ["HOME"] = tempfile.mkdtemp(prefix="fq21b-home-")
        os.environ.setdefault("NLTK_DATA", NLTK_DATA)
        try:
            import canonical_bootstrap as b
            b.write_inert_config()
            modules = b.load_index_modules()
        finally:
            os.chdir(cwd)
            if home is not None:
                os.environ["HOME"] = home
        import importlib
        names = {"embedding_utils": "rag.svr.task_executor_refactor.embedding_utils",
                 "chunk_post_processor": "rag.svr.task_executor_refactor.chunk_post_processor",
                 "artifact_enrichment": "rag.svr.task_executor_refactor.artifact_enrichment",
                 "document_service": "api.db.services.document_service",
                 "search": "rag.nlp.search", "reference_payload": "api.db.services.reference_payload",
                 "sparse_vector": "rag.utils.sparse_vector", "text_sparse_migration": "rag.utils.text_sparse_migration",
                 "text_lexical": "rag.utils.text_lexical", "string_utils": "common.string_utils",
                 "settings": "common.settings",
                 "dataflow_service": "rag.svr.task_executor_refactor.dataflow_service",
                 "parser": "rag.flow.parser.parser",
                 "flow_tokenizer": "rag.flow.tokenizer.tokenizer",
                 "raptor_service": "rag.svr.task_executor_refactor.raptor_service",
                 "raptor": "rag.advanced_rag.knowlege_compile.raptor"}
        ns = dict(modules, **{k: importlib.import_module(v) for k, v in names.items()})
        import nltk
        for path in NLTK_DATA.split(":"):
            if path not in nltk.data.path:
                nltk.data.path.append(path)
        from rag.svr.task_executor_refactor import recording_context
        recording_context.set_recording_context(recording_context.NullRecordingContext())
        _FORK = SimpleNamespace(**ns)
        import test_prodbug_qdrant_write as qw
        qw._FORK = SimpleNamespace(q=_FORK.qdrant_conn, lex=_FORK.text_lexical)
        _FORK.qw = qw
    return _FORK


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


class Dense:
    """Dense model stand-in: records every encode call; vector = [len(text), 1, 1, 1]."""
    max_length = 8192

    def __init__(self, sparse=True):
        self.calls, self.sparse_inputs, self.sparse = [], [], sparse

    def encode(self, texts):
        self.calls.append(list(texts))
        return np.array([[float(len(t)), 1.0, 1.0, 1.0] for t in texts], dtype=np.float32), len(texts)

    def supports_sparse(self):
        return self.sparse

    def encode_sparse(self, texts):
        self.sparse_inputs.extend(texts)
        return [{"indices": [i + 1], "values": [1.0]} for i, _ in enumerate(texts)], 0


class Limiter:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def chunk(cid, text, **fields):
    return dict({"id": cid, "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": text,
                 "content_ltks": " ".join(text.split()).lower() if "<" not in text else ""}, **fields)


def corpus():
    return [chunk("c1", "Alpha text about rivers."),
            chunk("c2", "<table><tr><td> </td></tr></table>"),
            chunk("c3", "", question_kwd=["What floods?"]),
            chunk("c4", "  \n "),
            chunk("c5", "&nbsp;<br>", artifact_label="Figure 2")]


EVIDENCE = {"c1", "c3", "c5"}


def dense_keys(row):
    return [k for k in row if k.startswith("q_") and k.endswith("_vec") and k != "q_sparse_vec"]


class SparseSpy:
    def __init__(self, real):
        self.real, self.inputs = real, []

    def encode(self, texts):
        self.inputs.extend(texts)
        return self.real.encode(texts)


class LabCase(unittest.TestCase):
    def setUp(self):
        if not LAB_RUNTIME:
            self.skipTest("the vendored fork imports only in the lab runtime")
        self.f = fork()
        self.sparse = SparseSpy(self.f.sparse_vector.TokenSparseEmbeddingModel())
        patcher = mock.patch.object(self.f.embedding_utils, "get_sparse_embedding_model", return_value=self.sparse)
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_partitioned(self, docs, evidence=EVIDENCE):
        for d in docs:
            if d["id"] in evidence:
                self.assertEqual(dense_keys(d), ["q_4_vec"], d["id"])
            else:
                self.assertEqual(dense_keys(d), [], d["id"])
                self.assertNotIn("q_sparse_vec", d, d["id"])

    def assert_inserts(self, docs):
        conn = self.f.qw.connection()
        self.assertEqual(conn.insert(copy.deepcopy(docs), "ragflow_tenant1", "kb1"), [])
        points = conn.client.calls[-1][1]["points"]
        self.assertEqual([p.vector == {} for p in points], [d["id"] not in EVIDENCE for d in docs])


class B2EmbedChunksTests(LabCase):
    def service(self):
        ctx = SimpleNamespace(embed_limiter=Limiter(), progress_cb=None, id="t1",
                              has_canceled_func=lambda _id: False)
        return self.f.embedding_service.EmbeddingService(ctx=ctx, embedding_batch_size=2)

    def test_b2_only_chunks_with_evidence_text_are_encoded_and_carry_vectors(self):
        docs = corpus()
        docs[1]["q_sparse_vec"] = {"indices": [9], "values": [1.0]}  # an inherited sparse vector is dropped
        model = Dense()
        _, size = run(self.service().embed_chunks(docs, model))
        self.assertEqual(size, 4)
        self.assertEqual(model.calls[0], ["Book.pdf"])  # the title, once
        self.assertEqual([t for call in model.calls[1:] for t in call],
                         ["Alpha text about rivers.", "What floods?", "Figure 2"])
        self.assert_partitioned(docs)
        self.assertEqual(self.sparse.inputs, [self.f.sparse_vector.sparse_source_text(d) for d in docs
                                              if d["id"] in EVIDENCE])
        self.assert_inserts(docs)

    def test_b2_without_any_evidence_text_the_size_is_the_titles(self):
        docs = [chunk("c2", "<br>"), chunk("c4", " ")]
        model = Dense()
        _, size = run(self.service().embed_chunks(docs, model))
        self.assertEqual((size, model.calls), (4, [["Book.pdf"]]))
        self.assert_partitioned(docs, evidence=set())


class B3LegacyEmbeddingTests(LabCase):
    def test_b3_legacy_embedding_partitions_like_embed_chunks(self):
        docs = corpus()
        model = Dense()
        _, size = run(self.f.executor.embedding(docs, model, {}, callback=lambda **_k: None))
        self.assertEqual(size, 4)
        self.assertEqual(model.calls[0], ["Book.pdf"])
        self.assertEqual([t for call in model.calls[1:] for t in call],
                         ["Alpha text about rivers.", "What floods?", "Figure 2"])
        self.assertEqual(len(model.sparse_inputs), 3)
        self.assertNotIn("Book.pdf", model.sparse_inputs)  # never title-only
        self.assert_partitioned(docs)
        self.assert_inserts(docs)

    def test_b3_without_any_evidence_text_the_size_is_the_titles(self):
        docs = [chunk("c2", "<br>")]
        model = Dense()
        _, size = run(self.f.executor.embedding(docs, model, {}, callback=lambda **_k: None))
        self.assertEqual((size, model.calls, model.sparse_inputs), (4, [["Book.pdf"]], []))
        self.assert_partitioned(docs, evidence=set())


class B4SparseTests(LabCase):
    def test_b4_sparse_source_text_is_empty_without_evidence_text(self):
        sst = self.f.sparse_vector.sparse_source_text
        self.assertEqual(sst({"docnm_kwd": "Book.pdf", "content_with_weight": "<br>"}), "")
        self.assertEqual(sst({"docnm_kwd": "Book.pdf", "content_with_weight": "", "question_kwd": [" "]}), "")
        self.assertEqual(sst({"docnm_kwd": "Book.pdf", "content_with_weight": "body"}), "Book.pdf\nbody")

    def test_b4_attach_skips_rows_without_source_text(self):
        docs = corpus()
        for d in docs:
            d["q_sparse_vec"] = {"indices": [9], "values": [1.0]}
        self.f.embedding_utils.EmbeddingUtils.attach_sparse_vectors(docs)
        self.assertEqual(len(self.sparse.inputs), 3)
        for d in docs:
            self.assertEqual("q_sparse_vec" in d, d["id"] in EVIDENCE, d["id"])
            if d["id"] in EVIDENCE:
                self.assertNotEqual(d["q_sparse_vec"], {"indices": [9], "values": [1.0]})

    def test_b4_the_toc_row_copies_the_last_chunk_with_vectors_and_keeps_its_sparse(self):
        th = self.f.task_handler
        docs = [chunk("c1", "Alpha.", q_4_vec=[1.0] * 4), chunk("c2", "Beta.", q_4_vec=[2.0] * 4),
                chunk("c3", "<br>")]
        self.assertIs(th.toc_source_row(docs), docs[1])
        self.assertIsNone(th.toc_source_row([chunk("c3", "<br>")]))
        toc = copy.deepcopy(th.toc_source_row(docs))
        toc["content_with_weight"] = json.dumps([{"title": "Intro", "chunk_id": "0"}])
        self.f.embedding_utils.EmbeddingUtils.attach_sparse_vectors([toc])
        self.assertTrue(toc["q_sparse_vec"]["indices"])

    def test_b4_both_executors_take_the_toc_row_by_one_rule(self):
        ex = self.f.executor
        self.assertIs(ex.toc_source_row, self.f.embedding_utils.toc_source_row)
        self.assertIs(self.f.task_handler.toc_source_row, self.f.embedding_utils.toc_source_row)

        async def run_toc_from_text(texts, chat_mdl, callback=None):
            return [{"level": "1", "title": "Intro", "chunk_id": "0"}]
        task = {"tenant_id": "t", "llm_id": "chat@x@F", "language": "English"}
        with mock.patch.object(ex, "resolve_model_config", lambda *a, **k: {}), \
                mock.patch.object(ex, "LLMBundle", lambda *a, **k: None), \
                mock.patch.object(ex, "run_toc_from_text", run_toc_from_text):
            docs = [chunk("c1", "Alpha.", q_4_vec=[1.0] * 4), chunk("c2", "<br>")]
            row = ex.build_TOC(task, docs, lambda **_k: None)
            self.assertEqual(row["q_4_vec"], [1.0] * 4)
            self.assertEqual(row["toc_kwd"], "toc")
            self.assertEqual(self.f.qw.connection().insert([row], "ragflow_tenant1", "kb1"), [])
            self.assertIsNone(ex.build_TOC(task, [chunk("c2", "<br>")], lambda **_k: None))


class B8ChunkApiTests(LabCase):
    """chunk_api imports only inside the app (init_settings, the route manager); its vector helpers are taken from
    the vendored source by name and run against stand-ins, and both routes are checked to call them."""
    NAMES = ("_chunk_embedding_text", "_encode_chunk_dense", "_attach_chunk_sparse_vector", "_attach_chunk_vectors")

    def helpers(self):
        source = (HERE / "vendor/api/apps/restful_apis/chunk_api.py").read_text()
        tree = ast.parse(source)
        defs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        module = ast.Module(body=[defs[n] for n in self.NAMES], type_ignores=[])
        sv = self.f.sparse_vector
        # The helpers' module names (chunk_api.py imports): since inv-172 the sparse input is sparse_source_text of
        # the row as it will be stored.
        ns = {"chunk_embedding_text": self.f.string_utils.chunk_embedding_text, "truncate": lambda t, n: t,
              "sparse_source_text": sv.sparse_source_text, "attach_sparse_vector": sv.attach_sparse_vector,
              "_encode_with_request_user": lambda mdl, texts, req: mdl.encode(texts)}
        exec(compile(module, "chunk_api.py", "exec"), ns)
        return ns, defs

    def test_b8_markup_only_chunks_get_no_encode_and_no_vector_keys(self):
        ns, _ = self.helpers()
        doc = SimpleNamespace(name="Book.pdf", parser_config={})
        for d in ({"content_with_weight": "<table><tr><td></td></tr></table>"},
                  {"content_with_weight": "&nbsp;", "question_kwd": ["<br>"]}):
            model = Dense()
            tokens = ns["_attach_chunk_vectors"](model, {}, doc, d, ns["_chunk_embedding_text"](d), None)
            self.assertEqual((tokens, model.calls, model.sparse_inputs, dense_keys(d)), (0, [], [], []))
            self.assertNotIn("q_sparse_vec", d)
        model = Dense()
        d = {"content_with_weight": "Real text."}
        self.assertEqual(ns["_attach_chunk_vectors"](model, {}, doc, d, ns["_chunk_embedding_text"](d), None), 2)
        self.assertEqual(model.calls, [["Book.pdf", "Real text."]])
        self.assertEqual(dense_keys(d), ["q_4_vec"])

    def test_b8_both_routes_go_through_the_helper(self):
        _, defs = self.helpers()
        for route in ("add_chunk", "update_chunk"):
            called = {n.func.id for n in ast.walk(defs[route]) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
            self.assertIn("_attach_chunk_vectors", called, route)
            self.assertNotIn("_encode_chunk_dense", called, route)


class FakeSparseStore:
    def __init__(self, points):
        self.points, self.updated, self.deleted = points, {}, []

    def scroll(self, collection_name, scroll_filter=None, limit=256, with_payload=True, with_vectors=None,
               offset=None):
        return [SimpleNamespace(id=pid, payload=dict(p["payload"]),
                                vector={"sparse": p["sparse"]} if p["sparse"] is not None else {})
                for pid, p in self.points.items()], None

    def update_vectors(self, collection_name, points, wait):
        for p in points:
            self.updated[p.id] = p.vector

    def delete_vectors(self, collection_name, vectors, points, wait):
        self.deleted.extend(points)

    def set_payload(self, collection_name, payload, points, wait):
        pass

    def count(self, collection_name, count_filter=None, exact=True):
        return SimpleNamespace(count=0)


class B9MigrationTests(LabCase):
    def sv(self, *pairs):
        return self.f.qdrant_conn.models.SparseVector(indices=[i for i, _ in pairs], values=[v for _, v in pairs])

    def store(self):
        return FakeSparseStore({
            "blank_stored": {"payload": {"docnm_kwd": "B.pdf", "content_with_weight": "<br>"},
                             "sparse": self.sv((5, 1.0))},
            "blank_missing": {"payload": {"docnm_kwd": "B.pdf", "content_with_weight": " "}, "sparse": None},
            "text": {"payload": {"docnm_kwd": "B.pdf", "content_with_weight": "body"}, "sparse": self.sv((5, 1.0))},
        })

    def test_b9_reencode_empties_without_evidence_text_and_never_recreates(self):
        store = self.store()
        m = self.f.text_sparse_migration.TextSparseSpaceMigrator(store, "ragflow_tenant1", 2 ** 32,
                                                                 recreate_missing=True)
        points, _ = store.scroll("ragflow_tenant1")
        m._reencode_batch(points)
        self.assertEqual(store.deleted, ["blank_stored"])
        self.assertEqual(set(store.updated), {"text"})

    def test_b9_verify_expects_no_sparse_vector_without_evidence_text(self):
        store = self.store()
        store.points["text"]["sparse"] = None
        m = self.f.text_sparse_migration.TextSparseSpaceMigrator(store, "ragflow_tenant1", 2 ** 32)
        with mock.patch.object(type(m), "counts", lambda self: SimpleNamespace(pending=0)):
            with self.assertRaisesRegex(RuntimeError, "blank_stored"):
                m.verify()
            # fork 109e9bfbf: an explicitly empty stored sparse vector (the shape _make_point writes for such a row)
            # counts as none, so verify accepts it
            store.points["blank_stored"]["sparse"] = self.sv()
            m.verify()
            del store.points["blank_stored"]
            m.verify()

    def test_b9b_lexical_backfill_stamps_only_the_marker_without_evidence_text(self):
        tl = self.f.text_lexical_migration
        title_only = self.sv((7, 1.0))
        client = mock.MagicMock()
        m = tl.TextLexicalMigrator(client, "ragflow_tenant1", state_store=object(),
                                   vector_builder=lambda payload: title_only)
        m._backfill_point(SimpleNamespace(id="p1", payload={"content_with_weight": "<br>", "content_ltks": "",
                                                            "title_tks": "book"}))
        client.update_vectors.assert_not_called()
        self.assertEqual(client.set_payload.call_args.kwargs["points"], ["p1"])
        # a row with evidence text, and a row that is not a chunk row, still get their vector
        for payload in ({"content_with_weight": "body", "content_ltks": "body"}, {"content_with_weight": "{}"}):
            client.reset_mock()
            m._backfill_point(SimpleNamespace(id="p2", payload=payload))
            client.update_vectors.assert_called_once()


class B10RaptorTests(LabCase):
    def test_b10_rows_without_evidence_text_are_counted_apart(self):
        rows = [{"content_with_weight": "Alpha.", "q_4_vec": [1.0] * 4},
                {"content_with_weight": "<br>"},
                {"content_with_weight": "", "question_kwd": [""]},
                {"content_with_weight": "Beta.", "q_8_vec": [1.0] * 8},
                {"content_with_weight": "Gamma.", "q_4_vec": None}]
        with self.assertLogs(level="WARNING") as logs:
            chunks, missing, without_text = self.f.executor.raptor_source_chunks(rows, "q_4_vec", "d1")
        self.assertEqual(([c[0] for c in chunks], missing, without_text), (["Alpha."], 2, 2))
        self.assertEqual(len(logs.records), 2)
        self.assertEqual(self.f.executor.RAPTOR_SOURCE_FIELDS[1:], ["question_kwd", "artifact_label"])


class FakeRechunkStore:
    def __init__(self, rows):
        self.rows, self.inserted = rows, []

    def index_exist(self, *args):
        return True

    def search(self, *args, **kwargs):
        return "res"

    def get_fields(self, res, fields):
        return {r["id"]: {k: v for k, v in r.items() if k != "id"} for r in self.rows}

    def insert(self, rows, index, kb_id):
        self.inserted.extend(rows)
        return []

    def update(self, *args):
        return True


class B12UploadAndRechunkTests(LabCase):
    def test_b12_upload_encodes_only_chunks_with_evidence_text(self):
        docs = corpus()
        model = Dense()
        size, tokens = self.f.document_service.embed_upload_chunks(model, docs, "Book.pdf")
        self.assertEqual((size, tokens), (4, 3))
        self.assertEqual([t for call in model.calls for t in call], [d["content_with_weight"] for d in docs
                                                                     if d["id"] in EVIDENCE])
        self.assert_partitioned(docs)
        self.assert_inserts(docs)
        none = [chunk("c2", "<br>")]
        model = Dense()
        self.assertEqual(self.f.document_service.embed_upload_chunks(model, none, "Book.pdf")[0], 4)
        self.assertEqual(model.calls, [["Book.pdf"]])
        self.assert_partitioned(none, evidence=set())

    def test_b12_rechunk_partitions_merged_rows_and_inserts_the_batch(self):
        cpp = self.f.chunk_post_processor
        rows = [{"id": "a", "content_with_weight": "Alpha text.", "page_num_int": [1], "top_int": [1]},
                {"id": "b", "content_with_weight": "Beta text.", "page_num_int": [1], "top_int": [2]},
                {"id": "c", "content_with_weight": "<table><tr><td> </td></tr></table>", "page_num_int": [2],
                 "top_int": [1]},
                {"id": "d", "content_with_weight": "<br>", "page_num_int": [2], "top_int": [2]}]
        tree = {"children": [{"children": [{"source_chunk_ids": ["a"]}, {"source_chunk_ids": ["b"]}]},
                             {"children": [{"source_chunk_ids": ["c"]}, {"source_chunk_ids": ["d"]}]}]}
        store = FakeRechunkStore(rows)
        model = Dense()
        handler = SimpleNamespace(_task_context=SimpleNamespace(tenant_id="t1", kb_id="kb1", doc_id="d1"))
        with mock.patch.object(self.f.settings, "docStoreConn", store, create=True):
            run(cpp.rechunk_doc_by_tree(handler, tree, "tpl", model))
        self.assertEqual(model.calls, [["x"], ["Alpha text.\n\nBeta text."]])
        self.assertEqual(len(store.inserted), 2)
        by_text = {r["content_with_weight"]: r for r in store.inserted}
        self.assertEqual(dense_keys(by_text["Alpha text.\n\nBeta text."]), ["q_4_vec"])
        blank = [r for r in store.inserted if r is not by_text["Alpha text.\n\nBeta text."]][0]
        self.assertEqual(dense_keys(blank), [])
        self.assertNotIn("q_sparse_vec", blank)
        conn = self.f.qw.connection()
        self.assertEqual(conn.insert(copy.deepcopy(store.inserted), "ragflow_tenant1", "kb1"), [])


class B13HeadingPrefixTests(LabCase):
    @staticmethod
    def c(cid, order, text, layout, **fields):
        return dict({"id": cid, "chunk_order_int": str(order), "chunk_sub_ord_int": "0", "content_with_weight": text,
                     "page_num_int": ["1"], "source_blocks_json": json.dumps([{"layout": layout, "matched_by_tag": True,
                                                                               "text": text}])}, **fields)

    def test_b13_targets_require_evidence_text(self):
        ae = self.f.artifact_enrichment
        chunks = [self.c("h1", 1, "Methods", "section_header"), self.c("b1", 2, "We sampled ten sites.", "text"),
                  self.c("b2", 3, "&nbsp;", "text"), self.c("b3", 4, "<td>&#160;</td>", "text")]
        self.assertEqual(ae.plan_heading_prefixes(chunks), [("b1", "Methods")])

    # Fork 109e9bfbf (plan review r1 finding 1), re-vendored 2026-10-19: the planner reads the questions, and a
    # rollback re-creates ingestion's embedding of the stored row (questions and label too), not the content alone.
    def test_b13_the_enrichment_select_fields_carry_the_questions(self):
        self.assertIn("question_kwd", self.f.artifact_enrichment.ENRICHMENT_SELECT_FIELDS)

    def test_b13_preservation_a_child_whose_evidence_is_its_questions_stays_a_target(self):
        chunks = [self.c("h1", 1, "Methods", "section_header"),
                  self.c("b4", 2, "&nbsp;", "text", question_kwd=["What floods?"])]
        self.assertEqual(self.f.artifact_enrichment.plan_heading_prefixes(chunks), [("b4", "Methods")])

    class Store:
        def __init__(self, rows):
            self.rows, self.inserted = rows, []

        def get(self, cid, index, kb_ids):
            return copy.deepcopy(self.rows.get(cid))

        def insert(self, points, index, kb_id):
            self.inserted.extend(copy.deepcopy(points))
            return []

    def reembed(self, ordered, stored):
        store, model = self.Store(stored), Dense(sparse=False)
        with mock.patch.object(self.f.settings, "docStoreConn", store, create=True):
            counts = run(self.f.artifact_enrichment.reembed_heading_prefixes_for_doc(
                tenant_id="t1", kb_id="kb1", doc_id="d1", docnm="Book.pdf", language="English", parser_config={},
                ordered_chunks=ordered, embedding_model=model, enabled=True))
        return counts, store, [t for call in model.calls[1:] for t in call]  # calls[0] is the title

    def test_b13_rollback_reembeds_a_child_whose_evidence_is_its_questions_or_label(self):
        # A marked child with no heading in scope rolls back; its stored content is entity-only, so its evidence text
        # is its questions or label alone. Content-only re-embedding gives it no dense vector and the store refuses it
        # (missing_dense_vector) on every retry.
        for evidence, probe in (({"question_kwd": ["What floods?"]}, "What floods?"),
                                ({"artifact_label": "Figure 2"}, "Figure 2")):
            with self.subTest(evidence=evidence):
                ordered = [self.c("b1", 1, "&nbsp;", "text", heading_prefix_kwd="Old Heading", **evidence)]
                stored = {"b1": dict({"id": "b1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "&nbsp;",
                                      "content_ltks": "", "heading_prefix_kwd": "Old Heading", "q_4_vec": [9.0] * 4},
                                     **evidence)}
                counts, store, texts = self.reembed(ordered, stored)
                self.assertEqual(counts, (0, 1, 0))
                self.assertTrue(any(probe in t for t in texts), texts)
                self.assertNotIn("None", texts)
                (point,) = store.inserted
                self.assertEqual(dense_keys(point), ["q_4_vec"])
                self.assertNotEqual(point["q_4_vec"], [9.0] * 4)
                self.assertEqual((point["heading_prefix_kwd"], point["content_with_weight"]), ("", "&nbsp;"))
                self.assertEqual(self.f.qw.connection().insert(copy.deepcopy(store.inserted), "ragflow_tenant1", "kb1"),
                                 [])

    def test_b13_rollback_with_questions_and_label_embeds_ingestions_text(self):
        # Rollback re-creates exactly ingestion's chunk_embedding_text: the label first, then the questions.
        evidence = {"question_kwd": ["What floods?"], "artifact_label": "Figure 2"}
        ordered = [self.c("b1", 1, "Body text.", "text", heading_prefix_kwd="Old Heading", **evidence)]
        stored = {"b1": dict({"id": "b1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "Body text.",
                              "content_ltks": "body text", "heading_prefix_kwd": "Old Heading", "q_4_vec": [9.0] * 4},
                             **evidence)}
        counts, store, texts = self.reembed(ordered, stored)
        self.assertEqual(counts, (0, 1, 0))
        self.assertEqual(texts, ["Figure 2\nWhat floods?"])
        self.assertEqual(texts, [self.f.string_utils.chunk_embedding_text(evidence["question_kwd"], "Body text.",
                                                                          evidence["artifact_label"])])

    def test_b13_preservation_apply_embeds_the_heading_and_the_content(self):
        ordered = [self.c("h1", 1, "Methods", "section_header"), self.c("b1", 2, "We sampled ten sites.", "text")]
        stored = {"b1": {"id": "b1", "doc_id": "d1", "docnm_kwd": "Book.pdf", "content_with_weight": "We sampled ten sites.",
                         "content_ltks": "we sampled ten sites", "heading_prefix_kwd": "", "q_4_vec": [9.0] * 4}}
        counts, store, texts = self.reembed(ordered, stored)
        self.assertEqual(counts, (1, 0, 0))
        self.assertEqual(texts, ["Methods\nWe sampled ten sites."])
        (point,) = store.inserted
        self.assertEqual((point["heading_prefix_kwd"], dense_keys(point)), ("Methods", ["q_4_vec"]))
        self.assertEqual(point["content_with_weight"], "We sampled ten sites.")


class FakeReadStore:
    def __init__(self, rows):
        self.rows = rows

    def get(self, cid, index, kb_ids):
        return copy.deepcopy(self.rows.get(cid))

    def search(self, *args, **kwargs):
        return "res"

    def get_fields(self, res, fields):
        return {"toc": {"content_with_weight": json.dumps([{"title": "Intro", "chunk_id": "0"}])}}


class B11PlaceholderTests(LabCase):
    def dealer(self, rows):
        return self.f.search.Dealer(FakeReadStore(rows))

    def test_b11_retrieval_by_toc_gives_a_chunk_without_vector_an_empty_one(self):
        rows = {"t1": {"content_ltks": "", "content_with_weight": "<br>", "kb_id": "kb1", "doc_id": "d1"},
                "t2": {"content_ltks": "x", "content_with_weight": "x", "kb_id": "kb1", "doc_id": "d1",
                       "q_4_vec": [0.5] * 4}}
        dealer = self.dealer(rows)

        async def identity(self, chunks, kb_ids):
            return chunks

        async def relevant(query, toc, chat_mdl, n):
            return [("t1", 0.9), ("t2", 0.8)]
        seed = [{"chunk_id": "s", "doc_id": "d1", "kb_id": "kb1", "similarity": 0.1, "vector": [0.1] * 4}]
        with mock.patch.object(type(dealer), "annotate_group_displays", identity), \
                mock.patch("rag.prompts.generator.relevant_chunks_with_toc", relevant):
            out = run(dealer.retrieval_by_toc("q", seed, ["t"], None, topn=6))
        vectors = {c["chunk_id"]: c["vector"] for c in out}
        self.assertEqual((vectors["t1"], vectors["t2"]), ([], [0.5] * 4))

    def test_b11_retrieval_by_children_gives_a_parent_without_vector_an_empty_one_and_dim_is_real(self):
        rows = {"m1": {"content_with_weight": "Parent.", "kb_id": "kb1", "doc_id": "d1"}}
        dealer = self.dealer(rows)
        children = [{"chunk_id": "k1", "mom_id": "m1", "kb_id": "kb1", "content_ltks": "", "similarity": 0.9},
                    {"chunk_id": "k2", "kb_id": "kb1", "content_ltks": "y", "similarity": 0.5,
                     "vector": [0.5] * 4}]
        out = dealer.retrieval_by_children(children, ["t"])
        self.assertEqual([c["vector"] for c in out], [[], [0.5] * 4])
        # the dialog's citation hydration takes its dimension from the first real vector (N8)
        import importlib
        dialog = importlib.import_module("api.db.services.dialog_service")
        seen = {}

        class Retriever:
            async def fetch_chunk_vectors(self, ids, tenant_ids, kb_ids, dim):
                seen.update(ids=list(ids), dim=dim)
                return {}
        with mock.patch.object(self.f.settings, "DOC_ENGINE_INFINITY", False, create=True), \
                mock.patch.object(self.f.settings, "DOC_ENGINE_OCEANBASE", False, create=True), \
                mock.patch.object(self.f.settings, "DOC_ENGINE_SERENEDB", False, create=True):
            run(dialog._hydrate_chunk_vectors(Retriever(), out, ["t"], ["kb1"]))
        self.assertEqual(seen, {"ids": ["m1"], "dim": 4})


class B14CitationTests(LabCase):
    class Model:
        def encode(self, texts):
            return np.array([[1.0, 0.0, 0.0, 0.0] for _ in texts], dtype=np.float32), len(texts)

    def cite(self, answer):
        rp = self.f.reference_payload
        hydrated = {"content_with_weight": "", "vision_expansion": "Rivers flood the valley every spring season",
                    "vector": []}
        other = {"content_with_weight": "Quantum lattices oscillate", "vector": [0.0, 1.0, 0.0, 0.0]}
        dealer = self.f.search.Dealer(FakeReadStore({}))
        chunks = [hydrated, other]
        return dealer.insert_citations(answer, [rp.citation_text_for_chunk(c) for c in chunks],
                                       [c["vector"] for c in chunks], self.Model(), tkweight=0.7, vtweight=0.3)

    def test_b14_a_hydrated_chunk_without_vectors_is_cited_by_its_text(self):
        _, idx = self.cite("Rivers flood the valley every spring season.\n")
        self.assertIn("0", idx)

    def test_b14_without_overlap_it_is_not_cited(self):
        _, idx = self.cite("Mountain goats climb steep granite cliffs.\n")
        self.assertNotIn("0", idx)


def dataflow_corpus():
    """Dataflow output chunks. TAKES_DF are those the dataflow writers encode: every chunk except one that will be
    stored as a chunk row (string content_with_weight and content_ltks; processing tokenizes a summary into
    content_ltks) without evidence text. "h" and "j" carry no content_ltks: not chunk rows, so they keep their vector
    (a full_text-skipped or embedding-only Tokenizer row)."""
    return [dict({"id": "a", "text": "Real text."}, content_ltks="real text"),
            dict({"id": "b", "text": "<br>"}, content_ltks=""),
            dict({"id": "c", "text": "  ", "summary": "Sum"}, content_ltks="sum"),
            dict({"id": "d", "text": "", "summary": "Sum"}, content_ltks="sum"),
            dict({"id": "e", "text": "<td></td>", "questions": "Why?"}, content_ltks=""),
            dict({"id": "f", "text": "x", "content_with_weight": "<br>"}, content_ltks=""),
            dict({"id": "g", "text": "<br>", "questions": "Q", "question_tks": "q", "question_kwd": ["Q"]}, content_ltks=""),
            {"id": "h", "text": "<br>"},
            {"id": "i", "text": "", "summary": ""},
            {"id": "j", "text": "Real json text."}]


TAKES_DF = {"a", "d", "e", "g", "h", "j"}


class B15DataflowTests(LabCase):
    """Operator 2026-10-16 and the final review: the dataflow writers skip exactly the chunks the store writes
    without vectors (a chunk row without evidence text), decided from the stored view."""

    def service(self, embed=None):
        ds = self.f.dataflow_service.DataflowService.__new__(self.f.dataflow_service.DataflowService)
        ds._task_context = SimpleNamespace(doc_id="d1", kb_id="kb1", tenant_id="t1", name="Book.pdf",
                                           embed_limiter=Limiter(), progress_cb=lambda **_k: None)
        ds._embedding_batch_size = 2
        return ds

    def processed(self, chunks):
        out = copy.deepcopy(chunks)
        self.service()._process_chunks(out)
        return out

    def stored_without_vectors(self, row):
        su = self.f.string_utils
        return su.is_chunk_row(row) and not su.row_has_evidence_text(row)

    def assert_inserts(self, rows):
        conn = self.f.qw.connection()
        self.assertEqual(conn.insert(copy.deepcopy(rows), "ragflow_tenant1", "kb1"), [])
        points = conn.client.calls[-1][1]["points"]
        self.assertEqual([p.vector == {} for p in points], [r["id"] not in TAKES_DF for r in rows])

    def test_b15_the_stored_view_is_what_processing_stores(self):
        corpus = dataflow_corpus()
        rows = self.processed(corpus)
        takes = self.f.embedding_utils.dataflow_chunk_takes_vectors
        self.assertEqual([not self.stored_without_vectors(r) for r in rows], [takes(c) for c in corpus])
        self.assertEqual({c["id"] for c in corpus if takes(c)}, TAKES_DF)

    def test_rc22_the_stored_view_carries_compile_kwd(self):
        # Processing keeps compile_kwd and a compiled row is never a chunk row (PB-4): a compiled row without
        # evidence text takes a vector; an empty compile_kwd is still a chunk row (fork pin of the same name).
        corpus = [
            dict({"id": "s", "text": "", "compile_kwd": "wiki"}, content_ltks=""),
            dict({"id": "l", "text": "<br>", "compile_kwd": ["tree"]}, content_ltks=""),
            dict({"id": "e", "text": "", "compile_kwd": []}, content_ltks=""),
            dict({"id": "z", "text": "", "compile_kwd": ""}, content_ltks=""),
            dict({"id": "t", "text": "Page text.", "compile_kwd": "wiki"}, content_ltks="page text"),
        ]
        rows = self.processed(corpus)
        takes = self.f.embedding_utils.dataflow_chunk_takes_vectors
        self.assertEqual([r.get("compile_kwd") for r in rows], [c["compile_kwd"] for c in corpus])
        self.assertEqual([not self.stored_without_vectors(r) for r in rows], [takes(c) for c in corpus])
        self.assertEqual({c["id"] for c in corpus if takes(c)}, {"s", "l", "t"})

    def test_b15_embed_chunks_encodes_exactly_the_chunks_the_store_keeps_vectors_for(self):
        ds = self.service()
        model = Dense()

        class Bundle:
            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return model

            def __exit__(self, *exc):
                return False
        chunks = dataflow_corpus()
        with mock.patch.object(type(ds), "_get_kb_by_id", classmethod(lambda cls, kb: (True, SimpleNamespace(
                embd_id="e@x@F", tenant_embd_id=None)))), \
                mock.patch.object(self.f.dataflow_service, "resolve_model_config", lambda *a, **k: {}), \
                mock.patch("api.db.services.llm_service.LLMBundle", Bundle), \
                mock.patch.object(type(ds), "_progress", lambda self, **k: None):
            out, _ = run(ds._embed_chunks(chunks, 0))
        self.assertEqual({c["id"] for c in out if dense_keys(c)}, TAKES_DF)
        self.assertEqual(sum(len(call) for call in model.calls), len(TAKES_DF))
        ds._process_chunks(out)
        self.f.embedding_utils.EmbeddingUtils.attach_sparse_vectors(out)
        self.assert_inserts(out)

    def test_b15_the_flow_tokenizer_embeds_only_chunks_the_store_keeps_vectors_for(self):
        tk = self.f.flow_tokenizer
        tok = tk.Tokenizer.__new__(tk.Tokenizer)
        tok._param = tk.TokenizerParam()
        tok._canvas = SimpleNamespace(_kb_id=None, _tenant_id="t1")
        tok.callback = lambda *a, **k: None
        model = Dense()
        chunks = dataflow_corpus()
        with mock.patch.object(tk, "get_tenant_default_model_by_type", lambda *a, **k: {}), \
                mock.patch.object(tk, "LLMBundle", lambda *a, **k: model):
            out, _ = run(tok._embedding("Book.pdf", chunks))
        # "b" (a chunk row without evidence text) is never embedded; "h" (no content_ltks: embedding-only output)
        # keeps its vector as before; "d" and "e" have no "text" to embed (the tokenizer's fields), as before
        self.assertEqual({c["id"] for c in out if dense_keys(c)}, {"a", "g", "h", "j"})
        rows = [c for c in out if c["id"] in ("b", "h", "j")]
        self.service()._process_chunks(rows)
        self.assert_inserts(rows)

    def test_b15_the_legacy_dataflow_path_takes_the_same_rule(self):
        ex = self.f.executor
        model = Dense()
        chunks = dataflow_corpus()
        tokens, size = run(ex.embed_dataflow_chunks("t1", chunks, model))
        self.assertEqual({c["id"] for c in chunks if dense_keys(c)}, TAKES_DF)
        # inv-172: no inline sparse vector here; run_dataflow attaches the canonical text sparse vector after
        # processing (EmbeddingUtils.attach_sparse_vectors, the fork's pin test_text_sparse_inv172.py)
        self.assertEqual((tokens, size, len(model.sparse_inputs)), (len(TAKES_DF), 4, 0))
        # RC-13: one selection rule and one text selector for both executors
        self.assertIs(ex.dataflow_chunks_to_embed, self.f.embedding_utils.dataflow_chunks_to_embed)
        self.assertIs(ex.EmbeddingUtils, self.f.embedding_utils.EmbeddingUtils)
        self.assertFalse(hasattr(ex, "dataflow_chunk_takes_vectors"))
        tree = ast.parse((HERE / "vendor/rag/svr/task_executor.py").read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "run_dataflow")
        called = {n.func.id for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        self.assertTrue({"embed_dataflow_chunks", "dataflow_chunks_to_embed", "dataflow_chunk_content",
                         "dataflow_chunk_questions"} <= called)


def b17_corpus():
    """The B15 corpus plus a json row with empty text ("k") and an embedding-only row with table-tag text ("l"),
    neither with content_ltks. The flow tokenizer embeds a, g, h, j; it skips d and e (no "text" to embed) and k, l
    (empty after its table-tag cleanup), which take vectors all the same."""
    return dataflow_corpus() + [{"id": "k", "text": ""}, {"id": "l", "text": "<td></td>"}]


TAKES_B17 = TAKES_DF | {"k", "l"}
W1_EMBEDDED = {"a", "g", "h", "j"}
# the texts each executor encodes for the rows the tokenizer skipped, in batch order (prepare_texts_for_dataflow_embedding)
FILLED_TEXTS = ["Sum", "Why?", "", "<td></td>"]


class FakePipeline:
    """Pipeline stand-in: its output is the given dataflow chunks (the tokenizer already ran)."""
    output = None

    def __init__(self, *a, **k):
        pass

    async def run(self, **_k):
        return {"chunks": copy.deepcopy(FakePipeline.output)}

    def __str__(self):
        return "pipeline"


class RawPipeline(FakePipeline):
    """Pipeline stand-in whose output is the given pipeline output itself ({"markdown": ...}, {"json": [...]}, ...)."""

    async def run(self, **_k):
        return copy.deepcopy(FakePipeline.output)


class DataflowDrivers(LabCase):
    """Both dataflow executors end to end (run_dataflow) with stand-ins for the pipeline (`pipeline`), the model, the
    document metadata and the store."""
    pipeline = FakePipeline

    def outcome(self):
        return SimpleNamespace(model=Dense(), progress=[], kb_lookups=0, inserted=None, logged=0, metadata=[])

    def refactored(self, chunks):
        """DataflowService.run_dataflow on the given pipeline output."""
        dfs, res = self.f.dataflow_service, self.outcome()
        from rag.svr.task_executor_refactor.recording_context import NullRecordingContext
        ctx = SimpleNamespace(doc_id="d1", kb_id="kb1", tenant_id="t1", name="Book.pdf", id="t1", dataflow_id="flow",
                              task_type="dataflow", language="English", file=None, embed_limiter=Limiter(),
                              progress_cb=lambda **k: res.progress.append(k), has_canceled_func=lambda _id: False,
                              recording_context=NullRecordingContext(), write_interceptor=None)
        ds = dfs.DataflowService(ctx, embedding_batch_size=2, doc_bulk_size=4)

        def kb(cls, kb_id):
            res.kb_lookups += 1
            return True, SimpleNamespace(embd_id="e@x@F", tenant_embd_id=None)

        class Bundle:
            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return res.model

            def __exit__(self, *exc):
                return False

        async def insert(self, task_id, tenant_id, kb_id, rows):
            res.inserted = rows
            return True

        def log(self, *a):
            res.logged += 1

        def metadata(self, doc_id, meta):
            res.metadata.append(meta)
        FakePipeline.output = chunks
        DS = dfs.DataflowService
        with mock.patch.object(DS, "_load_dsl", new=mock.AsyncMock(return_value=({}, "flow"))), \
                mock.patch.object(dfs, "Pipeline", self.pipeline), \
                mock.patch.object(DS, "_update_document_metadata", metadata), \
                mock.patch.object(DS, "_get_kb_by_id", classmethod(kb)), \
                mock.patch.object(dfs, "resolve_model_config", lambda *a, **k: {}), \
                mock.patch("api.db.services.llm_service.LLMBundle", Bundle), \
                mock.patch.object(DS, "_insert_chunks", insert), mock.patch.object(DS, "_record_pipeline_log", log), \
                mock.patch.object(dfs.DocumentService, "credit_task_chunks", lambda *a, **k: None):
            run(ds.run_dataflow())
        return res

    def legacy(self, chunks):
        """The legacy run_dataflow (task_executor.py) on the given pipeline output."""
        ex, res = self.f.executor, self.outcome()
        task = {"dataflow_id": "flow", "doc_id": "d1", "id": "t1", "kb_id": "kb1", "task_type": "dataflow",
                "tenant_id": "t1", "name": "Book.pdf", "language": "English"}

        def kb(kb_id):
            res.kb_lookups += 1
            return True, SimpleNamespace(embd_id="e@x@F", tenant_embd_id=None)

        async def insert(task_id, tenant_id, kb_id, rows, callback):
            res.inserted = rows
            return True

        def log(**_k):
            res.logged += 1
        meta = SimpleNamespace(document_metadata_lock=lambda _d: contextlib.nullcontext(),
                               get_document_metadata=lambda _d: {},
                               update_document_metadata=lambda _d, m: res.metadata.append(m) or True)
        FakePipeline.output = chunks
        with mock.patch("rag.flow.pipeline.Pipeline", self.pipeline), \
                mock.patch.object(ex, "DocMetadataService", meta), \
                mock.patch("api.db.services.canvas_service.UserCanvasService.get_by_id",
                           lambda *_a: (True, SimpleNamespace(dsl={}))), \
                mock.patch.object(ex, "KnowledgebaseService", SimpleNamespace(get_by_id=kb)), \
                mock.patch.object(ex, "resolve_model_config", lambda *a, **k: {}), \
                mock.patch.object(ex, "LLMBundle", lambda *a, **k: res.model), \
                mock.patch.object(ex, "set_progress", lambda _tid, **k: res.progress.append(k)), \
                mock.patch.object(ex, "insert_chunks", insert), \
                mock.patch.object(ex.PipelineOperationLogService, "create", log), \
                mock.patch.object(ex.DocumentService, "credit_task_chunks", lambda *a, **k: None):
            run(ex.run_dataflow(task))
        return res

    def executors(self):
        return (("refactored", self.refactored), ("legacy", self.legacy))

    def encoded(self, res):
        return [t for call in res.model.calls for t in call]

    def assert_inserts(self, rows, takes):
        conn = self.f.qw.connection()
        self.assertEqual(conn.insert(copy.deepcopy(rows), "ragflow_tenant1", "kb1"), [])
        points = conn.client.calls[-1][1]["points"]
        self.assertEqual([p.vector == {} for p in points], [r["id"] not in takes for r in rows])


class B17DataflowFillTests(DataflowDrivers):
    """RC-13 (production bug register): both dataflow executors encode, per chunk, every chunk that takes vectors and
    carries none yet, also in a batch where the flow tokenizer embedded other chunks; the whole batch then inserts.
    Each executor runs end to end (run_dataflow) with stand-ins for the pipeline, the model and the store."""

    def w1(self, chunks):
        tk = self.f.flow_tokenizer
        tok = tk.Tokenizer.__new__(tk.Tokenizer)
        tok._param = tk.TokenizerParam()
        tok._canvas = SimpleNamespace(_kb_id=None, _tenant_id="t1")
        tok.callback = lambda *a, **k: None
        with mock.patch.object(tk, "get_tenant_default_model_by_type", lambda *a, **k: {}), \
                mock.patch.object(tk, "LLMBundle", lambda *a, **k: Dense()):
            out, _ = run(tok._embedding("Book.pdf", chunks))
        self.assertEqual({c["id"] for c in out if dense_keys(c)}, W1_EMBEDDED & {c["id"] for c in out})
        return out

    def assert_fills_every_skipped_row(self, executor):
        tokenized = self.w1(b17_corpus())
        res = executor(tokenized)
        # S1: the tokenizer's vectors are kept, not re-encoded; S2a-d: the rows it skipped are encoded, from the
        # dataflow selector's text; S4 (b, c, f, i): rows without evidence text stay without vectors
        self.assertEqual(self.encoded(res), FILLED_TEXTS)
        rows = {r["id"]: r for r in res.inserted}
        self.assertEqual({i for i, r in rows.items() if dense_keys(r)}, TAKES_B17)
        for c in tokenized:
            if c["id"] in W1_EMBEDDED:
                self.assertEqual(rows[c["id"]]["q_4_vec"], c["q_4_vec"], c["id"])
        self.assertEqual([rows[i]["q_4_vec"][0] for i in ("d", "e", "k", "l")], [float(len(t)) for t in FILLED_TEXTS])
        self.assert_inserts(res.inserted, TAKES_B17)

    def test_b17_refactored_fills_every_row_the_tokenizer_skipped(self):
        self.assert_fills_every_skipped_row(self.refactored)

    def test_b17_legacy_fills_every_row_the_tokenizer_skipped(self):
        self.assert_fills_every_skipped_row(self.legacy)

    def assert_s5(self, executor):
        # S5: no questions, summary or text: both executors encode the content (or "") and insert
        res = executor([{"id": "p", "content_with_weight": "x"}, {"id": "q", "answer": 42}])
        self.assertEqual(self.encoded(res), ["x", ""])
        self.assert_inserts(res.inserted, {"p", "q"})

    def test_b17_refactored_s5_a_chunk_without_questions_summary_or_text(self):
        self.assert_s5(self.refactored)

    def test_b17_legacy_s5_a_chunk_without_questions_summary_or_text(self):
        self.assert_s5(self.legacy)

    def assert_s5b(self, executor):
        # S5b: an empty questions or summary falls through to the text
        res = executor([{"id": "r", "questions": "", "text": "T"}, {"id": "s", "summary": "", "text": "T"}])
        self.assertEqual(self.encoded(res), ["T", "T"])
        self.assert_inserts(res.inserted, {"r", "s"})

    def test_b17_refactored_s5b_an_empty_questions_or_summary_takes_the_text(self):
        self.assert_s5b(self.refactored)

    def test_b17_legacy_s5b_an_empty_questions_or_summary_takes_the_text(self):
        self.assert_s5b(self.legacy)

    def assert_s6(self, executor):
        # S6: nothing to fill: no embedding progress, no model lookup, and the batch inserts
        chunks = [dict({"id": "a", "text": "Real text.", "content_ltks": "real text"}, q_4_vec=[3.0, 1.0, 1.0, 1.0]),
                  {"id": "b", "text": "<br>", "content_ltks": ""}]
        res = executor(chunks)
        self.assertEqual((self.encoded(res), res.kb_lookups), ([], 0))
        self.assertFalse([p for p in res.progress if "Start to embedding" in str(p.get("msg"))])
        self.assert_inserts(res.inserted, {"a"})

    def test_b17_refactored_s6_nothing_to_fill_builds_no_model(self):
        self.assert_s6(self.refactored)

    def test_b17_legacy_s6_nothing_to_fill_builds_no_model(self):
        self.assert_s6(self.legacy)

    def test_b17_s7_a_vector_on_a_row_without_evidence_text_still_fails_the_insert(self):
        for name, executor in self.executors():
            vec = [2.0, 2.0, 2.0, 2.0]
            res = executor([{"id": "m", "text": "<br>", "content_ltks": "", "q_4_vec": vec}, {"id": "k", "text": ""}])
            self.assertEqual(self.encoded(res), [""], name)
            rows = {r["id"]: r for r in res.inserted}
            self.assertEqual((dense_keys(rows["m"]), rows["m"]["q_4_vec"]), (["q_4_vec"], vec), name)
            errors = self.f.qw.connection().insert(copy.deepcopy(res.inserted), "ragflow_tenant1", "kb1")
            self.assertTrue(errors and "unexpected_text_vector" in errors[0], (name, errors))

    def test_b17_s8_a_vector_of_another_dimension_is_kept_and_not_re_encoded(self):
        for name, executor in self.executors():
            vec = [1.0] * 8
            res = executor([{"id": "o", "text": "Other dimension", "q_8_vec": vec}, {"id": "k", "text": ""}])
            self.assertEqual(self.encoded(res), [""], name)
            rows = {r["id"]: r for r in res.inserted}
            self.assertEqual((dense_keys(rows["o"]), rows["o"]["q_8_vec"], dense_keys(rows["k"])),
                             (["q_8_vec"], vec, ["q_4_vec"]), name)

    def assert_s9(self, executor):
        # S9: a non-string questions without question_tks is an embedding error the executor catches: progress -1,
        # the pipeline log, no insert
        res = executor([{"id": "n", "questions": ["Why?"], "text": "T"}, {"id": "k", "text": ""}])
        self.assertIsNone(res.inserted)
        self.assertTrue([p for p in res.progress if p.get("prog") == -1 and "[ERROR]" in str(p.get("msg"))])
        self.assertEqual(res.logged, 1)

    def test_b17_refactored_s9_an_unreadable_chunk_is_a_caught_embedding_error(self):
        self.assert_s9(self.refactored)

    def test_b17_legacy_s9_an_unreadable_chunk_is_a_caught_embedding_error(self):
        self.assert_s9(self.legacy)


# RC-15 selector cells (rc14_rc15_dataflow_text_design.md, "Input shapes x paths"): row, the text the selector gives
B18_SELECTOR = [
    ("Q1", {"questions": "<td></td>", "text": "Real"}, "Real"),
    ("Q2", {"questions": "<td></td>", "summary": "S", "text": "T"}, "S"),
    ("Q3", {"questions": "Why?", "text": "T"}, "Why?"),
    ("Q4", {"questions": "<b>Why?</b>", "text": "T"}, "<b>Why?</b>"),
    ("Q5", {"questions": "<td></td>", "content_with_weight": "x"}, "x"),
    ("Q6", {"questions": "<td></td>"}, "<td></td>"),
    ("Q6b", {"questions": "<td></td>", "content_ltks": ""}, "<td></td>"),
    ("Q6c", {"questions": "<td></td>", "summary": ""}, "<td></td>"),
    ("Q7", {"summary": "<td></td>", "text": "Real"}, "Real"),
    ("Q8", {"text": "<td></td>"}, "<td></td>"),
]
# the cells each executor runs end to end; Q6b and Q6c are chunk rows without evidence text: no vector
B18_EXECUTOR_ROWS = ("Q1", "Q6", "Q6b", "Q6c", "Q7")
B18_TAKES = {"Q1", "Q6", "Q7"}
B18_SCALARS = (("markdown", "# T\nbody"), ("text", "plain"), ("html", "<p>c</p>"))
B18_MSG_HTML = "<p>Hello café</p>"


class B18DataflowTextShapeTests(DataflowDrivers):
    """RC-14, RC-15, RC-17 (production bug register; rc14_rc15_dataflow_text_design.md): a markdown/text/html pipeline
    output is one chunk whose text is the payload string (N1-N4); the dataflow selector takes the first field with
    evidence text (Q1-Q8); the email parser decodes the .msg HTML bytes body (E1-E3) and the .eml body parts (E4-E7).
    The executors run end to end on the raw pipeline output (RawPipeline)."""
    pipeline = RawPipeline

    def assert_n1_n3(self, executor):
        for key, payload in B18_SCALARS:
            res = executor({key: payload})
            self.assertEqual(self.encoded(res), [payload], key)
            self.assertEqual([r["content_with_weight"] for r in res.inserted], [payload], key)
            self.assert_inserts(res.inserted, {r["id"] for r in res.inserted})

    def test_b18_refactored_n1_n3_a_scalar_output_is_one_chunk_of_the_payload_string(self):
        self.assert_n1_n3(self.refactored)

    def test_b18_legacy_n1_n3_a_scalar_output_is_one_chunk_of_the_payload_string(self):
        self.assert_n1_n3(self.legacy)

    def assert_n4(self, executor):
        for key, _ in B18_SCALARS:
            res = executor({key: ""})
            self.assertEqual((self.encoded(res), res.inserted), ([], None), key)

    def test_b18_refactored_n4_an_empty_scalar_output_is_no_chunk(self):
        self.assert_n4(self.refactored)

    def test_b18_legacy_n4_an_empty_scalar_output_is_no_chunk(self):
        self.assert_n4(self.legacy)

    def test_b18_q1_q8_the_selector_takes_the_first_field_with_evidence_text(self):
        texts = self.f.embedding_utils.EmbeddingUtils.prepare_texts_for_dataflow_embedding(
            [copy.deepcopy(row) for _, row, _ in B18_SELECTOR])
        self.assertEqual(dict(zip([c for c, _, _ in B18_SELECTOR], texts)), {c: t for c, _, t in B18_SELECTOR})

    def assert_q_rows(self, executor):
        rows = {c: dict(row, id=c) for c, row, _ in B18_SELECTOR}
        res = executor({"chunks": [rows[c] for c in B18_EXECUTOR_ROWS]})
        want = {c: t for c, _, t in B18_SELECTOR}
        self.assertEqual(self.encoded(res), [want[c] for c in B18_EXECUTOR_ROWS if c in B18_TAKES])
        inserted = {r["id"]: r for r in res.inserted}
        self.assertEqual(set(inserted), set(B18_EXECUTOR_ROWS))
        self.assertEqual({c for c, r in inserted.items() if dense_keys(r)}, B18_TAKES)
        self.assert_inserts(res.inserted, B18_TAKES)

    def test_b18_refactored_q1_q6_q7_end_to_end(self):
        self.assert_q_rows(self.refactored)

    def test_b18_legacy_q1_q6_q7_end_to_end(self):
        self.assert_q_rows(self.legacy)

    def parse_email(self, name, blob, output_format="json"):
        """The flow parser's email branch on `blob` (fields: body), its outputs by name."""
        parser = self.f.parser.Parser.__new__(self.f.parser.Parser)
        parser._param = SimpleNamespace(setups={"email": {"output_format": output_format, "fields": ["body"]}})
        parser.callback = lambda *a, **k: None
        out = {}
        parser.set_output = out.__setitem__
        parser._email(name, blob)
        return out

    def eml(self, *, html=False, charset=None, body=""):
        """A single-part mail with raw 8-bit bytes (`body` encoded with `charset`, or gb2312 when undeclared)."""
        ctype = "text/html" if html else "text/plain"
        header = "Content-Type: %s%s\r\n" % (ctype, "; charset=%s" % charset if charset else "")
        return (b"From: a@example.org\r\nSubject: S\r\nMIME-Version: 1.0\r\n" + header.encode()
                + b"Content-Transfer-Encoding: 8bit\r\n\r\n" + body.encode(charset or "gb2312"))

    def test_b18_e4_a_text_plain_eml_with_a_declared_charset_is_decoded(self):
        row = self.parse_email("m.eml", self.eml(charset="koi8-r", body="привет"))["json"][0]
        # the fallback chain would decode these bytes differently (gb2312 first): only the declared charset gives this
        self.assertEqual((row["text"], row["text_html"]), ("привет", ""))

    def test_b18_e5_a_text_html_eml_without_a_charset_is_decoded_by_the_fallback(self):
        row = self.parse_email("m.eml", self.eml(html=True, body="<p>中文</p>"))["json"][0]
        self.assertEqual((row["text"], row["text_html"]), ("", "<p>中文</p>"))

    def test_b18_e6_a_multipart_alternative_eml_reads_its_parts(self):
        from email.message import EmailMessage
        msg = EmailMessage()
        msg["Subject"] = "S"
        msg.set_content("plain body")
        msg.add_alternative("<p>html body</p>", subtype="html")
        row = self.parse_email("m.eml", msg.as_bytes())["json"][0]
        self.assertEqual((row["text"], row["text_html"]), ("plain body\n", "<p>html body</p>\n"))

    def test_b18_e7_a_multipart_mixed_eml_reads_its_nested_alternative(self):
        from email.message import EmailMessage
        msg = EmailMessage()
        msg["Subject"] = "S"
        msg.set_content("plain body")
        msg.add_alternative("<p>html body</p>", subtype="html")
        msg.add_attachment(b"\x00\x01", maintype="application", subtype="octet-stream", filename="a.bin")
        self.assertEqual(msg.get_content_type(), "multipart/mixed")
        row = self.parse_email("m.eml", msg.as_bytes())["json"][0]
        self.assertEqual((row["text"], row["text_html"]), ("plain body\n", "<p>html body</p>\n"))

    def parse_msg(self, body, html_body, output_format="json"):
        """The .msg branch with an extract_msg.Message stand-in of the real types (body None or str, htmlBody bytes,
        date None, no attachments)."""
        import extract_msg
        msg = SimpleNamespace(sender="a@example.org", to="b@example.org", cc=None, bcc=None, date=None, subject="S",
                              messageId=None, inReplyTo=None, body=body, htmlBody=html_body, attachments=[])
        with mock.patch.object(extract_msg, "Message", lambda _blob: msg):
            return self.parse_email("m.msg", b"msg", output_format)

    def test_b18_e1_a_msg_html_bytes_body_is_decoded(self):
        row = self.parse_msg(None, B18_MSG_HTML.encode())["json"][0]
        self.assertEqual(row["text"], B18_MSG_HTML)

    def test_b18_e2_a_msg_html_bytes_body_is_in_the_text_output(self):
        self.assertIn("text:%s\n" % B18_MSG_HTML, self.parse_msg(None, B18_MSG_HTML.encode(), "text")["text"])

    def test_b18_e3_a_msg_str_body_is_unchanged(self):
        self.assertEqual(self.parse_msg("Plain body", B18_MSG_HTML.encode())["json"][0]["text"], "Plain body")
        self.assertIn("text:Plain body\n", self.parse_msg("Plain body", B18_MSG_HTML.encode(), "text")["text"])

    def assert_e1(self, executor):
        res = executor({"json": self.parse_msg(None, B18_MSG_HTML.encode())["json"]})
        self.assertEqual(self.encoded(res), [B18_MSG_HTML])
        self.assertEqual([r["content_with_weight"] for r in res.inserted], [B18_MSG_HTML])
        self.assert_inserts(res.inserted, {r["id"] for r in res.inserted})

    def test_b18_refactored_e1_a_msg_html_body_is_encoded_and_inserted(self):
        self.assert_e1(self.refactored)

    def test_b18_legacy_e1_a_msg_html_body_is_encoded_and_inserted(self):
        self.assert_e1(self.legacy)


EMAIL_FIELDS = ["from", "to", "cc", "bcc", "date", "subject", "body", "attachments", "metadata"]
B19_DATE = "Thu, 01 Oct 2026 12:00:00 +0200"
B19_PDF = b"%PDF-1.4\n\x00\xff\xfe\x80binary"
B19_TEXTS = ["Alpha text about rivers.", "Beta text about floods."]


def b19_date():
    import datetime
    return datetime.datetime(2026, 10, 1, 12, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=2)))


class B19ExtractorEmailTests(DataflowDrivers):
    """RC-16, RC-18 (production bug register; rc16_rc18_extractor_email_design.md, "Input shapes x paths"): the toc
    extractor appends no None chunk (T1, T2); the email parser keeps every attachment's filename and decodes only text
    attachments (A1-A8); the .msg date is RFC 2822 (M1-M3); an empty .eml body (D1). Every json output also encodes
    with the stock encoder: plain json.dumps is replaced process-wide once the fork is imported (api_utils)."""
    pipeline = RawPipeline

    def assert_stock_json(self, output):
        json.JSONEncoder(ensure_ascii=False).encode(output)

    # T1, T2: the extractor with field_name "toc" and a stubbed _build_TOC
    def extract_toc(self, toc):
        import importlib
        ex = importlib.import_module("rag.flow.extractor.extractor")
        obj = ex.Extractor.__new__(ex.Extractor)
        obj._param = ex.ExtractorParam()
        obj._param.field_name = "toc"
        # the default user prompt "{sys.query}" reads one canvas variable: a string, so the chunks stay the input
        obj._canvas = SimpleNamespace(_doc_id="d1", get_variable_value=lambda _exp: "")
        obj.callback = lambda *a, **k: None
        out = {}
        obj.set_output = out.__setitem__
        chunks = [{"text": t} for t in B19_TEXTS]
        with mock.patch.object(ex.Extractor, "_build_TOC", mock.AsyncMock(return_value=toc)):
            run(obj._invoke(output_format="chunks", chunks=chunks))
        return out["chunks"]

    def test_b19_t1_an_empty_toc_appends_no_chunk(self):
        self.assertEqual([c["text"] for c in self.extract_toc(None)], B19_TEXTS)

    def assert_t1(self, executor):
        res = executor({"chunks": self.extract_toc(None)})
        self.assertIsNotNone(res.inserted)
        self.assertEqual([r["content_with_weight"] for r in res.inserted], B19_TEXTS)
        self.assert_inserts(res.inserted, {r["id"] for r in res.inserted})

    def test_b19_refactored_t1_an_extractor_last_without_toc_inserts(self):
        self.assert_t1(self.refactored)

    def test_b19_legacy_t1_an_extractor_last_without_toc_inserts(self):
        self.assert_t1(self.legacy)

    def test_b19_t2_a_toc_is_appended(self):
        toc = {"id": "toc1", "text": "Beta text about floods.", "toc_kwd": "toc", "content_with_weight": "[]"}
        chunks = self.extract_toc(toc)
        self.assertEqual(([c["text"] for c in chunks[:2]], chunks[2:]), (B19_TEXTS, [toc]))

    # A1-A3, A7, D1: .eml through Parser._email with the default fields
    def parse(self, name, blob, output_format="json"):
        parser = self.f.parser.Parser.__new__(self.f.parser.Parser)
        parser._param = SimpleNamespace(setups={"email": {"output_format": output_format, "fields": EMAIL_FIELDS}})
        parser.callback = lambda *a, **k: None
        out = {}
        parser.set_output = out.__setitem__
        parser._email(name, blob)
        if output_format == "json":
            self.assert_stock_json(out["json"])
        return out

    def eml_attachments(self, attach, output_format="json"):
        from email.message import EmailMessage
        msg = EmailMessage()
        msg["From"] = "a@example.org"
        msg["Subject"] = "S"
        msg.set_content("plain body")
        attach(msg)
        out = self.parse("m.eml", msg.as_bytes(), output_format)
        return out["json"][0]["attachments"] if output_format == "json" else out["text"]

    def test_b19_a1_an_eml_text_attachment_with_a_declared_charset_is_decoded(self):
        att = self.eml_attachments(lambda m: m.add_attachment("привет".encode("koi8-r"), maintype="text",
                                                              subtype="plain", filename="a.txt",
                                                              params={"charset": "koi8-r"}))
        # the fallback chain would decode these bytes differently: only the declared charset gives this
        self.assertEqual(att, [{"filename": "a.txt", "payload": "привет"}])

    def test_b19_a2_an_eml_text_attachment_without_a_charset_is_decoded(self):
        att = self.eml_attachments(lambda m: m.add_attachment("café ü".encode(), maintype="text", subtype="plain",
                                                              filename="a.txt"))
        self.assertEqual(att, [{"filename": "a.txt", "payload": "café ü"}])

    def test_b19_a3_an_eml_binary_attachment_keeps_its_filename_with_an_empty_payload(self):
        def attach(m):
            m.add_attachment(B19_PDF, maintype="application", subtype="pdf", filename="a.pdf")
        self.assertEqual(self.eml_attachments(attach), [{"filename": "a.pdf", "payload": ""}])
        self.assertTrue(self.eml_attachments(attach, "text").endswith("a.pdf:\n"))

    def test_b19_a7_an_eml_message_attachment_has_an_empty_payload(self):
        from email.message import EmailMessage
        inner = EmailMessage()
        inner["Subject"] = "Inner"
        inner.set_content("inner body")
        att = self.eml_attachments(lambda m: m.add_attachment(inner))
        self.assertEqual([a["payload"] for a in att], [""])

    def test_b19_d1_an_empty_eml_body_is_an_empty_text(self):
        blob = (b"From: a@example.org\r\nSubject: S\r\nMIME-Version: 1.0\r\nContent-Type: text/plain; charset=utf-8\r\n"
                b"\r\n")
        row = self.parse("m.eml", blob)["json"][0]
        self.assertEqual((row["text"], row["text_html"], row["attachments"]), ("", "", []))

    # A4-A6, A8, M1-M3: .msg with an extract_msg.Message stand-in
    def msg(self, attachments=(), date=None):
        return SimpleNamespace(sender="a@example.org", to="b@example.org", cc=None, bcc=None, date=date, subject="S",
                               messageId=None, inReplyTo=None, body="Plain body", htmlBody=None,
                               attachments=list(attachments))

    def parse_msg(self, msg, output_format="json"):
        import extract_msg
        with mock.patch.object(extract_msg, "Message", lambda _blob: msg):
            return self.parse("m.msg", b"msg", output_format)

    def msg_attachments(self, *attachments, output_format="json"):
        out = self.parse_msg(self.msg(attachments), output_format)
        return out["json"][0]["attachments"] if output_format == "json" else out["text"]

    def test_b19_a4_a_msg_utf8_attachment_is_decoded(self):
        att = self.msg_attachments(SimpleNamespace(name="a.txt", data="café ü".encode()))
        self.assertEqual(att, [{"filename": "a.txt", "payload": "café ü"}])

    def test_b19_a5_a_msg_binary_attachment_keeps_its_filename_with_an_empty_payload(self):
        t = SimpleNamespace(name="a.pdf", data=B19_PDF)
        self.assertEqual(self.msg_attachments(t), [{"filename": "a.pdf", "payload": ""}])
        self.assertIn("a.pdf:\n", self.msg_attachments(t, output_format="text"))

    def test_b19_a6_a_msg_attachment_whose_data_is_not_bytes_has_an_empty_payload(self):
        import extract_msg
        # an embedded message's data is the message (an MSGFile); None only as a defensive stand-in
        embedded = extract_msg.Message.__new__(extract_msg.Message)
        att = self.msg_attachments(SimpleNamespace(name="inner.msg", data=embedded),
                                   SimpleNamespace(name="missing.bin", data=None))
        self.assertEqual(att, [{"filename": "inner.msg", "payload": ""}, {"filename": "missing.bin", "payload": ""}])

    def test_b19_a8_a_msg_web_attachment_keeps_its_filename_with_an_empty_payload(self):
        from extract_msg.attachments.web_att import WebAttachment
        # the real WebAttachment.data property (it raises NotImplementedError); only the name is a stand-in
        web = type("Web", (WebAttachment,), {"name": "cloud.pdf", "__init__": lambda self: None})()
        with self.assertRaises(NotImplementedError):
            web.data
        self.assertEqual(self.msg_attachments(web), [{"filename": "cloud.pdf", "payload": ""}])

    def test_b19_m1_a_msg_date_is_rfc_2822_through_pipeline_run(self):
        # File -> Parser (last) through the real Pipeline.run, its END callback included; stand-ins for the log
        # store, the blob, the image store and the task progress (no database)
        import importlib
        import extract_msg
        pl, pa = importlib.import_module("rag.flow.pipeline"), self.f.parser
        email = {"suffix": ["eml", "msg"], "fields": EMAIL_FIELDS, "output_format": "json"}
        dsl = {"components": {
            "File": {"obj": {"component_name": "File", "params": {}}, "downstream": ["Parser:0"], "upstream": []},
            "Parser:0": {"obj": {"component_name": "Parser", "params": {"setups": {"email": email}}},
                         "downstream": [], "upstream": ["File"]}}, "path": []}

        class Logs:
            def __init__(self):
                self.store = {}

            def get(self, key):
                return self.store.get(key)

            def set_obj(self, key, value, _exp=None):
                self.store[key] = json.dumps(value)
        progress, msg = [], self.msg(date=b19_date())
        with mock.patch.object(pl, "REDIS_CONN", Logs()), mock.patch.object(pl, "has_canceled", lambda _t: False), \
                mock.patch.object(pl.TaskService, "update_progress", lambda *a: progress.append(a)), \
                mock.patch.object(pa.FileService, "get_blob", lambda *_a: b"msg"), \
                mock.patch.object(pa.settings, "STORAGE_IMPL", SimpleNamespace(put=lambda *a, **k: None)), \
                mock.patch.object(extract_msg, "Message", lambda _blob: msg):
            pipeline = pl.Pipeline(dsl, tenant_id="t1", task_id="task1", flow_id="flow")
            out = run(pipeline.run(file=[{"name": "m.msg", "id": "f1", "created_by": "u1"}]))
        self.assertEqual((pipeline.error, progress, pipeline.path), ("", [], ["File", "Parser:0"]))
        self.assertEqual(out["json"][0]["date"], B19_DATE)
        self.assert_stock_json(out["json"])

    def test_b19_m2_a_msg_date_is_in_the_text_output(self):
        self.assertIn("date:%s\n" % B19_DATE, self.parse_msg(self.msg(date=b19_date()), "text")["text"])

    def test_b19_m3_a_msg_without_a_date_keeps_none(self):
        self.assertIsNone(self.parse_msg(self.msg(date=None))["json"][0]["date"])


class B16RaptorTests(LabCase):
    """Operator O10 2026-10-16: RAPTOR summaries and the live input count."""

    def summarizer(self, reply):
        embedded = []

        async def chat(system, history, gen_conf):
            return reply

        async def encode(txt):
            embedded.append(txt)
            return np.ones(4, dtype=np.float32)
        fake = SimpleNamespace(_check_task_canceled=lambda *a: None, _llm_model=SimpleNamespace(max_length=4096),
                               _max_token=256, _prompt="{cluster_content}", _chat=chat, _embedding_encode=encode,
                               _error_count=0, _max_errors=3)
        return fake, embedded

    def test_b16_a_summary_without_evidence_text_is_not_embedded(self):
        cls = self.f.raptor.RecursiveAbstractiveProcessing4TreeOrganizedRetrieval
        for reply in ("", "  \n", "<br>&nbsp;"):
            fake, embedded = self.summarizer(reply)
            self.assertIsNone(run(cls._summarize_texts(fake, ["alpha", "beta"])), reply)
            self.assertEqual((embedded, fake._error_count), ([], 0))
        fake, embedded = self.summarizer("Title\nRivers flood.")
        self.assertEqual(run(cls._summarize_texts(fake, ["alpha", "beta"]))[1], "Title\nRivers flood.")
        self.assertEqual(embedded, ["Title\nRivers flood."])

    def test_b16_the_live_raptor_input_counts_rows_without_evidence_text_apart(self):
        rs = self.f.raptor_service
        self.assertIs(self.f.executor.raptor_source_rows, rs.raptor_source_rows)
        seen, messages = {}, []

        class Retriever:
            def chunk_list(self, doc_id, tenant_id, kb_ids, max_count=1024, offset=0, fields=None,
                           sort_by_position=False, retrieve_all=False, exclude_fields=(), available_only=False):
                # Dealer.chunk_list's signature (search.py); RAPTOR asks for every available leaf (F-R-3)
                seen.update(fields=list(fields), retrieve_all=retrieve_all, available_only=available_only)
                return [{"id": "a", "content_with_weight": "Alpha.", "q_4_vec": [1.0] * 4},
                        {"id": "b", "content_with_weight": "<br>"},
                        {"id": "c", "content_with_weight": "Gamma."}]
        svc = rs.RaptorService.__new__(rs.RaptorService)
        svc._task_context = SimpleNamespace(tenant_id="t1", kb_id="kb1",
                                            progress_cb=lambda **k: messages.append(k.get("msg", "")))
        with mock.patch.object(self.f.settings, "retriever", Retriever(), create=True):
            chunks = svc._load_doc_chunks("d1", "q_4_vec")
        self.assertEqual([c[2] for c in chunks], ["a"])
        self.assertTrue({"question_kwd", "artifact_label"} <= set(seen["fields"]))
        self.assertEqual((seen["retrieve_all"], seen["available_only"]), (True, True))
        self.assertTrue(any("1 chunks without evidence text" in m for m in messages), messages)
        self.assertTrue(any("Skipped 1 chunks without vector field" in m for m in messages), messages)


class ClassBTests(unittest.TestCase):
    """C0 class (b): the constructions that make a chunk row's content carry evidence text."""

    def su(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("fq21b_su_b", HERE / "vendor/common/string_utils.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_json_content_always_has_evidence_text(self):
        su = self.su()
        for value in ({}, [], "", {"a": "<br>"}, {"a": "&nbsp;"}, [{"b": " "}], None):
            self.assertTrue(su.has_evidence_text(None, json.dumps(value, ensure_ascii=False)), value)
            self.assertTrue(su.has_evidence_text([], json.dumps(value)), value)

    def test_join_member_ocr_is_empty_or_has_evidence_text(self):
        if not LAB_RUNTIME:
            self.skipTest("the vendored fork imports only in the lab runtime")
        f = fork()
        join = f.artifact_enrichment._join_member_ocr
        by_id = {"a": {"content_with_weight": "<td>&nbsp;</td>"}, "b": {"content_with_weight": "Real-"},
                 "c": {"content_with_weight": "text"}}
        self.assertEqual(join(["a"], by_id), "")
        self.assertTrue(f.string_utils.has_evidence_text(None, join(["a", "b", "c"], by_id)))


if __name__ == "__main__":
    unittest.main()
