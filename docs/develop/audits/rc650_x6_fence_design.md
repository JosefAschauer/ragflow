# RC-650 X6 fence: the dirty worker against a fork document's run (lead, 2026-12-14, session 14b)

Closes design §2.14 #11 (Neon r2 R2-3) and ledger 13v "X6 item 5" before the X6 brief. Scope: the order between
the wiki dirty worker (W) and everything that holds a fork document's run lease (L). All citations READ by the
lead this session at spike `430f89b305`.

## Facts

- **W** (`knowledge_compile/wiki_dirty.go`): `claimWikiDirty` `:210-243` takes one pending (or lease-expired
  running) row, `SKIP LOCKED`, sets running/owner/10-min claim lease; no run lease, no task-state check.
  `processWikiDirty` `:245-282`: compiler nil error → row deleted at (revision, owner); any error → row back to
  pending, `run_after = now + 20s`, `error_msg` set (so an error is already a bounded re-pend; no immediate
  re-claim). The compiler is `compileDirtyWikiDocument` (`task/knowledge_compiler_wiring.go:198-282`): load doc,
  params, template ids, **source chunks**, compile (LLM), then `replaceDirtyWikiProducts` `:428-465`: under the
  dirty-row lock, write only if revision, `running` and owner still match; publish `doc_completed ["wiki"]` after.
- **Revision bumps** today: `markWikiDocumentDirty` (each mark), `BumpWikiDocumentDirtyRevision` (`:162-176`) from
  re-parse clear and delete (leased, X7) and RemoveChunks (no lease). **A fork run never bumps** (ledger 13v).
- **L** (`forkrun/lease.go`): Kvrocks lock `forkrun_<doc_id>`, TTL 5 min renewed every minute; `HoldRunLease`
  returns `ErrLeaseUnavailable` when held. Holders: the run (`handleAndExecute` → `leaseForkRun`,
  `service/fork_document.go:457-469`; held through X5's compile and settle), every purge and request guard
  (`forkrun.HoldGuard`, `purge.go:507-539`: re-parse, delete, reset), the purge sweep, enrichment, large-source.
  A run delivery that finds L held only renews its broker lease and is redelivered (`ingestion_service.go:670-674`);
  a request guard answers "document %s is busy … retry" (`purge.go:527`).
- **What can change a fork document's source rows**: the run (its prior-output purge and its writes), purges
  (sweep, re-parse clear, delete, reset), chunk switch/remove (`chunk.go:1427`, `:1875`, which mark dirty). Every
  one except the chunk toggles holds L while it changes them; the toggles mark (bump) the row.
- X5's compile writes the compile store under L (`fork_document.go:296-315`) and its discard/stale delete remove
  by its own attempt's ids.

## Problem

W reads sources and writes compile rows with no L. Two failures: (a) W writes while a run (X5) writes the same
document's compile rows, or between the run's source rewrite and its compile; (b) W compiled from sources that a
lease holder changed before W's write (a run, a purge), and its write lands after that holder released L, with the
revision unchanged, so the revision check passes: stale wiki rows, and a `doc_completed` that merges them.

## Options considered

- **A. Run bumps the revision at its source commit** (13v lean). Fences (b) for runs only: a purge holder still
  changes sources with no bump unless every holder is enumerated and bumps; a claim made after the bump still
  writes alongside X5 (a). Touches X5's path and every holder.
- **B. W holds L for its whole compile.** Fences (a) and (b), but holds L through LLM calls (minutes): every
  re-parse, delete or reset request of the document is answered "busy" meanwhile, and the user cannot stop it.
- **C (chosen). W takes L only around its write, and re-verifies its sources under L.** Local to X6; no holder
  enumeration; L held for seconds.

## Design C

For a **fork-profile** document only (the profile read X6 already does for the binding; a read error is an error →
re-pend). Non-fork documents: unchanged, no L.

1. **Pre-check (cost, not correctness).** Before loading sources: try L (`HoldRunLease`, owner
   `wikidirty:<claim owner>`), release at once. Held → return `errDirtyRunLeaseHeld` (no LLM call spent).
2. Load sources, record `digest = sha256` over the ordered `(id, content_with_weight)` of the selected rows
   (the exact list passed to the compiler). Compile as today.
3. **Write window.** Take L (same owner). Held → `errDirtyRunLeaseHeld`. Under L, with L's context:
   1. re-load sources with the same loader; digest differs → `errDirtySourcesChanged`;
   2. the existing `replaceDirtyWikiProducts` (revision/state/owner check, write, publish);
   3. release L (deferred, also on error and panic).
4. Both sentinels reach `processWikiDirty` as errors: the row goes back to pending with `run_after + 20s` (existing
   path, no new state); the next claim recompiles from current sources. A sources-changed refusal costs one
   recompile; nothing is written.
5. L lost during the window: its context is cancelled; the write returns an error → re-pend. A partial engine write
   is replaced by the next attempt's full replace (as today for any mid-write error).

The empty-source and unbound branches (`replaceDirtyWikiProducts(..., nil, …, true)`, a full delete of the
document's wiki rows) are writes too: on a fork document they also go through step 3 (L + digest of the empty
selection + revision check).

## Interleavings (one pin per row)

| # | Order | Outcome | Pin |
|---|---|---|---|
| I1 | no holder; W claims, compiles, writes | rows rebuilt, row deleted, `doc_completed ["wiki"]` | P6.1 (design) |
| I2 | a run holds L at W's pre-check | `errDirtyRunLeaseHeld`, no compile call, row pending `+20s` | P6.5 |
| I3 | W compiled; a run holds L at W's write | same sentinel, nothing written, no publish | P6.6 |
| I4 | W read sources; a run (or purge) changed them and released L; W writes | digest differs → `errDirtySourcesChanged`, nothing written, no publish; next claim compiles from the new sources | P6.7 |
| I5 | W read partial sources mid-run (pre-check passed just before the run took L); run ends; W writes | digest of the final sources differs → refused (I4) | P6.7 (same cell, partial set) |
| I6 | W holds L in its write window; a run delivery arrives | delivery finds L held, renews, is redelivered; W's write and publish complete first | P6.8 |
| I7 | W holds L; a re-parse/delete/reset request | "document … busy … retry" for the seconds of the window (named, accepted) | statement |
| I8 | a chunk toggle marks the row after W's claim (no L) | revision bumped → W's write skipped by the existing check (P6.4) | P6.4 (design) |
| I9 | L lost inside the window | write ctx cancelled → error → re-pend; no publish | P6.9 |
| I10 | non-fork document | no L taken (lock factory never called), behaviour as base | P6.3 (design, extended) |
| I11 | unbound or empty-source fork document | the full-delete branch also takes L and checks the digest | P6.10 |

Remaining risk, named: I7 (a request answered "busy" during W's write window); W compiles twice when sources move
under it (cost, not correctness). A run that changes sources **without** holding L does not exist today (Facts);
a future one would break I4's premise.

## Pins added to the X6 page

P6.5-P6.10 above, unit tier with `forkrun.RunLocks` replaced (in-memory lock) and the source loader seamed; P6.8 and
P6.9 use the in-memory lock's held/lost controls. Mutants: pre-check removed (P6.5 compile call counted);
L not taken in the write window (P6.6); digest not compared (P6.7); L released before publish (P6.8 order);
lease context not used for the write (P6.9); full-delete branch bypasses the window (P6.10); L taken for a
non-fork document (P6.3).
