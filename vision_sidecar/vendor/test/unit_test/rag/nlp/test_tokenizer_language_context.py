#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""Invariant 181 (F-Q-15): the tokenizer's stemming language is per context, not per process."""

import asyncio
import contextvars
import threading

import common.settings  # noqa: F401
from common.misc_utils import thread_pool_exec
from rag.nlp import rag_tokenizer
from rag.utils import dataset_language

tok = rag_tokenizer.tokenizer


def test_a_language_set_in_one_context_does_not_leak_into_another():
    seen = {}

    def german():
        tok.set_language("German")
        seen["german"] = tok.stemmer.stem("kindern")

    contextvars.copy_context().run(german)
    seen["outside"] = tok.stemmer.stem("running")
    assert seen == {"german": "kind", "outside": "run"}


def test_concurrent_threads_keep_their_own_language():
    barrier = threading.Barrier(2)
    results = {}

    def worker(language, word):
        def run():
            tok.set_language(language)
            barrier.wait()  # both languages are set before either stems
            results[language] = tok.stemmer.stem(word)
        contextvars.copy_context().run(run)

    threads = [threading.Thread(target=worker, args=("German", "kindern")),
               threading.Thread(target=worker, args=("English", "running"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == {"German": "kind", "English": "run"}


def test_a_language_without_a_stemmer_resets_to_english():
    def run():
        tok.set_language("German")
        tok.set_language("Chinese")
        return tok.stemmer.stem("running"), tok._use_lemmatizer

    assert contextvars.copy_context().run(run) == ("run", True)


def test_language_scope_restores_the_previous_language():
    def run():
        tok.set_language("German")
        with tok.language_scope("English"):
            inner = tok.stemmer.stem("running")
        return inner, tok.stemmer.stem("kindern")

    assert contextvars.copy_context().run(run) == ("run", "kind")


def test_thread_pool_exec_workers_see_the_callers_language():
    async def main():
        tok.set_language("German")
        return await thread_pool_exec(lambda: tok.stemmer.stem("kindern"))

    assert contextvars.copy_context().run(asyncio.run, main()) == "kind"


def test_payload_language_uses_the_points_dataset(monkeypatch):
    from types import SimpleNamespace

    from api.db.services import knowledgebase_service

    monkeypatch.setattr(dataset_language, "_LANGUAGES", {})
    monkeypatch.setattr(knowledgebase_service.KnowledgebaseService, "get_by_id",
                        lambda kb_id: (True, SimpleNamespace(language="German")))

    def run():
        with dataset_language.payload_language({"kb_id": "kb-de"}):
            inside = tok.stemmer.stem("kindern")
        return inside, tok.stemmer.stem("running")

    assert contextvars.copy_context().run(run) == ("kind", "run")


def test_chunk_api_writes_tokenise_in_the_dataset_language():
    # Read as text: chunk_api's route module is heavy to import in this unit tree.
    from pathlib import Path

    source = (Path(__file__).resolve().parents[4] / "api/apps/restful_apis/chunk_api.py").read_text()
    for handler in ("async def add_chunk(", "async def update_chunk("):
        body = source[source.index(handler):]
        body = body[:body.index("\n@manager.route")] if "\n@manager.route" in body else body
        assert body.index('rag_tokenizer.tokenizer.set_language(getattr(chunk_kb, "language", None))') < body.index("rag_tokenizer.tokenize("), handler


def test_task_handler_sets_the_task_language_first():
    # Read as text: importing task_handler pulls in umap/TensorFlow warnings this unit tree treats as errors.
    from pathlib import Path

    source = (Path(__file__).resolve().parents[4] / "rag/svr/task_executor_refactor/task_handler.py").read_text()
    handle = source[source.index("    async def handle(self) -> None:"):]
    assert handle.index("rag_tokenizer.tokenizer.set_language(ctx.language)") < handle.index('if task_type == "memory"')
