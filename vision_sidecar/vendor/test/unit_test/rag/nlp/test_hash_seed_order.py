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
"""Invariant 174 (PB-2, RC-1): retrieval and citation output must not depend on
the process hash seed.

- WordNet synonyms were collected in a set and cut to the top 8, so which
  synonyms expanded a query changed between processes.
- Highlight keywords were a set; get_highlight marks them in iteration order,
  so overlapping keywords nested differently between processes.
- insert_citations kept 4 of the tied chunks via list(set(...))[:4].

The seed checks run the code in child interpreters under fixed PYTHONHASHSEED
values, so a set-ordered regression fails deterministically."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
QUESTION = "give herbal treatment for sinus pain with herb tea"
TOKENS = ["break", "establish", "give", "herbal", "light", "make", "run", "set", "take"]

PRELUDE = r"""
import asyncio, json, sys
sys.path.insert(0, %r)
import common.settings  # resolves the settings/redis import cycle first
from unittest import mock
import numpy as np
from common import settings
from rag.nlp import search, synonym
""" % str(REPO_ROOT)

KEYWORDS = r"""
class Store:
    def __init__(self):
        self.keywords = None
    def search(self, *args, **kwargs):
        return {"hits": {"total": {"value": 1, "relation": "eq", "scope": "exact"}, "hits": []}}
    def get_total(self, res):
        return 1
    def get_doc_ids(self, res):
        return []
    def get_highlight(self, res, keywords, field):
        self.keywords = list(keywords)
        return {}
    def get_aggregation(self, res, field):
        return []
    def get_fields(self, res, fields):
        return {}

def recorded_keywords(question):
    store = Store()
    dealer = search.Dealer(store)
    with mock.patch.object(settings, "DOC_ENGINE_QDRANT", False):
        asyncio.run(dealer.search({"question": question}, ["idx"], ["kb"], None, highlight=True))
    return store.keywords
"""

CITATIONS = r"""
class Embd:
    def encode(self, texts):
        return [[1.0, 0.0] for _ in texts], 0

def cited(n_chunks):
    dealer = object.__new__(search.Dealer)
    qryr = mock.MagicMock()
    qryr.rmWWW.side_effect = lambda t: t
    # every chunk ties at the maximum similarity
    qryr.hybrid_similarity.side_effect = lambda a, v, at, ct, tw, vw: (np.ones(len(v)), np.ones(len(v)), np.ones(len(v)))
    dealer.qryr = qryr
    chunks = ["chunk number %d about herbs" % i for i in range(n_chunks)]
    answer, _ = dealer.insert_citations("Herbs are used for sinus pain.", chunks, [[1.0, 0.0]] * n_chunks, Embd())
    return answer
"""


def child(seed, body):
    """Runs body in a fresh interpreter under PYTHONHASHSEED=seed; the last stdout line is its JSON result."""
    env = dict(os.environ, PYTHONHASHSEED=str(seed))
    done = subprocess.run([sys.executable, "-B", "-c", PRELUDE + KEYWORDS + CITATIONS + body],
                          capture_output=True, timeout=600, cwd=str(REPO_ROOT), env=env)
    if done.returncode != 0:
        raise AssertionError(done.stderr.decode(errors="replace")[-3000:])
    return json.loads(done.stdout.decode().strip().splitlines()[-1])


def wordnet_order(token, topn=8):
    """The expected lookup, computed from wordnet.synsets order directly (not through Dealer.lookup)."""
    from nltk.corpus import wordnet

    heads = []
    for syn in wordnet.synsets(token):
        head = syn.name().split(".")[0].replace("_", " ")
        if head != token and head not in heads:
            heads.append(head)
    return heads[:topn]


@pytest.fixture(scope="module")
def seeds():
    body = ("print(json.dumps({'lookup': {t: synonym.Dealer(None).lookup(t) for t in %r}, "
            "'keywords': recorded_keywords(%r), 'cited': cited(7)}))\n" % (TOKENS, QUESTION))
    return [child(seed, body) for seed in (1, 2, 3)]


def test_synonym_lookup_is_the_same_under_three_hash_seeds(seeds):
    assert seeds[0]["lookup"] == seeds[1]["lookup"] == seeds[2]["lookup"]


def test_synonym_lookup_follows_wordnet_sense_order(seeds):
    for token in TOKENS:
        assert seeds[0]["lookup"][token] == wordnet_order(token), token
        assert token not in seeds[0]["lookup"][token]


def test_dictionary_hits_keep_file_order():
    from rag.nlp import synonym

    dealer = synonym.Dealer(None)
    dealer.dictionary = {"zeta": ["omega", "alpha", "mu"]}
    assert dealer.lookup("zeta", topn=2) == ["omega", "alpha"]


def test_highlight_keywords_are_the_same_under_three_hash_seeds(seeds):
    keywords = seeds[0]["keywords"]
    assert keywords == seeds[1]["keywords"] == seeds[2]["keywords"]
    assert "give" in keywords


def test_insert_citations_keeps_the_first_four_tied_chunks(seeds):
    for result in seeds:
        assert re.findall(r"\[ID:(\d+)\]", result["cited"]) == ["0", "1", "2", "3"]
