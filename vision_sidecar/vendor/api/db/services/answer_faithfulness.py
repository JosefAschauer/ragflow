"""Lightweight LLM-as-judge faithfulness verifier for chat answers.

Runs a single extra LLM call against the same answer model with a tight
SUPPORTED/UNSUPPORTED rubric. A REJECT verdict is surfaced as a deterministic
notice by the caller; the verifier never substitutes or hides the answer.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass
from typing import Any

from common.text_repetition import trim_runaway
from rag.prompts.generator import ANSWER_FAITHFULNESS_CHECK_PROMPT, ANSWER_REVISION_PROMPT, FAITHFULNESS_NOTICE_PROMPT, FAITHFULNESS_REPAIR_PROMPT, PROMPT_JINJA_ENV

# Default behaviour when the toggle is unset in llm_setting. On — the user
# explicitly asked for hallucinations to be killed. The toggle exists for
# people who want raw model output for debugging.
ANSWER_FAITHFULNESS_CHECK_DEFAULT = True

# A successful verifier reply must start with one of these tokens. Anything
# else is treated as a parse failure and the answer passes through (we never
# block answers on a flaky verifier).
_OK_PREFIX = re.compile(r"^\s*OK\b", re.IGNORECASE)
_REJECT_PREFIX = re.compile(r"^\s*REJECT\b", re.IGNORECASE)

# If the candidate answer is shorter than this it's treated as a refusal-style
# reply that doesn't need verification (refusals are SUPPORTED by definition).
_MIN_VERIFIABLE_ANSWER_CHARS = 30

_ANSWER_FAITHFULNESS_TIMEOUT_SECONDS = 20.0
_ANSWER_REPAIR_TIMEOUT_SECONDS = 20.0
_ANSWER_REVISION_TIMEOUT_SECONDS = 30.0


def _timeout_seconds(value: float | int | str | None, env_key: str, default: float) -> float | None:
    raw = value if value is not None else os.environ.get(env_key, default)
    try:
        timeout = float(raw)
    except (TypeError, ValueError):
        timeout = default
    return timeout if timeout > 0 else None


@dataclass(frozen=True)
class FaithfulnessVerdict:
    passed: bool
    reason: str
    raw_verdict: str = ""
    unfaithful_spans: tuple[str, ...] = ()
    evidence_used_indices: tuple[int, ...] = ()
    skipped: bool = False

    def __iter__(self):
        """Back-compat for older tests/callers that unpack ``(passed, text)``."""
        yield self.passed
        if self.reason.startswith(("unparseable:", "verifier-error:")):
            yield self.reason
        else:
            yield self.raw_verdict or self.reason

    def to_trace(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "reason": self.reason,
            "raw_verdict": self.raw_verdict,
            "unfaithful_spans": list(self.unfaithful_spans),
            "evidence_used_indices": list(self.evidence_used_indices),
            "skipped": self.skipped,
        }


@dataclass(frozen=True)
class AnswerRevisionResult:
    revised_answer: str
    revised: bool
    reason: str


def answer_faithfulness_check_enabled(llm_setting: dict | None) -> bool:
    val = (llm_setting or {}).get("answer_faithfulness_check")
    if val is None:
        return ANSWER_FAITHFULNESS_CHECK_DEFAULT
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes", "on")
    return ANSWER_FAITHFULNESS_CHECK_DEFAULT


def _strip_citation_markers(answer: str) -> str:
    return re.sub(r"\[(?:ID:)?\d+\]", "", answer or "").strip()


def _citation_indices(answer: str) -> tuple[int, ...]:
    indices = []
    seen = set()
    for match in re.finditer(r"\[(?:ID:)?(\d+)\]", answer or ""):
        value = int(match.group(1))
        if value in seen:
            continue
        seen.add(value)
        indices.append(value)
    return tuple(indices)


def _reject_reason(verdict: str) -> str:
    reason = re.sub(r"^\s*REJECT\s*:?\s*", "", verdict or "", flags=re.IGNORECASE).strip()
    return reason or "unsupported content"


def render_faithfulness_notice(verdict: FaithfulnessVerdict, *, answer_position: str = "below") -> str:
    """Render the user-facing notice for a failed faithfulness verdict."""
    if verdict.passed:
        return ""
    return PROMPT_JINJA_ENV.from_string(FAITHFULNESS_NOTICE_PROMPT).render(
        reason=verdict.reason,
        unfaithful_spans=verdict.unfaithful_spans,
        evidence_used_indices=verdict.evidence_used_indices,
        answer_position=answer_position,
    ).strip()


async def verify_answer_faithfulness(
    *,
    answer_mdl: Any,
    question: str,
    evidence: str,
    answer: str,
    llm_setting: dict | None = None,
    timeout_seconds: float | int | str | None = None,
) -> FaithfulnessVerdict:
    """Return a structured verdict. On parse failure or model error, passes.

    ``passed=False`` means the verifier explicitly emitted REJECT. The caller
    should surface a notice, not replace the answer.
    """
    if not answer_faithfulness_check_enabled(llm_setting):
        return FaithfulnessVerdict(True, "disabled", skipped=True)
    if answer_mdl is None:
        return FaithfulnessVerdict(True, "no-model", skipped=True)

    cleaned_answer = _strip_citation_markers(answer)
    if len(cleaned_answer) < _MIN_VERIFIABLE_ANSWER_CHARS:
        return FaithfulnessVerdict(True, "short-answer", skipped=True)
    if not (evidence or "").strip():
        return FaithfulnessVerdict(True, "no-evidence", skipped=True)

    prompt = PROMPT_JINJA_ENV.from_string(ANSWER_FAITHFULNESS_CHECK_PROMPT).render(
        question=question or "",
        evidence=evidence,
        answer=cleaned_answer,
    )
    timeout = _timeout_seconds(
        timeout_seconds,
        "ANSWER_FAITHFULNESS_TIMEOUT_SECONDS",
        _ANSWER_FAITHFULNESS_TIMEOUT_SECONDS,
    )
    try:
        verdict = await asyncio.wait_for(
            answer_mdl.async_chat(
                prompt,
                [{"role": "user", "content": "Verify."}],
                {"temperature": 0.0, "max_tokens": 96},
            ),
            timeout=timeout,
        )
    except (asyncio.TimeoutError, TimeoutError):
        reason = f"verifier-timeout: {timeout:g}s" if timeout else "verifier-timeout"
        logging.warning("Answer faithfulness check timed out after %ss (passing through)", timeout)
        return FaithfulnessVerdict(True, reason, skipped=True)
    except Exception as exc:
        logging.warning("Answer faithfulness check failed (passing through): %s", exc)
        return FaithfulnessVerdict(True, f"verifier-error: {exc}", skipped=True)

    verdict = (verdict or "").strip()
    if _REJECT_PREFIX.match(verdict):
        logging.info("Answer faithfulness check REJECT: %s", verdict[:200])
        reason = _reject_reason(verdict)
        return FaithfulnessVerdict(
            False,
            reason,
            raw_verdict=verdict,
            unfaithful_spans=(reason,),
            evidence_used_indices=_citation_indices(answer),
        )
    if _OK_PREFIX.match(verdict):
        return FaithfulnessVerdict(True, verdict, raw_verdict=verdict, evidence_used_indices=_citation_indices(answer))
    logging.info("Answer faithfulness check unparseable verdict (passing through): %s", verdict[:200])
    return FaithfulnessVerdict(True, f"unparseable: {verdict[:120]}", raw_verdict=verdict, skipped=True)


async def repair_unfaithful_answer(
    *,
    answer_mdl: Any,
    original_answer: str,
    verdict: FaithfulnessVerdict,
    timeout_seconds: float | int | str | None = None,
) -> str | None:
    """Ask the answer model to rewrite ``original_answer`` with the rejected
    claims excised. Returns the revised answer text, or ``None`` if the
    repair model call fails / returns empty.

    The repair model is the same model that produced the answer (one extra
    call per rejected answer). The prompt instructs it to remove the
    flagged content and bridge the cut — NOT to invent replacement content
    from training knowledge. The caller MUST re-verify the result; the
    repaired answer is not guaranteed faithful on its own.

    .. note::

       **The default chat pipeline does NOT call this function.** P14
       (2026-05-22) removed the repair-then-swap path from
       ``api/db/services/dialog_service.py::async_chat`` because silently
       replacing the user-visible answer violates the
       ``feedback_core_contracts.md`` "no hiding problems" rule. The
       chat path now surfaces the ORIGINAL grounded answer with a soft
       notice listing the flagged spans; the user decides which claims
       to trust.

       This function and its prompt remain in the codebase for explicit
       hard-retry callers (e.g. a future "auto-fix" UI control where
       the user opts in to a sanitized rewrite). Callers MUST re-verify
       and MUST surface the swap to the user so the no-hiding contract
       is preserved.
    """
    if verdict.passed or answer_mdl is None:
        return None
    unfaithful_reason = verdict.reason or "unsupported content"
    if verdict.unfaithful_spans:
        unfaithful_reason = "\n".join(
            f"- {span}" for span in verdict.unfaithful_spans
        )
    prompt = PROMPT_JINJA_ENV.from_string(FAITHFULNESS_REPAIR_PROMPT).render(
        original_answer=original_answer,
        unfaithful_reason=unfaithful_reason,
    )
    timeout = _timeout_seconds(
        timeout_seconds,
        "ANSWER_REPAIR_TIMEOUT_SECONDS",
        _ANSWER_REPAIR_TIMEOUT_SECONDS,
    )
    try:
        repaired = await asyncio.wait_for(
            answer_mdl.async_chat(
                prompt,
                [{"role": "user", "content": "Revise."}],
                {"temperature": 0.0},
            ),
            timeout=timeout,
        )
    except (asyncio.TimeoutError, TimeoutError):
        logging.warning("Answer faithfulness repair timed out after %ss (passing through original)", timeout)
        return None
    except Exception as exc:
        logging.warning("Answer faithfulness repair failed (passing through original): %s", exc)
        return None
    repaired = (repaired or "").strip() if isinstance(repaired, str) else ""
    if repaired.startswith("**ERROR**"):
        # Fork (Go-lab register, 2026-10-20): the model's error text is not a repaired answer.
        logging.warning("Answer faithfulness repair failed (passing through original): %s", repaired)
        return None
    if not repaired:
        return None
    return repaired


async def revise_unfaithful_answer(
    *,
    answer: str,
    evidence: str,
    verdict: FaithfulnessVerdict,
    chat_mdl: Any,
    max_tokens: int,
    timeout_seconds: float | int | str | None = None,
    citations_off: bool = False,
) -> AnswerRevisionResult:
    """Explicit opt-in revision pass for unsupported claims.

    The default chat path must still surface the faithfulness notice unless the
    caller explicitly enables revision and persists the revision trace.
    ``citations_off`` (RC-232a): the turn has citations disabled, so the prompt asks for no markers.
    """
    if verdict.passed:
        return AnswerRevisionResult(answer, False, "verdict_passed")
    if chat_mdl is None:
        return AnswerRevisionResult(answer, False, "no_model")
    if not verdict.unfaithful_spans:
        return AnswerRevisionResult(answer, False, "no_unfaithful_spans")
    prompt = PROMPT_JINJA_ENV.from_string(ANSWER_REVISION_PROMPT).render(
        answer=answer,
        evidence=evidence,
        unsupported_claims="\n".join(f"- {span}" for span in verdict.unfaithful_spans),
        ambiguous_claims="",
        citations_off=citations_off,
    )
    timeout = _timeout_seconds(
        timeout_seconds,
        "ANSWER_REVISION_TIMEOUT_SECONDS",
        _ANSWER_REVISION_TIMEOUT_SECONDS,
    )
    try:
        revised = await asyncio.wait_for(
            chat_mdl.async_chat(
                prompt,
                [{"role": "user", "content": "Revise."}],
                {"temperature": 0.0, "max_tokens": max(1, int(max_tokens or 512))},
                stop_on_repetition=True,
            ),
            timeout=timeout,
        )
    except (asyncio.TimeoutError, TimeoutError):
        reason = f"revision-timeout: {timeout:g}s" if timeout else "revision-timeout"
        logging.warning("Answer revision timed out after %ss (passing through original)", timeout)
        return AnswerRevisionResult(answer, False, reason)
    except Exception as exc:
        logging.warning("Answer revision failed (passing through original): %s", exc)
        return AnswerRevisionResult(answer, False, f"revision_error: {exc}")
    revised = (revised or "").strip() if isinstance(revised, str) else ""
    if revised.startswith("**ERROR**"):
        # Fork (Go-lab register, 2026-10-20): the model's error text is not a revised answer.
        logging.warning("Answer revision failed (passing through original): %s", revised)
        return AnswerRevisionResult(answer, False, f"revision_error: {revised}")
    if not revised:
        return AnswerRevisionResult(answer, False, "empty_revision")
    if trim_runaway(revised)[1] is not None:
        # RC-144: a revision that ran into a runaway repetition is not a revised answer; the original stands and
        # the reason is persisted in the revision trace.
        logging.warning("Answer revision ran into a runaway repetition (passing through original)")
        return AnswerRevisionResult(answer, False, "revision_repetition")
    return AnswerRevisionResult(revised, True, "revised")
