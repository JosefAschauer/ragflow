"""Single-source-of-truth for chat-level Vision RAG toggles.

Read once at the start of each `chat()` invocation via `load_toggle_state(dialog)`
and threaded through downstream call sites instead of re-reading
`dialog.llm_setting`/`dialog.prompt_config` ad-hoc. This eliminates the drift
that allowed Stage 1 patch grounding to keep firing while the retrieval-side
gate at `rag/nlp/search.py` saw it disabled, and makes the degradation matrix
testable.

Boolean fields are resolved with the same defaults the rest of the codebase
uses (mirrors `vision_grounding_enabled`, `answer_faithfulness_check_enabled`,
and the empty-string conventions for rerank ids in `_DEFAULT_LLM_SETTING`).
Conversation memory is always on; operators tune its context budget through
`conversation_memory_context_size`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rag.utils.vision_rag import VISION_GROUNDING_ENABLED_DEFAULT


CONVERSATION_MEMORY_ENABLED_DEFAULT = True
CONVERSATION_MEMORY_CONTEXT_SIZE_DEFAULT = 8000
CONVERSATION_MEMORY_CONTEXT_SIZE_MIN = 1000
CONVERSATION_MEMORY_CONTEXT_SIZE_MAX = 32000
REFINE_MULTITURN_DEFAULT = True
ANSWER_FAITHFULNESS_CHECK_DEFAULT = True
ANSWER_REVISION_DEFAULT = False
STRUCTURED_CITATION_ATTRIBUTION_DEFAULT = False


def _coerce_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ("1", "true", "yes", "on"):
            return True
        if normalized in ("0", "false", "no", "off", ""):
            return False
    return default


def _has_rerank_id(value: Any) -> bool:
    return bool((value or "").strip()) if isinstance(value, str) else value is not None and bool(value)


def _coerce_int_range(value: Any, default: int, *, min_value: int, max_value: int) -> int:
    if value is None:
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(min_value, min(max_value, parsed))


@dataclass(frozen=True)
class VisionToggleState:
    """All chat-level Vision RAG toggles resolved against their defaults.

    Attributes mirror the names exposed on the chat settings UI; downstream
    code should read from this struct rather than re-deriving from
    `dialog.llm_setting`.
    """

    grounding_enabled: bool
    text_rerank_enabled: bool
    vision_rerank_enabled: bool
    refine_multiturn_enabled: bool
    conversation_memory_enabled: bool
    faithfulness_check_enabled: bool
    conversation_memory_context_size: int = CONVERSATION_MEMORY_CONTEXT_SIZE_DEFAULT
    # RC-230 (U1): the opt-in faithfulness revision. Its only reader is the revision site in `decorate_answer`;
    # the stream gate in `async_chat` reads it too, so both see the same coerced value.
    answer_revision_enabled: bool = ANSWER_REVISION_DEFAULT
    # RC-241 (invariant 256): claim-anchor attribution. A stored string "false" must stay off, so it is coerced here
    # like every other toggle instead of a raw `bool()` in `async_chat`.
    structured_citation_attribution: bool = STRUCTURED_CITATION_ATTRIBUTION_DEFAULT


def load_toggle_state(dialog: Any) -> VisionToggleState:
    """Read every Vision RAG toggle off `dialog` exactly once.

    `dialog` is a `Dialog` ORM instance or any object exposing
    `llm_setting` / `prompt_config` / `rerank_id` attributes.
    """
    llm_setting = getattr(dialog, "llm_setting", None) or {}
    prompt_config = getattr(dialog, "prompt_config", None) or {}
    legacy_memory_enabled = _coerce_bool(
        llm_setting.get("conversation_memory_enabled"),
        CONVERSATION_MEMORY_ENABLED_DEFAULT,
    )
    memory_context_size = _coerce_int_range(
        llm_setting.get("conversation_memory_context_size"),
        CONVERSATION_MEMORY_CONTEXT_SIZE_DEFAULT,
        min_value=CONVERSATION_MEMORY_CONTEXT_SIZE_MIN,
        max_value=CONVERSATION_MEMORY_CONTEXT_SIZE_MAX,
    )
    if "conversation_memory_context_size" not in llm_setting and legacy_memory_enabled is False:
        memory_context_size = CONVERSATION_MEMORY_CONTEXT_SIZE_MIN

    return VisionToggleState(
        grounding_enabled=_coerce_bool(
            llm_setting.get("vision_grounding_enabled"),
            VISION_GROUNDING_ENABLED_DEFAULT,
        ),
        text_rerank_enabled=_has_rerank_id(getattr(dialog, "rerank_id", None)),
        vision_rerank_enabled=_has_rerank_id(llm_setting.get("vision_rerank_id")),
        refine_multiturn_enabled=_coerce_bool(
            prompt_config.get("refine_multiturn"),
            REFINE_MULTITURN_DEFAULT,
        ),
        conversation_memory_enabled=True,
        conversation_memory_context_size=memory_context_size,
        faithfulness_check_enabled=_coerce_bool(
            llm_setting.get("answer_faithfulness_check"),
            ANSWER_FAITHFULNESS_CHECK_DEFAULT,
        ),
        answer_revision_enabled=_coerce_bool(
            llm_setting.get("answer_revision_enabled"),
            ANSWER_REVISION_DEFAULT,
        ),
        structured_citation_attribution=_coerce_bool(
            llm_setting.get("structured_citation_attribution"),
            STRUCTURED_CITATION_ATTRIBUTION_DEFAULT,
        ),
    )
