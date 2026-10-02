"""Pins for adapter identity (Phase B, step B0).

The vision loader wraps its PEFT path in a bare `except Exception` and falls back
to the BASE model. Silently: a corrupt or missing adapter loads fine, runs fine,
and measures the base model against itself while the report says "fine-tuned".

Two designs were wrong before this one, and both are pinned here so they cannot
come back. Recovering identity FROM the model object fails in both directions —
`merge_and_unload()` returns a plain model with no `peft_config`, and the
wrapper's `.model` is deliberately `None` between operations because weights live
in a TTL cache. Recording it in a PATH-KEYED GLOBAL fails because the cache holds
an entry per model NAME and several names can resolve to one snapshot, so one
record could only ever describe whichever loaded last; that mismatch produced
three separate false attestations. Identity is now recorded at load time, taken
from a one-shot mailbox, and BOUND TO THE CACHE ENTRY.
"""

import json

import pytest

from rag.llm import adapter_identity
from rag.llm.adapter_identity import (
    AdapterNotLoaded,
    adapter_artifact_fingerprint,
    assert_adapter,
    record_load,
    take_load,
)


@pytest.fixture(autouse=True)
def _clean():
    adapter_identity.reset_for_tests()
    yield
    adapter_identity.reset_for_tests()


def _adapter(tmp_path, *, r=16, weights=b"weights-A"):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "adapter_config.json").write_text(json.dumps({"r": r, "peft_type": "LORA"}))
    (tmp_path / "adapter_model.safetensors").write_bytes(weights)
    return tmp_path


# --------------------------------------------------------------------------
# What the guard is for
# --------------------------------------------------------------------------

def test_measuring_the_base_model_by_accident_is_refused():
    """THE point: the silent fallback becomes a loud stop."""
    record_load("/models/jina", adapter_loaded=False, reason="FileNotFoundError: adapter_config.json")
    with pytest.raises(AdapterNotLoaded) as caught:
        assert_adapter(take_load("/models/jina"))
    assert "BASE model" in str(caught.value)


def test_a_model_with_no_identity_is_refused():
    """Absence of evidence is not evidence: weights carrying no record cannot be
    identified at all, so they cannot be measured under an adapter's name."""
    with pytest.raises(AdapterNotLoaded) as caught:
        assert_adapter(None)
    assert "no load record" in str(caught.value)


def test_a_loaded_adapter_passes_and_carries_its_fingerprint(tmp_path):
    path = str(_adapter(tmp_path))
    record_load(path, adapter_loaded=True, adapter_path=path)
    identity = assert_adapter(take_load(path))
    assert identity["adapter_loaded"] is True and identity["fingerprint"]


def test_a_different_adapter_is_refused(tmp_path):
    """Comparing two measurements taken under different adapters is not a
    comparison."""
    path = str(_adapter(tmp_path))
    record_load(path, adapter_loaded=True, adapter_path=path)
    with pytest.raises(AdapterNotLoaded) as caught:
        assert_adapter(take_load(path), expected_fingerprint="0000000000000000")
    assert "different adapter" in str(caught.value)


# --------------------------------------------------------------------------
# The fingerprint identifies the artifact, not just its shape
# --------------------------------------------------------------------------

def test_two_adapters_with_the_SAME_config_but_different_weights_differ(tmp_path):
    """The failure the first design had: hashing only rank and target modules
    made two separately trained adapters compare as identical, so a comparison
    across them would have looked valid."""
    a = adapter_artifact_fingerprint(_adapter(tmp_path / "a", weights=b"weights-A"))
    b = adapter_artifact_fingerprint(_adapter(tmp_path / "b", weights=b"weights-B"))
    assert a and b and a != b


def test_the_config_also_participates_in_the_fingerprint(tmp_path):
    a = adapter_artifact_fingerprint(_adapter(tmp_path / "a", r=16))
    b = adapter_artifact_fingerprint(_adapter(tmp_path / "b", r=32))
    assert a != b


