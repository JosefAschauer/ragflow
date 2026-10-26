"""Index mode's tokenizer language adapter (Gate SV-a, L13).

The fork's tokenizer language is process state: its parser sets it per task while chunking
(chunk_builder.py:111 -> rag/app/naive.py tokenize*(..., language=lang) -> rag/nlp/__init__.py:427, 1123) and
nothing on the embed, insert or TOC path sets it again. Lab index mode runs in a fresh process after
canonical mode chunked the range in another one; `canonical_index.set_task_language` sets the task's
language once before `embed_chunks`, so both writers that tokenise there follow it: the text sparse vector
(`EmbeddingUtils.attach_sparse_vectors`, `sparse_source_text`) and the insert's `text_lexical` vector
(`_make_point` -> `build_text_lexical_vector`, which re-tokenises the stored `*_tks` fields).

The unit tier pins the setters statically. The LAB_RUNTIME tier runs the real vendored index path on German
rows: a fixture process tokenises them with the fork's own `rag.nlp.tokenize(..., language="German")` (what
canonical mode stores) and encodes the expected vectors under German and English; a second, fresh process runs
`index()` on those rows with only the store, the gateway and the embedding model stood in, and reads the
vectors the fork's own `_make_point` builds for the insert. The tokenizer stems only ASCII tokens, so the
words are ASCII German words whose German stems differ from the English stemmer's (`-nisse` and `unserer`
re-stem differently, which is what `text_lexical` sees). `title_tks` stays English: naive.py:1182 tokenises
it before the first setter (F-Q-15), and the fixture does the same.

The attach runs on the real path: index() sets the request's text sparse triple for the whole call (Gate SV-c),
so `get_sparse_embedding_model` selects `TokenSparseEmbeddingModel` (2**32 space) itself.
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

from test_canonical_index import request
from test_canonical_index_vision import HERE, LAB_RUNTIME, run_index

VENDOR = Path(HERE) / "vendor"
GOLDEN = Path(HERE) / "testdata" / "go_toc_index_request.json"
SETTER = re.compile(r"\bset_language\(")
# Every set_language call in the vendored fork (e2261192e): the parsers' own (rag/app, rag/nlp), the tokenizer's
# language scope (rag_tokenizer.py), and since F-Q-15 the query's dataset language (search.py
# Dealer._set_query_language), the chunk routes (chunk_api.py, not run by any lab mode), TaskHandler.handle
# (task_handler.py) and the legacy executor's, which production does not run (TE_RUN_MODE unset -> "0").
VENDOR_SETTERS = {"api/apps/restful_apis/chunk_api.py": 2, "rag/app/qa.py": 1, "rag/app/resume.py": 1,
                  "rag/app/tag.py": 1, "rag/nlp/__init__.py": 2, "rag/nlp/rag_tokenizer.py": 2, "rag/nlp/search.py": 2,
                  "rag/svr/task_executor.py": 4, "rag/svr/task_executor_refactor/task_handler.py": 1}
NAME = "Heilpflanzen-Bericht.pdf"
TEXTS = ("Die Ergebnisse unserer Untersuchungen: Kenntnisse und Erlebnisse der Kinder mit Pflanzen.",
         "Geheimnisse und Hindernisse der Behandlungen wurden in Zeugnisse geschrieben.")
# A probe tokenised at the moments that matter, in each language.
PROBE = "Kinder Ergebnisse"
PROBE_TOKENS = {"German": "kind ergebnis", "English": "kinder ergebniss"}

COMMON = r"""
import asyncio, copy, json, os, sys
ARGS = list(sys.argv)  # the fork loader resets sys.argv
sys.path.insert(0, ARGS[1])
import canonical as c, canonical_bootstrap as b, canonical_index as ci
b.isolate("index")
CFG = json.loads(ARGS[2])
modules = b.load_index_modules()
from rag.nlp import rag_tokenizer
from rag.utils.sparse_vector import TokenSparseEmbeddingModel, sparse_source_text
from rag.utils.text_lexical import build_text_lexical_vector

def plain(vector):
    if isinstance(vector, dict):
        return {"indices": list(vector["indices"]), "values": list(vector.get("values") or [])}
    return {"indices": list(vector.indices), "values": list(vector.values or [])}
