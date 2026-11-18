"""Runaway repetition of a generated answer (RC-144, invariant 242).

A runaway tail is an answer that ends in consecutive verbatim copies of one unit and has spent at least as much text
on those repeated copies as on everything else. The signal has one threshold, ``redundant >= kept``: the answer has
repeated itself for longer than it has said anything. It is not a length cap. A unit only counts when its primitive
root (the shortest piece the whole periodic tail repeats) carries ``SUBSTANTIVE_MIN_WORDS`` word tokens, the same
floor the answer dedupe uses, so repeated table cells, separators and citation fragments never qualify.
"""

import logging
import re

from common.llm_call_kind import trace_record

# The "substantive fragment" floor shared with the answer dedupe (vision_pipeline._DEDUP_MIN_WORDS).
SUBSTANTIVE_MIN_WORDS = 4

_WORD = re.compile(r"\w+")


def _z_function(s: str) -> list[int]:
    n = len(s)
    z = [0] * n
    left = right = 0
    for i in range(1, n):
        if i < right:
            z[i] = min(right - i, z[i - left])
        while i + z[i] < n and s[z[i]] == s[i + z[i]]:
            z[i] += 1
        if i + z[i] > right:
            left, right = i, i + z[i]
    return z


def runaway_tail(text: str) -> tuple[int, int] | None:
    """``(kept_len, period)`` when ``text`` ends in a runaway repetition, else None.

    ``z[p]`` of the reversed text is how far the tail repeats with period ``p``: the redundant copies after the
    first. A fire needs one full extra copy (``redundant >= p``) and ``redundant >= kept``; ``kept_len`` is the
    prefix plus the first copy. The tail of length ``p + redundant`` has period ``q`` iff ``z[q] >= p + redundant
    - q``; the smallest such ``q`` is the root the word floor applies to.
    """
    n = len(text or "")
    if n < 2:
        return None
    z = _z_function(text[::-1])
    for p in range(1, n // 2 + 1):
        redundant = z[p]
        if redundant < p or redundant < n - redundant:
            continue
        tail = p + redundant
        root = next(q for q in range(1, p + 1) if q == p or z[q] >= tail - q)
        if len(_WORD.findall(text[n - root:])) < SUBSTANTIVE_MIN_WORDS:
            continue
        return n - redundant, p
    return None


class RepetitionGuard:
    """Watches one generation attempt. ``feed`` checks the growing answer each time it has doubled since the last
    check (amortised linear work); ``finish`` checks once more at completion, before any length notice is added.
    A detector failure is traced and logged and counts as no fire: the guard never breaks a generation."""

    def __init__(self):
        self._next_check = 1
        self.fired: tuple[int, int, int] | None = None  # (fired_at, kept_len, period)

    def feed(self, text: str) -> bool:
        if len(text) < self._next_check:
            return False
        self._next_check = 2 * len(text)
        return self._check(text)

    def finish(self, text: str) -> bool:
        return self.fired is not None or self._check(text)

    def _check(self, text: str) -> bool:
        try:
            hit = runaway_tail(text)
        except Exception as exc:  # noqa: BLE001 - the guard must not break generation
            logging.warning("runaway repetition check failed: %s", exc)
            trace_record("answer.repetition_guard_error", error=str(exc))
            return False
        if hit is None:
            return False
        self.fired = (len(text), hit[0], hit[1])
        trace_record("answer.repetition_fired", fired_at=len(text), kept=hit[0], period=hit[1])
        logging.warning("runaway repetition: stopped at %d chars, period %d, kept %d", len(text), hit[1], hit[0])
        return True


def trim_runaway(answer: str) -> tuple[str, tuple[int, int] | None]:
    """The answer cut back to its kept part when it ends in a runaway repetition, plus ``(kept, period)``.
    Pure and deterministic: an answer whose generation the guard stopped reproduces the same cut here."""
    try:
        hit = runaway_tail(answer or "")
    except Exception as exc:  # noqa: BLE001
        logging.warning("runaway repetition trim failed: %s", exc)
        trace_record("answer.repetition_guard_error", error=str(exc))
        return answer, None
    if hit is None:
        return answer, None
    return answer[: hit[0]], hit
