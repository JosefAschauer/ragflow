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
"""Invariant 231, slice S-B (B1): the wave runner, the zero-image exits and the per-fragment loader (plan §4.4 rows
W1-W7, Z1-Z6, M1-M2, T1-T2; §2.1, §2.2, §2.4, §2.5). One pin per row; each names the mutation it kills. Every await
that a surviving mutant would hang on is bounded, so a hang fails fast."""
import asyncio
import base64
import threading
import weakref
from io import BytesIO

import pytest
from PIL import Image, ImageDraw

import api.db.services.grounding_fragments as gf
import api.db.services.grounding_waves as gw
from api.db.services.evidence_units import EvidenceUnit


def unit(uid, *indices):
    return EvidenceUnit(id=uid, kind="selected", indices=tuple(indices), member_ids=tuple(f"c{i}" for i in indices),
                        expected_ids=(), rank=0, score=None, scored=False)


def spec(uid, *members, kind="crop", image_id=None, bbox=None):
    out = {"unit_id": uid, "members": members, "kind": kind, "image_id": image_id or f"img:{uid}:{members}"}
    if bbox:
        out["bbox"] = bbox
    return out


def words(items):
    return sum(len(text.split()) for _, text in items)


def cut(units, specs, texts, per_call=2, origin="R1"):
    return gf.cut_fragments(units, specs, per_call, 100, member_text=texts, locator_cost=words, origin=origin)


def bounded(coro, seconds=2):
    return asyncio.run(asyncio.wait_for(coro, seconds))


class Calls(list):
    def __init__(self, rule=None, delay=0.0):
        super().__init__()
        self.rule = rule or (lambda f: gf.CallOutcome(gf.OK, {m: f"block {m}" for m, _ in f.text}))
        self.delay = delay

    async def __call__(self, fragment, uris):
        self.append(fragment.fid)
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.rule(fragment)


class Loads:
    """Stub loader: spec ids in `fail` do not load; `delay[spec id]` delays that fragment's load."""

    def __init__(self, fail=(), delay=None, on_loaded=None):
        self.fail, self.delay, self.on_loaded, self.returned = set(fail), delay or {}, on_loaded, []

    async def __call__(self, fragment):
        wait = max((self.delay.get(s, 0.0) for s, _ in fragment.specs), default=0.0)
        if wait:
            await asyncio.sleep(wait)
        ok = [s for s, _ in fragment.specs if s not in self.fail]
        loaded = gw.LoadedImages(uris=[f"data:{s}" for s in ok], specs=tuple(ok),
                                 failed=tuple(s for s, _ in fragment.specs if s in self.fail))
        if ok and self.on_loaded:
            self.on_loaded()
        self.returned.append(loaded)
        return loaded


def statuses(fragments):
    return {f.fid: f.status for f in fragments}


# --- W: the wave (S1) --------------------------------------------------------------------------------------------

def test_text_waits_for_a_late_success_after_a_first_load_failure():
    plan = cut([unit("a", 0), unit("b", 1), unit("t", 2)], [spec("a", 0), spec("b", 1)], {0: "", 1: "", 2: "t x."})
    calls = Calls()
    fragments, _ = bounded(gw.run_wave(plan.fragments, call=calls, load=Loads(fail={0}, delay={1: 0.1}),
                                       parallel=2))
    assert statuses(fragments) == {"R1:a#0": gf.NO_IMAGES, "R1:b#0": gf.OK, "R1:t#0": gf.OK}
    assert "R1:t#0" in calls


def test_all_loads_fail_releases_text_unsent_and_makes_zero_calls():
    plan = cut([unit("a", 0), unit("b", 1), unit("t", 2)], [spec("a", 0), spec("b", 1)], {0: "", 1: "", 2: "t x."})
    calls = Calls()
    fragments, outcomes = bounded(gw.run_wave(plan.fragments, call=calls, load=Loads(fail={0, 1}), parallel=2))
    assert calls == [] and outcomes == {}
    assert statuses(fragments)["R1:t#0"] == gf.NOT_DISPATCHED


def test_cancel_while_waiting_propagates_and_leaves_no_pending_task():
    """Cancelled while the image load is still blocked, so the text fragment is inside its two-event wait (sol B1 #2);
    the image task, the text task and both helper tasks must all be finished afterwards."""
    plan = cut([unit("a", 0), unit("t", 1)], [spec("a", 0)], {0: "a x.", 1: "t x."})
    calls = Calls()

    async def scenario():
        task = asyncio.ensure_future(gw.run_wave(plan.fragments, call=calls, load=Loads(delay={0: 30}), parallel=1))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
        return [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]

    assert asyncio.run(scenario()) == []
    assert calls == []


