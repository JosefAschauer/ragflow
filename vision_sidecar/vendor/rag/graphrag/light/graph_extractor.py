# Copyright (c) 2024 Microsoft Corporation.
# Licensed under the MIT License

"""
Reference:
 - [graphrag](https://github.com/microsoft/graphrag)
"""

import logging
import re
from dataclasses import dataclass
from typing import Any

import networkx as nx

from common.token_utils import num_tokens_from_string
from rag.graphrag.general.extractor import (
    ENTITY_EXTRACTION_MAX_COMPLETION_TOKENS,
    ENTITY_EXTRACTION_MAX_GLEANINGS,
    ENTITY_EXTRACTION_MAX_PROMPT_TOKENS,
    ENTITY_EXTRACTION_REQUEST_TIMEOUT_SECONDS,
    Extractor,
)
from rag.graphrag.light.graph_prompt import PROMPTS
from rag.graphrag.utils import pack_user_ass_to_openai_messages, split_string_by_multi_markers
from rag.llm.chat_model import Base as CompletionLLM


@dataclass
class GraphExtractionResult:
    """Unipartite graph extraction result class definition."""

    output: nx.Graph
    source_docs: dict[Any, Any]


def _record_separator(accumulated: str, addition: str, delimiter: str) -> str:
    """Glue two extraction responses back into one parseable record list."""
    addition = addition or ""
    if not addition.strip() or not accumulated.strip():
        return addition
    return addition if accumulated.rstrip().endswith(delimiter) else delimiter + addition


