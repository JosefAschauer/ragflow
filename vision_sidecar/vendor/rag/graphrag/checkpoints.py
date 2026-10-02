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

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from common.misc_utils import thread_pool_exec
from rag.utils.redis_conn import REDIS_CONN

COMMUNITY_CHECKPOINT = "graphrag_checkpoint_community"
RESOLUTION_CHECKPOINT = "graphrag_checkpoint_resolution"
EXTRACTION_CHECKPOINT = "graphrag_checkpoint_extraction_v1"
CHECKPOINT_PAGE_SIZE = 1000
CHECKPOINT_TTL_SECONDS = 7 * 24 * 3600


def stable_checkpoint_key(*parts: Any) -> str:
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def community_checkpoint_key(level: str, community_id: str, nodes: list[str]) -> str:
    return stable_checkpoint_key("community", str(level), str(community_id), sorted(nodes))


def resolution_checkpoint_key(entity_type: str, pairs: list[tuple[str, str]]) -> str:
    normalized_pairs = sorted([sorted([a, b]) for a, b in pairs])
    return stable_checkpoint_key("resolution", entity_type, normalized_pairs)


def _coerce_checkpoint_generation(generation: int) -> int:
    try:
        generation = int(generation)
    except (TypeError, ValueError) as exc:
        raise ValueError("GraphRAG checkpoint generation must be an integer") from exc
    if generation < 0:
        raise ValueError("GraphRAG checkpoint generation cannot be negative")
    return generation


def _checkpoint_generation_key(tenant_id: str, kb_id: str) -> str:
    return f"graphrag:checkpoint:{tenant_id}:{kb_id}:generation"


def graphrag_write_lock_key(kb_id: str) -> str:
    """Return the single KB lease shared by GraphRAG writers and rebuilds."""
    return f"graphrag_task_{kb_id}"


def _generation_suffix(generation: int) -> str:
    generation = _coerce_checkpoint_generation(generation)
    # Generation zero deliberately retains the exact legacy Redis key layout.
    # An explicit rebuild moves to a disjoint namespace instead of rewriting
    # old data, so a stale worker can never save into the new build's index.
    return "" if generation == 0 else f":g{generation}"


def _checkpoint_index_key(tenant_id: str, kb_id: str, checkpoint_type: str, generation: int = 0) -> str:
    return f"graphrag:checkpoint:{tenant_id}:{kb_id}:{checkpoint_type}{_generation_suffix(generation)}:keys"


def _checkpoint_data_key(tenant_id: str, kb_id: str, checkpoint_type: str, checkpoint_key: str, generation: int = 0) -> str:
    return f"graphrag:checkpoint:{tenant_id}:{kb_id}:{checkpoint_type}{_generation_suffix(generation)}:{checkpoint_key}"


def checkpoint_generation(tenant_id: str, kb_id: str) -> int:
    """Return the active rebuild generation, failing closed on Redis errors.

    A missing key is generation zero, which is intentionally compatible with
    the historical checkpoint namespace. A failed read is different: callers
    must not silently treat an unknown post-rebuild generation as zero.
    """
    generation_key = _checkpoint_generation_key(tenant_id, kb_id)
    for attempt in range(2):
        # Re-read REDIS_CONN.REDIS for the retry so a redis-py reconnect or
        # connection replacement is visible. Do not use RedisDB.get here:
        # it intentionally makes a failed read indistinguishable from a
        # missing generation-zero key.
        redis_client = getattr(REDIS_CONN, "REDIS", None)
        if redis_client is None or not hasattr(redis_client, "get"):
            error = RuntimeError("Redis generation read is unavailable for GraphRAG checkpoints")
        else:
            try:
                value = _decode_redis_value(redis_client.get(generation_key))
                if value is None:
                    return 0
                return _coerce_checkpoint_generation(value)
            except Exception as exc:
                error = exc

        if attempt == 0:
            logging.warning("Retrying GraphRAG checkpoint generation read kb=%s", kb_id, exc_info=error)
            continue
        raise RuntimeError("Redis generation read failed for GraphRAG checkpoints") from error

    raise AssertionError("checkpoint generation retry loop must return or raise")


def advance_checkpoint_generation(tenant_id: str, kb_id: str) -> int:
    """Atomically fence all prior checkpoint namespaces before a full wipe."""
    redis_client = getattr(REDIS_CONN, "REDIS", None)
    if redis_client is None or not hasattr(redis_client, "incr"):
        raise RuntimeError("Redis generation advance is unavailable for GraphRAG checkpoints")
    generation = _coerce_checkpoint_generation(redis_client.incr(_checkpoint_generation_key(tenant_id, kb_id)))
    if generation == 0:
        raise RuntimeError("Redis returned an invalid GraphRAG checkpoint generation")
    logging.info("Advanced GraphRAG checkpoint generation kb=%s generation=%d", kb_id, generation)
    return generation


def _decode_redis_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return value


def _checkpoint_page_size(page_size: int | None) -> int:
    return page_size if page_size and page_size > 0 else CHECKPOINT_PAGE_SIZE


