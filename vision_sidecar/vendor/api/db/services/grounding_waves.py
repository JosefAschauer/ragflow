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
"""Invariant 231, slice S-B (B1): the wave runner and the per-fragment image loader.

Plan `plan_evidence_unit.md` §2.1 (S1, the wait), §2.4 (S4, the working set) and §2.5 (crop before the page
encode). Image fragments load their own images inside a semaphore slot and release them when their call returns.
Text fragments wait, BEFORE taking a slot, until an image fragment has loaded at least one image or every image
fragment has settled; with nothing loaded they are released unsent (`not_dispatched`), as B makes no text call beside
zero image batches. Wave 2 re-cuts only `image_limit` fragments. Cancellation propagates and leaves no task pending.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from functools import partial
from typing import Awaitable, Callable, Sequence

from api.db.services.grounding_fragments import (
    CALL_STATUSES,
    ERROR,
    IMAGE_LIMIT,
    NO_IMAGES,
    NOT_DISPATCHED,
    SUPERSEDED,
    CallOutcome,
    DeliveryRecord,
    Fragment,
    FragmentPlan,
    RouteError,
    RouteMachine,
    aggregate,
    recut,
    replan_as_text,
)
from api.db.services.vision_pipeline import _crop_image_by_bbox, _image_to_data_uri
from common import settings
from common.misc_utils import thread_pool_exec
from rag.utils.base64_image import id2image

Call = Callable[[Fragment, list[str]], Awaitable[CallOutcome]]


@dataclass
class LoadedImages:
    """One fragment's encoded images (`uris`, aligned with `specs`) and the spec ids that failed to load. The decoded
    sources and crops are already closed; `close()` drops the payloads once the call has returned."""
    uris: list[str]
    specs: tuple[int, ...] = ()
    failed: tuple[int, ...] = ()

    def close(self) -> None:
        self.uris.clear()


Load = Callable[[Fragment], Awaitable[LoadedImages]]
_Semaphore = asyncio.Semaphore  # the existing `vision_grounding_parallel_batches` bound; no new concurrency


def _load_image(image_id: str):
    return id2image(image_id, partial(settings.STORAGE_IMPL.get))


def _close(image) -> None:
    if image is None:
        return
    try:
        image.close()
    except Exception:
        pass


async def _owned(func, *args):
    """`thread_pool_exec` for a call that returns an image the caller must close. A cancellation waits for the worker
    (the executor shuts down with wait) but drops its return value; the holder keeps it so it is closed, not
    orphaned."""
    holder = []

    def run():
        out = func(*args)
        holder.append(out)
        return out

    try:
        return await thread_pool_exec(run)
    except asyncio.CancelledError:
        for image in holder:
            _close(image)
        raise


async def _encode_spec(source, spec: dict) -> str | None:
    if spec.get("kind") != "page-crop":
        return await thread_pool_exec(_image_to_data_uri, source)
    crop = await _owned(_crop_image_by_bbox, source, spec.get("bbox"))
    if crop is None:
        return None
    try:
        return await thread_pool_exec(_image_to_data_uri, crop)
    finally:
        _close(crop)


def _encode_order(group: list[tuple[int, dict]]) -> list[tuple[int, dict]]:
    """§2.5: every page-crop of one image is cut from the pristine source BEFORE the page spec's encode, which may
    thumbnail the source in place. URIs are still emitted in spec order (page first, invariant 207)."""
    return sorted(group, key=lambda item: item[1].get("kind") != "page-crop")


async def load_fragment_images(specs: Sequence[tuple[int, dict]]) -> LoadedImages:
    """Load one fragment's specs (`(spec id, spec)` in §5 order). One decoded source at a time per image id, closed
    in `finally`; a crop is closed after its encode. A spec whose image is missing or does not encode is `failed`."""
    uri_of: dict[int, str] = {}
    failed: list[int] = []
    groups: dict[str, list[tuple[int, dict]]] = {}
    for spec_id, spec in specs:
        image_id = spec.get("image_id")
        if not image_id:
            failed.append(spec_id)
            continue
        groups.setdefault(image_id, []).append((spec_id, spec))
    for image_id, group in groups.items():
        source = None
        try:
            try:
                source = await _owned(_load_image, image_id)
            except Exception:
                logging.exception("grounder fragment image load raised: id=%s", image_id)
                source = None
            if source is None:
                logging.warning("Grounder fragment skipped image load failure: id=%s kinds=%s", image_id,
                                [s.get("kind") for _, s in group])
                failed.extend(spec_id for spec_id, _ in group)
                continue
            for spec_id, spec in _encode_order(group):
                uri = await _encode_spec(source, spec)
                if uri:
                    uri_of[spec_id] = uri
                else:
                    failed.append(spec_id)
        finally:
            _close(source)
    loaded = tuple(spec_id for spec_id, _ in specs if spec_id in uri_of)
    return LoadedImages(uris=[uri_of[s] for s in loaded], specs=loaded, failed=tuple(failed))


@dataclass
class _Wave:
    call: Call
    load: Load
    slots: asyncio.Semaphore
    loaded: asyncio.Event
    settled: asyncio.Event
    fragments: list[Fragment]
    outcomes: dict[str, CallOutcome] = field(default_factory=dict)
    text_tasks: list[asyncio.Task] = field(default_factory=list)


async def _dispatch(fragment: Fragment, uris: list[str], wave: _Wave) -> None:
    try:
        outcome = await wave.call(fragment, uris)
    except asyncio.CancelledError:
        fragment.status = "cancelled"
        raise
    except Exception:
        logging.exception("grounder fragment %s call raised", fragment.fid)
        outcome = CallOutcome(status=ERROR)
    fragment.status = outcome.status
    wave.outcomes[fragment.fid] = outcome


async def _await_first_image(wave: _Wave) -> bool:
    """§2.1: wait on `loaded OR all image fragments settled` (two helper tasks, never the image tasks themselves);
    the pending helper is cancelled and awaited. True iff some image fragment loaded an image."""
    helpers = {asyncio.ensure_future(wave.loaded.wait()), asyncio.ensure_future(wave.settled.wait())}
    try:
        await asyncio.wait(helpers, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for helper in helpers:
            helper.cancel()
        await asyncio.gather(*helpers, return_exceptions=True)
    return wave.loaded.is_set()


async def _text_fragment(fragment: Fragment, wave: _Wave) -> None:
    if not await _await_first_image(wave):
        fragment.status = NOT_DISPATCHED
        return
    async with wave.slots:
        await _dispatch(fragment, [], wave)


async def _load_or_nothing(fragment: Fragment, wave: _Wave) -> LoadedImages:
    try:
        return await wave.load(fragment)
    except Exception:
        logging.exception("grounder fragment %s image load raised", fragment.fid)
        return LoadedImages(uris=[], failed=tuple(s for s, _ in fragment.specs))


async def _image_fragment(fragment: Fragment, wave: _Wave) -> None:
    async with wave.slots:
        loaded = await _load_or_nothing(fragment, wave)
        try:
            fragment.failed_specs = tuple(loaded.failed)
            if loaded.uris:
                wave.loaded.set()
                await _dispatch(fragment, list(loaded.uris), wave)
            else:
                fragment.status = NO_IMAGES
        finally:
            loaded.close()
    if fragment.status == NO_IMAGES:
        _replan(fragment, wave)


def _replan(fragment: Fragment, wave: _Wave) -> None:
    """The slot is released first (with parallel 1 a fragment holding it would block the next image fragment from
    loading); the re-planned text fragment joins this wave under the same wait rule, before this task settles."""
    text = replan_as_text(fragment)
    if text is not None:
        wave.fragments.append(text)
        wave.text_tasks.append(asyncio.ensure_future(_text_fragment(text, wave)))


def _settle_counter(count: int, settled: asyncio.Event):
    """Sets `settled` when every image-fragment task has finished, whatever its outcome; pre-set with none."""
    if count == 0:
        settled.set()
        return None
    remaining = [count]

    def _done(_task) -> None:
        remaining[0] -= 1
        if remaining[0] == 0:
            settled.set()

    return _done


async def run_wave(fragments: Sequence[Fragment], *, call: Call, load: Load, parallel: int,
                   images_loaded: bool = False) -> tuple[list[Fragment], dict[str, CallOutcome]]:
    """One wave (§2.1): image fragments first, text fragments behind the wait. Returns every fragment (re-planned
    ones appended) and the outcome per dispatched fragment id. An outside `CancelledError` propagates; every
    still-pending task is cancelled and awaited first."""
    wave = _Wave(call=call, load=load, slots=_Semaphore(max(1, int(parallel))), loaded=asyncio.Event(),
                 settled=asyncio.Event(), fragments=list(fragments))
    if images_loaded:
        wave.loaded.set()
    image_fragments = [f for f in fragments if f.is_image]
    on_done = _settle_counter(len(image_fragments), wave.settled)
    image_tasks: list[asyncio.Task] = []
    try:
        for fragment in image_fragments:
            task = asyncio.ensure_future(_image_fragment(fragment, wave))
            task.add_done_callback(on_done)
            image_tasks.append(task)
        for fragment in fragments:
            if not fragment.is_image:
                wave.text_tasks.append(asyncio.ensure_future(_text_fragment(fragment, wave)))
        await wave.settled.wait()
        await asyncio.gather(*image_tasks)
        await asyncio.gather(*wave.text_tasks)
    finally:
        pending = [t for t in image_tasks + wave.text_tasks if not t.done()]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    return wave.fragments, wave.outcomes


async def run_wave_two(plan: FragmentPlan, fragments: list[Fragment], outcomes: dict[str, CallOutcome], *,
                       call: Call, load: Load, parallel: int) -> tuple[list[Fragment], dict[str, CallOutcome]]:
    """Wave 2 (RFC §6.4): after wave 1 fully returned, only `image_limit` fragments are superseded and re-cut, at the
    learned cap (the smallest cap this wave's limit errors disclosed); a timeout or any other status is never
    retried. A second limit error takes the fallback (no wave 3)."""
    caps = [outcomes[f.fid].image_limit for f in fragments
            if f.status == IMAGE_LIMIT and f.fid in outcomes and outcomes[f.fid].image_limit]
    cap = min(caps) if caps else 0
    children: list[Fragment] = []
    for fragment in fragments:
        if fragment.status != IMAGE_LIMIT or cap < 1 or cap >= len(fragment.specs):
            continue
        fragment.status = SUPERSEDED
        children.extend(recut(plan, fragment, cap))
    if not children:
        return fragments, outcomes
    done, more = await run_wave(children, call=call, load=load, parallel=parallel, images_loaded=True)
    return fragments + done, {**outcomes, **more}


async def run_frag(machine: RouteMachine, origin: str, plan: FragmentPlan, *, call: Call, load: Load,
                   parallel: int, entered: bool = False) -> tuple[DeliveryRecord, dict[str, CallOutcome]]:
    """FRAG(from): wave 1, wave 2, then AGG (gate armed iff from = R1) when an image loaded; with nothing loaded
    anywhere NO_IMAGES(from), never AGG (§2.2): records only, → R2REDO from R1 (the gate fires trivially), else → R4.
    Enters the exit state and returns the `DeliveryRecord`. `entered`: the caller already entered FRAG(from) before
    its preparation (the R1 block, plan §4.4b P-exc)."""
    if not entered:
        machine.enter(f"FRAG({origin})")
    elif machine.current != f"FRAG({origin})":
        raise RouteError(f"run_frag(entered=True) outside FRAG({origin}) (states visited {machine.states})")
    fragments, outcomes = await run_wave(plan.fragments, call=call, load=load, parallel=parallel)
    fragments, outcomes = await run_wave_two(plan, fragments, outcomes, call=call, load=load, parallel=parallel)
    plan.fragments = fragments
    loaded_any = any(f.is_image and f.status in CALL_STATUSES for f in fragments)
    if not loaded_any:
        machine.enter("NO_IMAGES")
        record = aggregate(fragments, outcomes, plan=plan, gate_armed=machine.gate_armed, route=origin)
    else:
        machine.enter("AGG")
        record = aggregate(fragments, outcomes, plan=plan, gate_armed=machine.gate_armed, route=origin)
    machine.enter(record.exit)
    record.states = tuple(machine.states)
    return record, outcomes
