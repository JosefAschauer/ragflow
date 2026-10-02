"""Pins for the shared-space entity↔figure alignment core (slice 3).

Contract (plan v2.1, operator decision): alignment is mutual bipartite rank
matching in the shared jina-v4 space — the PRIMARY path uses no VLM and no
absolute similarity anywhere; the VLM verifier audits orphans first, then
the weak (deep-rank) band.
"""

from rag.visual_graph_align import (
    ambiguous_band,
    entity_rank_lists,
    mutual_bipartite_edges,
)


def test_depicted_in_requires_mutual_rank_membership():
    e2f = {
        "PC6": ["figA", "figB"],
        "ST36": ["figB"],
        "kidney": ["figC"],
    }
    f2e = {
        "figA": ["PC6"],          # mutual with PC6
        "figB": ["ST36", "PC6"],  # mutual with both
        "figC": ["spleen"],       # kidney ranks figC, figC doesn't rank kidney
    }
    edges = mutual_bipartite_edges(e2f, f2e)
    assert edges == [("PC6", "figA", 1), ("PC6", "figB", 2), ("ST36", "figB", 1)]


def test_edge_rank_is_worst_of_both_directions_never_a_score():
    e2f = {"e": ["f1", "f2", "f3"]}
    f2e = {"f3": ["x", "y", "e"]}
    edges = mutual_bipartite_edges(e2f, f2e)
    assert edges == [("e", "f3", 3)]  # forward rank 3, back rank 3 -> worst 3


def test_verifier_band_puts_orphan_figures_first_and_sorts_weak_deepest_first():
    edges = [("e1", "f1", 1), ("e2", "f2", 4), ("e3", "f3", 6)]
    band = ambiguous_band(edges, ["f1", "f2", "f3", "f4"], band_from_rank=3)
    assert band["orphan_figures"] == ["f4"]
    assert band["weak_edges"] == [("e3", "f3", 6), ("e2", "f2", 4)]


def test_entity_rank_lists_orders_by_rank_then_name_and_caps_at_k():
    ranks = {"e": {"b": 2, "a": 2, "c": 1, "d": 9}}
    out = entity_rank_lists(ranks, k=3)
    assert out == {"e": ["c", "a", "b"]}


def test_every_vision_knn_nominates_on_the_pooled_dense_vector():
    """Full late MaxSim is the corpus-scale cost this file learned twice
    (invariant #51 item 8, then again in slice 6b). The entity-alignment rail
    was the last one still paying it and blew the Qdrant read timeout on a
    38,858-figure KB, after slice 6a had already completed its work. All three
    kNN paths — visual similarity, cross-modal 6b, entity alignment — must
    nominate on the pooled dense vector; mutual rank matching is what qualifies
    an edge, so nomination cost buys nothing."""
    from pathlib import Path

    src = Path(__file__).resolve().parents[3].joinpath("rag", "visual_graph.py").read_text(encoding="utf-8")
    assert "using=VISION_LATE_VECTOR_NAME" not in src, "a kNN path is back on full late MaxSim"
    assert src.count("using=VISION_DENSE_VECTOR_NAME") == 3, "expected exactly three dense-nominating kNN paths"


def test_every_batched_qdrant_query_sets_its_own_timeout():
    """The client's configured timeout is 10s. On the 60k-point TCM collection a
    batch of 32 costs 0.26s on the pooled dense vector but 6.0s on the late one —
    close enough that a busy Qdrant tips over. The alignment call was the one
    that inherited the default, and two full 4.5-hour builds died 30 seconds into
    that stage with "timed out". Inheriting the default here is the bug.
    """
    import ast
    import pathlib

    source = pathlib.Path("rag/visual_graph.py").read_text()
    calls = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "query_batch_points"
    ]
    assert calls, "no batched queries found — has the module moved?"
    for call in calls:
        assert any(kw.arg == "timeout" for kw in call.keywords), f"rag/visual_graph.py:{call.lineno} query_batch_points inherits the 10s client default"


def test_a_long_query_batch_is_split_by_payload_not_by_count():
    """A late-interaction query grows with its input's token count, and Qdrant
    rejects an oversized REQUEST outright: 32 full-chunk-text queries serialised
    to 40,779,896 bytes against a 32 MiB limit and killed a build that had
    already finished its alignment stage. The batch adapts to the payload.
    """
    import numpy as np

    from rag.visual_graph import estimated_query_bytes, payload_bounded_slices

    budget = 1_000_000
    small = np.zeros((10, 128), dtype=np.float32)
    assert list(payload_bounded_slices([small] * 8, budget)) == [(0, 8)], "small queries stay in one request"

    big = np.zeros((1000, 128), dtype=np.float32)
    assert estimated_query_bytes(big) > budget / 2
    slices = list(payload_bounded_slices([big] * 8, budget))
    assert len(slices) == 8, f"each oversized query needs its own request, got {slices}"
    assert [lo for lo, _ in slices] == list(range(8))
    # every slice is covered exactly once, in order — no query silently dropped
    assert [i for lo, hi in slices for i in range(lo, hi)] == list(range(8))


