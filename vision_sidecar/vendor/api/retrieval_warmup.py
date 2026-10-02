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
"""Load the retrieval-side models before a user's first query needs them.

Measured on this deployment: the first retrieval in a fresh process took 23-41s
while steady state on the same query was ~3s, and the largest single term is the
LAZY load of the sparse encoder — `naver/splade-v3-distilbert` alone took
**15.73s**, after which encodes cost 0.01s. Nothing warmed it, so the first chat
after every restart or deploy paid that, and it read as slow retrieval rather
than a one-off load.

Stated honestly, because the numbers do not close the gap: 15.73s does NOT by
itself explain a 23-41s first call, and the ~3s steady state (of which only
~270ms is query embedding plus vector search) is not yet attributed. The local
vision model is a second known lazy path — it loads through its own cache and
evicts after an idle TTL — and is deliberately NOT warmed here until its cold
cost is measured, since it can hold substantial GPU memory. This module fixes the
term that was measured, and claims nothing about the rest.

It also does not GUARANTEE a fast first query: the thread starts just before the
server serves, so a request arriving inside the load window still waits for it —
the same wait it would have paid anyway, not a new one.

The set of models to warm is READ FROM THE DATASETS, never hardcoded: whichever
sparse mode/model the vision-enabled datasets actually declare is what gets
loaded. A deployment with no vision datasets warms nothing.

Fail-open by construction: this is an optimisation, so every failure is logged
and swallowed. A model that cannot be pre-loaded is simply loaded lazily later,
exactly as before.
"""

import logging
import os
import threading
import time

WARMUP_DISABLED_ENV = "RAGFLOW_DISABLE_RETRIEVAL_WARMUP"


def _declared_sparse_models() -> set[tuple[str, str]]:
    """(mode, model_name) pairs the vision-enabled datasets actually declare.

    Read under a DB connection context, like every other non-request DB access,
    and gated on the same condition the request path uses: `_resolve_vision_context`
    returns immediately unless the doc engine is Qdrant (`rag/nlp/search.py:271`),
    so on any other engine these models are never used and must not be loaded.
    """
    from api.db.db_models import DB, Knowledgebase
    from rag.utils.vision_rag import is_vision_enabled, vision_sparse_mode, vision_sparse_model_id

    from common import settings

    if not settings.DOC_ENGINE_QDRANT:
        return set()

    declared: set[tuple[str, str]] = set()
    with DB.connection_context():
        for kb in Knowledgebase.select(Knowledgebase.parser_config):
            config = kb.parser_config or {}
            if not is_vision_enabled(config):
                continue
            mode = vision_sparse_mode(config)
            if not mode or mode == "off":
                continue
            declared.add((mode, vision_sparse_model_id(config) or ""))
    return declared


def _warm() -> None:
    from rag.utils.vision_sparse import get_vision_sparse_model

    try:
        declared = _declared_sparse_models()
    except Exception:
        logging.exception("retrieval warm-up: could not read dataset sparse settings; skipping")
        return
    if not declared:
        logging.info("retrieval warm-up: no vision dataset declares a sparse model; nothing to warm")
        return

    for mode, model_name in sorted(declared):
        started = time.time()
        try:
            model = get_vision_sparse_model(mode, model_name or None)
            if model is None:
                logging.info("retrieval warm-up: %s/%s resolved to no model", mode, model_name)
                continue
            # Load is lazy in some backends; one encode proves the weights are in.
            model.encode_queries("warm up")
            logging.info("retrieval warm-up: %s/%s ready in %.2fs", mode, model_name or "default", time.time() - started)
        except Exception:
            logging.exception("retrieval warm-up: %s/%s failed after %.2fs; it will load lazily", mode, model_name, time.time() - started)


def start_retrieval_warmup() -> threading.Thread | None:
    """Warm in a daemon thread so startup is never delayed by it."""
    if os.environ.get(WARMUP_DISABLED_ENV, "").strip().lower() in {"1", "true", "yes"}:
        logging.info("retrieval warm-up disabled by %s", WARMUP_DISABLED_ENV)
        return None
    thread = threading.Thread(target=_warm, daemon=True, name="retrieval-warmup")
    thread.start()
    return thread