"""

# The fork's own parser helper, as canonical mode runs it for a German task: title first (no setter yet),
# then rag.nlp.tokenize(..., language="German"). Then the expected vectors of each row in each language.
FIXTURE = COMMON + r"""
import re
from rag.nlp import tokenize
rows = []
for i, text in enumerate(CFG["texts"]):
    d = {"docnm_kwd": CFG["name"], "title_tks": rag_tokenizer.tokenize(re.sub(r"\.[a-zA-Z]+$", "", CFG["name"]))}
    d["title_sm_tks"] = rag_tokenizer.fine_grained_tokenize(d["title_tks"])
    tokenize(d, text, False, language="German")
    rows.append(d)
expected = {}
for language in ("German", "English"):
    rag_tokenizer.tokenizer.set_language(language)
    expected[language] = [{"sparse": plain(TokenSparseEmbeddingModel()._encode_text(sparse_source_text(row))),
                           "text_lexical": plain(build_text_lexical_vector(row))} for row in rows]
print("RESULT:" + json.dumps({"rows": rows, "expected": expected}))
"""

# A fresh index process: index() once per run, in order, on the real fork. Stand-ins: the embedding model
# (fixed dense vectors), the gateway, and the store (whose insert builds the fork's own points).
INDEX = COMMON + r"""
import numpy as np
from rag.svr.task_executor_refactor import embedding_service
LOADED_STATE = rag_tokenizer.tokenize(CFG["probe"])

class Bundle:
    max_length = 8192
    def __init__(self, *args, **kwargs):
        pass
    def encode(self, texts):
        return np.array([[0.5, 0.25, 0.125, 0.0625]] * len(texts)), 3 * len(texts)
modules["llm_service"].LLMBundle = Bundle

LOG = {}
real_embed = embedding_service.EmbeddingService.embed_chunks
async def embed_chunks(self, chunks, model, parser_config):
    LOG["at_embed"] = rag_tokenizer.tokenize(CFG["probe"])
    return await real_embed(self, chunks, model, parser_config)
embedding_service.EmbeddingService.embed_chunks = embed_chunks

wire = ci.qdrant_connection("http://gateway:8080")
class Conn:
    def create_idx(self, *args):
        pass
    def insert(self, chunks, index_name, kb_id, refresh="wait_for"):
        LOG["at_insert"] = rag_tokenizer.tokenize(CFG["probe"])
        for chunk in chunks:
            point = wire._make_point(index_name, chunk, kb_id, include_text_lexical=True)[2]
            LOG["points"][chunk["id"]] = {"sparse": plain(point.vector["sparse"]),
                                          "text_lexical": plain(point.vector["text_lexical"])}
        return []

class Gw:
    def __init__(self, base):
        self.ids = None
    def document_status(self):
        return "1"
    def chunk_ids(self, task_id):
        return self.ids
    def set_chunk_ids(self, task_id, ids):
        self.ids = ids
    def __getattr__(self, name):
        def call(*a, **k):
            raise AssertionError("unexpected gateway call " + name)
        return call

ci.Gateway = Gw
ci.qdrant_connection = lambda url: Conn()
ci.model_key = lambda: ""
from api.db.services.tenant_llm_service import TenantLLMService
MODEL_INSTANCE = TenantLLMService.__dict__["model_instance"]

def one(spec):
    # one index() per process in production; the adapters unwrap the constructor once
    TenantLLMService.model_instance = MODEL_INSTANCE
    LOG.clear()
    LOG["points"] = {}
    parsed, _ = ci.read_index_request(json.dumps(spec["request"]).encode())
    error = None
    try:
        asyncio.run(ci.index(parsed, None))
    except BaseException as caught:
        error = [type(caught).__name__, str(caught)]
    return {"name": spec["name"], "error": error, "log": copy.deepcopy(LOG)}

print("RESULT:" + json.dumps({"loaded": LOADED_STATE, "runs": [one(spec) for spec in CFG["runs"]]}))
"""


def run_child(script, config, timeout=900):
    process = subprocess.run([sys.executable, "-B", "-c", script, HERE, json.dumps(config)], capture_output=True,
                             timeout=timeout)
    line = next((l for l in process.stdout.decode().splitlines() if l.startswith("RESULT:")), None)
    if line is None:
        raise AssertionError("no result (rc=%s): %s" % (process.returncode, process.stderr.decode()[-3000:]))
    return json.loads(line[len("RESULT:"):])


def index_request(rows, language):
    """The Go runner's index request for one range without vision and without TOC, with the German rows."""
    request = json.loads(GOLDEN.read_text(encoding="utf-8"))
    request["chat_model_config"] = None
    task, scope = request["task"], request["scope"]
    task.update(name=NAME, parser_config={}, kb_parser_config={})
    if language is None:
        task.pop("language")
    else:
        task["language"] = language
    chunks = []
    for i, row in enumerate(rows):
        chunk = dict(row, id="%016x" % (0x5a0 + i), doc_id=scope["doc_id"], kb_id=scope["kb_id"], page_num_int=[i + 1],
                     position_int=[[i + 1, 10, 200, 10, 60]], top_int=[10], chunk_order_int=i)
        chunks.append(chunk)
    request["chunks"] = chunks
    return request