def test_the_fingerprint_is_stable_for_the_same_artifact(tmp_path):
    path = _adapter(tmp_path)
    assert adapter_artifact_fingerprint(path) == adapter_artifact_fingerprint(path)


def test_a_directory_without_an_adapter_has_no_fingerprint(tmp_path):
    assert adapter_artifact_fingerprint(tmp_path) is None


# --------------------------------------------------------------------------
# The loader must record, and the record must not become a registry
# --------------------------------------------------------------------------

def test_the_loader_records_both_outcomes():
    """Pins the WIRING. Without the call in the loader this module records
    nothing and every assert_adapter would fail for the wrong reason."""
    import ast
    import inspect

    import rag.llm.vision_retrieval_model as module

    source = inspect.getsource(module._load_local_model)
    tree = ast.parse(source.lstrip())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "record_load"]
    assert len(calls) >= 2, "the loader must record BOTH the adapter path and the base-model fallback"
    kwargs = [{k.arg: ast.unparse(k.value) for k in c.keywords} for c in calls]
    assert any(kw.get("adapter_loaded") == "True" for kw in kwargs)
    assert any(kw.get("adapter_loaded") == "False" for kw in kwargs)


def test_the_fallback_is_no_longer_silent(caplog):
    """The bare `except Exception` still falls back — deliberately, since a plain
    model directory has no adapter — but it must now say so.

    The REASON is what makes it audible: `record_load` only warns when one is
    given, so dropping the argument silences the fallback while leaving both
    wiring pins green (codex review 2026-08-01)."""
    import ast
    import inspect
    import logging

    import rag.llm.vision_retrieval_model as module

    tree = ast.parse(inspect.getsource(module._load_local_model).lstrip())
    fallback = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "record_load"
        and any(k.arg == "adapter_loaded" and ast.unparse(k.value) == "False" for k in n.keywords)
    ]
    assert fallback, "the base-model fallback is not recorded at all"
    reason = [k for k in fallback[0].keywords if k.arg == "reason"]
    assert reason, "the fallback is recorded without a reason, so it logs nothing"
    assert "adapter_error" in ast.unparse(reason[0].value), "the reason does not carry what actually failed"

    # ...and a reason really does produce the warning.
    with caplog.at_level(logging.WARNING):
        record_load("/tmp/vision-test-snapshots/quiet", adapter_loaded=False, reason="FileNotFoundError")
    assert any("BASE model" in r.getMessage() for r in caplog.records), "the fallback logged nothing"


def test_taking_a_record_clears_it():
    """The mailbox must not become a registry again: after a load, nothing global
    describes any resident model, so no later load, failure or eviction can leave
    a stale claim behind."""
    record_load("/models/jina", adapter_loaded=True, adapter_path="/models/jina")
    assert take_load("/models/jina") is not None
    assert take_load("/models/jina") is None, "the record survived being taken"


# --------------------------------------------------------------------------
# Identity belongs to the ENTRY. These are the three false attestations that
# a path-keyed record produced, each reproduced live before the redesign.
# --------------------------------------------------------------------------

# Synthetic snapshot paths live under /tmp, not /root: `adapter_artifact_fingerprint`
# stats the directory, and an unprivileged interpreter raises PermissionError on a
# 0700 /root before the test body runs (codex review 2026-08-01). These paths are
# never created — they only have to be inert.
def _stub_loader(module, path, loader):
    """Point the cache's resolution at `path` and its adapter at `loader`."""
    originals = (module._resolve_snapshot_path, module._load_config_dict, module.HuggingFaceVisionRetrieval._resolve_adapter)
    module._resolve_snapshot_path = lambda *a, **k: path
    module._load_config_dict = lambda *a, **k: {}
    module.HuggingFaceVisionRetrieval._resolve_adapter = classmethod(lambda c, *a, **k: loader)
    return originals


def _restore_loader(module, originals):
    module._resolve_snapshot_path, module._load_config_dict, module.HuggingFaceVisionRetrieval._resolve_adapter = originals