def _iter_checkpoint_keys(index_key: str, page_size: int | None):
    redis_client = getattr(REDIS_CONN, "REDIS", None)
    if redis_client is None or not hasattr(redis_client, "sscan_iter"):
        raise RuntimeError("Redis SSCAN is unavailable for GraphRAG checkpoint index iteration")
    return redis_client.sscan_iter(index_key, count=_checkpoint_page_size(page_size))


def _load_checkpoints_sync(
    tenant_id: str,
    kb_id: str,
    checkpoint_type: str,
    page_size: int | None,
    generation: int = 0,
) -> dict[str, Any]:
    checkpoints: dict[str, Any] = {}
    index_key = _checkpoint_index_key(tenant_id, kb_id, checkpoint_type, generation)
    try:
        checkpoint_keys = _iter_checkpoint_keys(index_key, page_size)
    except Exception:
        logging.exception("Failed to load GraphRAG checkpoint index type=%s kb=%s", checkpoint_type, kb_id)
        return checkpoints

    for checkpoint_key in checkpoint_keys:
        checkpoint_key = _decode_redis_value(checkpoint_key)
        try:
            value = REDIS_CONN.get(_checkpoint_data_key(tenant_id, kb_id, checkpoint_type, checkpoint_key, generation))
            value = _decode_redis_value(value)
            if not value:
                continue
            checkpoints[checkpoint_key] = json.loads(value)
        except Exception:
            logging.exception("Failed to parse GraphRAG checkpoint type=%s kb=%s key=%s", checkpoint_type, kb_id, checkpoint_key)
    logging.info("Loaded %d GraphRAG checkpoints type=%s kb=%s generation=%d", len(checkpoints), checkpoint_type, kb_id, generation)
    return checkpoints


async def load_checkpoints(
    tenant_id: str,
    kb_id: str,
    checkpoint_type: str,
    *,
    page_size: int | None = None,
    generation: int = 0,
) -> dict[str, Any]:
    generation = _coerce_checkpoint_generation(generation)
    # Preserve the historical thread-pool call shape for ordinary pause/resume.
    if generation == 0:
        return await thread_pool_exec(_load_checkpoints_sync, tenant_id, kb_id, checkpoint_type, page_size)
    return await thread_pool_exec(_load_checkpoints_sync, tenant_id, kb_id, checkpoint_type, page_size, generation)


async def save_checkpoint(
    tenant_id: str,
    kb_id: str,
    checkpoint_type: str,
    checkpoint_key: str,
    payload: Any,
    *,
    generation: int = 0,
) -> bool:
    generation = _coerce_checkpoint_generation(generation)
    index_key = _checkpoint_index_key(tenant_id, kb_id, checkpoint_type, generation)
    data_key = _checkpoint_data_key(tenant_id, kb_id, checkpoint_type, checkpoint_key, generation)
    try:
        redis_client = getattr(REDIS_CONN, "REDIS", None)
        if redis_client is None or not hasattr(redis_client, "pipeline"):
            logging.warning("GraphRAG checkpoint Redis client unavailable type=%s kb=%s key=%s", checkpoint_type, kb_id, checkpoint_key)
            return False
        pipeline = redis_client.pipeline(transaction=True)
        pipeline.set(data_key, json.dumps(payload, ensure_ascii=False), ex=CHECKPOINT_TTL_SECONDS)
        pipeline.sadd(index_key, checkpoint_key)
        pipeline.expire(index_key, CHECKPOINT_TTL_SECONDS)
        pipeline.execute()
        logging.info("Saved GraphRAG checkpoint type=%s kb=%s key=%s generation=%d", checkpoint_type, kb_id, checkpoint_key, generation)
        return True
    except Exception:
        logging.exception("Failed to save GraphRAG checkpoint type=%s kb=%s key=%s generation=%d", checkpoint_type, kb_id, checkpoint_key, generation)
        return False


async def cleanup_checkpoints(
    tenant_id: str,
    kb_id: str,
    checkpoint_type: str,
    *,
    page_size: int | None = None,
    generation: int = 0,
) -> bool:
    generation = _coerce_checkpoint_generation(generation)
    index_key = _checkpoint_index_key(tenant_id, kb_id, checkpoint_type, generation)
    try:
        cleaned_count = 0
        checkpoint_keys = _iter_checkpoint_keys(index_key, page_size)
        for checkpoint_key in checkpoint_keys:
            checkpoint_key = _decode_redis_value(checkpoint_key)
            REDIS_CONN.delete(_checkpoint_data_key(tenant_id, kb_id, checkpoint_type, checkpoint_key, generation))
            cleaned_count += 1
        REDIS_CONN.delete(index_key)
        logging.info("Cleaned up %d GraphRAG checkpoints type=%s kb=%s generation=%d", cleaned_count, checkpoint_type, kb_id, generation)
        return True
    except Exception:
        logging.exception("Failed to cleanup GraphRAG checkpoints type=%s kb=%s", checkpoint_type, kb_id)
        return False
