# Copyright (c) 2024 Microsoft Corporation.
# Licensed under the MIT License

"""
Reference:
 - [graphrag](https://github.com/microsoft/graphrag)
"""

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
from rag.graphrag.general.graph_prompt import (
    COMPACT_GRAPH_EXTRACTION_PROMPT,
    CONTINUE_PROMPT,
    GRAPH_EXTRACTION_PROMPT,
    LOOP_PROMPT,
)
from rag.graphrag.utils import ErrorHandlerFn, perform_variable_replacements, split_string_by_multi_markers
from rag.llm.chat_model import Base as CompletionLLM

DEFAULT_TUPLE_DELIMITER = "<|>"
DEFAULT_RECORD_DELIMITER = "##"
DEFAULT_COMPLETION_DELIMITER = "<|COMPLETE|>"


@dataclass
class GraphExtractionResult:
    """Unipartite graph extraction result class definition."""

    output: nx.Graph
    source_docs: dict[Any, Any]


class GraphExtractor(Extractor):
    """Unipartite graph extractor class definition."""

    _join_descriptions: bool
    _tuple_delimiter_key: str
    _record_delimiter_key: str
    _entity_types_key: str
    _input_text_key: str
    _completion_delimiter_key: str
    _entity_name_key: str
    _input_descriptions_key: str
    _extraction_prompt: str
    _summarization_prompt: str
    _max_gleanings: int
    _on_error: ErrorHandlerFn

    def __init__(
        self,
        llm_invoker: CompletionLLM,
        language: str | None = "English",
        entity_types: list[str] | None = None,
        tuple_delimiter_key: str | None = None,
        record_delimiter_key: str | None = None,
        input_text_key: str | None = None,
        entity_types_key: str | None = None,
        completion_delimiter_key: str | None = None,
        join_descriptions=True,
        max_gleanings: int | None = None,
        on_error: ErrorHandlerFn | None = None,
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
        # TODO: streamline construction
        self._llm = llm_invoker
        self._join_descriptions = join_descriptions
        self._input_text_key = input_text_key or "input_text"
        self._tuple_delimiter_key = tuple_delimiter_key or "tuple_delimiter"
        self._record_delimiter_key = record_delimiter_key or "record_delimiter"
        self._completion_delimiter_key = completion_delimiter_key or "completion_delimiter"
        self._entity_types_key = entity_types_key or "entity_types"
        self._extraction_prompt = COMPACT_GRAPH_EXTRACTION_PROMPT if self._prompt_profile == "compact" else GRAPH_EXTRACTION_PROMPT
        self._max_gleanings = max_gleanings if max_gleanings is not None else ENTITY_EXTRACTION_MAX_GLEANINGS
        self._on_error = on_error or (lambda _e, _s, _d: None)
        self.prompt_token_count = num_tokens_from_string(self._extraction_prompt)

        # Wire defaults into the prompt variables
        self._prompt_variables = {
            self._tuple_delimiter_key: DEFAULT_TUPLE_DELIMITER,
            self._record_delimiter_key: DEFAULT_RECORD_DELIMITER,
            self._completion_delimiter_key: DEFAULT_COMPLETION_DELIMITER,
            self._entity_types_key: ",".join(entity_types),
            "glossary": "",
        }

    def _record_separator(self, accumulated: str, addition: str) -> str:
        """Glue two extraction responses back into one parseable record list."""
        addition = addition or ""
        if not addition.strip() or not accumulated.strip():
            return addition
        delimiter = self._prompt_variables[self._record_delimiter_key]
        return addition if accumulated.rstrip().endswith(delimiter) else delimiter + addition

    async def _extract_single_content(self, chunk_key: str, content: str, task_id=""):
        token_count = 0
        variables = {
            **self._prompt_variables,
            self._input_text_key: content,
        }
        if self._prompt_profile == "compact":
            variables["glossary"] = self._chunk_glossary_prefix(content).strip()
            hint_prompt = perform_variable_replacements(self._extraction_prompt, variables=variables)
        else:
            hint_prompt = perform_variable_replacements(self._extraction_prompt, variables=variables)
            # Legacy prompt ordering is intentionally retained for compatibility.
            hint_prompt = self._chunk_glossary_prefix(content) + hint_prompt
        gen_conf = self._stop_at(self._prompt_variables[self._completion_delimiter_key])
        response = await self._async_chat(hint_prompt, [{"role": "user", "content": "Output:"}], gen_conf, task_id)
        token_count += self._request_token_count(hint_prompt, [{"role": "user", "content": "Output:"}]) + num_tokens_from_string(response)

        results = response or ""
        history = [
            {"role": "system", "content": hint_prompt},
            {"role": "user", "content": "Output:"},
            {"role": "assistant", "content": response},
        ]

        # Repeat to ensure we maximize entity count
        for i in range(self._max_gleanings):
            history.append({"role": "user", "content": CONTINUE_PROMPT})
            response = await self._async_chat("", history, gen_conf, task_id)
            token_count += self._request_token_count("", history) + num_tokens_from_string(response)
            # Join on the RECORD delimiter. Each response now stops AT the
            # completion delimiter, which the provider excludes, so a bare
            # concatenation fuses the last record of one response to the first
            # of the next: the parser sees no boundary, loses a record per
            # glean, and writes the fused text as a description.
            results += self._record_separator(results, response)
            history.append({"role": "assistant", "content": response})

            # if this is the final glean, don't bother updating the continuation flag
            if i >= self._max_gleanings - 1:
                break
            history.append({"role": "user", "content": LOOP_PROMPT})
            continuation = await self._async_chat(
                "",
                history,
                {"max_completion_tokens": 16},
                task_id,
                allow_truncated=True,
            )
            token_count += self._request_token_count("", history) + num_tokens_from_string(continuation)
            normalized_continuation = continuation.strip().strip('"').strip("'").upper()
            if normalized_continuation not in {"Y", "YES"}:
                break
            history.append({"role": "assistant", "content": "Y"})

        records = split_string_by_multi_markers(
            results,
            [self._prompt_variables[self._record_delimiter_key], self._prompt_variables[self._completion_delimiter_key]],
        )
        rcds = []
        for record in records:
            record = re.search(r"\((.*)\)", record)
            if record is None:
                continue
            rcds.append(record.group(1))
        records = rcds
        maybe_nodes, maybe_edges = self._entities_and_relations(chunk_key, records, self._prompt_variables[self._tuple_delimiter_key])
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
