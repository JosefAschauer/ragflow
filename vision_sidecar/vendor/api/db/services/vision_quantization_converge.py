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
"""RC-357 (invariant 292): converge a dataset's vision collection quantization to its row.

The dataset row is authoritative (operator decision D2): while the row enables vision, the current generation's
collection, when it exists, carries the row's mode on ``vision_dense`` and ``vision_late`` (``on_disk`` true exactly
when the mode is not ``none``). A settings save writes no store state under its row lock; after the commit the writer's
thread submits ``converge_vision_quantization`` here (``dataset_api_service._save_then_submit_converge``). The generation
sweep (``scripts/sweep_vision_generations.py --apply``) runs it too.

A pass: (a) read the row (autocommit, outside any transaction); row gone or vision off -> CONVERGED. (b) strict-read
the current generation's collection; absent or equal -> CONVERGED. (c) the stall rule. (d) write the row's mode; the
next pass always follows, so C never ends right after a write. A read error in (a) or (b) ends UNKNOWN.

Stall rule: a pass is NEW when its row read (generation, mode) differs from the previous pass's (or it is the first).
A non-new pass that still finds a difference gets one more write; a second consecutive non-new pass that finds one ends
UNCONVERGED. A new pass needs a save committed meanwhile, and between two new passes there are at most two writes, so
C ends; there is no iteration cap. Design: docs/develop/audits/prodbug_round4_20261025/rc357_design_20261130.md."""

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass

CONVERGED = "CONVERGED"
UNCONVERGED = "UNCONVERGED"
UNKNOWN = "UNKNOWN"

# The reader's value for a collection-level quantization config (plan S3): a per-vector write cannot change it.
COLLECTION_LEVEL = "unknown-collection-level"

# Long-lived (never a ``with`` block: its exit would wait for a stalled call). An abandoned C (past the route's
# deadline) still finishes the whole rule here.
_VISION_CONVERGE_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rc357-converge")


@dataclass(frozen=True)
class ConvergeOutcome:
    state: str  # CONVERGED | UNCONVERGED | UNKNOWN
    mode: str | None  # the row's mode at the last row read
    read: str | None  # the reader's last value (None: absent or not read)
    reason: str


def _read_row(dataset_id: str):
    """The dataset row as ``(owner tenant_id, vision_generation, parser_config)``, or None when it is gone. A plain
    autocommit SELECT in its own connection context, never inside a transaction: a transaction's snapshot could hide
    a save committed on another connection (design pin 18)."""
    from api.db.db_models import DB, Knowledgebase

    if DB.in_transaction():
        raise RuntimeError("the converge row read must not run inside a transaction")
    with DB.connection_context():
        row = (Knowledgebase.select(Knowledgebase.tenant_id, Knowledgebase.vision_generation, Knowledgebase.parser_config)
               .where(Knowledgebase.id == dataset_id).first())
    if row is None:
        return None
    return str(row.tenant_id), int(row.vision_generation or 0), row.parser_config or {}


def converge_vision_quantization(dataset_id: str, *, store, read_row=None) -> ConvergeOutcome:
    """Run the converge rule for one dataset. Never raises: an unexpected error ends UNKNOWN with it as the reason.
    Logs at ERROR whenever the end state is not CONVERGED."""
    seen = {"mode": None, "read": None}
    try:
        outcome = _converge(dataset_id, store, read_row or _read_row, seen)
    except Exception as exc:  # noqa: BLE001 - the future must never raise (plan S4, sol r1 M1a)
        logging.exception("RC-357: vision quantization converge of dataset %s failed unexpectedly", dataset_id)
        outcome = ConvergeOutcome(UNKNOWN, seen["mode"], seen["read"], f"unexpected error: {exc}")
    if outcome.state != CONVERGED:
        logging.error("RC-357: vision quantization of dataset %s ended %s: mode=%s read=%s reason=%s",
                      dataset_id, outcome.state, outcome.mode, outcome.read, outcome.reason)
    return outcome


def _converge(dataset_id, store, read_row, seen) -> ConvergeOutcome:
    # S6: the store check comes first, before any database read (harness stores without the reader stay inert).
    if not hasattr(store, "vision_quantization_state"):
        return ConvergeOutcome(CONVERGED, None, None, "not a Qdrant store")
    from rag.utils.vision_rag import vision_index_name, vision_quantization

    previous = None
    stalled = 0
    while True:
        # (a) the row
        try:
            row = read_row(dataset_id)
        except Exception as exc:
            return ConvergeOutcome(UNKNOWN, seen["mode"], seen["read"], f"the dataset row could not be read ({exc})")
        if row is None:
            return ConvergeOutcome(CONVERGED, None, seen["read"], "dataset row gone")
        tenant_id, generation, parser_config = row
        mode = vision_quantization(parser_config)
        seen["mode"] = mode
        if not (parser_config or {}).get("enable_vision_rag"):
            return ConvergeOutcome(CONVERGED, mode, seen["read"], "vision off")
        is_new = (generation, mode) != previous
        previous = (generation, mode)
        collection = vision_index_name(tenant_id, dataset_id, generation=generation)
        # (b) the collection
        try:
            read = store.vision_quantization_state(collection)
        except Exception as exc:
            return ConvergeOutcome(UNKNOWN, mode, seen["read"], f"the vision collection {collection} could not be read ({exc})")
        seen["read"] = read
        if read is None:
            return ConvergeOutcome(CONVERGED, mode, None, "collection absent")
        if read == mode:
            return ConvergeOutcome(CONVERGED, mode, read, "collection matches the row")
        if read == COLLECTION_LEVEL:
            return ConvergeOutcome(UNKNOWN, mode, read, f"the vision collection {collection} has a collection-level "
                                                        "quantization config, which needs an operator fix")
        # (c) the stall rule
        stalled = 0 if is_new else stalled + 1
        if stalled >= 2:
            return ConvergeOutcome(UNCONVERGED, mode, read, f"the vision collection {collection} still reads '{read}' "
                                                            "after a repeated write")
        # (d) the write; the next pass reads again whatever the write did
        try:
            store.set_vision_quantization(collection, mode)
        except Exception as exc:
            logging.warning("RC-357: writing vision quantization '%s' to %s failed (%s); reading again", mode, collection, exc)


def submit_vision_converge(dataset_id: str) -> Future:
    """Submit C for ``dataset_id`` on the long-lived converge pool. Called by the settings route's writer thread right
    after a committed save. The store is the process's doc store (C is a no-op unless it is Qdrant)."""
    from common import settings

    return _VISION_CONVERGE_EXECUTOR.submit(converge_vision_quantization, dataset_id, store=settings.docStoreConn)
