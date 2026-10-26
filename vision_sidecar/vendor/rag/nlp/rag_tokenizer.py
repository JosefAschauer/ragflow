#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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

import contextlib
import contextvars
import logging
import threading

import infinity.rag_tokenizer
from nltk.stem import SnowballStemmer

# Fork (F-Q-15): the stemming language is per context, not per process. Upstream keeps
# it on the module singleton, so concurrent tasks (and a task's titles, its Qdrant
# text-lexical vectors and every query) used whatever language some other caller set
# last. A ContextVar isolates asyncio tasks and requests; thread_pool_exec copies the
# context into its worker, so a task's chunking threads see the task's language.
# None = the English default (stemmer + WordNet lemmatizer).
_LANGUAGE_STATE: contextvars.ContextVar = contextvars.ContextVar("rag_tokenizer_language_state", default=None)
_STEMMERS: dict[str, SnowballStemmer] = {}
_STEMMERS_LOCK = threading.Lock()


def _snowball_stemmer(language: str) -> SnowballStemmer:
    with _STEMMERS_LOCK:
        stemmer = _STEMMERS.get(language)
        if stemmer is None:
            stemmer = _STEMMERS[language] = SnowballStemmer(language)
        return stemmer


class RagTokenizer(infinity.rag_tokenizer.RagTokenizer):
    @property
    def stemmer(self):
        state = _LANGUAGE_STATE.get()
        return state[0] if state else self._english_stemmer

    @stemmer.setter
    def stemmer(self, value):
        # Only the upstream __init__ assigns it: that is the English default.
        self._english_stemmer = value

    @property
    def _use_lemmatizer(self):
        state = _LANGUAGE_STATE.get()
        return state[1] if state else True

    @_use_lemmatizer.setter
    def _use_lemmatizer(self, value):
        # Upstream __init__ sets True for English; the per-context state decides after that.
        pass

    def set_language(self, language: str | None):
        """Set the stemming language for the current context (task, request or thread).

        A language without a Snowball stemmer (Chinese, Japanese, ...) resets to the
        English default instead of keeping whatever was set before.
        """
        snowball = infinity.rag_tokenizer._SNOWBALL_LANGUAGE_MAP.get((language or "").strip().lower())
        if snowball is None or snowball == "english":
            _LANGUAGE_STATE.set(None)
        else:
            _LANGUAGE_STATE.set((_snowball_stemmer(snowball), False))
        logging.debug("Tokenizer language for this context: %s (Snowball: %s)", language, snowball or "english")

    @contextlib.contextmanager
    def language_scope(self, language: str | None):
        """set_language for a block only; the previous language is restored afterwards."""
        token = _LANGUAGE_STATE.set(_LANGUAGE_STATE.get())
        try:
            self.set_language(language)
            yield
        finally:
            _LANGUAGE_STATE.reset(token)

    def tokenize(self, line: str) -> str:
        from common import settings  # moved from the top of the file to avoid circular import

        if settings.DOC_ENGINE_INFINITY:
            return line
        else:
            return super().tokenize(line)

    def fine_grained_tokenize(self, tks: str) -> str:
        from common import settings  # moved from the top of the file to avoid circular import

        if settings.DOC_ENGINE_INFINITY:
            return tks
        else:
            return super().fine_grained_tokenize(tks)


def is_chinese(s):
    return infinity.rag_tokenizer.is_chinese(s)


def is_number(s):
    return infinity.rag_tokenizer.is_number(s)


def is_alphabet(s):
    return infinity.rag_tokenizer.is_alphabet(s)


def naive_qie(txt):
    return infinity.rag_tokenizer.naive_qie(txt)


tokenizer = RagTokenizer()
tokenize = tokenizer.tokenize
fine_grained_tokenize = tokenizer.fine_grained_tokenize
tag = tokenizer.tag
freq = tokenizer.freq
tradi2simp = tokenizer._tradi2simp
strQ2B = tokenizer._strQ2B
