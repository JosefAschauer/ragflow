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
"""RC-357 U2: the converge step C (design D1.2; plan S1, S2, S6, S8).

Every interleaving is scripted step by step on a fake store and a fake row read (no sleeps, no database, no Qdrant).
Cells: 3 absent; 4 R raises; 4b the row SELECT raises; 4c an unexpected exception (the future does not raise);
6 stale overwrite; 7 lost write reply with the row moved; 8 a write that does not take (exactly 2 writes, then
UNCONVERGED); 9 A-B-A; 10 bump / row delete before the write (404); 10b row unchanged, write 404, collection absent;
14a vision off; 14b non-Qdrant store; 20 stale overwrites between the newest converge's passes; S3 collection-level;
no iteration cap; the ERROR log; 18u the row read runs in connection_context, outside any transaction."""

import logging
from types import SimpleNamespace

import pytest

T, KB = "t1", "kb1"


def _conv():
    from api.db.services import vision_quantization_converge as conv

    return conv


def _name(gen):
    return f"ragflow_{T}_{KB}_vision" if gen == 0 else f"ragflow_{T}_{KB}_g{gen}_vision"


class _World:
    """A dataset row and the Qdrant collections, with hooks that run at the n-th row read / R read / write."""

    def __init__(self, mode="int8", gen=0, vision=True, collections=None):
        self.row = {"gen": gen, "cfg": {"enable_vision_rag": vision, "vision_quantization": mode}}
        self.collections = dict(collections or {})
        self.events = []
        self.hooks = {}
        self.write_takes = True
        self.write_error = None
        self.read_error = None
        self.row_error = None

    def save(self, mode=None, gen=None, vision=None):
        if mode is not None:
            self.row["cfg"]["vision_quantization"] = mode
        if gen is not None:
            self.row["gen"] = gen
        if vision is not None:
            self.row["cfg"]["enable_vision_rag"] = vision

    def _event(self, *event):
        """Record the event and run the hook registered for the n-th event of its kind (0-based)."""
        n = sum(1 for e in self.events if e[0] == event[0])
        self.events.append(event)
        fn = self.hooks.get((event[0], n))
        if fn:
            fn()

    def read_row(self, kb_id):
        assert kb_id == KB
        self._event("row")
        if self.row_error:
            raise self.row_error
        if self.row is None:
            return None
        return T, self.row["gen"], {k: v for k, v in self.row["cfg"].items()}

    # the store
    def vision_quantization_state(self, collection):
        self._event("R", collection)
        if self.read_error:
            raise self.read_error
        return self.collections.get(collection)

    def set_vision_quantization(self, collection, mode):
        self._event("W", collection, mode)
        if collection not in self.collections:
            from qdrant_client.http.exceptions import UnexpectedResponse

            raise UnexpectedResponse(status_code=404, reason_phrase="Not Found", content=b"", headers={})
        if self.write_takes:
            self.collections[collection] = mode
        if self.write_error:
            raise self.write_error

    def writes(self):
        return [e[1:] for e in self.events if e[0] == "W"]


def _run(world):
    conv = _conv()
    return conv.converge_vision_quantization(KB, store=world, read_row=world.read_row)


# --- end states without a write --------------------------------------------------------------------------------

def test_3_collection_absent_no_write_converged():
    world = _World(mode="int8")
    out = _run(world)
    assert out.state == "CONVERGED" and world.writes() == []


def test_equal_collection_no_write_converged():
    world = _World(mode="int8", collections={_name(0): "int8"})
    out = _run(world)
    assert (out.state, out.mode, out.read) == ("CONVERGED", "int8", "int8") and world.writes() == []


def test_4_r_raises_unknown_without_a_write():
    world = _World(mode="int8", collections={_name(0): "none"})
    world.read_error = RuntimeError("qdrant 500")
    out = _run(world)
    assert out.state == "UNKNOWN" and "qdrant 500" in out.reason and world.writes() == []


