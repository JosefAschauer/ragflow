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
"""Invariant 231, slice S-B (B1): an evidence unit across consecutive grounder calls.

RFC `rfc_section_evidence_unit.md` §6.1-§6.3 and §6.5; plan `plan_evidence_unit.md` §2.2. A unit's admitted specs
and its members' text are cut into fragments (`cut_fragments`) on metadata only; the wave runner
(`grounding_waves.py`) loads and calls them; `aggregate` is the one place that decides fallback, as set arithmetic
over atomic text positions, and returns the production `DeliveryRecord`. `RouteMachine` validates the states a turn
visits (acyclic: FRAG at most twice, R2REDO at most once).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Callable, Mapping, Sequence

from common.token_utils import num_tokens_from_string
from rag.prompts.generator import _split_evidence_units

OK = "ok"
PARSE_EMPTY = "parse_empty"
ERROR = "error"
TIMEOUT = "timeout"
IMAGE_LIMIT = "image_limit"
SUPERSEDED = "superseded"
CANCELLED = "cancelled"
NO_IMAGES = "no_images"            # an image fragment none of whose images loaded; never a call
NOT_DISPATCHED = "not_dispatched"  # a text fragment released unsent because no image fragment loaded; never a call
PLANNED = "planned"
CALL_STATUSES = frozenset({OK, PARSE_EMPTY, ERROR, TIMEOUT, IMAGE_LIMIT, SUPERSEDED, CANCELLED})
MEMBER_OVERSIZED = "unit:member_oversized"
NOT_SENT = "unit:not_sent"  # R2X (plan §4.4e X6): a unit at or after the first whose text does not fit the budget

Interval = tuple[int, int]


@dataclass
class Fragment:
    """RFC §6.1: `{unit_id, ordinal, of, wave, attempt, from, text, specs, status}`. `text` is
    `((member, (i, j)), ...)` over the member's canonical positions; `specs` is `((spec id, member set), ...)` in §5
    order (spec id = index into the turn's admitted spec list)."""
    fid: str
    unit_id: str
    ordinal: int
    of: int
    origin: str                       # "R1" | "R2" | "R2REDO" (the RFC's `from`)
    wave: int = 1
    attempt: int = 0
    text: tuple[tuple[int, Interval], ...] = ()
    specs: tuple[tuple[int, frozenset], ...] = ()
    status: str = PLANNED
    replan_of: str | None = None
    failed_specs: tuple[int, ...] = ()
    units: tuple[str, ...] = ()       # a packed fragment's units in rank order (plan §4.4b); empty = (unit_id,)

    @property
    def is_image(self) -> bool:
        return bool(self.specs)

    @property
    def unit_ids(self) -> tuple[str, ...]:
        return self.units or (self.unit_id,)

    def spec_members(self) -> frozenset:
        return frozenset(m for _, members in self.specs for m in members)

    def carried_members(self) -> frozenset:
        """The members this call may cite and whose stored text is its own fallback (G20/G21; G4 under U-P)."""
        return self.spec_members() | {m for m, _ in self.text}


@dataclass(frozen=True)
class CallOutcome:
    """What one grounder call returned: its status, the parsed block per member it produced a block for, the image
    cap a limit error disclosed (wave 2), and an extraction call's transcription (R2X, plan §4.4e X0)."""
    status: str
    blocks: Mapping[int, str] = field(default_factory=dict)
    image_limit: int | None = None
    text: str = ""


@dataclass
class FragmentPlan:
    fragments: list[Fragment]
    positions: dict[int, list[str]]           # member -> its canonical positions (split once per turn)
    unit_members: dict[str, tuple[int, ...]]  # unit id -> its members in flow order
    oversized: dict[int, tuple[int, ...]]     # member -> positions never planned (one sentence over the budget)
    locator_budget: int
    locator_cost: Callable[[list[tuple[int, str]]], int]
    spec_unit: dict[int, str] = field(default_factory=dict)  # admitted spec id -> its unit id
    regions_per_batch: int = 1                               # units per call (0 = to the image cap); 1 = unpacked
    member_text: dict[int, str] = field(default_factory=dict)  # member -> its stripped stored text
    spans: dict[int, list[Interval]] = field(default_factory=dict)  # member -> each position's [start, end) in it
    not_sent: tuple[str, ...] = ()                            # R2X: units whose text the single call does not carry


def default_locator_cost(items: list[tuple[int, str]]) -> int:
    return sum(num_tokens_from_string(text) for _, text in items)


def position_spans(text: str, positions: Sequence[str]) -> list[Interval]:
    """Each position's `[start, end)` in `text` (B2b-1 unit T). The splitter's pieces are stripped substrings of the
    stripped text, in order and non-overlapping, so a cursor-based search finds each; a piece it cannot find is a bug."""
    out: list[Interval] = []
    cursor = 0
    for piece in positions:
        start = text.find(piece, cursor)
        if start < 0:
            raise ValueError(f"position {len(out)} is not in the member text after offset {cursor}: {piece[:80]!r}")
        out.append((start, start + len(piece)))
        cursor = start + len(piece)
    return out


def fragment_text_items(items, plan: "FragmentPlan") -> list[tuple[int, str]]:
    """The stored text of each `(member, [i, j))` item: the slice from position i's start to position j-1's end, so
    paragraph and line breaks between positions are kept as stored."""
    return [(m, plan.member_text[m][plan.spans[m][i][0]:plan.spans[m][j - 1][1]]) for m, (i, j) in items]


def _fits(items, plan: "FragmentPlan") -> bool:
    return plan.locator_cost(fragment_text_items(items, plan)) <= plan.locator_budget


def _pack_text(members, plan: FragmentPlan, oversized) -> list[list[tuple[int, Interval]]]:
    """G9 text fragments: members whole, cut at member boundaries and packed to the locator budget; a member larger
    than one call is split at position boundaries across consecutive fragments; one position larger than the budget
    is not scheduled (`unit:member_oversized`)."""
    packs: list[list[tuple[int, Interval]]] = []
    current: list[tuple[int, Interval]] = []

    def flush():
        nonlocal current
        if current:
            packs.append(current)
            current = []

    for m in members:
        n = len(plan.positions[m])
        whole = (m, (0, n))
        if _fits([whole], plan):
            if not _fits(current + [whole], plan):
                flush()
            current.append(whole)
            continue
        flush()
        i = 0
        while i < n:
            if not _fits([(m, (i, i + 1))], plan):
                oversized.setdefault(m, []).append(i)
                i += 1
                continue
            j = i + 1
            while j < n and _fits([(m, (i, j + 1))], plan):
                j += 1
            current.append((m, (i, j)))
            flush()
            i = j
    flush()
    return packs


def _cut_unit(unit_id, members, spec_items, text_members, *, per_call_budget, plan: FragmentPlan, origin, wave,
              attempt, fid_prefix, oversized) -> list[Fragment]:
    """One unit's fragments in reading order: image fragments (specs cut at spec boundaries, at most
    `per_call_budget` each), then text fragments for the members no image fragment carries."""
    per_call_budget = max(1, int(per_call_budget))
    order = {m: k for k, m in enumerate(members)}
    cuts: list[tuple[tuple, tuple]] = []
    carried: set[int] = set()
    for start in range(0, len(spec_items), per_call_budget):
        chunk = tuple(spec_items[start:start + per_call_budget])
        in_specs = sorted({m for _, ms in chunk for m in ms if m in text_members}, key=lambda m: order.get(m, len(order)))
        text: list[tuple[int, Interval]] = []
        for m in in_specs:
            candidate = text + [(m, (0, len(plan.positions[m])))]
            if not _fits(candidate, plan):
                break  # this member and the rest go to text fragments; the record says where (C4)
            text = candidate
        carried.update(m for m, _ in text)
        cuts.append((chunk, tuple(text)))
    rest = [m for m in members if m in text_members and m not in carried]
    for pack in _pack_text(rest, plan, oversized):
        cuts.append(((), tuple(pack)))
    return [
        Fragment(fid=f"{fid_prefix}#{k}", unit_id=unit_id, ordinal=k, of=len(cuts), origin=origin, wave=wave,
                 attempt=attempt, text=text, specs=chunk)
        for k, (chunk, text) in enumerate(cuts)
    ]


def cut_fragments(units, admitted_specs: Sequence[dict], per_call_budget: int, locator_budget: int, *,
                  member_text: Mapping[int, str], locator_cost=default_locator_cost, split=_split_evidence_units,
                  origin: str = "R1") -> FragmentPlan:
    """RFC §6.2 on metadata (no image is loaded here). Every unit's members' text is planned, whether or not the
    unit has admitted specs (F1: a quota-rejected unit's text is planned and submitted). An admitted spec carries
    `unit_id` and `members` (package indices)."""
    texts = {m: (member_text.get(m) or "").strip() for u in units for m in u.indices}
    positions = {m: split(text) for m, text in texts.items()}
    oversized: dict[int, list[int]] = {}
    fragments: list[Fragment] = []
    unit_members = {}
    plan = FragmentPlan(fragments=fragments, positions=positions, unit_members=unit_members, oversized={},
                        locator_budget=locator_budget, locator_cost=locator_cost, member_text=texts,
                        spans={m: position_spans(texts[m], ps) for m, ps in positions.items()})
    for unit in units:
        unit_members[unit.id] = tuple(unit.indices)
        spec_items = [(i, frozenset(spec.get("members") or ())) for i, spec in enumerate(admitted_specs)
                      if spec.get("unit_id") == unit.id]
        text_members = {m for m in unit.indices if positions[m]}
        fragments.extend(_cut_unit(
            unit.id, list(unit.indices), spec_items, text_members, per_call_budget=per_call_budget, plan=plan,
            origin=origin, wave=1, attempt=0, fid_prefix=f"{origin}:{unit.id}", oversized=oversized))
    plan.spec_unit = {i: spec.get("unit_id") for i, spec in enumerate(admitted_specs) if spec.get("unit_id")}
    plan.oversized = {m: tuple(p) for m, p in oversized.items()}
    return plan


def single_fragment(units, admitted_specs: Sequence[dict], *, member_text: Mapping[int, str], locator_budget: int,
                    locator_cost=default_locator_cost, split=_split_evidence_units, origin: str = "R2",
                    units_sent=None) -> FragmentPlan:
    """Plan §4.4e X0 (G10b): the single call as a one-fragment plan on metadata. The fragment carries every unit in
    rank order, every admitted spec in admitted order and every text member whole in unit flow order (a quota- or
    cap-rejected unit's text included, F1). `units_sent` (R2X, X6) limits the text to those units; the others are
    `plan.not_sent`, which `aggregate` reports as `unit:not_sent`. Whether the text fits is `single_fits(plan)`."""
    texts = {m: (member_text.get(m) or "").strip() for u in units for m in u.indices}
    positions = {m: split(text) for m, text in texts.items()}
    sent = None if units_sent is None else set(units_sent)
    text = tuple((m, (0, len(positions[m]))) for u in units if sent is None or u.id in sent
                 for m in u.indices if positions[m])
    unit_ids = tuple(u.id for u in units)
    fragment = Fragment(fid=f"{origin}:single", unit_id=unit_ids[0] if unit_ids else "", ordinal=0, of=1,
                        origin=origin, text=text, units=unit_ids,
                        specs=tuple((i, frozenset(spec.get("members") or ())) for i, spec in enumerate(admitted_specs)))
    return FragmentPlan(
        fragments=[fragment], positions=positions, unit_members={u.id: tuple(u.indices) for u in units}, oversized={},
        locator_budget=locator_budget, locator_cost=locator_cost, member_text=texts,
        spans={m: position_spans(texts[m], ps) for m, ps in positions.items()},
        spec_unit={i: spec.get("unit_id") for i, spec in enumerate(admitted_specs) if spec.get("unit_id")},
        not_sent=tuple(u for u in unit_ids if sent is not None and u not in sent))


def single_fits(plan: FragmentPlan) -> bool:
    """Whether the single fragment's text fits the locator budget (else R8: FRAG(R2 | R2REDO))."""
    return _fits(plan.fragments[0].text, plan)


def units_within_budget(plan: FragmentPlan) -> list[str]:
    """X6 (D1(b), O-h): the longest rank-order prefix of whole units whose text fits the locator budget; at the first
    unit that does not fit, it and every later unit are not sent."""
    fragment = plan.fragments[0]
    items: list[tuple[int, Interval]] = []
    sent: list[str] = []
    for unit_id in fragment.unit_ids:
        mine = set(plan.unit_members.get(unit_id, ()))
        candidate = items + [item for item in fragment.text if item[0] in mine]
        if not _fits(candidate, plan):
            break
        items = candidate
        sent.append(unit_id)
    return sent


def _spec_owner(plan: FragmentPlan, fragment: Fragment, spec_id: int) -> str:
    return plan.spec_unit.get(spec_id, fragment.unit_id)


def _joins(pack: list[Fragment], fragment: Fragment, plan: FragmentPlan, regions_per_batch: int,
           per_call_budget: int) -> bool:
    units = {u for f in pack for u in f.unit_ids}
    if units & set(fragment.unit_ids):
        return False  # two fragments of one unit were cut apart by a budget and stay apart
    if sum(len(f.specs) for f in pack) + len(fragment.specs) > per_call_budget:
        return False
    if regions_per_batch > 0 and len(units | set(fragment.unit_ids)) > regions_per_batch:
        return False
    items = [item for f in pack for item in f.text] + list(fragment.text)
    return _fits(items, plan)


def _merge(pack: list[Fragment]) -> Fragment:
    if len(pack) == 1:
        return pack[0]
    first = pack[0]
    return replace(first, fid="&".join(f.fid for f in pack),
                   units=tuple(u for f in pack for u in f.unit_ids),
                   text=tuple(item for f in pack for item in f.text),
                   specs=tuple(item for f in pack for item in f.specs))


def _pack(fragments: Sequence[Fragment], plan: FragmentPlan, regions_per_batch: int,
          per_call_budget: int) -> list[Fragment]:
    if regions_per_batch == 1:
        return list(fragments)
    packs: list[list[Fragment]] = []
    open_pack: dict[bool, list[Fragment] | None] = {True: None, False: None}
    for fragment in fragments:
        lane = fragment.is_image  # image and text fragments never share a call
        current = open_pack[lane]
        if current is not None and _joins(current, fragment, plan, regions_per_batch, per_call_budget):
            current.append(fragment)
            continue
        open_pack[lane] = [fragment]
        packs.append(open_pack[lane])
    return [_merge(pack) for pack in packs]


def pack_fragments(plan: FragmentPlan, *, regions_per_batch: int, per_call_budget: int) -> None:
    """Plan §4.4b (P-pack): several units' fragments share one call, by the rule of
    the former `_partition_image_specs_into_batches` counted in units: in plan order, per lane (image, text), the open pack takes
    the next fragment iff its unit is not in the pack yet, the specs stay within `per_call_budget`, the distinct units
    within `regions_per_batch` (0 = no unit bound) and the text within the locator budget. `regions_per_batch == 1`
    is the unpacked plan. A pack is one fragment, so the wave runner sees one load, one call, one status."""
    plan.regions_per_batch = max(0, int(regions_per_batch or 0))
    plan.fragments = _pack(plan.fragments, plan, plan.regions_per_batch, max(1, int(per_call_budget)))


def recut(plan: FragmentPlan, fragment: Fragment, cap: int) -> list[Fragment]:
    """Wave 2 (RFC §6.4): the fragment's OWN specs and text, re-cut at the learned cap under the same unit id with
    `attempt + 1`; text that no longer fits beside the images goes to wave-2 text fragments. A packed fragment is
    re-cut unit by unit (each child's id carries its unit) and the children are packed again at the cap."""
    carried = fragment.carried_members()
    packed = len(fragment.unit_ids) > 1
    oversized: dict[int, list[int]] = {}
    children: list[Fragment] = []
    for unit_id in fragment.unit_ids:
        members = [m for m in plan.unit_members.get(unit_id, ()) if m in carried]
        mine = set(members)
        children.extend(_cut_unit(
            unit_id, members, [s for s in fragment.specs if _spec_owner(plan, fragment, s[0]) == unit_id],
            {m for m, _ in fragment.text if m in mine}, per_call_budget=cap, plan=plan, origin=fragment.origin, wave=fragment.wave + 1, attempt=fragment.attempt + 1,
            fid_prefix=f"{fragment.fid}/{unit_id}" if packed else fragment.fid, oversized=oversized))
    for m, ps in oversized.items():
        plan.oversized[m] = tuple(sorted(set(plan.oversized.get(m, ())) | set(ps)))
    return _pack(children, plan, plan.regions_per_batch, max(1, int(cap)))


def replan_as_text(fragment: Fragment) -> Fragment | None:
    """§2.2 / §6.4: an image fragment whose images all failed to load re-enters the wave as a text fragment carrying
    the text it carried (same unit, same wave). None when it carried no text."""
    if not fragment.text:
        return None
    return replace(fragment, fid=f"{fragment.fid}~text", specs=(), status=PLANNED, replan_of=fragment.fid,
                   failed_specs=())


@dataclass(frozen=True)
class Coverage:
    text: dict[int, frozenset]
    specs: frozenset


def coverage(fragments: Sequence[Fragment]) -> Coverage:
    """Planned atoms: `(member, position)` for text, spec ids for images. A superseded fragment owns no atoms."""
    text: dict[int, set[int]] = {}
    specs: set[int] = set()
    for f in fragments:
        if f.status == SUPERSEDED:
            continue
        for m, (i, j) in f.text:
            text.setdefault(m, set()).update(range(i, j))
        specs.update(s for s, _ in f.specs)
    return Coverage(text={m: frozenset(p) for m, p in text.items()}, specs=frozenset(specs))


def runs(positions) -> tuple[Interval, ...]:
    """Maximal contiguous runs of a position set, as `[i, j)` intervals."""
    out: list[list[int]] = []
    for p in sorted(positions):
        if out and out[-1][1] == p:
            out[-1][1] = p + 1
        else:
            out.append([p, p + 1])
    return tuple((i, j) for i, j in out)


@dataclass
class MemberDelivery:
    positions: int
    planned: frozenset
    submitted: frozenset
    grounded: frozenset
    fallback_runs: tuple[Interval, ...]
    unplanned_runs: tuple[Interval, ...]
    placed: tuple[tuple[str, Interval], ...]  # where each planned interval went: (fragment id, interval)


@dataclass
class UnitDelivery:
    unit_id: str
    members: dict[int, MemberDelivery]
    planned_specs: frozenset
    submitted_specs: frozenset
    images_not_admitted: tuple[tuple[int, str], ...]  # (spec id, cause)


@dataclass
class DeliveryRecord:
    """Production-owned (plan §4.4, astra #2): the engine returns it; the §8 note, the `Evidence trace [groups]`
    log and the harness sink read this value; a trace copy is optional, never the source."""
    route: str
    exit: str                    # "R2REDO" | "STAGE2" | "R3" | "R4" | "R2x" | "R2y"
    gate_fired: bool | None
    units: dict[str, UnitDelivery]
    fragments: tuple[tuple[str, str], ...]  # (fragment id, status)
    input_delivery_failures: tuple[tuple[str, int, Interval, str], ...]  # (unit, member, run, cause)
    states: tuple[str, ...] = ()

    def fallback(self) -> list[tuple[str, int, Interval]]:
        """Every stored-text fallback run, planned-but-ungrounded and never-planned alike, in unit/member order."""
        out = []
        for unit in self.units.values():
            for m, md in unit.members.items():
                for run in sorted(md.fallback_runs + md.unplanned_runs):
                    out.append((unit.unit_id, m, run))
        return out


def _gate_fires(fragments: Sequence[Fragment], outcomes: Mapping[str, CallOutcome], plan: FragmentPlan) -> bool:
    """§6.3 gate, by provenance: fires when no IMAGE-CALL fragment produced a grounded block or has stored text for
    its carried members (that call's own fallback). Text-fragment results never arm it; unit membership is not
    consulted (a prose sibling grounded in a text fragment does not stop it)."""
    positions = plan.positions
    for f in fragments:
        if not f.is_image or f.status not in CALL_STATUSES or f.status == SUPERSEDED:
            continue
        outcome = outcomes.get(f.fid)
        if f.status == OK and outcome is not None and any(outcome.blocks.get(m) for m in f.carried_members()):
            return False
        if any(positions.get(m) for m in f.carried_members()):
            return False
    return True


def aggregate(fragments: Sequence[Fragment], outcomes: Mapping[str, CallOutcome], *, plan: FragmentPlan,
              gate_armed: bool, route: str) -> DeliveryRecord:
    """RFC §6.3: the one owner of fallback. `planned − grounded` per member as maximal runs; never-planned positions
    are input-delivery failures with their own runs. Exits (plan §2.2): nothing loaded anywhere → records only,
    R2REDO when the gate is armed (it fires trivially) else R4; gate fired → R2REDO (results discarded); R2X → planned
    and submitted only, R2x when it produced text else R2y; else STAGE2 with evidence, R3 without."""
    live = [f for f in fragments if f.status != SUPERSEDED]
    loaded_any = any(f.is_image and f.status in CALL_STATUSES for f in fragments)
    gate_fired = None
    if not loaded_any and route != "R2X":
        exit_, write = ("R2REDO" if gate_armed else "R4"), False
        gate_fired = True if gate_armed else None
    elif route == "R2X":
        produced = any(outcomes.get(f.fid) and (any(outcomes[f.fid].blocks.values()) or outcomes[f.fid].text)
                       for f in live if f.status == OK)
        exit_, write = ("R2x" if produced else "R2y") if loaded_any else "R4", False
    elif gate_armed and _gate_fires(fragments, outcomes, plan):
        exit_, write, gate_fired = "R2REDO", False, True
    else:
        exit_, write = None, True
        gate_fired = False if gate_armed else None

    units: dict[str, UnitDelivery] = {}
    failures = []
    for unit_id, members in plan.unit_members.items():
        mine = [f for f in live if unit_id in f.unit_ids]

        def own(spec_ids, f, unit_id=unit_id):
            return [s for s in spec_ids if _spec_owner(plan, f, s) == unit_id]
        md: dict[int, MemberDelivery] = {}
        for m in members:
            n = len(plan.positions.get(m, ()))
            planned, submitted, grounded, placed = set(), set(), set(), []
            for f in mine:
                for tm, (i, j) in f.text:
                    if tm != m:
                        continue
                    planned.update(range(i, j))
                    placed.append((f.fid, (i, j)))
                    if f.status in CALL_STATUSES:
                        submitted.update(range(i, j))
                    outcome = outcomes.get(f.fid)
                    if write and f.status == OK and outcome is not None and outcome.blocks.get(m):
                        grounded.update(range(i, j))
            unplanned = set(range(n)) - planned
            md[m] = MemberDelivery(
                positions=n, planned=frozenset(planned), submitted=frozenset(submitted),
                grounded=frozenset(grounded), fallback_runs=runs(planned - grounded) if write else (),
                unplanned_runs=runs(unplanned) if write else (), placed=tuple(placed))
            for run in runs(unplanned):
                failures.append((unit_id, m, run, NOT_SENT if unit_id in plan.not_sent else MEMBER_OVERSIZED))
        not_admitted = []
        for f in mine:
            if f.status == NO_IMAGES:
                not_admitted.extend((s, "load") for s in own([s for s, _ in f.specs], f))
            else:
                not_admitted.extend((s, "load") for s in own(f.failed_specs, f))
        units[unit_id] = UnitDelivery(
            unit_id=unit_id, members=md,
            planned_specs=frozenset(s for f in mine for s in own([s for s, _ in f.specs], f)),
            submitted_specs=frozenset(s for f in mine if f.status in CALL_STATUSES
                                      for s in own([s for s, _ in f.specs], f) if s not in f.failed_specs),
            images_not_admitted=tuple(sorted(set(not_admitted))))

    if exit_ is None:
        evidence = any(md.grounded or md.fallback_runs or md.unplanned_runs
                       for u in units.values() for md in u.members.values())
        evidence = evidence or any(f.status == OK and outcomes.get(f.fid) and any(outcomes[f.fid].blocks.values())
                                   for f in live)
        exit_ = "STAGE2" if evidence else "R3"
    if failures:
        logging.warning("grounder input-delivery failures (invariant 231): %s", failures)
    return DeliveryRecord(route=route, exit=exit_, gate_fired=gate_fired, units=units,
                          fragments=tuple((f.fid, f.status) for f in fragments),
                          input_delivery_failures=tuple(failures))


class RouteError(RuntimeError):
    pass


_START = "START"
_TRANSITIONS = {
    _START: {"R0", "R2X", "FRAG(R1)", "R2"},
    "R2": {"AGG", "FRAG(R2)", "NO_IMAGES"},
    "R2X": {"NO_IMAGES", "R2x", "R2y"},
    "FRAG(R1)": {"AGG", "NO_IMAGES"},
    "FRAG(R2)": {"AGG", "NO_IMAGES"},
    "FRAG(R2REDO)": {"AGG", "NO_IMAGES"},
    "AGG": {"R2REDO", "STAGE2", "R3"},
    "R2REDO": {"AGG", "FRAG(R2REDO)", "NO_IMAGES"},
    "NO_IMAGES": {"R2REDO", "R4"},
    "R3": {"R4"},
}


class RouteMachine:
    """RFC §6.5 as a validator over the states a turn visits (plan §2.2: FRAG exits to AGG only when an image loaded,
    else to NO_IMAGES). The gate is armed only on the AGG or NO_IMAGES entered from FRAG(R1), and R2REDO is legal only
    then: R2REDO runs at most once and FRAG is entered at most twice."""

    def __init__(self):
        self.states: list[str] = []
        self.gate_armed = False

    @property
    def current(self) -> str:
        return self.states[-1] if self.states else _START

    def enter(self, state: str) -> None:
        current = self.current
        if state not in _TRANSITIONS.get(current, ()):
            raise RouteError(f"route {current} -> {state} not allowed (states visited {self.states})")
        if state == "R2REDO" and not self.gate_armed:
            raise RouteError(f"R2REDO only from the gate after FRAG(R1) (states visited {self.states})")
        if state in ("AGG", "NO_IMAGES"):
            self.gate_armed = current == "FRAG(R1)"
        self.states.append(state)

    def fail(self, reason: str) -> None:
        """Plan §4.4b (P-exc): an exception inside the R1 block (preparation or engine) takes today's single-call redo
        (`batched_exception`). Legal only once FRAG(R1) was entered and before any R2REDO, so R2REDO still runs at most
        once; an exception on any other route propagates. The current state must be FRAG(R1) or the AGG / NO_IMAGES it
        leads to: after an exit (STAGE2, R3) a redo would be a second route (astra, B2b-2a)."""
        if self.current not in ("FRAG(R1)", "AGG", "NO_IMAGES") or "FRAG(R1)" not in self.states or "R2REDO" in self.states:
            raise RouteError(f"route failure '{reason}' outside FRAG(R1) (states visited {self.states})")
        self.gate_armed = False
        self.states.append("R2REDO")