def test_text_fragments_hold_no_slot_while_waiting(monkeypatch):
    state = {"loaded": False, "requests": []}

    class Slots(asyncio.Semaphore):
        async def __aenter__(self):
            state["requests"].append((asyncio.current_task().get_coro().__qualname__, state["loaded"]))
            return await super().__aenter__()

    monkeypatch.setattr(gw, "_Semaphore", Slots)
    plan = cut([unit("a", 0), unit("t", 1)], [spec("a", 0)], {0: "", 1: "t x."})
    loads = Loads(delay={0: 0.1}, on_loaded=lambda: state.update(loaded=True))
    fragments, _ = bounded(gw.run_wave(plan.fragments, call=Calls(), load=loads, parallel=1))
    assert statuses(fragments)["R1:t#0"] == gf.OK
    text_requests = [loaded for name, loaded in state["requests"] if name == "_text_fragment"]
    assert text_requests == [True]


def test_no_images_fragment_releases_its_slot_and_is_replanned():
    plan = cut([unit("a", 0), unit("b", 1)], [spec("a", 0), spec("b", 1)], {0: "a x.", 1: ""})
    calls = Calls()
    fragments, _ = bounded(gw.run_wave(plan.fragments, call=calls, load=Loads(fail={0}), parallel=1), 1)
    assert statuses(fragments) == {"R1:a#0": gf.NO_IMAGES, "R1:b#0": gf.OK, "R1:a#0~text": gf.OK}
    assert sorted(calls) == ["R1:a#0~text", "R1:b#0"]


def test_wave_two_recuts_only_the_image_limit_fragment():
    plan = cut([unit("a", 0), unit("b", 1)], [spec("a", 0), spec("a", 0), spec("b", 1), spec("b", 1)],
               {0: "", 1: ""})

    def rule(f):
        if f.unit_id == "a" and len(f.specs) == 2:
            return gf.CallOutcome(gf.IMAGE_LIMIT, image_limit=1)
        return gf.CallOutcome(gf.OK)

    calls = Calls(rule)
    record, _ = bounded(gw.run_frag(gf.RouteMachine(), "R1", plan, call=calls, load=Loads(), parallel=2))
    assert sorted(calls) == ["R1:a#0", "R1:a#0#0", "R1:a#0#1", "R1:b#0"]
    assert dict(record.fragments)["R1:a#0"] == gf.SUPERSEDED


def test_wave_with_no_image_fragments_releases_text_unsent():
    plan = cut([unit("t", 0)], [], {0: "t x."})
    calls = Calls()
    fragments, _ = bounded(gw.run_wave(plan.fragments, call=calls, load=Loads(), parallel=2), 1)
    assert calls == [] and statuses(fragments) == {"R1:t#0": gf.NOT_DISPATCHED}


# --- Z: zero-image contract per fragment origin (S2) ------------------------------------------------------------

def _two_units(origin):
    return cut([unit("a", 0), unit("b", 1)], [spec("a", 0), spec("b", 1)], {0: "a x. a y.", 1: ""}, origin=origin)


def _machine_at(*states):
    machine = gf.RouteMachine()
    for state in states:
        machine.enter(state)
    return machine


def test_zero_images_frag_r1_nothing_loaded_zero_calls_exit_no_images_r1():
    plan = cut([unit("a", 0), unit("t", 1)], [spec("a", 0)], {0: "a x.", 1: "t x."})
    calls = Calls()
    machine = gf.RouteMachine()
    record, _ = bounded(gw.run_frag(machine, "R1", plan, call=calls, load=Loads(fail={0}), parallel=2))
    assert calls == []
    assert machine.states == ["FRAG(R1)", "NO_IMAGES", "R2REDO"]
    assert record.exit == "R2REDO" and record.gate_fired is True
    assert record.fallback() == []
    assert dict(record.fragments) == {"R1:a#0": gf.NO_IMAGES, "R1:t#0": gf.NOT_DISPATCHED,
                                      "R1:a#0~text": gf.NOT_DISPATCHED}


def test_failed_unit_text_replanned_and_dispatched_when_another_fragment_loaded():
    plan = cut([unit("a", 0), unit("b", 1)], [spec("a", 0), spec("b", 1)], {0: "a x. a y.", 1: "b x."})
    calls = Calls()
    record, _ = bounded(gw.run_frag(gf.RouteMachine(), "R1", plan, call=calls, load=Loads(fail={0}), parallel=2))
    assert "R1:a#0~text" in calls
    member = record.units["a"].members[0]
    assert member.submitted == member.grounded == {0, 1}
    assert record.units["a"].images_not_admitted == ((0, "load"),)


def test_zero_images_frag_r2_exits_r4_without_aggregation():
    machine = _machine_at("R2")
    calls = Calls()
    record, _ = bounded(gw.run_frag(machine, "R2", _two_units("R2"), call=calls, load=Loads(fail={0, 1}),
                                    parallel=2))
    assert machine.states == ["R2", "FRAG(R2)", "NO_IMAGES", "R4"]
    assert calls == [] and record.fallback() == []