def test_4b_the_row_select_raises_unknown_without_a_store_call():
    world = _World(mode="int8", collections={_name(0): "none"})
    world.row_error = RuntimeError("mysql gone away")
    out = _run(world)
    assert out.state == "UNKNOWN" and "mysql gone away" in out.reason
    assert [e for e in world.events if e[0] != "row"] == []


def test_4c_an_unexpected_exception_ends_unknown_and_the_future_does_not_raise(monkeypatch):
    conv = _conv()
    world = _World(mode="int8", collections={_name(0): "none"})
    world.read_row = lambda _kb: ("too", "short")  # malformed: unpacking raises inside C
    monkeypatch.setattr(conv, "_read_row", world.read_row)
    from common import settings

    monkeypatch.setattr(settings, "docStoreConn", world, raising=False)
    future = conv.submit_vision_converge(KB)
    out = future.result(timeout=10)  # never raises out of the future
    assert future.exception() is None
    assert out.state == "UNKNOWN" and out.reason


def test_14a_vision_off_no_store_call():
    world = _World(mode="int8", vision=False, collections={_name(0): "none"})
    out = _run(world)
    assert out.state == "CONVERGED" and [e for e in world.events if e[0] != "row"] == []


def test_row_gone_converged_without_a_store_call():
    world = _World(collections={_name(0): "none"})
    world.row = None
    out = _run(world)
    assert out.state == "CONVERGED" and [e for e in world.events if e[0] != "row"] == []


def test_14b_a_non_qdrant_store_is_a_no_op_before_the_row_read():
    """S6: the store check is C's FIRST step; a harness store without the reader never reaches the database."""
    rows = []
    out = _conv().converge_vision_quantization(KB, store=SimpleNamespace(), read_row=lambda kb: rows.append(kb))
    assert out.state == "CONVERGED" and "not a Qdrant store" in out.reason and rows == []


def test_s3_a_collection_level_config_ends_unknown_without_a_write():
    world = _World(mode="int8", collections={_name(0): "unknown-collection-level"})
    out = _run(world)
    assert out.state == "UNKNOWN" and "operator" in out.reason and world.writes() == []


# --- converging writes --------------------------------------------------------------------------------------------

def test_a_difference_writes_once_and_ends_on_a_read():
    world = _World(mode="int8", collections={_name(0): "none"})
    out = _run(world)
    assert out.state == "CONVERGED" and world.writes() == [(_name(0), "int8")]
    assert world.events[-1][0] == "R"  # C never ends right after a write


def test_6_stale_overwrite_is_repaired_on_the_next_pass():
    """C2 converged on `none`; C1 (read int8 earlier) writes int8 after it. C1's next pass reads none and writes it."""
    world = _World(mode="int8", collections={_name(0): "none"})

    def c2_saves_and_converges():
        world.save(mode="none")
        assert _run(world).state == "CONVERGED"  # C2: row none, collection none: no write

    world.hooks[("W", 0)] = c2_saves_and_converges  # right before C1's first (stale) write
    out = _run(world)
    assert out.state == "CONVERGED" and out.mode == "none"
    assert world.collections[_name(0)] == "none"
    assert world.writes() == [(_name(0), "int8"), (_name(0), "none")]


def test_7_a_write_that_raises_but_was_applied_is_followed_by_a_read_pass():
    world = _World(mode="int8", collections={_name(0): "none"})
    world.write_error = TimeoutError("reply lost")

    def row_moves():
        world.save(mode="binary")

    world.hooks[("W", 0)] = row_moves

    def reply_ok_again():
        world.write_error = None

    world.hooks[("W", 1)] = reply_ok_again
    out = _run(world)
    assert out.state == "CONVERGED" and world.collections[_name(0)] == "binary"
    assert world.writes() == [(_name(0), "int8"), (_name(0), "binary")]


