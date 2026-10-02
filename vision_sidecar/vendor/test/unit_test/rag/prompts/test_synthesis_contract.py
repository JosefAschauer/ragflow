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
"""Pins the requested-synthesis contract (2026-07-13).

The user's corpora must support COMPOSING new artifacts (a new herbal
formula, a combined diagnosis) from corpus evidence when explicitly asked.
Two prompt legs make that safe: the answer contract permits labeled,
per-component-cited construction, and the faithfulness checker judges the
building blocks instead of rejecting the composition as bridging. An
upstream prompt overwrite in a rebase would silently revert either leg —
these tests fail if the clauses disappear.
"""
from rag.prompts.template import load_prompt


def test_answer_contract_permits_labeled_requested_synthesis():
    text = load_prompt("answer_contract_suffix")
    assert "Requested synthesis is the one exception to strict grounding" in text
    # the five construction rules: per-block citations, labeled section, named gaps
    assert "must come from the supplied knowledge and carry its citation" in text
    assert "clearly labeled synthesis heading" in text
    assert "name that gap explicitly instead of inventing the component" in text
    # strict grounding for everything else is still present
    assert "grounded strictly in the supplied knowledge" in text


def test_faithfulness_checker_judges_building_blocks_of_labeled_synthesis():
    text = load_prompt("answer_faithfulness_check")
    assert "Requested synthesis" in text
    assert "judge only the BUILDING BLOCKS" in text
    # composition itself must not be treated as bridging/fabrication
    assert "rule 3's bridging clause and rule 4's verbatim requirement do not apply" in text
    # unlabeled synthesis stays rejected
    assert "Unlabeled synthesis" in text


def test_answer_contract_pins_question_language():
    text = load_prompt("answer_contract_suffix")
    assert "Answer in the language of the user's question" in text


def test_grounded_answer_prompt_pins_question_language():
    text = load_prompt("vision_grounded_answer")
    assert "Write the answer in the language of the user question" in text


def test_grounded_answer_prompt_carries_the_synthesis_exception():
    """The grounded path renders VISION_GROUNDED_ANSWER_PROMPT alone (no
    contract suffix) — the requested-synthesis exception must live in the
    prompt itself or the primary path forbids composition (review 2026-07-13
    finding #1)."""
    text = load_prompt("vision_grounded_answer")
    assert "Requested synthesis is the one exception to rule C" in text
    assert "clearly labeled synthesis heading" in text
    assert "name that gap explicitly instead of inventing the component" in text


def test_faithfulness_checker_treats_translation_as_paraphrase():
    text = load_prompt("answer_faithfulness_check")
    assert "faithful TRANSLATION of evidence into the language of the user question is paraphrase" in text