def test_a_single_query_over_the_whole_budget_is_still_sent():
    """Content is never truncated to fit a request: an honest server error beats
    a silently shortened query."""
    import numpy as np

    from rag.visual_graph import payload_bounded_slices

    huge = np.zeros((5000, 128), dtype=np.float32)
    assert list(payload_bounded_slices([huge], budget=1000)) == [(0, 1)]


def _function_source(name):
    import ast
    import pathlib

    tree = ast.parse(pathlib.Path("rag/visual_graph.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"{name} not found in rag/visual_graph.py")


QUERY_FUNCTIONS = ("_cross_modal_text_vision_edges", "_align_entities_to_figures")


def test_the_query_side_is_never_pooled():
    """`vision_token_pool` states the contract: doc-side token pooling is
    standard, the query side stays full. MaxSim sums one maximum PER QUERY ROW,
    so collapsing those rows changes the ranking — an earlier version of the
    payload fix pooled the query and would have silently degraded every
    text-vision edge in the graph.

    Pinned on the invariant rather than on a helper's name: the vectors handed to
    the kNN must come straight off the encoder, so the expression that builds
    them contains NO call at all, and what reaches `query=` may only be
    `.tolist()`. Any transform — however named — trips this.
    """
    import ast

    for name in QUERY_FUNCTIONS:
        fn = _function_source(name)
        assignments = [
            node
            for node in ast.walk(fn)
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "vectors" for t in node.targets)
        ]
        assert assignments, f"{name} no longer builds a `vectors` list"
        for node in assignments:
            calls = [c for c in ast.walk(node.value) if isinstance(c, ast.Call)]
            assert not calls, f"{name} transforms the encoder output: {[ast.unparse(c) for c in calls]}"

        requests = [
            node
            for node in ast.walk(fn)
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "QueryRequest"
        ]
        assert requests, f"{name} builds no QueryRequest"
        for request in requests:
            query_kw = next((kw for kw in request.keywords if kw.arg == "query"), None)
            assert query_kw is not None, f"{name}: QueryRequest without a query"
            called = {
                getattr(c.func, "attr", "") or getattr(c.func, "id", "")
                for c in ast.walk(query_kw.value)
                if isinstance(c, ast.Call)
            }
            assert called <= {"tolist", "hasattr"}, f"{name}: query is transformed by {sorted(called - {'tolist', 'hasattr'})}"


def test_both_query_paths_actually_split_by_payload():
    """The helper being correct is not the invariant — the invariant is that both
    query paths USE it. Deleting a call-site slicer left the earlier pins green.
    """
    import ast

    for name in QUERY_FUNCTIONS:
        fn = _function_source(name)
        queries = [
            node
            for node in ast.walk(fn)
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "query_batch_points"
        ]
        assert queries, f"{name} issues no batched query"
        parents = {}
        for node in ast.walk(fn):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        for call in queries:
            walker, bounded = parents.get(call), False
            while walker is not None:
                if isinstance(walker, ast.For) and "payload_bounded_slices" in ast.unparse(walker.iter):
                    bounded = True
                    break
                walker = parents.get(walker)
            assert bounded, f"{name}: query_batch_points at line {call.lineno} is not inside a payload_bounded_slices loop"


def test_the_size_estimate_never_under_estimates():
    """The whole payload bound rests on this constant, and the first version was
    14 bytes/value — nearly half the truth, because `ndarray.tolist()` produces
    Python floats with full double repr (`0.10000000149011612`). Measured
    21.7 b/value for unit-norm float32 and 23.9 for denormals. An under-estimate
    reproduces the exact HTTP 400 the bound exists to prevent, so this compares
    the estimate against REAL serialised output instead of trusting the number.
    """
    import json

    import numpy as np

    from rag.visual_graph import estimated_query_bytes

    rng = np.random.default_rng(0)
    cases = {
        "unit-norm": (lambda a: (a / np.linalg.norm(a, axis=1, keepdims=True)).astype(np.float32))(rng.standard_normal((200, 128))),
        "denormal": (rng.standard_normal((50, 128)) * 1e-8).astype(np.float32),
        "large": (rng.standard_normal((50, 128)) * 1e8).astype(np.float32),
        "single-row": (rng.standard_normal((1, 128))).astype(np.float32),
    }
    for name, arr in cases.items():
        actual = len(json.dumps(arr.tolist()))
        assert estimated_query_bytes(arr) >= actual, f"{name}: estimate {estimated_query_bytes(arr)} < actual {actual}"


def _cross_modal_kwargs(chunk_ids, encoder, **over):
    """Minimal wiring for _cross_modal_text_vision_edges: the kNN side is stubbed
    so the test is only about what happens to the ENCODE of each chunk."""
    import numpy as np

    class _Client:
        def __init__(self):
            self.queried = 0

        def query_batch_points(self, collection_name, requests, timeout=None):
            self.queried += len(requests)
            return [type("R", (), {"points": []})() for _ in requests]

    # Distinct content per chunk: the encodes run on a thread pool, so a test
    # that keyed on CALL ORDER would be flaky by construction.
    points = {cid: {"content_with_weight": f"content-of-{cid}", "doc_id": "d", "page_num_int": [1]} for cid in chunk_ids}
    kwargs = {
        "client": _Client(),  # exposed as kwargs["client"].queried
        "used_collection": "c",
        "all_text_points": points,
        "text_edges": [],
        "structural_pairs": [],
        "figure_names_by_pid": {},
        "qdrant_to_payload": {},
        "vision_model": type("M", (), {"encode_visual_query": staticmethod(encoder)})(),
        "budget": len(chunk_ids),
        "tv_k": 2,
        "knn_filter": None,
        "progress": lambda *a, **k: None,
    }
    kwargs.update(over)
    return kwargs, np


def test_one_unencodable_chunk_does_not_throw_away_the_whole_build():
    """The real failure: 6 of 39,674 TCM chunks exceed the shared GPU's headroom
    (10,000 chars encode, 17,145 OOM). Aborting the run for those six discarded
    five hours of completed work, five times."""
    import asyncio

    import numpy as np

    from rag import visual_graph

    ids = [f"c{i}" for i in range(20)]

    def _enc(text):
        if text == "content-of-c2":
            raise RuntimeError("500 Server Error for url: http://jina-hf-runtime:8080/pooling")
        return np.zeros((2, 4), dtype=np.float32), 2

    kwargs, _ = _cross_modal_kwargs(ids, _enc)
    _edges, skipped = asyncio.run(visual_graph._cross_modal_text_vision_edges(**kwargs))
    assert list(skipped) == ["c2"], f"expected exactly the failing chunk to be dropped, got {skipped}"
    assert "out of memory" in skipped["c2"] or "500" in skipped["c2"], "the reason was not recorded"
    # The SURVIVORS must still be queried. Checking only the skipped map let a
    # "drop the whole batch when any chunk fails" implementation pass, which
    # discards 19 healthy chunks to lose 1 (codex review 2026-08-01).
    assert kwargs["client"].queried == len(ids) - 1, (
        f"only {kwargs['client'].queried} of {len(ids) - 1} surviving chunks reached the store"
    )


def test_a_dead_encoder_still_fails_the_build():
    """Fail-closed keeps its teeth: everything failing looks exactly like a broken
    encoder, and that must not produce a graph at all."""
    import asyncio

    from rag import visual_graph

    def _dead(text):
        raise RuntimeError("connection refused")

    kwargs, _ = _cross_modal_kwargs([f"c{i}" for i in range(20)], _dead)
    try:
        asyncio.run(visual_graph._cross_modal_text_vision_edges(**kwargs))
    except RuntimeError as exc:
        assert "aborting before write" in str(exc)
    else:
        raise AssertionError("a fully failed encode pass was written as a successful graph")


def test_the_skip_tolerance_is_far_below_a_broken_encoder_and_above_the_real_outliers():
    from rag import visual_graph

    assert 0.015 / 100 < visual_graph.MAX_ENCODE_SKIP_RATIO < 0.5
    # The EXACT value, because invariant #20 states it: mutating 0.05 to 0.10
    # passed every other 6b pin (codex review 2026-08-01). Changing it is a
    # deliberate act that should have to update the doc too.
    assert visual_graph.MAX_ENCODE_SKIP_RATIO == 0.05
    assert visual_graph.MAX_ENCODE_SKIP_FLOOR == 3


def test_the_tolerance_holds_at_every_budget_size():
    """A flat floor made the rule discontinuous: it tolerated 3 of 4 chunks (a
    majority, called a success) at the small end while aborting a 300-chunk run
    over 4 failures — the multi-hour loss this change exists to prevent, at a
    failure rate 87x below "broken" (codex review 2026-07-31)."""
    from rag.visual_graph import _abort_if_encoder_is_dead

    def tolerated(n):
        """Largest number of failures that does NOT abort a budget of n."""
        for k in range(n + 1):
            try:
                _abort_if_encoder_is_dead({f"c{i}": "boom" for i in range(k)}, [f"c{i}" for i in range(n)])
            except RuntimeError:
                return k - 1
        return n

    assert tolerated(4) == 2, "a majority of a small budget could fail and still be called a graph"
    assert tolerated(300) >= 4, "a mid-size run still aborts over a handful of outliers"
    assert tolerated(2000) >= 6, "the real TCM build (6 oversized chunks) would abort"
    for n in (1, 2, 4, 10, 100, 300, 2000):
        assert tolerated(n) <= n // 2, f"budget {n} tolerates a majority"


def test_a_small_budget_survives_a_single_outlier():
    """Small budgets select the TOP-ranked chunks, which skew long — a pure ratio
    would abort a 100-chunk run on two of them."""
    import asyncio

    import numpy as np

    from rag import visual_graph

    def _enc(text):
        if text == "content-of-c1":
            raise RuntimeError("CUDA out of memory")
        return np.zeros((2, 4), dtype=np.float32), 2

    kwargs, _ = _cross_modal_kwargs([f"c{i}" for i in range(8)], _enc)
    _edges, skipped = asyncio.run(visual_graph._cross_modal_text_vision_edges(**kwargs))
    assert list(skipped) == ["c1"]


def test_shutdown_is_not_mistaken_for_an_unencodable_chunk():
    """EXECUTED, not grepped. The first version of this pin asserted that the
    function's source contained a raise AND mentioned CancelledError anywhere —
    which stayed true when cancellation was recorded in `skipped` and swallowed.
    Swallowing it turns a shutdown into a silently thinner graph.

    Honest scope: only the CancelledError leg discriminates. asyncio re-raises
    KeyboardInterrupt/SystemExit into the loop itself, so those two pass even
    with our guard deleted — they are regression cover for the runtime, not for
    us. The structural rule that covers the rest (notably GeneratorExit, which
    is not reachable through a thread pool here) is pinned separately below."""
    import asyncio

    import numpy as np

    from rag import visual_graph

    for signal in (asyncio.CancelledError, KeyboardInterrupt, SystemExit):

        def _enc(text, _signal=signal):
            if text == "content-of-c1":
                raise _signal()
            return np.zeros((2, 4), dtype=np.float32), 2

        kwargs, _ = _cross_modal_kwargs([f"c{i}" for i in range(8)], _enc)
        try:
            asyncio.run(visual_graph._cross_modal_text_vision_edges(**kwargs))
        except signal:
            pass
        else:
            raise AssertionError(f"{signal.__name__} was swallowed and recorded as a bad chunk")


def test_a_dead_encoder_aborts_without_burning_the_whole_budget():
    """The tolerance was only evaluated after the entire budget was attempted, so
    a dead encoder still cost every chunk before aborting — the same waste this
    change removed, in the other direction."""
    import asyncio

    from rag import visual_graph

    attempts = []

    def _dead(text):
        attempts.append(text)
        raise RuntimeError("connection refused")

    kwargs, _ = _cross_modal_kwargs([f"c{i}" for i in range(500)], _dead)
    try:
        asyncio.run(visual_graph._cross_modal_text_vision_edges(**kwargs))
    except RuntimeError:
        pass
    else:
        raise AssertionError("a dead encoder produced a graph")
    assert len(attempts) < 200, f"burned {len(attempts)} encodes to learn the encoder was dead"


def test_an_empty_selection_returns_the_same_shape_as_a_real_run():
    """The caller unpacks two values; an image-only KB (or one whose text rows are
    all filtered out) reaches the early return and would crash there."""
    import asyncio

    from rag import visual_graph

    kwargs, _ = _cross_modal_kwargs([], lambda text: None, all_text_points={}, budget=5)
    edges, skipped = asyncio.run(visual_graph._cross_modal_text_vision_edges(**kwargs))
    assert edges == [] and skipped == {}


def test_total_failure_aborts_at_every_budget_size():
    """An earlier version let the flat floor tolerate a tiny all-failed budget and
    write an empty graph as a success. The majority cap now covers this at every
    N, which is why there is no longer a separate all-failed guard."""
    import asyncio

    from rag import visual_graph

    def _dead(text):
        raise RuntimeError("connection refused")

    for n in (1, 2, 3, 4, 8):
        kwargs, _ = _cross_modal_kwargs([f"c{i}" for i in range(n)], _dead)
        try:
            asyncio.run(visual_graph._cross_modal_text_vision_edges(**kwargs))
        except RuntimeError:
            continue
        raise AssertionError(f"a fully failed budget of {n} was written as a graph")


def test_dropped_chunks_are_named_in_the_build_record():
    """An absent edge otherwise reads as "no match found" rather than "never asked".

    Asserts the field is DERIVED from the drop map. The previous version checked
    only that the literal key appeared somewhere in the module source, so it
    could not fail if the value were hard-coded to `[]` or the key dropped from
    the returned dict (codex review 2026-07-31)."""
    import ast
    import inspect

    from rag import visual_graph

    tree = ast.parse(inspect.getsource(visual_graph))
    run = next(
        n for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "run_visual_graph_for_kb"
    )
    pairs = [
        (ast.unparse(k), ast.unparse(v))
        for node in ast.walk(run) if isinstance(node, ast.Dict)
        for k, v in zip(node.keys, node.values) if k is not None
    ]
    named = [v for k, v in pairs if "cross_modal_unencodable_chunks" in k]
    assert named, "the build record does not name the dropped chunks"
    assert "cross_modal_skipped" in named[0], f"the field is not derived from the drop map: {named[0]}"

    # ...and the drop map must come from the 6b call, not be an empty local.
    assigns = [
        n for n in ast.walk(run)
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and "cross_modal_skipped" in ast.unparse(n.targets if isinstance(n, ast.Assign) else n.target)
    ]
    from_6b = [a for a in assigns if a.value is not None and "_cross_modal_text_vision_edges" in ast.unparse(a.value)]
    assert from_6b, "cross_modal_skipped is never populated from the encode pass"
    # Nothing may reassign it AFTER that: resetting it to {} right after the call
    # left every other assertion green while the record reported no drops (codex
    # review 2026-08-01).
    populated_at = from_6b[0].lineno
    later = [a for a in assigns if a.lineno > populated_at]
    assert not later, f"cross_modal_skipped is reassigned after the encode pass at line(s) {[a.lineno for a in later]}"
    # Nor MUTATED: rebinding is not the only way to empty it, and an adjacent
    # `.clear()` slipped past the reassignment check (codex review 2026-08-01).
    mutations = [
        ast.unparse(n) for n in ast.walk(run)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and ast.unparse(n.func.value) == "cross_modal_skipped"
        and n.func.attr in {"clear", "pop", "popitem", "update", "setdefault", "__setitem__", "__delitem__"}
        and n.lineno > populated_at
    ]
    deletions = [
        ast.unparse(n) for n in ast.walk(run)
        if isinstance(n, ast.Delete)
        and any("cross_modal_skipped" in ast.unparse(t) for t in n.targets)
        and n.lineno > populated_at
    ]
    assert not mutations + deletions, (
        f"cross_modal_skipped is emptied or edited after the encode pass: {mutations + deletions}"
    )


def test_control_flow_is_excluded_structurally_not_by_a_list_of_names():
    """An enumeration of CancelledError/KeyboardInterrupt/SystemExit silently
    missed GeneratorExit, which was recorded as an unencodable chunk. Everything
    outside Exception is control flow and says nothing about the chunk."""
    import asyncio

    import numpy as np

    from rag import visual_graph

    def _enc(text):
        if text == "content-of-c1":
            raise GeneratorExit()
        return np.zeros((2, 4), dtype=np.float32), 2

    kwargs, _ = _cross_modal_kwargs([f"c{i}" for i in range(8)], _enc)
    try:
        asyncio.run(visual_graph._cross_modal_text_vision_edges(**kwargs))
    except GeneratorExit:
        pass
    else:
        raise AssertionError("GeneratorExit was recorded as an unencodable chunk")


def test_control_flow_means_ANY_non_exception_not_a_known_list():
    """Discriminates the rule from an enumeration of the classes we happened to
    think of: a tuple naming CancelledError/KeyboardInterrupt/SystemExit/
    GeneratorExit passes every other control-flow pin (codex review 2026-08-01).
    A BaseException nobody listed must still propagate."""
    import asyncio

    import numpy as np

    from rag import visual_graph

    class _UnlistedSignal(BaseException):
        pass

    def _enc(text):
        if text == "content-of-c1":
            raise _UnlistedSignal()
        return np.zeros((2, 4), dtype=np.float32), 2

    kwargs, _ = _cross_modal_kwargs([f"c{i}" for i in range(8)], _enc)
    try:
        asyncio.run(visual_graph._cross_modal_text_vision_edges(**kwargs))
    except _UnlistedSignal:
        pass
    else:
        raise AssertionError("an unlisted BaseException was recorded as an unencodable chunk")
