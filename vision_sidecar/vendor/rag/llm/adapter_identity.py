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
"""Record which weights were loaded, at the moment they are loaded.

Phase B step B0. The local vision loader wraps its PEFT path in a bare
`except Exception` and falls back to `from_pretrained` on the base model, so a
corrupt, missing or incompatible adapter loads as the BASE model and every
measurement then compares the base against itself while reporting a fine-tune.

Identity CANNOT be recovered from the model object afterwards, which an earlier
version of this module got wrong:

* the loader calls `merge_and_unload()`, which folds the adapter into the weights
  and returns a plain model with **no `peft_config`** — so inspecting the object
  reports "no adapter" for a correctly loaded one;
* the vision wrapper's `.model` is deliberately `None` between operations,
  because weights live in a TTL cache.

So the load EVENT is recorded instead, by the loader itself, handed to the cache
and BOUND TO THE ENTRY it produced (a path is not an identity: the cache holds an
entry per model name, and several names can resolve to one snapshot). The
fingerprint is taken from the adapter ARTIFACT on disk — its config plus its weight files —
which is what actually distinguishes one training run from another. Two adapters
that share a rank and target modules but were trained differently produce
different files, and therefore different fingerprints.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from pathlib import Path

# A one-shot MAILBOX, not a registry. The loader records what it resolved; the
# cache TAKES that record and binds it to the entry it just built, leaving this
# empty. Nothing attests from here.
#
# It was a path-keyed registry until 2026-08-01, and that shape could not be made
# correct: the cache holds an entry per model NAME while a record was per PATH,
# so two names for one snapshot shared one record and it could only ever describe
# whichever loaded last. Three separate false-attestation bugs came out of that
# single mismatch (orphaned records on eviction, an overwritten record left by a
# failed re-load, and a surviving adapter claim after the adapted alias was
# evicted). Binding identity to the entry removes the class, not the instances.
_PENDING: dict[str, dict] = {}
_LOCK = threading.Lock()

ADAPTER_WEIGHT_FILES = ("adapter_model.safetensors", "adapter_model.bin")


class AdapterNotLoaded(RuntimeError):
    """Raised when an adapter was required but the base model is what loaded."""


def adapter_artifact_fingerprint(adapter_path: str | Path) -> str | None:
    """A digest of the adapter ARTIFACT: its config and its weights.

    The weight file is what separates two training runs that share a rank and
    target modules, so hashing the config alone would let different adapters
    compare as identical.
    """
    directory = Path(adapter_path)
    config_file = directory / "adapter_config.json"
    if not config_file.exists():
        return None
    digest = hashlib.sha256()
    try:
        # Config first, canonicalised so key order cannot change the digest.
        digest.update(json.dumps(json.loads(config_file.read_text()), sort_keys=True).encode("utf-8"))
        for name in ADAPTER_WEIGHT_FILES:
            weights = directory / name
            if not weights.exists():
                continue
            with weights.open("rb") as handle:
                for block in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(block)
            break
    except Exception:
        logging.exception("could not fingerprint the adapter at %s", directory)
        return None
    return digest.hexdigest()[:16]


def record_load(model_path: str, *, adapter_loaded: bool, adapter_path: str | None = None, reason: str = "") -> dict:
    """Called by the loader with what actually happened. This is the evidence."""
    entry = {
        "model_path": model_path,
        "adapter_loaded": bool(adapter_loaded),
        "adapter_path": adapter_path,
        "fingerprint": adapter_artifact_fingerprint(adapter_path) if adapter_loaded and adapter_path else None,
        "reason": reason,
    }
    with _LOCK:
        _PENDING[model_path] = entry
    if adapter_loaded:
        logging.info("vision model %s loaded WITH adapter %s (%s)", model_path, adapter_path, entry["fingerprint"])
    elif reason:
        # The silent fallback is the whole problem; make it audible.
        logging.warning("vision model %s loaded as the BASE model — the adapter path failed: %s", model_path, reason)
    return entry


def take_load(model_path: str) -> dict | None:
    """Collect and CLEAR what the loader just recorded for this path.

    Taking rather than reading is what keeps the mailbox from becoming a registry
    again: after a load, nothing global describes any resident model, so no later
    load, failure or eviction can leave a stale claim behind.
    """
    with _LOCK:
        return _PENDING.pop(model_path, None)


def assert_adapter(identity: dict | None, *, expected_fingerprint: str | None = None) -> dict:
    """Fail LOUDLY unless an adapter really is what loaded for THESE weights.

    Takes the identity carried by the cache entry whose resources are held, not a
    path: a path does not identify a resident model. Call before any measurement
    that claims to be about an adapted model — a run that silently measured the
    base model is worse than no run, because it produces a number that looks like
    evidence and is not.
    """
    if identity is None:
        raise AdapterNotLoaded(
            "the held vision model carries no load record, so the weights in memory cannot be "
            "identified. Load it through the instrumented loader before measuring with it."
        )
    if not identity["adapter_loaded"]:
        raise AdapterNotLoaded(
            f"{identity['model_path']!r} loaded as the BASE model ({identity['reason'] or 'no adapter present'}). "
            f"The loader falls back silently when an adapter cannot be read, so this run would have measured "
            f"the base model while reporting it as adapted."
        )
    if expected_fingerprint and identity["fingerprint"] != expected_fingerprint:
        raise AdapterNotLoaded(
            f"a different adapter is loaded for {identity['model_path']!r}: expected {expected_fingerprint}, "
            f"found {identity['fingerprint']}. Comparing measurements across different adapters is not a comparison."
        )
    return identity


def reset_for_tests() -> None:
    with _LOCK:
        _PENDING.clear()