def token_index(token, digest_size):
    value = int.from_bytes(hashlib.blake2b(token.encode(), digest_size=digest_size).digest(), "big")
    return value % 2 ** 32


class SetterTests(unittest.TestCase):
    """N2/N3: the sidecar sets the task language where the fork's TaskHandler.handle does (index mode's adapter,
    chunk mode's build); the query path's setter is the vendored fork's own (F-Q-15)."""

    def test_the_task_setters_are_index_mode_and_chunk_mode(self):
        counts = {p.name: len(SETTER.findall(p.read_text(encoding="utf-8"))) for p in Path(HERE).glob("*.py")
                  if not p.name.startswith("test_")}
        self.assertEqual({name: n for name, n in counts.items() if n}, {"canonical_index.py": 1,
                                                                        "canonical_bootstrap.py": 1})
        self.assertIn("rag_tokenizer.tokenizer.set_language(ctx.language)",
                      (Path(HERE) / "canonical_index.py").read_text(encoding="utf-8"))
        self.assertIn("rag_tokenizer.tokenizer.set_language(context.language)",
                      (Path(HERE) / "canonical_bootstrap.py").read_text(encoding="utf-8"))

    def test_the_task_language_is_set_once_before_embedding(self):
        # The stub fork (test_canonical_index_vision) records each set_language with the events before it.
        req = request()
        req["task"]["language"] = "German"
        log, _, _, error, _ = run_index(req, None)
        self.assertIsNone(error)
        self.assertEqual(log.seen["languages"], [("German", [])])
        self.assertEqual(log.events[0], "embed")

    def test_an_empty_range_sets_no_language(self):
        # The fork embeds nothing for a range without chunks, and index mode returns before the adapter.
        req = request()
        req["chunks"] = []
        log, _, outcome, error, _ = run_index(req, None)
        self.assertIsNone(error)
        self.assertEqual((outcome["chunk_count"], log.seen.get("languages")), (0, None))

    def test_the_vendored_setters_are_the_forks_known_ones(self):
        found = {}
        for path in VENDOR.rglob("*.py"):
            rel = path.relative_to(VENDOR).as_posix()
            if rel.startswith("test/"):
                continue
            n = len(SETTER.findall(path.read_text(encoding="utf-8", errors="replace")))
            if n:
                found[rel] = n
        self.assertEqual(found, VENDOR_SETTERS)

    def test_the_refactored_executor_tokenises_with_a_language_only_in_artifact_enrichment(self):
        # rag.nlp.tokenize and its tokenize_* helpers set the language (rag/nlp/__init__.py:427); the
        # refactored executor calls them only in artifact enrichment, a task type of its own that index mode
        # does not run. Bare and `nlp.`-qualified calls count; rag_tokenizer.tokenize (no setter) does not.
        callers = sorted(p.name for p in (VENDOR / "rag/svr/task_executor_refactor").glob("*.py")
                         if re.search(r"(?:(?<![\w.])|(?<=nlp\.))tokenize(?:_\w+)?\(",
                                      p.read_text(encoding="utf-8")))
        self.assertEqual(callers, ["artifact_enrichment.py"])


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class LanguageAdapterTests(unittest.TestCase):
    """One fixture process and one fresh index process for the class; runs in order: an unsupported
    language first (fresh state), then German, then a task without a language."""

    @classmethod
    def setUpClass(cls):
        fixture = run_child(FIXTURE, {"name": NAME, "texts": list(TEXTS)})
        cls.rows, cls.expected = fixture["rows"], fixture["expected"]
        runs = [{"name": "chinese", "request": index_request(cls.rows, "Chinese")},
                {"name": "german", "request": index_request(cls.rows, "German")},
                {"name": "absent", "request": index_request(cls.rows, None)}]
        result = run_child(INDEX, {"probe": PROBE, "runs": runs})
        cls.loaded = result["loaded"]
        cls.runs = {run["name"]: run for run in result["runs"]}
        cls.ids = [chunk["id"] for chunk in runs[0]["request"]["chunks"]]

    def vectors(self, run, name):
        self.assertIsNone(self.runs[run]["error"])
        points = self.runs[run]["log"]["points"]
        self.assertEqual(sorted(points), sorted(self.ids))
        return [points[i][name] for i in self.ids]

    def test_the_fixture_is_german_and_its_vectors_differ_by_language(self):
        self.assertEqual(self.rows[0]["content_ltks"].split()[:3], ["die", "ergebnis", "uns"])
        self.assertEqual(self.rows[0]["title_tks"], "heilpflanzen bericht")
        for name in ("sparse", "text_lexical"):
            for de, en in zip(self.expected["German"], self.expected["English"]):
                self.assertNotEqual(de[name], en[name], name)
        # The differences are the stems: `kind` (German) vs `kinder` (English) for sparse; text_lexical
        # re-tokenises the stored German stems, where `ergebnis`/`kenntnis` and `uns` re-stem in English.
        sparse_de = set(self.expected["German"][0]["sparse"]["indices"])
        sparse_en = set(self.expected["English"][0]["sparse"]["indices"])
        self.assertIn(token_index("kind", 8), sparse_de - sparse_en)
        self.assertIn(token_index("kinder", 8), sparse_en - sparse_de)
        lexical_de = set(self.expected["German"][0]["text_lexical"]["indices"])
        lexical_en = set(self.expected["English"][0]["text_lexical"]["indices"])
        for de, en in (("ergebnis", "ergebni"), ("kenntnis", "kenntni"), ("uns", "un")):
            self.assertIn(token_index(de, 4), lexical_de - lexical_en)
            self.assertIn(token_index(en, 4), lexical_en - lexical_de)

    def test_a_fresh_index_process_is_english(self):
        self.assertEqual(self.loaded, PROBE_TOKENS["English"])

    def test_the_language_is_set_before_embedding(self):
        self.assertEqual(self.runs["german"]["log"]["at_embed"], PROBE_TOKENS["German"])
        self.assertEqual(self.runs["german"]["log"]["at_insert"], PROBE_TOKENS["German"])

    def test_sparse_follows_the_task_language(self):
        self.assertEqual(self.vectors("german", "sparse"), [e["sparse"] for e in self.expected["German"]])

    def test_text_lexical_follows_the_task_language(self):
        self.assertEqual(self.vectors("german", "text_lexical"), [e["text_lexical"] for e in self.expected["German"]])

    def test_an_unsupported_language_tokenises_in_english(self):
        self.assertEqual(self.runs["chinese"]["log"]["at_embed"], PROBE_TOKENS["English"])
        for name in ("sparse", "text_lexical"):
            self.assertEqual(self.vectors("chinese", name), [e[name] for e in self.expected["English"]])

    def test_an_absent_language_resets_to_english_as_the_fork(self):
        # TaskContext.language defaults to "Chinese", which has no stemmer: since F-Q-15 set_language resets the
        # task's language to the English default, so the previous task's German does not leak.
        self.assertEqual(self.runs["absent"]["log"]["at_embed"], PROBE_TOKENS["English"])
        for name in ("sparse", "text_lexical"):
            self.assertEqual(self.vectors("absent", name), [e[name] for e in self.expected["English"]])