def test_identity_is_carried_by_the_entry_not_by_a_global():
    """The structural fix. A path is not an identity: the cache holds an entry per
    model NAME and several names can resolve to one snapshot."""
    import rag.llm.vision_retrieval_model as module

    path = "/tmp/vision-test-snapshots/models--jinaai/bound"

    class _Loads:
        @classmethod
        def load(cls, *args, **kwargs):
            record_load(path, adapter_loaded=True, adapter_path=path)
            return object(), object()

    cls = module.HuggingFaceVisionRetrieval
    originals = _stub_loader(module, path, _Loads)
    try:
        key, entry = cls._acquire_cache_entry("jina-bound")
        try:
            assert entry.identity is not None, "the entry does not carry what the loader recorded"
            assert entry.identity["adapter_loaded"] is True
            assert take_load(path) is None, "the record was left in the global mailbox"
        finally:
            cls._release_cache_entry(key, entry)
    finally:
        _restore_loader(module, originals)
        with cls._lock:
            cls._instances.pop(("HuggingFaceVisionRetrieval", "jina-bound"), None)


def test_two_aliases_for_one_snapshot_attest_their_OWN_weights_end_to_end():
    """The end-to-end pin for the entry-bound design, driven through the REAL
    `_local_resources` context rather than a fabricated entry.

    Without it, this regression passes every other pin (codex review 2026-08-01):
    keep `entry.identity` populated but unused, restore a last-writer
    `_LOADED[path]` registry, and populate `self.loaded_identity` from THAT. Two
    aliases would again attest whichever loaded last. Here the adapted alias
    loads FIRST and the base alias second, so a last-writer registry makes the
    adapted one report "base" — which is precisely the false attestation."""
    import rag.llm.vision_retrieval_model as module

    path = "/tmp/vision-test-snapshots/models--jinaai/two-aliases"
    ADAPTED, BASE = "jina-adapted-alias", "jina-base-alias"

    class _LoadsPerName:
        @classmethod
        def load(cls, model_name, resolved_model_path, **kwargs):
            if model_name == ADAPTED:
                record_load(path, adapter_loaded=True, adapter_path=path)
            else:
                record_load(path, adapter_loaded=False, reason="FileNotFoundError: adapter_config.json")
            return object(), object()

    cls = module.HuggingFaceVisionRetrieval
    originals = _stub_loader(module, path, _LoadsPerName)

    def _wrapper(name):
        wrapper = object.__new__(cls)
        wrapper.model_name = name
        wrapper.base_url = ""
        wrapper.hf_token = None
        wrapper.remote_runtime = None
        return wrapper

    try:
        adapted, base = _wrapper(ADAPTED), _wrapper(BASE)
        with adapted._local_resources():
            with base._local_resources():
                with pytest.raises(AdapterNotLoaded):
                    assert_adapter(base.loaded_identity)
            # The base alias loaded LAST, so a path registry now says "base".
            # Re-enter the adapted alias exactly as a ladder rung does — reading
            # identity once at the start would hide the bug, since the adapted
            # wrapper captured its value before the base alias ever loaded.
            with adapted._local_resources():
                assert_adapter(adapted.loaded_identity)
    finally:
        _restore_loader(module, originals)
        with cls._lock:
            for name in (ADAPTED, BASE):
                cls._instances.pop((cls.__name__, name), None)