def _some_loaded(machine, origin):
    calls = Calls(lambda f: gf.CallOutcome(gf.OK) if f.specs else gf.CallOutcome(gf.ERROR))
    return bounded(gw.run_frag(machine, origin, _two_units(origin), call=calls, load=Loads(fail={0}),
                               parallel=2))[0]


def test_frag_r2_failed_unit_replanned_gate_off_fallback_for_failed_intervals():
    machine = _machine_at("R2")
    record = _some_loaded(machine, "R2")
    assert machine.states == ["R2", "FRAG(R2)", "AGG", "STAGE2"]
    assert record.gate_fired is None
    assert record.fallback() == [("a", 0, (0, 2))]


def test_zero_images_frag_r2redo_exits_r4_without_aggregation():
    machine = _machine_at("FRAG(R1)", "AGG", "R2REDO")
    calls = Calls()
    record, _ = bounded(gw.run_frag(machine, "R2REDO", _two_units("R2REDO"), call=calls,
                                    load=Loads(fail={0, 1}), parallel=2))
    assert machine.states[3:] == ["FRAG(R2REDO)", "NO_IMAGES", "R4"]
    assert calls == [] and record.fallback() == []


def test_frag_r2redo_failed_unit_replanned_gate_off():
    machine = _machine_at("FRAG(R1)", "AGG", "R2REDO")
    record = _some_loaded(machine, "R2REDO")
    assert machine.states[3:] == ["FRAG(R2REDO)", "AGG", "STAGE2"]
    assert machine.states.count("R2REDO") == 1
    assert record.fallback() == [("a", 0, (0, 2))]


# --- M, T: the per-fragment loader (S4, §2.5) --------------------------------------------------------------------

class Live:
    """Counts live decoded sources, crops, converted copies and encoded payloads; peaks sampled at every event."""

    def __init__(self):
        self.lock = threading.Lock()
        self.sources, self.crops = {}, {}
        self.converted = weakref.WeakSet()
        self.loaded: list[gw.LoadedImages] = []
        self.peak = {"S": 0, "C": 0, "V": 0, "U": 0}
        self.first_load_fragments = None

    def sample(self):
        with self.lock:
            now = {"S": len(self.sources), "C": len(self.crops), "V": len(list(self.converted)),
                   "U": sum(len(loaded.uris) for loaded in self.loaded)}
            for key, value in now.items():
                self.peak[key] = max(self.peak[key], value)
            return now


def page(mode="RGB"):
    image = Image.new(mode, (1000, 1400), 255 if mode in ("L", "P") else "white")
    return image


@pytest.fixture
def live(monkeypatch):
    tracker = Live()
    original_close, original_convert = Image.Image.close, Image.Image.convert
    original_crop = gw._crop_image_by_bbox

    def close(self):
        with tracker.lock:
            tracker.sources.pop(id(self), None)
            tracker.crops.pop(id(self), None)
        return original_close(self)

    def convert(self, *args, **kwargs):
        out = original_convert(self, *args, **kwargs)
        with tracker.lock:
            tracker.converted.add(out)
        tracker.sample()
        return out

    def crop(image, bbox):
        out = original_crop(image, bbox)
        if out is not None:
            with tracker.lock:
                tracker.crops[id(out)] = out
            tracker.sample()
        return out

    monkeypatch.setattr(Image.Image, "close", close)
    monkeypatch.setattr(Image.Image, "convert", convert)
    monkeypatch.setattr(gw, "_crop_image_by_bbox", crop)
    return tracker


def _instrumented_run(live, monkeypatch, specs, per_call, parallel, *, modes=None, call=None, seconds=20):
    modes = modes or {}

    def load_image(image_id):
        image = page(modes.get(image_id, "RGB"))
        with live.lock:
            live.sources[id(image)] = image
        live.sample()
        return image

    monkeypatch.setattr(gw, "_load_image", load_image)
    members = tuple(range(len(specs)))
    plan = cut([unit("g", *members)], specs, {m: "" for m in members}, per_call=per_call)

    async def load(fragment):
        if live.first_load_fragments is None:
            live.first_load_fragments = len(plan.fragments)
        loaded = await gw.load_fragment_images([(s, specs[s]) for s, _ in fragment.specs])
        live.loaded.append(loaded)
        live.sample()
        return loaded

    async def default_call(fragment, uris):
        live.sample()
        await asyncio.sleep(0.01)
        return gf.CallOutcome(gf.OK)

    fragments, _ = bounded(gw.run_wave(plan.fragments, call=call or default_call, load=load, parallel=parallel), seconds)
    return plan, fragments