def test_8_a_write_that_does_not_take_gets_one_extra_write_then_unconverged():
    world = _World(mode="int8", collections={_name(0): "none"})
    world.write_takes = False
    out = _run(world)
    assert out.state == "UNCONVERGED" and (out.mode, out.read) == ("int8", "none")
    assert len(world.writes()) == 2  # exactly two: no loop
    assert world.events[-1][0] == "R"


def test_8_a_new_row_read_resets_the_stall_rule():
    """Stall-rule cell: the extra write is per run of CONSECUTIVE non-new passes. A save between them (a new row read)
    starts a fresh count, so the converge does not end UNCONVERGED on the next non-new pass."""
    world = _World(mode="int8", collections={_name(0): "none"})
    world.write_takes = False
    world.hooks[("W", 1)] = lambda: world.save(mode="binary")  # during the extra write: a new save

    def takes_again():
        world.write_takes = True

    world.hooks[("W", 3)] = takes_again  # the binary run's extra write takes
    out = _run(world)
    assert out.state == "CONVERGED" and world.collections[_name(0)] == "binary"
    assert len(world.writes()) == 4


def test_8_a_bump_with_the_same_mode_is_a_new_row_read():
    """Stall-rule cell: novelty is (generation, mode), so a bump that keeps the mode is a new pass."""
    world = _World(mode="int8", collections={_name(0): "none", _name(1): "none"})
    world.write_takes = False

    def bump_and_take():
        world.save(gen=1)
        world.write_takes = True

    world.hooks[("W", 1)] = bump_and_take  # the extra write on g0 is lost; the row moved to g1 meanwhile
    out = _run(world)
    assert out.state == "CONVERGED" and world.collections[_name(1)] == "int8"


def test_9_aba_saves_racing_three_converges_end_on_the_newest_row():
    world = _World(mode="int8", collections={_name(0): "none"})
    outcomes = {}

    def save_b_and_run_c2():  # before C1's first write: the row goes to binary, C2 runs
        world.save(mode="binary")
        world.hooks[("W", 1)] = save_a_and_run_c3  # before C2's first write: the row goes back to int8, C3 runs
        outcomes["c2"] = _run(world)

    def save_a_and_run_c3():
        world.save(mode="int8")
        outcomes["c3"] = _run(world)

    world.hooks[("W", 0)] = save_b_and_run_c2
    outcomes["c1"] = _run(world)
    assert world.collections[_name(0)] == "int8"
    # C2's row read changed (binary -> int8): it must not report UNCONVERGED.
    assert {k: o.state for k, o in outcomes.items()} == {"c1": "CONVERGED", "c2": "CONVERGED", "c3": "CONVERGED"}


@pytest.mark.parametrize("change", ["bump", "delete"])
def test_10_bump_or_row_delete_before_the_write_ends_converged(change):
    world = _World(mode="int8", collections={_name(0): "none"})

    def move():
        world.collections.pop(_name(0))  # a bump's sweep or the dataset delete drops the old collection
        if change == "bump":
            world.save(gen=1)
        else:
            world.row = None

    world.hooks[("W", 0)] = move  # between R and the write: the write gets a 404
    out = _run(world)
    assert out.state == "CONVERGED" and len(world.writes()) == 1
    if change == "bump":
        assert ("R", _name(1)) in world.events


def test_10b_row_unchanged_write_404_then_absent_is_converged():
    world = _World(mode="int8", collections={_name(0): "none"})
    world.hooks[("W", 0)] = lambda: world.collections.pop(_name(0))
    out = _run(world)
    assert out.state == "CONVERGED" and out.read is None and len(world.writes()) == 1


def test_20_stale_overwrites_between_the_newest_passes_end_on_the_newest_row():
    """R2-2: the newest converge may report UNCONVERGED (false alarm), but the stale ones, re-reading after their own
    writes, leave the collection at the newest row."""
    world = _World(mode="none", collections={_name(0): "int8"})
    stale_writes = iter(["int8", "binary"])

    def stale_write():
        world.collections[_name(0)] = next(stale_writes)

    # After each of the newest converge's writes, a stale converge's write lands.
    world.hooks[("R", 1)] = stale_write
    world.hooks[("R", 2)] = stale_write
    newest = _run(world)
    assert newest.state == "UNCONVERGED"  # the accepted false alarm of this script
    assert len(world.writes()) == 2
    # The two stale converges now take their next pass: each reads the newest row and repairs.
    stale = [_run(world), _run(world)]
    assert world.collections[_name(0)] == "none"
    assert all(o.state == "CONVERGED" for o in stale)


