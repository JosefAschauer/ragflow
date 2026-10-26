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
"""A dataset's language for tokenisation outside an ingestion task (F-Q-15).

Ingestion sets the tokenizer language once per task (TaskHandler.handle). Code
that rebuilds token-derived vectors for stored points of many datasets (the
text-lexical and text-sparse migrations, the heading-prefix reconcile) has no
task, so it looks up each point's dataset language here and tokenises inside
``rag_tokenizer.tokenizer.language_scope``.
"""

from __future__ import annotations

import contextlib

from rag.nlp import rag_tokenizer

_LANGUAGES: dict[str, str | None] = {}


def dataset_language(kb_id: str | None) -> str | None:
    """The dataset's ``language`` column, cached per process (a migration run)."""
    if not kb_id:
        return None
    if kb_id not in _LANGUAGES:
        from api.db.services.knowledgebase_service import KnowledgebaseService

        found, kb = KnowledgebaseService.get_by_id(kb_id)
        _LANGUAGES[kb_id] = (getattr(kb, "language", None) or None) if found else None
    return _LANGUAGES[kb_id]


@contextlib.contextmanager
def payload_language(payload: dict | None):
    """Tokenise in the language of the dataset a stored point belongs to."""
    with rag_tokenizer.tokenizer.language_scope(dataset_language((payload or {}).get("kb_id"))):
        yield