def _page_and_crop_specs(count, p_image=None):
    specs = []
    for k in range(count):
        image_id = f"page:{k // 2}"
        kind = "page" if k % 2 == 0 else "page-crop"
        specs.append(spec("g", k, kind=kind, image_id=image_id, bbox=(100, 100, 300, 300)))
    return specs


@pytest.mark.parametrize("parallel", [1, 2])
@pytest.mark.parametrize("per_call", [1, 3])
def test_loader_working_set_accounting_real_crop_encode(live, monkeypatch, parallel, per_call):
    specs = _page_and_crop_specs(3 * per_call)
    plan, fragments = _instrumented_run(live, monkeypatch, specs, per_call, parallel, modes={"page:0": "P"})
    assert live.first_load_fragments == len(plan.fragments) == 3
    assert all(f.status == gf.OK for f in fragments)
    assert live.peak["S"] <= parallel * per_call
    assert live.peak["C"] <= parallel
    assert live.peak["V"] <= parallel
    assert live.peak["U"] <= parallel * per_call
    assert live.sources == {} and live.crops == {}
    if parallel == per_call == 1:
        assert live.peak["S"] == 1 and live.peak["C"] == 1  # one source and one crop, counted apart


@pytest.mark.parametrize("cell", ["success", "error", "cancel"])
def test_loader_releases_sources_and_crops_after_success_error_and_cancellation(live, monkeypatch, cell):
    specs = _page_and_crop_specs(2)
    if cell == "error":
        original = gw._image_to_data_uri

        def encode(image):
            if image.size != (1000, 1400):
                raise RuntimeError("encode failed")
            return original(image)

        monkeypatch.setattr(gw, "_image_to_data_uri", encode)
    if cell == "cancel":
        async def call(fragment, uris):
            await asyncio.sleep(30)

        with pytest.raises(asyncio.TimeoutError):
            _instrumented_run(live, monkeypatch, specs, 2, 1, call=call, seconds=0.5)
    else:
        _, fragments = _instrumented_run(live, monkeypatch, specs, 2, 1)
        assert fragments[0].status == (gf.OK if cell == "success" else gf.NO_IMAGES)
    assert live.sources == {} and live.crops == {}
    assert all(loaded.uris == [] for loaded in live.loaded)


@pytest.mark.parametrize("cell", ["in_load", "in_crop"])
def test_loader_closes_an_image_produced_after_cancellation(live, monkeypatch, cell):
    """Astra B1 #1: a cancellation while a worker thread decodes a source or cuts a crop waits for the thread but
    drops its result; the loader must still close that image."""
    import time

    def load_image(image_id):
        if cell == "in_load":
            time.sleep(0.3)
        image = page()
        with live.lock:
            live.sources[id(image)] = image
        return image

    monkeypatch.setattr(gw, "_load_image", load_image)
    tracked_crop = gw._crop_image_by_bbox

    def slow_crop(image, bbox):
        time.sleep(0.3)
        return tracked_crop(image, bbox)

    monkeypatch.setattr(gw, "_crop_image_by_bbox", slow_crop)
    specs = [(0, {"kind": "page-crop", "image_id": "P", "bbox": (100, 100, 300, 300)})]
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(asyncio.wait_for(gw.load_fragment_images(specs), 0.1))
    assert live.sources == {} and live.crops == {}


def _decode(uri):
    return Image.open(BytesIO(base64.b64decode(uri.split(",", 1)[1])))


def _rect_page(mode):
    image = Image.new(mode, (1000, 1400), "white" if mode == "RGB" else 255)
    ImageDraw.Draw(image).rectangle((600, 900, 699, 999), fill="black" if mode == "RGB" else 0)
    return image


@pytest.mark.parametrize("mode", ["RGB"])
def test_page_crop_pixel_bbox_survives_page_encode_rgb_1400px(monkeypatch, mode):
    _assert_crop_survives(monkeypatch, mode)


def test_page_crop_pixel_bbox_survives_page_encode_l_mode(monkeypatch):
    _assert_crop_survives(monkeypatch, "L")


def _assert_crop_survives(monkeypatch, mode):
    monkeypatch.setattr(gw, "_load_image", lambda image_id: _rect_page(mode))
    specs = [(0, {"kind": "page", "image_id": "P"}),
             (1, {"kind": "page-crop", "image_id": "P", "bbox": (600, 900, 700, 1000)})]
    loaded = asyncio.run(gw.load_fragment_images(specs))
    assert loaded.specs == (0, 1)  # emitted in spec order, page first (invariant 207)
    page_uri, crop_uri = loaded.uris
    assert max(_decode(page_uri).size) == 1280
    crop = _decode(crop_uri).convert("L")
    assert crop.size == (100, 100)
    assert sum(crop.getdata()) / (100 * 100) < 40