def test_evicting_one_alias_cannot_change_what_another_attests():
    """Reproduced live under the old design: a base entry and an adapted alias
    shared one path-keyed record; evicting the adapted alias left an adapter claim
    standing while only base weights remained resident."""
    import rag.llm.vision_retrieval_model as module

    path = "/tmp/vision-test-snapshots/models--jinaai/shared"
    cls = module.HuggingFaceVisionRetrieval
    base = module._CachedVisionResources(
        adapter=None, model=object(), processor=object(), device=None, model_path=path,
        identity={"model_path": path, "adapter_loaded": False, "adapter_path": None, "fingerprint": None, "reason": "no adapter"},
    )
    adapted = module._CachedVisionResources(
        adapter=None, model=object(), processor=object(), device=None, model_path=path,
        identity={"model_path": path, "adapter_loaded": True, "adapter_path": path, "fingerprint": "abc", "reason": ""},
    )
    with cls._lock:
        cls._instances[(cls.__name__, "jina-base")] = base
        cls._instances[(cls.__name__, "jina-adapted")] = adapted
    try:
        cls.evict_idle_models()
        # The base entry's identity is its own and says so, whatever happened to
        # the adapted one.
        with pytest.raises(AdapterNotLoaded):
            assert_adapter(base.identity)
    finally:
        with cls._lock:
            for name in ("jina-base", "jina-adapted"):
                cls._instances.pop((cls.__name__, name), None)


def test_a_load_that_fails_after_recording_leaves_nothing_behind():
    """The loader records the moment it knows what loaded, but `model.eval()` and
    the processor load run after. A failure there used to strand a record that no
    eviction could ever reach, and `assert_adapter` then passed for weights that
    never became resident."""
    import rag.llm.vision_retrieval_model as module

    path = "/tmp/vision-test-snapshots/models--jinaai/half-loaded"

    class _RecordsThenDies:
        @classmethod
        def load(cls, *args, **kwargs):
            record_load(path, adapter_loaded=True, adapter_path=path)
            raise RuntimeError("model.eval() failed after the record was written")

    cls = module.HuggingFaceVisionRetrieval
    originals = _stub_loader(module, path, _RecordsThenDies)
    try:
        with pytest.raises(RuntimeError):
            cls._acquire_cache_entry("jina-half-loaded")
        assert take_load(path) is None, "a failed load stranded its record"
        assert not any(e.model_path == path for e in cls._instances.values()), "a failed load cached an entry"
    finally:
        _restore_loader(module, originals)


def test_a_load_interrupted_by_a_base_exception_also_leaves_nothing():
    """`except BaseException`, not `except Exception`: a cancelled or interrupted
    load must not strand a record either. Both rollback pins previously raised
    only RuntimeError, so narrowing the clause passed them (codex review
    2026-08-01)."""
    import rag.llm.vision_retrieval_model as module

    path = "/tmp/vision-test-snapshots/models--jinaai/interrupted"

    class _RecordsThenInterrupted:
        @classmethod
        def load(cls, *args, **kwargs):
            record_load(path, adapter_loaded=True, adapter_path=path)
            raise KeyboardInterrupt()

    cls = module.HuggingFaceVisionRetrieval
    originals = _stub_loader(module, path, _RecordsThenInterrupted)
    try:
        with pytest.raises(KeyboardInterrupt):
            cls._acquire_cache_entry("jina-interrupted")
        assert take_load(path) is None, "an interrupted load stranded its record"
    finally:
        _restore_loader(module, originals)


def test_nothing_global_survives_a_load_so_nothing_needs_cleaning_up():
    """The whole point of binding identity to the entry: eviction has no record to
    drop, so there is no cleanup path left to get wrong. Three separate bugs came
    from that cleanup.

    Asserted by INSPECTING MODULE STATE after a real load, not by forbidding two
    historical names — a registry under any new name (plus a renamed cleanup)
    passed the name-based version (codex review 2026-08-01)."""
    import rag.llm.vision_retrieval_model as module

    path = "/tmp/vision-test-snapshots/models--jinaai/no-globals"

    class _Loads:
        @classmethod
        def load(cls, *args, **kwargs):
            record_load(path, adapter_loaded=True, adapter_path=path)
            return object(), object()

    cls = module.HuggingFaceVisionRetrieval
    originals = _stub_loader(module, path, _Loads)
    try:
        key, entry = cls._acquire_cache_entry("jina-no-globals")
        try:
            assert entry.identity is not None
            # Look INSIDE the containers, not just at their keys: a registry keyed
            # by model name with the path nested in the record survived a
            # top-level key check (codex review 2026-08-01).
            holders = [
                name for name, value in vars(adapter_identity).items()
                if isinstance(value, (dict, list, set, tuple)) and path in repr(value)
            ]
            assert not holders, f"module-level state still describes the loaded model: {holders}"
        finally:
            cls._release_cache_entry(key, entry)
    finally:
        _restore_loader(module, originals)
        with cls._lock:
            cls._instances.pop((cls.__name__, "jina-no-globals"), None)


