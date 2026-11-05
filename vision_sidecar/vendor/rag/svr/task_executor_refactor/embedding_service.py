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

"""
Embedding Service Module.

Provides [`EmbeddingService`](rag/svr/task_executor_refactor/embedding_service.py:42) for vector embedding operations.
"""

import asyncio
import logging
from typing import Any, Dict, List, Tuple

import numpy as np
from common import settings
from common.exceptions import TaskCanceledException
from common.misc_utils import thread_pool_exec
from common.token_utils import truncate
from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils, attach_mother_vectors, mother_embedding_text, mother_texts_to_embed
from rag.svr.task_executor_refactor.task_context import TaskContext


class EmbeddingService:
    """Service for vector embedding operations.

    This service handles:
    - Batch encoding of text chunks
    - Title + content vector combination
    - Embedding model rate limiting

    All intermediate results are recorded via RecordingContext for comparison.
    """

    def __init__(
        self,
        ctx: TaskContext,
        embedding_batch_size: int = None,
    ):
        """Initialize EmbeddingService.

        Args:
            ctx: TaskContext containing task configuration and execution resources.
            embedding_batch_size: Batch size for embedding operations.
        """
        self._task_context = ctx

        self._embedding_batch_size = embedding_batch_size or settings.EMBEDDING_BATCH_SIZE

    async def embed_chunks(
        self,
        docs: List[Dict[str, Any]],
        embedding_model,
        parser_config: Dict = None,
    ) -> Tuple[int, int]:
        """Embed a list of chunks.

        Args:
            docs: List of chunk dictionaries to embed.
            embedding_model: The embedding model bundle (LLMBundle).
            parser_config: Parser configuration for filename embedding weight.

        Returns:
            Tuple of (token_count, vector_size).
        """
        if parser_config is None:
            parser_config = {}

        # Prepare text for embedding using EmbeddingUtils. A chunk without evidence text ("") is
        # not encoded and carries no text similarity vectors (PB-3).
        titles, all_contents = EmbeddingUtils.prepare_texts_for_embedding(docs)
        embedded_docs = [d for d, text in zip(docs, all_contents) if text]
        contents = [text for text in all_contents if text]

        # Encode the title once; its dimension is the vector size when no chunk has text.
        tk_count = 0
        title_size = 0
        title_vec = None
        if len(titles) > 0:
            async with self._task_context.embed_limiter:
                vts, c = await thread_pool_exec(embedding_model.encode, titles[0:1])
            title_vec = vts[0]
            tts = np.tile(title_vec, (len(contents), 1))
            title_size = len(vts[0])
            tk_count += c
        else:
            tts = None

        # Batch encode contents using EmbeddingUtils
        vects_batches = []
        for i in range(0, len(contents), self._embedding_batch_size):
            batch = contents[i : i + self._embedding_batch_size]
            truncated = [truncate(t, embedding_model.max_length - 10) for t in batch]
            vts, c = await self._encode_batch_resilient(truncated, embedding_model)
            vects_batches.append(vts)
            tk_count += c
            if self._task_context.progress_cb:
                self._task_context.progress_cb(prog=0.7 + 0.2 * (i + 1) / len(contents), msg="")

        # Stack vectors using EmbeddingUtils
        cnts = EmbeddingUtils.stack_vectors(vects_batches)

        # Combine title and content vectors using EmbeddingUtils
        title_weight = parser_config.get("filename_embd_weight", EmbeddingUtils.DEFAULT_TITLE_WEIGHT)
        vects = EmbeddingUtils.combine_title_content_vectors(tts, cnts, title_weight)

        assert len(vects) == len(embedded_docs)

        # Attach vectors to the chunks with evidence text using EmbeddingUtils
        vector_size = EmbeddingUtils.attach_vectors(embedded_docs, vects) if embedded_docs else title_size

        # Invariant 227: the parent texts, with the children's formula (same title blend); no sparse vector.
        mother_texts = mother_texts_to_embed(docs)
        if mother_texts:
            mother_vects_batches = []
            for i in range(0, len(mother_texts), self._embedding_batch_size):
                batch = [truncate(mother_embedding_text(t), embedding_model.max_length - 10) for t in mother_texts[i : i + self._embedding_batch_size]]
                vts, c = await self._encode_batch_resilient(batch, embedding_model)
                mother_vects_batches.append(vts)
                tk_count += c
            mother_cnts = EmbeddingUtils.stack_vectors(mother_vects_batches)
            mother_tts = np.tile(title_vec, (len(mother_texts), 1)) if title_vec is not None else None
            attach_mother_vectors(docs, mother_texts, EmbeddingUtils.combine_title_content_vectors(mother_tts, mother_cnts, title_weight))
        # Invariant 171: the text sparse vector, from sparse_source_text(doc) like the migration.
        await thread_pool_exec(EmbeddingUtils.attach_sparse_vectors, docs)

        return tk_count, vector_size

    async def _encode_batch_resilient(self, texts: List[str], embedding_model) -> Tuple[np.ndarray, int]:
        """Encode with transient retry, then batch-splitting on persistent failure.

        2026-07-03: one specific 16-text batch (page window 613-625 of a 650p
        book) 500'd the co-resident encoder with a CUDA OOM on every attempt
        across three reparse runs — the batch's combined token load is simply
        too large for the GPU headroom at that moment, so backoff alone cannot
        clear it. Halving the batch reduces peak activation memory; recursion
        bottoms out at single texts, whose failure is genuine and surfaces.
        Cancellation is never retried.
        """
        def _raise_if_canceled():
            # 2026-07-06 (external-review find): a canceled ingestion must not
            # keep burning GPU through retries/splits — poll before every
            # retry sleep and recursion, not only when the encoder raises.
            try:
                canceled = self._task_context.has_canceled_func(self._task_context.id)
            except Exception:
                return
            if canceled:
                raise TaskCanceledException("Task has been canceled.")

        last_exc: Exception | None = None
        for attempt in range(3):
            _raise_if_canceled()
            try:
                async with self._task_context.embed_limiter:
                    return await thread_pool_exec(self._batch_encode_wrapper, texts, embedding_model)
            except TaskCanceledException:
                raise
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    delay = 2 * (4**attempt)  # 2s, 8s
                    logging.warning(
                        "Embedding batch of %d failed (attempt %d/3), retrying in %ds: %s",
                        len(texts),
                        attempt + 1,
                        delay,
                        exc,
                    )
                    await asyncio.sleep(delay)
        _raise_if_canceled()
        if len(texts) > 1:
            mid = len(texts) // 2
            logging.warning(
                "Embedding batch of %d failed persistently; splitting into %d+%d: %s",
                len(texts),
                mid,
                len(texts) - mid,
                last_exc,
            )
            left_vts, left_count = await self._encode_batch_resilient(texts[:mid], embedding_model)
            right_vts, right_count = await self._encode_batch_resilient(texts[mid:], embedding_model)
            return np.vstack([left_vts, right_vts]), left_count + right_count
        # Single text still failing: the encoder cannot fit THIS text under the
        # GPU headroom of the moment (observed 2026-07-03: 356MiB free with a
        # concurrent docling task resident — a ~500MiB activation cannot
        # allocate no matter how often we retry). Halve the TEXT and retry:
        # the vector then indexes a prefix; the chunk's stored text remains
        # complete. The floor only terminates the recursion — a text this
        # short failing means the encoder is genuinely down.
        text = texts[0]
        if len(text) > 512:
            half = text[: len(text) // 2]
            logging.warning(
                "Embedding single text of %d chars failed persistently; embedding %d-char prefix instead: %s",
                len(text),
                len(half),
                last_exc,
            )
            return await self._encode_batch_resilient([half], embedding_model)
        raise last_exc

    @staticmethod
    def _batch_encode_wrapper(txts: List[str], embedding_model) -> Tuple[np.ndarray, int]:
        """Synchronous wrapper for batch encoding — used with thread_pool_exec."""
        return embedding_model.encode(txts)
