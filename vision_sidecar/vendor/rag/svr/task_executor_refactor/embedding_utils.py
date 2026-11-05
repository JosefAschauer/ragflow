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
Embedding Utils Module.

Provides utility functions for vector embedding operations to avoid code duplication
across different services (e.g., [`EmbeddingService`](rag/svr/task_executor_refactor/embedding_service.py),
[`DataflowService`](rag/svr/task_executor_refactor/dataflow_service.py)).

This module centralizes:
- Batch encoding of texts with truncation
- Vector stacking from multiple batches
- Vector attachment to chunk dictionaries
- Title and content vector combination with configurable weights
"""

import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from common.string_utils import chunk_embedding_text, has_evidence_text, is_chunk_row, row_has_evidence_text
from common.token_utils import truncate
from rag.utils.sparse_vector import SPARSE_VECTOR_FIELD, attach_sparse_vector, get_sparse_embedding_model, sparse_source_text


def dataflow_chunk_content(ck: Dict[str, Any]) -> str:
    """The ``content_with_weight`` a dataflow chunk is stored with (both executors' dataflow
    processing): its own, else its text, summary or questions."""
    if "content_with_weight" in ck:
        return ck["content_with_weight"]
    text = ck.get("text") or ck.get("summary") or ck.get("questions") or ""
    return text if isinstance(text, str) else str(text)


def dataflow_chunk_questions(ck: Dict[str, Any]):
    """The ``question_kwd`` a dataflow chunk is stored with: its ``questions`` split by line
    unless the tokenizer already set them (``question_tks``)."""
    if "questions" in ck and "question_tks" not in ck:
        return ck["questions"].split("\n")
    return ck.get("question_kwd")


def dataflow_stored_view(ck: Dict[str, Any]) -> Dict[str, Any]:
    """The fields of a dataflow chunk the store's vector rule reads, as both executors'
    dataflow processing will store them: content, questions, label, ``compile_kwd`` (kept as
    is; a compiled row is never a chunk row) and ``content_ltks`` (processing tokenizes a
    ``summary`` into it when the chunk has none)."""
    view = {"content_with_weight": dataflow_chunk_content(ck), "question_kwd": dataflow_chunk_questions(ck),
            "artifact_label": ck.get("artifact_label"), "compile_kwd": ck.get("compile_kwd")}
    if "content_ltks" in ck:
        view["content_ltks"] = ck["content_ltks"]
    elif "summary" in ck:
        view["content_ltks"] = ""
    return view


def dataflow_chunk_takes_vectors(ck: Dict[str, Any]) -> bool:
    """Whether a dataflow writer encodes the chunk: not when it will be stored as a chunk row
    without evidence text, the rows the store writes without text similarity vectors (PB-3,
    ``is_chunk_row`` and ``row_has_evidence_text`` of the stored view). A row that will not be a
    chunk row keeps its vector."""
    view = dataflow_stored_view(ck)
    return not (is_chunk_row(view) and not row_has_evidence_text(view))


def dataflow_chunks_to_embed(chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The chunks a dataflow executor encodes (both executors): those that take vectors and
    carry no dense text vector yet. The flow tokenizer skips some chunks that take vectors (no
    text in its field), so the executor fills exactly those and keeps every vector it finds."""
    return [c for c in chunks if dataflow_chunk_takes_vectors(c) and not any(re.fullmatch(r"q_\d+_vec", str(k)) for k in c)]


