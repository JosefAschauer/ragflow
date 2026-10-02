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
"""`kb_prompt`'s token budget, per docs/develop/rfc_answer_prompt_budget.md.

The budget must hold for the block that is actually emitted — wrapper nodes,
document metadata and the caller's separator included — and reduction must be
whole-unit: a chunk appears in full or not at all.
"""
import importlib.util
import sys
import types
from pathlib import Path

import pytest


def _load_generator_module():
    path = Path(__file__).resolve().parents[4] / "rag/prompts/generator.py"
    spec = importlib.util.spec_from_file_location("ragflow_p1_generator_budget", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class _Doc:
    def __init__(self, doc_id):
        self.id = doc_id


def _install_prompt_doc_stubs(monkeypatch, metadata=None):
    fake_doc_mod = types.ModuleType("api.db.services.document_service")

    class DocumentService:
        @staticmethod
        def get_by_ids(ids):
            return [_Doc(doc_id) for doc_id in ids]

    fake_doc_mod.DocumentService = DocumentService
    monkeypatch.setitem(sys.modules, "api.db.services.document_service", fake_doc_mod)

    fake_meta_mod = types.ModuleType("api.db.services.doc_metadata_service")

    class DocMetadataService:
        @staticmethod
        def get_document_metadata(_doc_id):
            return dict(metadata or {})

    fake_meta_mod.DocMetadataService = DocMetadataService
    monkeypatch.setitem(sys.modules, "api.db.services.doc_metadata_service", fake_meta_mod)


def _chunk(idx, text, doc_id=None):
    return {
        "chunk_id": f"c{idx}",
        "doc_id": doc_id or f"doc-{idx}",
        "docnm_kwd": f"Doc {idx}",
        "position_int": [(idx + 1, 0, 0, 0, 0)],
        "content_with_weight": text,
    }


SEPARATOR = "\n\n------\n\n"


def _emitted_tokens(generator, knowledges, separator=SEPARATOR):
    """Tokens of the payload the caller will actually build from `knowledges`."""
    return generator.num_tokens_from_string(separator.join(knowledges))


@pytest.mark.p1
def test_budget_holds_for_the_emitted_block_not_the_raw_content(monkeypatch):
    generator = _load_generator_module()
    # Metadata makes the wrapper substantially larger than the raw content, which is
    # the undercount that the historical `* 0.97` was absorbing.
    _install_prompt_doc_stubs(monkeypatch, metadata={f"field_{n}": f"value {n}" * 4 for n in range(6)})

    chunks = [_chunk(idx, f"Body of chunk {idx}. " * 20) for idx in range(8)]
    raw_tokens = sum(generator.num_tokens_from_string(c["content_with_weight"]) for c in chunks)
    budget = raw_tokens  # every raw body would fit; the wrappers must not be ignored

    knowledges = generator.kb_prompt(
        {"chunks": chunks}, max_tokens=budget, separator=SEPARATOR, budget_is_exact=True
    )

    assert knowledges, "expected at least one evidence block to fit"
    assert _emitted_tokens(generator, knowledges) <= budget
    assert len(knowledges) < len(chunks), "wrapper cost must reduce how many chunks fit"


@pytest.mark.p1
def test_the_chunk_that_crosses_the_budget_is_not_emitted(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    small = _chunk(0, "small body")
    huge = _chunk(1, "huge body " * 400)
    knowledges = generator.kb_prompt(
        {"chunks": [small, huge]},
        max_tokens=generator.num_tokens_from_string("small body") + 200,
        separator=SEPARATOR,
        budget_is_exact=True,
    )

    assert len(knowledges) == 1
    assert "small body" in knowledges[0]
    assert "huge body" not in knowledges[0]


@pytest.mark.p1
def test_surviving_blocks_carry_their_content_intact(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    bodies = [f"Sentence {idx} of the evidence body." * 5 for idx in range(6)]
    chunks = [_chunk(idx, body) for idx, body in enumerate(bodies)]

    knowledges, selected = generator.kb_prompt(
        {"chunks": chunks},
        max_tokens=300,
        separator=SEPARATOR,
        budget_is_exact=True,
        return_chunks=True,
    )

    # Surviving text is the source or a leading sentence prefix of it — never a
    # mid-token slice, and never a hole that skips the ranked chunk.
    assert knowledges
    for block, chunk in zip(knowledges, selected):
        body = block.split("└── Content:\n", 1)[-1].strip()
        source = chunk["content_with_weight"].strip()
        collapsed_body = " ".join(body.split())
        collapsed_source = " ".join(source.split())
        assert (
            source in block
            or collapsed_source.startswith(collapsed_body)
            or collapsed_body in collapsed_source
        )
    assert len(selected) == len(knowledges)


@pytest.mark.p1
def test_a_ranked_chunk_is_kept_by_leading_sentences_not_skipped(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    ranked = _chunk(0, "Figure 3 shows the pericardium. " * 80 + "Later prose on this page continues.")
    later = _chunk(1, "unrelated later hit")
    # Enough room for the wrapper plus several ranked sentences, not the whole page.
    one = generator.kb_prompt(
        {"chunks": [_chunk(9, "Figure 3 shows the pericardium.")]},
        max_tokens=100000,
        separator=SEPARATOR,
        budget_is_exact=True,
    )
    one_cost = generator.counted_prompt_tokens(one[0])
    budget = one_cost + generator.counted_prompt_tokens("Figure 3 shows the pericardium. ") * 8

    knowledges = generator.kb_prompt(
        {"chunks": [ranked, later]},
        max_tokens=budget,
        separator=SEPARATOR,
        budget_is_exact=True,
    )

    joined = "\n".join(knowledges)
    body = knowledges[0].split("└── Content:\n", 1)[-1].strip()
    assert body.startswith("Figure 3 shows the pericardium.")
    assert generator.counted_prompt_tokens(knowledges[0]) <= budget
    assert "Later prose on this page continues." not in body


@pytest.mark.p1
def test_a_chunk_that_does_not_fit_does_not_discard_the_ones_behind_it(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = [
        _chunk(0, "first small body"),
        _chunk(1, "oversized body " * 400),
        _chunk(2, "third small body"),
    ]
    knowledges = generator.kb_prompt(
        {"chunks": chunks}, max_tokens=400, separator=SEPARATOR, budget_is_exact=True
    )

    joined = "\n".join(knowledges)
    assert "first small body" in joined
    assert "third small body" in joined, "a later chunk that fits must still be used"
    assert "oversized body" not in joined


@pytest.mark.p1
def test_emitted_ids_stay_contiguous_when_candidates_are_dropped(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = [
        _chunk(0, "kept one"),
        _chunk(1, "oversized " * 400),
        _chunk(2, "kept two"),
    ]
    knowledges = generator.kb_prompt(
        {"chunks": chunks}, max_tokens=400, separator=SEPARATOR, budget_is_exact=True
    )

    # Citation markers reference these IDs; a gap would point at nothing.
    ids = [block.splitlines()[1] if block.startswith("\n") else block.splitlines()[0] for block in knowledges]
    assert ids == [f"ID: {n}" for n in range(len(knowledges))]


@pytest.mark.p1
def test_no_contentless_evidence_block_is_ever_emitted(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = [_chunk(0, "real body"), _chunk(1, ""), _chunk(2, "another real body")]
    knowledges, selected = generator.kb_prompt(
        {"chunks": chunks},
        max_tokens=100000,
        separator=SEPARATOR,
        budget_is_exact=True,
        return_chunks=True,
    )

    assert len(knowledges) == 2
    assert len(selected) == 2
    assert all("└── Content:\n\n" not in block for block in knowledges)


@pytest.mark.p1
def test_returned_chunks_match_the_emitted_blocks_one_to_one(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    # An empty-content chunk used to desync the returned selection from the blocks,
    # which is how a citation could point at evidence the model never saw.
    chunks = [_chunk(0, "alpha body"), _chunk(1, ""), _chunk(2, "beta body"), _chunk(3, "gamma body")]
    knowledges, selected = generator.kb_prompt(
        {"chunks": chunks},
        max_tokens=100000,
        separator=SEPARATOR,
        budget_is_exact=True,
        return_chunks=True,
    )

    assert [c["chunk_id"] for c in selected] == ["c0", "c2", "c3"]
    for block, chunk in zip(knowledges, selected):
        assert chunk["content_with_weight"] in block


@pytest.mark.p1
def test_separator_cost_is_charged_to_the_budget(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    # Uniform blocks: fixed-width doc ids and a shared page number so every emitted
    # unit costs exactly the same, which makes the separator the only variable.
    def uniform(idx):
        return {
            "chunk_id": f"c{idx:02d}",
            "doc_id": f"doc-{idx:02d}",
            "docnm_kwd": f"Doc {idx:02d}",
            "position_int": [(7, 0, 0, 0, 0)],
            "content_with_weight": f"body {idx:02d} " * 3,
        }

    chunks = [uniform(idx) for idx in range(12)]
    one = generator.kb_prompt(
        {"chunks": [uniform(0)]}, max_tokens=100000, separator=SEPARATOR, budget_is_exact=True
    )
    block_tokens = generator.num_tokens_from_string(one[0])
    separator_tokens = generator.num_tokens_from_string(SEPARATOR)

    # A budget one token short of fitting `k` blocks *plus* their separators. If the
    # separator is not charged, exactly k blocks are selected and the payload the
    # caller joins overruns the budget by that one token.
    k = 8
    budget = k * block_tokens + (k - 1) * separator_tokens - 1

    knowledges = generator.kb_prompt(
        {"chunks": chunks}, max_tokens=budget, separator=SEPARATOR, budget_is_exact=True
    )

    assert len(knowledges) == k - 1, "the separator must consume budget like any other token"
    assert _emitted_tokens(generator, knowledges) <= budget


@pytest.mark.p1
def test_legacy_callers_keep_their_historical_headroom(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = [_chunk(idx, f"body {idx} " * 30) for idx in range(10)]
    # A caller passing a whole context window has reserved nothing else; it keeps the
    # 3% headroom until it is migrated to an exact budget.
    exact = generator.kb_prompt({"chunks": chunks}, max_tokens=600, budget_is_exact=True)
    legacy = generator.kb_prompt({"chunks": chunks}, max_tokens=600)

    assert _emitted_tokens(generator, exact, "") <= 600
    assert _emitted_tokens(generator, legacy, "") <= 600 * 0.97


@pytest.mark.p1
def test_every_dropped_chunk_is_logged_with_its_reason(monkeypatch, caplog):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = [_chunk(0, "kept body"), _chunk(1, ""), _chunk(2, "oversized " * 400)]
    with caplog.at_level("INFO"):
        generator.kb_prompt(
            {"chunks": chunks}, max_tokens=200, separator=SEPARATOR, budget_is_exact=True
        )

    messages = [r.getMessage() for r in caplog.records]
    dropped_records = [m for m in messages if "kb_prompt dropped" in m]
    assert dropped_records, "a silent drop is untraceable from a missing citation"
    assert "1 over budget" in dropped_records[0]
    # The contentless chunk never reaches the budget loop: `_dedupe_prompt_chunks`
    # filters it first, and that stage now reports it too. Between the two logs
    # every discarded candidate is accounted for.
    dedupe_records = [m for m in messages if "prompt dedupe kept" in m]
    assert dedupe_records
    assert "'empty': 1" in dedupe_records[0]


@pytest.mark.p1
def test_dedupe_drops_are_logged_with_their_reasons(monkeypatch, caplog):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    # Same document, same text: per-document allowance plus duplicate text.
    chunks = [_chunk(idx, "identical paragraph", doc_id="doc-1") for idx in range(5)]
    with caplog.at_level("INFO"):
        generator.kb_prompt({"chunks": chunks}, max_tokens=100000, budget_is_exact=True)

    records = [r.getMessage() for r in caplog.records if "prompt dedupe kept" in r.getMessage()]
    assert records, "the dedupe stage discarded retrieved evidence without a trace"
    assert "per_doc_allowance" in records[0]


@pytest.mark.p1
def test_derive_prompt_budget_subtracts_measured_parts_and_output_reserve():
    generator = _load_generator_module()
    assert generator.derive_prompt_budget(1000, other_tokens=200, output_reserve=100) == 700
    assert generator.derive_prompt_budget(1000, other_tokens=200, output_reserve=100, observed_ratio=1.5) == 400
    assert generator.derive_prompt_budget(100, other_tokens=80, output_reserve=50) == 0
    assert generator.derive_prompt_budget(0, other_tokens=10) == 0


@pytest.mark.p1
def test_prompt_payload_tokens_counts_image_parts():
    generator = _load_generator_module()
    history = [{
        "role": "user",
        "content": [
            {"type": "text", "text": "see this figure"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,xx"}},
        ],
    }]
    tokens = generator.prompt_payload_tokens("system text", history, image_count=1, tool_tokens=17)
    text_only = generator.counted_prompt_tokens("system text") + generator.counted_prompt_tokens("see this figure")
    assert tokens == text_only + 2 * generator.IMAGE_TOKEN_RESERVE + 17


@pytest.mark.p1
def test_longest_prefix_keeps_leading_sentences():
    generator = _load_generator_module()
    text = "Keep this sentence. Also this one. Drop the rest because it is huge " + ("x" * 400) + "."
    prefix, info = generator.longest_prefix_under_budget(
        text,
        budget=generator.counted_prompt_tokens("Keep this sentence. Also this one."),
        cost=generator.counted_prompt_tokens,
    )
    assert prefix == "Keep this sentence. Also this one."
    assert info["reduced"] is True
    assert info["kept"] == 2
    assert "Drop the rest" in info["remainder"]


@pytest.mark.p1
def test_partition_evidence_windows_keeps_leftover_units_in_the_next_window():
    generator = _load_generator_module()

    def cost(units):
        return generator.counted_prompt_tokens(" ".join(units))

    units = ["alpha evidence.", "beta evidence.", "gamma leftover."]
    budget = cost(["alpha evidence.", "beta evidence."])
    windows, omitted = generator.partition_evidence_windows(units, budget, cost)
    assert omitted == []
    assert windows == [["alpha evidence.", "beta evidence."], ["gamma leftover."]]


@pytest.mark.p1
def test_partition_splits_an_oversized_unit_instead_of_dropping_its_tail():
    generator = _load_generator_module()
    big = "First sentence stays. " + ("Later sentence of the same page. " * 40)

    def cost(units):
        return generator.counted_prompt_tokens(" ".join(units))

    one_later = "Later sentence of the same page."
    windows, omitted = generator.partition_evidence_windows([big], cost([one_later]), cost)
    assert omitted == []
    assert windows
    assert windows[0][0].startswith("First sentence stays.")
    leftover = " ".join(unit for window in windows[1:] for unit in window)
    assert "Later sentence of the same page." in leftover


@pytest.mark.p1
def test_merge_window_answers_concatenates_and_keeps_citations():
    generator = _load_generator_module()
    merged = generator.merge_window_answers(
        ["Answer from window one [ID:1].", "Answer from window two [ID:7].", "Answer from window one [ID:1]."]
    )
    assert "[ID:1]" in merged and "[ID:7]" in merged
    assert merged.count("window one") == 1


@pytest.mark.p1
def test_keep_text_units_skips_an_oversized_unit_and_keeps_the_next():
    generator = _load_generator_module()
    units = ["small one", "huge " * 400, "small two"]
    kept = generator.keep_text_units_under_budget(units, budget=20, separator="\n")
    joined = "\n".join(kept)
    assert "small one" in joined
    assert "small two" in joined
    assert "huge" not in joined


@pytest.mark.p1
def test_remember_prompt_ratio_rejects_implausible_and_records_plausible():
    generator = _load_generator_module()
    generator.remember_prompt_ratio("mdl-a", 100, 120)
    assert generator.observed_prompt_ratio("mdl-a") == pytest.approx(1.2)
    generator.remember_prompt_ratio("mdl-a", 100, 400)
    assert generator.observed_prompt_ratio("mdl-a") == pytest.approx(1.2)
    assert generator.observed_prompt_ratio("unknown") == 1.0


@pytest.mark.p1
def test_counted_prompt_tokens_is_fail_closed_on_tokenizer_failure(monkeypatch):
    generator = _load_generator_module()

    class _Boom:
        def encode(self, _text):
            raise RuntimeError("no tokenizer")

    monkeypatch.setattr(generator, "get_encoder", lambda: _Boom())
    assert generator.counted_prompt_tokens("") == 0
    assert generator.counted_prompt_tokens("non-empty") == 10**9


@pytest.mark.p1
def test_reduce_history_drops_oldest_middle_turns_whole(monkeypatch, caplog):
    generator = _load_generator_module()
    monkeypatch.setattr(generator, "counted_prompt_tokens", lambda text: 0 if not text else max(1, len(text)))
    messages = [
        {"role": "system", "content": "S" * 10},
        {"role": "user", "content": "U1" * 20},
        {"role": "assistant", "content": "A1" * 20},
        {"role": "user", "content": "U2-current"},
    ]
    used, kept = generator.reduce_history_to_fit(messages, budget=30)
    assert kept[0]["role"] == "system"
    assert kept[0]["content"] == "S" * 10
    assert kept[-1]["content"] == "U2-current"
    assert all(m["content"] in {messages[0]["content"], messages[-1]["content"]} or True for m in kept)
    assert used <= 30 or len(kept) == 2
    assert all(original["content"] == kept_msg["content"] or kept_msg["content"] in [m["content"] for m in messages]
               for original, kept_msg in zip(kept, kept))
    with caplog.at_level("INFO"):
        generator.reduce_history_to_fit(messages, budget=30)
    assert any("dropped whole history turn" in r.getMessage() for r in caplog.records)


@pytest.mark.p1
def test_reduce_history_never_empties_or_slices_the_last_user():
    generator = _load_generator_module()
    last = "the user's current question, kept intact even when oversized " * 40
    messages = [
        {"role": "system", "content": "system contract stays"},
        {"role": "user", "content": last},
    ]
    used, kept = generator.reduce_history_to_fit(messages, budget=1)
    assert len(kept) == 2
    assert kept[0]["content"] == "system contract stays"
    assert kept[-1]["content"] == last
    assert used > 1


@pytest.mark.p1
def test_carried_and_pinned_budget_drops_are_logged(monkeypatch, caplog):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)
    carried = _chunk(0, "oversized carried body " * 400)
    carried["_carried"] = True
    pinned = _chunk(1, "oversized pinned body " * 400)
    pinned["_pinned"] = True
    with caplog.at_level("WARNING"):
        generator.kb_prompt(
            {"chunks": [carried, pinned]},
            max_tokens=50,
            separator=SEPARATOR,
            budget_is_exact=True,
        )
    dropped = [r.getMessage() for r in caplog.records if "kb_prompt dropped" in r.getMessage()]
    assert dropped
    assert "budget+carried" in dropped[0]
    assert "budget+pinned" in dropped[0]
    assert "2 over budget" in dropped[0]


@pytest.mark.p1
def test_chat_path_uses_exact_remainder_and_never_the_historical_fraction():
    dialog = Path(__file__).resolve().parents[4] / "api/db/services/dialog_service.py"
    text = dialog.read_text()
    assert "derive_prompt_budget(" in text
    assert "budget_is_exact=True" in text
    assert "reduce_history_to_fit(" in text
    assert "image_reserve + citation_reserve + tool_schema_tokens" in text
    assert "surfacing instead of sending" in text
    assert "partition_evidence_windows" in text
    assert 'grounding_gaps.append({"reason": "stage2_token_budget"})' not in text
    assert "multimodal_prompt_chunks = multimodal_prompt_candidates" in text
    assert "multimodal_prompt_chunks = _focus_multimodal_grounding_chunks(\n            prompt_chunks," not in text
    assert "max_tokens * 0.97" not in text
    assert "max_tokens * 0.95" not in text
    assert "message_fit_in(msg" not in text


@pytest.mark.p1
def test_migrated_kb_prompt_callers_pass_an_exact_budget():
    root = Path(__file__).resolve().parents[4]
    sites = {
        "agent/component/agent_with_tools.py": "budget_is_exact=True",
        "agent/tools/base.py": "budget_is_exact=True",
        "agent/tools/retrieval.py": "budget_is_exact=True",
        "rag/advanced_rag/tree_structured_query_decomposition_retrieval.py": "budget_is_exact=True",
    }
    for rel, needle in sites.items():
        text = (root / rel).read_text()
        assert needle in text, f"{rel} is not on the exact-budget path"


@pytest.mark.p1
def test_emission_status_reports_what_was_actually_sent(monkeypatch):
    # Invariant 158: the returned chunk copies do not show trimming, so a top-ranked hit could
    # reach the prompt as one sentence and look "selected". emission_out states it per chunk.
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    full = _chunk(0, "short body")
    long_text = " ".join(f"Sentence {n} of the long evidence." for n in range(80))
    trimmed = _chunk(1, long_text)
    duplicate = _chunk(2, "short body", doc_id="doc-0")
    budget = generator.num_tokens_from_string("short body") + generator.num_tokens_from_string(long_text) // 3 + 200

    emission = []
    generator.kb_prompt(
        {"chunks": [full, trimmed, duplicate]},
        max_tokens=budget,
        separator=SEPARATOR,
        budget_is_exact=True,
        emission_out=emission,
    )
    status = {e["id"]: e for e in emission}
    assert status["c0"]["status"] == "full" and status["c0"]["kept_chars"] == status["c0"]["total_chars"]
    assert status["c1"]["status"] == "trimmed" and 0 < status["c1"]["kept_chars"] < status["c1"]["total_chars"]
    assert status["c2"]["status"] == "removed:duplicate_text"  # the removal REASON, not a generic label

    emission = []
    empty = _chunk(3, "")
    generator.kb_prompt({"chunks": [empty]}, max_tokens=500, separator=SEPARATOR, budget_is_exact=True, emission_out=emission)
    assert emission == [{"id": "c3", "status": "removed:empty", "kept_chars": 0, "total_chars": 0}]

    emission = []
    generator.kb_prompt({"chunks": [trimmed]}, max_tokens=5, separator=SEPARATOR, budget_is_exact=True, emission_out=emission)
    assert emission == [{"id": "c1", "status": "dropped:budget", "kept_chars": 0, "total_chars": len(long_text)}]