class GraphExtractor(Extractor):
    _max_gleanings: int

    def __init__(
        self,
        llm_invoker: CompletionLLM,
        language: str | None = "English",
        entity_types: list[str] | None = None,
        example_number: int = 2,
        max_gleanings: int | None = None,
        symbol_domains: set[str] | None = None,
        max_completion_tokens: int = ENTITY_EXTRACTION_MAX_COMPLETION_TOKENS,
        max_prompt_tokens: int = ENTITY_EXTRACTION_MAX_PROMPT_TOKENS,
        max_requests_per_minute: int = 0,
        rate_limit_scope: str = "",
        system_prompt_prefix: str = "",
        request_timeout_seconds: int = ENTITY_EXTRACTION_REQUEST_TIMEOUT_SECONDS,
        stream: bool = False,
        max_concurrent_requests: int = 0,
        request_semaphore=None,
        request_retry_attempts: int = 2,
        request_retry_backoff_seconds: float = 2.0,
        context_window_tokens: int = 0,
        extraction_checkpoints: dict[str, object] | None = None,
        save_extraction_checkpoint=None,
        extraction_checkpoint_fingerprint: str = "",
        prompt_profile: str = "legacy",
        pre_admission_split_mode: str = "off",
        dense_source_token_budget: int = 2048,
        description_consolidation_mode: str = "llm",
    ):
        super().__init__(
            llm_invoker,
            language,
            entity_types,
            symbol_domains=symbol_domains,
            max_completion_tokens=max_completion_tokens,
            max_prompt_tokens=max_prompt_tokens,
            max_requests_per_minute=max_requests_per_minute,
            rate_limit_scope=rate_limit_scope,
            system_prompt_prefix=system_prompt_prefix,
            request_timeout_seconds=request_timeout_seconds,
            stream=stream,
            max_concurrent_requests=max_concurrent_requests,
            request_semaphore=request_semaphore,
            request_retry_attempts=request_retry_attempts,
            request_retry_backoff_seconds=request_retry_backoff_seconds,
            context_window_tokens=context_window_tokens,
            extraction_checkpoints=extraction_checkpoints,
            save_extraction_checkpoint=save_extraction_checkpoint,
            extraction_checkpoint_fingerprint=extraction_checkpoint_fingerprint,
            prompt_profile=prompt_profile,
            pre_admission_split_mode=pre_admission_split_mode,
            dense_source_token_budget=dense_source_token_budget,
            description_consolidation_mode=description_consolidation_mode,
        )
        """Init method definition."""
        self._max_gleanings = max_gleanings if max_gleanings is not None else ENTITY_EXTRACTION_MAX_GLEANINGS
        self._example_number = example_number
        examples = "\n".join(PROMPTS["entity_extraction_examples"][: int(self._example_number)])

        example_context_base = dict(
            tuple_delimiter=PROMPTS["DEFAULT_TUPLE_DELIMITER"],
            record_delimiter=PROMPTS["DEFAULT_RECORD_DELIMITER"],
            completion_delimiter=PROMPTS["DEFAULT_COMPLETION_DELIMITER"],
            entity_types=",".join(self._entity_types),
            language=self._language,
        )
        # add example's format
        examples = examples.format(**example_context_base)

        self._entity_extract_prompt = (
            PROMPTS["entity_extraction_compact"] if self._prompt_profile == "compact" else PROMPTS["entity_extraction"]
        )
        self._context_base = dict(
            tuple_delimiter=PROMPTS["DEFAULT_TUPLE_DELIMITER"],
            record_delimiter=PROMPTS["DEFAULT_RECORD_DELIMITER"],
            completion_delimiter=PROMPTS["DEFAULT_COMPLETION_DELIMITER"],
            entity_types=",".join(self._entity_types),
            examples=examples,
            language=self._language,
        )

        self._continue_prompt = PROMPTS["entity_continue_extraction"].format(**self._context_base)
        self._if_loop_prompt = PROMPTS["entity_if_loop_extraction"]

        self._left_token_count = llm_invoker.max_length - num_tokens_from_string(
            self._entity_extract_prompt.format(**self._context_base, glossary="", input_text="")
        )
        self._left_token_count = max(llm_invoker.max_length * 0.6, self._left_token_count)

    async def _extract_single_content(self, chunk_key: str, content: str, task_id=""):
        token_count = 0
        if self._prompt_profile == "compact":
            hint_prompt = self._entity_extract_prompt.format(
                **self._context_base,
                glossary=self._chunk_glossary_prefix(content).strip(),
                input_text=content,
            )
        else:
            hint_prompt = self._entity_extract_prompt.format(**self._context_base, input_text=content)
            hint_prompt = self._chunk_glossary_prefix(content) + hint_prompt

        gen_conf = self._stop_at(self._context_base["completion_delimiter"])
        logging.info("GraphRAG light extraction start source=%s profile=%s", chunk_key, self._prompt_profile)
        if self.callback:
            self.callback(msg=f"[GraphRAG] light extraction start source={chunk_key} profile={self._prompt_profile}")
        final_result = await self._async_chat("", [{"role": "user", "content": hint_prompt}], gen_conf, task_id)
        token_count += self._request_token_count("", [{"role": "user", "content": hint_prompt}]) + num_tokens_from_string(final_result)
        history = pack_user_ass_to_openai_messages(hint_prompt, final_result, self._continue_prompt)
        glean_count = 0
        for now_glean_index in range(self._max_gleanings):
            glean_result = await self._async_chat("", history, gen_conf, task_id)
            history.extend([{"role": "assistant", "content": glean_result}])
            token_count += self._request_token_count("", history[:-1]) + num_tokens_from_string(glean_result)
            # See the general extractor: responses now stop AT the completion
            # delimiter, so they must be rejoined on the record delimiter or
            # the boundary record is lost.
            final_result += _record_separator(final_result, glean_result, self._context_base["record_delimiter"])
            glean_count = now_glean_index + 1
            if now_glean_index == self._max_gleanings - 1:
                break

            history.extend([{"role": "user", "content": self._if_loop_prompt}])
            if_loop_result = await self._async_chat(
                "",
                history,
                {"max_completion_tokens": 16},
                task_id,
                allow_truncated=True,
            )
            token_count += self._request_token_count("", history) + num_tokens_from_string(if_loop_result)
            if_loop_result = if_loop_result.strip().strip('"').strip("'").lower()
            if if_loop_result not in {"y", "yes"}:
                break
            history.extend([{"role": "assistant", "content": if_loop_result}, {"role": "user", "content": self._continue_prompt}])

        logging.info(
            "GraphRAG light extraction complete source=%s profile=%s gleanings=%s tokens=%s",
            chunk_key,
            self._prompt_profile,
            glean_count,
            token_count,
        )
        if self.callback:
            self.callback(
                msg=(
                    f"[GraphRAG] light extraction complete source={chunk_key} profile={self._prompt_profile} "
                    f"gleanings={glean_count} tokens={token_count}"
                )
            )
        records = split_string_by_multi_markers(
            final_result,
            [self._context_base["record_delimiter"], self._context_base["completion_delimiter"]],
        )
        rcds = []
        for record in records:
            record = re.search(r"\((.*)\)", record)
            if record is None:
                continue
            rcds.append(record.group(1))
        records = rcds
        maybe_nodes, maybe_edges = self._entities_and_relations(chunk_key, records, self._context_base["tuple_delimiter"])
        return maybe_nodes, maybe_edges, token_count

    async def _process_single_content(self, chunk_key_dp: tuple[str, str], chunk_seq: int, num_chunks: int, out_results, task_id=""):
        chunk_key, content = chunk_key_dp
        maybe_nodes, maybe_edges, token_count = await self._extract_with_splitting(
            chunk_key,
            content,
            self._extract_single_content,
            task_id,
            checkpoint_scope=f"chunk:{chunk_seq}",
        )
        out_results.append((maybe_nodes, maybe_edges, token_count))
        if self.callback:
            self.callback(
                msg=f"Entities extraction of chunk {chunk_seq + 1}/{num_chunks} done, {len(maybe_nodes)} nodes, {len(maybe_edges)} edges, {token_count} tokens.",
            )
