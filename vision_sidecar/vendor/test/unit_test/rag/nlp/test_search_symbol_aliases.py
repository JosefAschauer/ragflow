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
"""Pins the equal-weight symbol-alias augmentation (Dealer._augment_symbol_aliases).

ES-family engines apply a fractional minimum_should_match over ALL top-level
query_string clauses, so appending alias clauses raises the absolute match
floor and can drop documents that match only the user's original terms
(verified on ES 9.2.2). The augmentation must therefore (a) freeze a
fractional floor at its pre-augmentation absolute value and (b) append each
concept's aliases as ONE parenthesized group.
"""
from types import SimpleNamespace

import rag.utils.symbol_lexicon as symbol_lexicon_mod
from rag.nlp.search import Dealer


def test_top_level_clause_count():
    # Real FulltextQueryer shape: per-token groups + quoted bigram phrases.
    text = '(govern^0.2 "regul"^0.05) (vessel^0.2) "govern vessel"^0.4 headach^0.2'
    assert Dealer._top_level_clause_count(text) == 4
    assert Dealer._top_level_clause_count("alpha beta gamma") == 3
    assert Dealer._top_level_clause_count("") == 0
    assert Dealer._top_level_clause_count('"one two three"') == 1


def _augment(monkeypatch, matching_text, extra_options, pairs):
    dealer = Dealer.__new__(Dealer)  # no dataStore needed for this method
    monkeypatch.setattr(
        symbol_lexicon_mod, "get_symbol_lexicon",
        lambda: SimpleNamespace(query_concept_aliases=lambda q, d: pairs),
    )
    expr = SimpleNamespace(matching_text=matching_text, extra_options=extra_options)
    return dealer._augment_symbol_aliases(expr, "q", {"tcm"})


def test_fractional_min_match_is_frozen_at_original_absolute_floor(monkeypatch):
    expr = _augment(
        monkeypatch,
        "alpha beta gamma delta epsilon zeta",  # 6 clauses, 30% -> floor 1
        {"minimum_should_match": 0.3, "original_query": "q"},
        [("alpha", ["a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8"])],
    )
    # Floor stays the pre-augmentation absolute value, aliases become 1 group.
    assert expr.extra_options["minimum_should_match"] == 1
    assert expr.matching_text.count("(") == 1
    assert "a1^" in expr.matching_text and "a8^" in expr.matching_text


def test_absolute_min_match_is_left_alone(monkeypatch):
    expr = _augment(
        monkeypatch,
        "alpha beta",
        {"minimum_should_match": 3, "original_query": "q"},
        [("alpha", ["a1"])],
    )
    assert expr.extra_options["minimum_should_match"] == 3


def test_no_min_match_key_stays_absent(monkeypatch):
    expr = _augment(monkeypatch, "alpha beta", {"original_query": "q"}, [("alpha", ["a1"])])
    assert "minimum_should_match" not in expr.extra_options
    assert "a1^" in expr.matching_text


def test_multi_word_alias_is_quoted_inside_group(monkeypatch):
    expr = _augment(
        monkeypatch,
        "alpha",
        {"minimum_should_match": 0.3},
        [("alpha", ["du mai", "督脉"])],
    )
    assert '"du mai"^' in expr.matching_text
    assert expr.matching_text.count("(") == 1


def test_alias_groups_are_structured_without_leaking_into_native_backend_options(monkeypatch):
    expr = _augment(
        monkeypatch,
        "alpha",
        {"original_query": "q"},
        [("alpha", ["du mai", "督脉", "du mai"]), ("beta", ["督脉"])],
    )

    assert expr.symbol_alias_groups == [["alpha", "du mai", "督脉"], ["beta", "督脉"]]
    assert "symbol_alias_groups" not in expr.extra_options