def test_no_iteration_cap_many_new_passes_still_converge():
    """Core contract: the bound comes from the stall rule, not a cap. 30 saves, each landing during a write."""
    cycle = ["binary", "none", "int8"]
    world = _World(mode="int8", collections={_name(0): "none"})
    saves = iter([cycle[i % 3] for i in range(30)])  # each save differs from the one before: every pass is new
    last = {}

    def next_save():
        mode = next(saves, None)
        if mode is not None:
            world.save(mode=mode)
            last["mode"] = mode
            world.hooks[("W", sum(1 for e in world.events if e[0] == "W"))] = next_save

    world.hooks[("W", 0)] = next_save
    out = _run(world)
    assert out.state == "CONVERGED" and world.collections[_name(0)] == last["mode"]
    assert len(world.writes()) == 31


def test_the_end_state_other_than_converged_is_logged_at_error(caplog):
    world = _World(mode="int8", collections={_name(0): "none"})
    world.write_takes = False
    with caplog.at_level(logging.ERROR):
        out = _run(world)
    assert out.state == "UNCONVERGED"
    records = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert records and all(s in records[-1].getMessage() for s in (KB, "UNCONVERGED", "int8", "none"))


def test_converged_logs_no_error(caplog):
    world = _World(mode="int8", collections={_name(0): "none"})
    with caplog.at_level(logging.ERROR):
        assert _run(world).state == "CONVERGED"
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


# --- 18u: the row read runs in connection_context, outside any transaction ---------------------------------------

class _RecordingDB:
    def __init__(self, in_tx=False):
        self.in_tx, self.log, self.depth = in_tx, [], 0

    def in_transaction(self):
        self.log.append(("in_transaction", self.in_tx))
        return self.in_tx

    def connection_context(self):
        db = self

        class _Ctx:
            def __enter__(self):
                db.depth += 1
                db.log.append(("enter",))

            def __exit__(self, *_a):
                db.depth -= 1
                db.log.append(("exit",))

        return _Ctx()

    def atomic(self, *_a, **_k):
        raise AssertionError("the converge row read must never open a transaction")


def _recording_model(db):
    class _Q:
        def where(self, *_a):
            return self

        def first(self):
            assert db.depth == 1, "the SELECT runs inside connection_context"
            db.log.append(("select",))
            return SimpleNamespace(tenant_id=T, vision_generation=3, parser_config={"enable_vision_rag": True})

    field = object()
    return SimpleNamespace(select=lambda *_a: _Q(), id=field, tenant_id=field, vision_generation=field, parser_config=field)


def test_18u_the_row_read_is_autocommit_inside_connection_context(monkeypatch):
    from api.db import db_models

    db = _RecordingDB()
    monkeypatch.setattr(db_models, "DB", db)
    monkeypatch.setattr(db_models, "Knowledgebase", _recording_model(db))
    assert _conv()._read_row(KB) == (T, 3, {"enable_vision_rag": True})
    assert db.log == [("in_transaction", False), ("enter",), ("select",), ("exit",)]


def test_18u_a_row_read_inside_a_transaction_refuses(monkeypatch):
    from api.db import db_models

    db = _RecordingDB(in_tx=True)
    monkeypatch.setattr(db_models, "DB", db)
    monkeypatch.setattr(db_models, "Knowledgebase", _recording_model(db))
    world = _World(collections={_name(0): "none"})
    out = _conv().converge_vision_quantization(KB, store=world)  # the default (real) row read
    assert out.state == "UNKNOWN" and "transaction" in out.reason and ("select",) not in db.log