# --------------------------------------------------------------------------
# The ladder must attest the weights it actually measures
# --------------------------------------------------------------------------

def test_the_ladder_can_be_required_to_attest_the_adapter():
    """A guard with no caller enforces nothing: the runner must be able to refuse
    to measure when the base model is what actually loaded."""
    import ast
    import pathlib

    source = pathlib.Path("scripts/vidore_ladder.py").read_text()
    assert "--require-adapter" in source, "the ladder cannot be told to attest the adapter"
    tree = ast.parse(source)
    main = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "main")
    body = ast.unparse(main)
    assert "attested_adapter" in body, "the ladder never calls the guard"
    assert body.index("attested_adapter") < body.index("run_r0"), "the guard runs after the rungs"

    # The attestation must SPAN the rungs, not precede them: each rung re-enters
    # _local_resources, and with an idle TTL of 0 every release disposes the
    # entry — so a point-in-time check would vouch for one load while the
    # measured encodes ran on later, unattested ones.
    spanning = [n for n in ast.walk(main) if isinstance(n, ast.With) and "run_r0" in ast.unparse(n)]
    assert spanning, "the rungs do not run inside the attestation"
    # EVERY rung, not just the first: holding R0 while running the Qdrant rungs
    # outside passed the earlier version, leaving most of the measurement
    # unattested (codex review 2026-08-01).
    held_source = ast.unparse(spanning[0])
    for rung in ("run_r0", "run_qdrant"):
        assert rung in held_source, f"{rung} runs outside the attestation"
    wrappers = {ast.unparse(item.context_expr) for node in spanning for item in node.items}
    assert any("held" == w or "attested_adapter" in w for w in wrappers), (
        f"the rungs run inside {wrappers}, not inside the attestation"
    )
    held = [n for n in ast.walk(main) if isinstance(n, ast.Assign) and "held" in ast.unparse(n.targets)]
    assert held and "attested_adapter" in ast.unparse(held[0].value), "`held` is not the attestation"
    # ...and it must attest when the flag IS given, not when it is absent:
    # inverting the condition passed every assertion above (codex review
    # 2026-08-01).
    choice = ast.unparse(held[0].value)
    assert "args.require_adapter is not None" in choice, (
        f"the attestation is not enabled by --require-adapter: {choice}"
    )
    assert choice.index("attested_adapter") < choice.index("nullcontext"), (
        "the flag selects nullcontext and its absence selects the attestation"
    )


def test_the_ladder_attests_the_held_entrys_identity_while_it_is_held():
    """Both halves matter and neither is implied by the other: the lookup must
    read the HELD ENTRY's identity (not a path — a path cannot identify one of
    several resident entries), and the `yield` must stay INSIDE the resources
    block, or the weights are released before the rungs run (codex review
    2026-08-01)."""
    import ast
    import pathlib

    tree = ast.parse(pathlib.Path("scripts/vidore_ladder.py").read_text())
    attest = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "attested_adapter")
    blocks = [n for n in ast.walk(attest) if isinstance(n, ast.With)]
    assert blocks, "attestation does not hold the resources it is attesting"
    inside = ast.unparse(blocks[0])
    assert "assert_adapter" in inside, "the lookup happens outside the held-resources block"
    assert "loaded_identity" in inside, "the guard is not keyed on the held entry's identity"
    assert any(isinstance(n, ast.Yield) for n in ast.walk(blocks[0])), (
        "the resources are released before the caller's body runs"
    )