def toc_source_row(docs: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The chunk a TOC row is copied from (both executors): the last one carrying a dense text
    vector, or None. A chunk without evidence text carries none (PB-3), and the TOC row has
    text and needs a dense vector."""
    for d in reversed(docs):
        if any(re.fullmatch(r"q_\d+_vec", str(k)) for k in d):
            return d
    return None


# Invariant 227 (RC-11): a parent ("mother") row needs a dense vector to be stored on Qdrant, and two of its write
# paths (dataflow, TOC) have no embedding model at insert time. So the embed sites encode each parent text and put the
# vector on its children under this key; ``ChunkService._create_mother_chunks`` gives it to the parent and pops the key
# from every row, so it never reaches a store. Not a ``q_<n>_vec`` name: no store reads it as a vector.
MOTHER_VECTOR_FIELD = "mom_q_vec"


def chunk_mother_text(ck: Dict[str, Any]) -> str:
    """The parent text a chunk carries (both chunkers), or ``""``."""
    return ck.get("mom") or ck.get("mom_with_weight") or ""


def mother_texts_to_embed(chunks: List[Dict[str, Any]]) -> List[str]:
    """The distinct parent texts, in first-seen order, that no chunk of the batch carries a parent vector for."""
    carried = {chunk_mother_text(ck) for ck in chunks if MOTHER_VECTOR_FIELD in ck}
    texts: Dict[str, None] = {}
    for ck in chunks:
        mom = chunk_mother_text(ck)
        if mom and mom not in carried:
            texts.setdefault(mom, None)
    return list(texts)


def mother_embedding_text(mom: str) -> str:
    """What the standard executors encode for a parent text: the children's rule (``chunk_embedding_text``). A parent
    row is stored whatever its text, so it always takes a vector: the raw text when the rule leaves nothing."""
    return chunk_embedding_text(None, mom, None) or mom


def attach_mother_vectors(chunks: List[Dict[str, Any]], texts: List[str], vectors: np.ndarray) -> None:
    """Put the vector of each encoded parent text on every chunk of that parent that carries none."""
    if len(vectors) != len(texts):
        raise ValueError(f"parent vectors/texts length mismatch: {len(vectors)} != {len(texts)}")
    by_text = {text: vectors[i].tolist() for i, text in enumerate(texts)}
    for ck in chunks:
        vector = by_text.get(chunk_mother_text(ck))
        if vector is not None and MOTHER_VECTOR_FIELD not in ck:
            ck[MOTHER_VECTOR_FIELD] = vector


class EmbeddingUtils:
    """Utility class for common embedding operations.

    This class provides static methods for:
    - Preparing texts for embedding (title/content extraction, HTML normalization)
    - Batch encoding with truncation
    - Stacking vector batches
    - Attaching vectors to chunk dictionaries
    - Combining title and content vectors with weights
    """

    DEFAULT_TITLE_WEIGHT = 0.1
    DEFAULT_TITLE_PLACEHOLDER = "Title"

    @classmethod
    def prepare_texts_for_embedding(
        cls,
        docs: List[Dict[str, Any]],
    ) -> Tuple[List[str], List[str]]:
        """Prepare title and content texts for embedding.

        The title is 'docnm_kwd'; the content is ``chunk_embedding_text`` of the
        chunk (its questions, else its content; the artifact label first; markup
        stripped), ``""`` for a chunk without evidence text, which is not encoded.

        Args:
            docs: List of chunk dictionaries.

        Returns:
            Tuple of (titles, contents) lists.
        """
        titles = []
        contents = []
        for d in docs:
            titles.append(d.get("docnm_kwd", cls.DEFAULT_TITLE_PLACEHOLDER))
            contents.append(chunk_embedding_text(d.get("question_kwd"), d.get("content_with_weight"), d.get("artifact_label")))
        return titles, contents

    @classmethod
    def prepare_texts_for_dataflow_embedding(
        cls,
        chunks: List[Dict[str, Any]],
    ) -> List[str]:
        """Prepare texts for dataflow embedding.

        Takes the first of 'questions', 'summary', 'text', 'content_with_weight' (in priority
        order) that has evidence text (``has_evidence_text``, the single rule, of that value as
        content); when none has, the first truthy one, else ``""``. The text is the raw field
        (markup not stripped).

        Args:
            chunks: List of chunk dictionaries from dataflow output.

        Returns:
            List of text strings for embedding.
        """
        texts = []
        for chunk in chunks:
            fields = [chunk.get(k) for k in ("questions", "summary", "text", "content_with_weight")]
            text = next((v for v in fields if has_evidence_text(None, v)), None)
            if text is None:
                text = next((v for v in fields if v), "")
            texts.append(text)
        return texts

    @classmethod
    def truncate_texts(cls, texts: List[str], max_length: int) -> List[str]:
        """Truncate texts to the specified maximum length.

        Args:
            texts: List of text strings to truncate.
            max_length: Maximum length for each text (will subtract 10 for safety margin).

        Returns:
            List of truncated text strings.
        """
        safe_max_length = max_length - 10
        return [truncate(text, safe_max_length) for text in texts]

    @classmethod
    def stack_vectors(cls, vects_batches: List[np.ndarray]) -> np.ndarray:
        """Stack a list of vector batches into a single array.

        Args:
            vects_batches: List of numpy arrays from batch encoding.

        Returns:
            Stacked numpy array, or empty array if no batches provided.
        """
        return np.vstack(vects_batches) if vects_batches else np.array([])

    @classmethod
    def attach_vectors(
        cls,
        docs: List[Dict[str, Any]],
        vectors: np.ndarray,
        vector_key_template: str = "q_%d_vec",
    ) -> int:
        """Attach vectors to chunk dictionaries.

        Args:
            docs: List of chunk dictionaries to modify in-place.
            vectors: Numpy array of vectors to attach.
            vector_key_template: Format string for the vector key (default: "q_%d_vec").

        Returns:
            The size of each vector (assumes uniform size).
        """
        vector_size = 0
        if len(vectors) != len(docs):
            raise ValueError(f"vectors/docs length mismatch: {len(vectors)} != {len(docs)}")
        for i, doc in enumerate(docs):
            vector = vectors[i].tolist()
            vector_size = len(vector)
            key = vector_key_template % vector_size
            doc[key] = vector
        return vector_size

    @classmethod
    def attach_sparse_vectors(cls, docs: List[Dict[str, Any]]) -> None:
        """Attach the text sparse vector (hybrid retrieval's sparse half) to each chunk row.

        Fork invariant 171: upstream's refactored executor attached only dense vectors, so every
        document parsed by the default executor was missing from sparse retrieval. The input is
        ``sparse_source_text(row)`` of the row as it is stored, the same function the inv-169
        migration rebuilds from, so ``--verify`` finds no drift. The sparse model is the global
        factory (what ``LLMBundle.supports_sparse``/``encode_sparse`` use), so no embedding model
        has to be in reach: dataflow attaches after its model context closed and TOC has none.
        Overwrites an inherited vector (a deep-copied row). A row whose source text is ``""`` (no
        evidence text, PB-3) is not encoded and loses an inherited vector. A no-op when sparse is
        disabled.
        """
        model = get_sparse_embedding_model()
        if model is None:
            return
        texts = [sparse_source_text(doc) for doc in docs]
        encoded = [doc for doc, text in zip(docs, texts) if text]
        for doc, text in zip(docs, texts):
            if not text:
                doc.pop(SPARSE_VECTOR_FIELD, None)
        if not encoded:
            return
        sparse_vectors, _ = model.encode([text for text in texts if text])
        if len(sparse_vectors) != len(encoded):
            raise ValueError(f"sparse vectors/docs length mismatch: {len(sparse_vectors)} != {len(encoded)}")
        for doc, vector in zip(encoded, sparse_vectors):
            attach_sparse_vector(doc, vector)

    @classmethod
    def combine_title_content_vectors(
        cls,
        title_vecs: Optional[np.ndarray],
        content_vecs: np.ndarray,
        title_weight: Optional[float] = None,
    ) -> np.ndarray:
        """Combine title and content vectors with a configurable weight.

        Args:
            title_vecs: Title embedding vectors (may be None).
            content_vecs: Content embedding vectors.
            title_weight: Weight for title vectors (0.0 to 1.0). Defaults to 0.1.

        Returns:
            Combined vector array. If title_vecs is None or shapes don't match,
            returns content_vecs unchanged.
        """
        if title_weight is None:
            title_weight = cls.DEFAULT_TITLE_WEIGHT

        if title_vecs is not None and content_vecs.ndim == 2 and title_vecs.shape == content_vecs.shape:
            return title_weight * title_vecs + (1 - title_weight) * content_vecs
        return content_vecs