CHUNK = r"""
import asyncio, json, sys
ARGS = list(sys.argv)
sys.path.insert(0, ARGS[1])
import canonical as c, canonical_bootstrap as b
CFG = json.loads(ARGS[2])
b.isolate()
build, _ = b.load_chunk_service(CFG["request"], c.Closed(), c.Closed(), lambda *args, **kwargs: None)
from rag.nlp import rag_tokenizer
from rag.svr.task_executor_refactor import chunk_service
seen = {}
async def build_chunks(self, binary):
    # rag/app/naive.py:1182 tokenises the title first, in the task's language.
    seen["title_tks"] = rag_tokenizer.tokenize(CFG["probe"])
    return []
chunk_service.ChunkService.build_chunks = build_chunks
with b.build_recording_context():  # as canonical.compute runs it
    asyncio.run(build(b""))
print("RESULT:" + json.dumps(seen))
"""


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class ChunkModeLanguageTests(unittest.TestCase):
    """M4: chunk mode sets the task language before build_chunks, as the fork's TaskHandler.handle does
    (task_handler.py:218-220), so a German task's title tokens are German stems."""

    def test_chunk_mode_tokenises_the_title_in_the_task_language(self):
        from test_canonical import fixture
        for language, probe in (("German", PROBE_TOKENS["German"]), ("English", PROBE_TOKENS["English"])):
            with self.subTest(language=language):
                request = fixture()
                request["task"]["language"] = language
                self.assertEqual(run_child(CHUNK, {"request": request, "probe": PROBE})["title_tks"], probe)


if __name__ == "__main__":
    unittest.main()
