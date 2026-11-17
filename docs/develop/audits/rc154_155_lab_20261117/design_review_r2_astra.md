# Unit 4 design v2: review round 2 (strong reviewer, final)

2026-11-17. Scope: `design.md` at `c4a83282c` (diff `0bdf7283e..c4a83282c`). Read-only review, round 2 of 2.
Inputs: `design_review_r1_astra.md` (F1-F16), design §10, §17.

Reviewer: codex gpt-6-astra (profile: default). Codex exited 0 and left the tree unchanged (`git status --short`
shows only the untracked paths from before). The invoking agent checked each Codex finding against the v2 line
numbers and added four findings of its own, marked "agent". No build or test was run.

## Impact checked

CodeGraph is initialized for this checkout. Codex used the CLI (`impact`, `callers`, `callees`, `explore`). It
reports Serena references for method values. The brief to Codex did not ask for Serena explicitly, so treat that
claim as Codex's own. The agent re-read the cited design lines. It ran literal sweeps for `retry_count` (Go,
non-test) and for concurrency in the enrichment lane (`asyncio.gather`/`create_task` in `artifact_enrichment.py` and
`task_executor.py`).

| Symbol / contract | Tool | Callers, writers, readers found |
|---|---|---|
| `ClassifyEnrichment`, `Runner.Enrich`, `ProcessSidecar.Enrich` | CodeGraph + read | `runForkEnrichment`, then setup and admission, then gateway and child, then classification, then `Finish` |
| `handleForkEnrichment`, `runForkEnrichment`, `forkRunner` | CodeGraph | Broker dispatch, claim, runner/context load, panic recovery, terminal write, ack/nack |
| `Claim`, `Finish`, `writeTerminal` | CodeGraph | Handler. `writeTerminal` also serves `supersede`, `PublishUnpublished` and `SweepRow` |
| `SweepCandidates`, `sweepKinds`, `sweepEligible`, `SweepRow`, `EnrichmentStaleAfter` | CodeGraph | Ticker, then candidate scan, then document lease, then transition/publication |
| `Create`, `rearmRow`, `supersede`, `PublishUnpublished` | CodeGraph + literal sweep | Parse completion, marker `queueSource`, unpublished sweep. `rearmRow` writes `retry_count: 0` (`enrichment.go:230`) |
| `retry_count` column (literal) | grep, non-test Go | Writers: `rearmRow` (`enrichment.go:230`), `SweepRow` (`:659-684`), marker upsert and `ResolveMarker` (`enrichment_marker.go:53, :179`). Readers: `SweepRow` (`:653-666`), `ResolveMarker` (`:157`). No other package reads it |
| `Queue`, `queueSource`, `ResolveMarker`, `dropMarker`, `DueMarkers`, `MarkEnrichmentDue` | CodeGraph | Config writers, then revisioned marker, then source/config read, then plan, then create/re-arm, then publish, then a separate marker delete |
| `MaxEnrichmentRetries`, `EnrichmentExhausted*`, `EnrichmentRetryable`, `LaneError`, `MarkerExhausted` | CodeGraph + literal | Sweep, marker, classifier, handler. CodeGraph misses some constant uses |
| `serveEnrichment`, `serveEnrichmentVersion` (W8), `WriteVersion`, `recordBackend` | CodeGraph + Serena (Codex) | Gateway dispatch. `recordBackend` also serves index and visual-graph attempts |
| `FailureCode`, `boundaryCode`, Python `failure_code` | CodeGraph | Child stderr, then the Go classifier. The Python helper is shared by every sidecar mode |
| `CallEnrich`, `validateEnrichResult`, `VLM_STAT_KEYS`, `serialize_enrich_result` | CodeGraph | Strict key sets on both sides |
| `bounded_adjudicator`, `EnrichRun.install`, `EnrichGateway._answer`, `EnrichStorage`; `cv_model.*.async_chat`, `_bind_embedding_model`, `LLMBundle.async_chat` | CodeGraph + read | IMAGE2TEXT lane reaches `cv_model`. The bind calls `encode(["ok"])`. The adjudication loop is sequential (`artifact_enrichment.py:1199-1208`, no gather), and so is the GROUP encode path (`thread_pool_exec`). One resource call is in flight per attempt, so a single in-flight slot is sufficient |
| `PurgeDocument` | CodeGraph + Serena (Codex) | Deletes enrichment rows. Does not write `fork_resource_hold` (liveness read covers it) |

### Lock-order enumeration (Q2)

E is an enrichment task row and R is a `fork_resource_hold` row. An UPDATE locks the row it touches.

| Writer | Locks taken, and the order the design sets |
|---|---|
| `Create` / `supersede` / insert | other E, then new E; no R |
| `rearmRow` | other E (supersede), then target E; no R |
| `PublishUnpublished` | E; no R |
| `Claim` | E update; reads holds. The design does not say whether the read locks |
| `Finish` | E (fenced update) plus one R (failure, rule 1) **and** possibly several R (rule 4 evidence on every resource with an `ok`). **The order is unspecified** |
| Shutdown hand-back | fenced E; no R |
| `SweepRow` release | several R (all slots in one transaction) plus target E; FIFO and trial-liveness reads of other E. **The order is unspecified, and so is whether the reads lock** |
| Other `SweepRow` transitions, purge, marker | E only |
| Migration | E only, app stopped |

No inversion is established, but deadlock freedom is not established either: see R2-4.

## Findings

| # | Severity | Unit | Issue | Source | Status |
|---|---|---|---|---|---|
| R2-1 | High | U3 | Two open holds: no row can be released, neither hold ever closes | Codex + agent (independent) | VERIFIED (design text) |
| R2-2 | Medium | U2/U3 | A stale `ok` from a long run closes a newer outage | Codex | VERIFIED (design text) |
| R2-3 | Medium | U2/U3 | A tiny call's `ok` closes the hold. This is the minimal-request probe that §5.4 rejects | agent | VERIFIED (design text) |
| R2-4 | Medium | U2/U3 | Record locking has no key order and no rule for an absent row. A deadlock victim loses its cost (F8a returns) | Codex (order) + agent (absent row, victim path) | VERIFIED design gap; no deadlock reproduced |
| R2-5 | Low | U2 | Fence token can repeat after a re-arm | agent (Codex notes it under risks) | VERIFIED (code + design text) |
| R2-6 | Low | U1/U2 | A swallowed VLM failure leaves `vlm` in flight, so a later kill is attributed to `vlm` | agent | VERIFIED (design text) |

### R2-1 (High): two open holds make every row unreleasable
- UNIT: U3 (§5.3 rules 2-3).
- VERDICT: FIX (fold-in, before U3 is written).
- REASON:
  - Every row declares all six resources (rule 2). A waiting row stores one `resource` (§3.2:122). Release needs,
    for each declared resource with an open hold, that this row is "the first by `waiting_since` among the waiting
    rows whose `resource` is that one" (rule 3, :299-301).
  - Take open, due holds on A and B with no live trial. Row X waits on A and row Y waits on B. X is never first
    among the B-waiters and Y is never first among the A-waiters, so neither is released.
  - No run takes place, so rule 4 never fires and both holds stay open after both services recover. Stale
    detection does not cover terminal (-1) waiting rows. All enrichment stops permanently. Plausible trigger: a
    store hiccup during an embedding outage, or the VLM and the embedding runtime down together.
  - The single-hold case heals itself only because the gate writes the held resource on the gated row.
- EVIDENCE: design.md:122, :295-302; pin 50 (:583) covers one resource only.
- SCOPE: rule 3 and its pins only.
  - Make trial eligibility for resource r FIFO over all waiting rows that declare r, which with rule 2 means all
    waiting rows. Do not select by the stored `resource`.
  - Take all of the first row's slots in one transaction, as today.
  - State whether `waiting_since` keeps its value or resets when a failed trial re-enters waiting. Rule 5's
    "next row" reading needs a reset; F7's "old rows first" needs it kept. Pick one and pin it.
  - Add a pin: two holds open, rows waiting on each, both recover, and every row reaches done.

### R2-2 (Medium): a stale success closes a newer outage
- UNIT: U2/U3 (§4.2, §5.3 rule 4).
- VERDICT: FIX (fold-in).
- REASON:
  - The journal keeps a count of `ok` per resource (:166). `Finish` runs only after the whole run returns
    (`fork_enrichment.go:126-137`).
  - Run A records `ok(r)` early and works on for hours. Meanwhile B and C fail on r and open the hold. A then
    finishes without having failed on r, rule 4 fires ("any run", :303-305), and the hold closes with
    `failed_seconds = 0`. The pacing debt is lost and the gate releases every waiting row at once against the
    outage.
- EVIDENCE: design.md:163-166, :287-291, :303-305.
- SCOPE: rule 4 and the journal.
  - Only an `ok` whose timestamp is after the hold's open time (or its `last_end`) counts. The gateway records the
    time of the last `ok` per resource, and `Finish` compares it under the record lock.
  - Pin: A.ok, then B.fail, then C.fail (hold opens), then A.Finish. The hold stays open.

### R2-3 (Medium): a tiny call's success counts as recovery
- UNIT: U2/U3 (§5.3 rule 4). Carried from v1's `uses`; not raised in r1.
- VERDICT: FIX, or record it as an accepted risk in §15.
- REASON:
  - `_bind_embedding_model` calls `encode(["ok"])` on every run (fact 3). Through the bundle wrapper that is a
    `begin`/`ok` on the embedding resource.
  - A vision document makes no other runtime call (fact 3), so its run ends with `ok` on r and no failure on r.
    That satisfies rule 4 and closes the hold, even though the real batch encodes still fail.
  - §5.4 rejects exactly this as a probe: "a tiny encode can pass where a real batch runs out of memory". With the
    single-slot runtime in its CPU fallback (fact 1), a one-string encode can succeed.
  - The effect is bounded. The hold reopens after two more document failures, and rows keep their row-scope yield
    (k·d). Pacing reverts to row scope; it is not a hot loop.
- EVIDENCE: design.md:76-79 (fact 3), :303-305 (rule 4), :330 (§5.4).
- SCOPE: rule 4 only. Two options:
  - Count only a run that issued a call on r whose request was not refused and that ended in done or a lane
    terminal. This still admits the bind.
  - Better: once a hold is open, only the trial's run may close it, and only if the trial made at least one call
    on r beyond the bind. The wrapper marks the bind call. Outside an open hold (suspect stage), any `ok` may clear
    `suspect_doc`.
  - If neither is adopted, add the over-optimistic close to §15.

### R2-4 (Medium): record locking has no order and no rule for an absent row
- UNIT: U2/U3 (§5.2). This is what is left of F8.
- VERDICT: FIX (fold-in, implementation rule plus one pin).
- REASON:
  - `Finish` can lock several records (rule 1 on r, rule 4 on every resource with an `ok`), and release locks
    several slots. Two transactions that lock {A, B} in opposite orders deadlock. So do a `Finish` that does
    E then R and a release that does R then E across different rows, because release reads other E rows for
    FIFO and liveness.
  - `SELECT … FOR UPDATE` on a missing key, as on the first failure on a new `host:port`, takes a gap lock under
    InnoDB REPEATABLE READ. Two concurrent first finishes that then INSERT deadlock on insert intention. That is
    exactly pin 28's shape (N finishes at the start of an outage).
  - Victim path: MySQL 1213, the transaction rolls back, `Finish` errors, the handler nacks, the redelivery hits
    `Claim` on a 0.01 row, and rule 6 makes it `interrupted`. The resource and the cost are lost, which is the F8a
    defect v2 meant to remove. §5.2 says "no retry loop".
- EVIDENCE: design.md:279-283 (§5.2), :298-302 (release), :309-311 (rule 6), :561 (pin 28), :583 (pin 50).
- SCOPE: §5.2 text plus U2/U3 implementation. Three parts:
  - Create every record row up front with an upsert that leaves an existing row unchanged (`INSERT … ON DUPLICATE
    KEY UPDATE resource = resource`, or seed at start for the six kinds plus each configured host:port), so that
    `FOR UPDATE` always hits an existing row.
  - One lock order for every writer: E first, then R in sorted key order. Release locks the target E, takes its
    FIFO and liveness reads without locks, then locks R sorted.
  - On error 1213, retry the whole transaction once. That is a bounded retry, not a CAS loop.
  - Pin 28 starts from an empty table. Add a pin where two finishes lock {A, B} in opposite natural orders.

### R2-5 (Low): the fence token can repeat after a re-arm
- UNIT: U2 (§3.2 fence).
- VERDICT: FIX (one sentence plus a pin).
- REASON:
  - The fence is `progress = 0.01 AND retry_count = n − 1`. Today `rearmRow` writes `retry_count: 0`
    (`enrichment.go:230`). The design does not say whether `executions` survives `rearmRow`, a code re-arm or the
    settings re-queue.
  - If it resets, consider a stale handler with n = 1 whose row went terminal under it (a sweep stale-claim, then
    a marker or code re-arm, then a new claim with n = 1). It passes the fence and writes over the live run's row
    and record.
  - Narrow: it needs a handler alive past `EnrichmentStaleAfter`.
- EVIDENCE: design.md:133-137, :339-340; `internal/ingestion/forkrun/enrichment.go:230`.
- SCOPE:
  - State that `executions` is monotonic for the row's life and never reset by any re-arm. `rearmRow` stops writing
    `retry_count: 0` and writes `executions − 1` instead.
  - Alternatively, fence on `begin_at` as well.
  - Pin 26 variant: the claim was replaced after a re-arm.

### R2-6 (Low): a swallowed VLM failure leaves `vlm` in flight
- UNIT: U1/U2 (§4.2).
- VERDICT: FIX (wording plus a pin 15 variant).
- REASON:
  - `bounded_adjudicator` posts `ok` only "when the list is empty" (:215). The in-flight slot is cleared only by
    `ok` or the next `begin` (:165-166).
  - After a VLM call fails, whether rejected (4xx) or unavailable, the lane continues: the fork swallows it. If
    the run is then killed outside any resource call, before the next `begin`, §4.3 maps it to waiting(`vlm`)
    (:242). It should be `interrupted`, and if the failure was a 4xx it should never feed a hold.
- EVIDENCE: design.md:165-166, :214-215, :242-243.
- SCOPE: add an `end` event that clears the slot without counting as an `ok`, posted in a `finally` around every
  wrapped call. Pin: VLM call fails, `end` is posted, the run is killed, and the result is `interrupted`.

## Q1: F1-F16 dispositions

| # | Verdict | Path checked |
|---|---|---|
| F1 | RESOLVED | Capture in every `cv_model` `async_chat` (`Base` :284-317 and overrides) through a mutable cell. IMAGE2TEXT reaches it (`artifact_enrichment.py:1038-1039`). `LLMBundle.async_chat` re-raises. Pins 8, 8b, 11, 13 |
| F2 | PARTIAL, remainder accepted | `begin` then kill gives waiting(r). `begin`, `ok`, kill stays row scope. The over-budget no-call case is accepted as risk 3. See R2-6 for a gap in the observer |
| F3 | RESOLVED (freshness: R2-2) | Memory evidence is a child exit without an OOM observation. One small document can close a memory hold that two large ones opened: same class as R2-3, bounded by row-scope yield |
| F4 | RESOLVED | One resource list for codes, declarations and records; `objects` and `memory` are declared |
| F5 | RESOLVED | `errors_unusable` gives row-scope waiting. The failed object GET is recorded with its resource (`canonical_enrich.py:541-549`) |
| F6 | RESOLVED | A hold opens only on a second document's failure |
| F7 | PARTIAL | FIFO removes the fresh-row preference. Per-`resource` FIFO plus "all slots" introduces R2-1 |
| F8 | PARTIAL | (a) Row lock replaces the CAS; ordering and absent-row rule missing (R2-4). (b) Fence specified; token reuse (R2-5) |
| F9 | RESOLVED | `marker_revision` is compared inside the re-arm transaction (`queueSource:828-839`) |
| F10 | RESOLVED | Per-family identity, `tried` set, rejected codes excluded, no binary digest |
| F11 | RESOLVED | Cap removed; typed classification keeps the marker on transient source reads; marker `due` |
| F12 | RESOLVED | Runner/context errors and panic go through typed errors and `Finish` |
| F13 | RESOLVED | `Finish` writes queued unpublished; the unpublished kind publishes |
| F14 | RESOLVED by acceptance | Recorded as risk 4 |
| F15 | RESOLVED | `--migrate` fails while a legacy cause remains; idempotent |
| F16 | RESOLVED | A committed expected stamp is done; only "done, no stamp" stays refused |

## Q2: new mechanisms

- **Gateway begin/ok observation:** R2-2 (stale count) and R2-6 (no clear on failure). Lane and GROUP encodes are
  sequential, so one in-flight slot per attempt is enough.
- **Two-document opening:** sound (F6). Its close side is R2-3.
- **FIFO trial selection:** R2-1. This is the only starvation, and it never ends.
- **Row-locked record:** R2-4.
- **Fence:** R2-5. Otherwise sound. A replaced handler rolls back, the claim gate writes waiting without a run,
  and an interrupted 0.01 row never runs twice. No double run found.
- **`marker_revision`:** sound (F9).
- **Code identity and rules version:** sound. A re-arm burst after a deploy hits §5 normally.
- **Typed runner/panic errors:** sound. A panic path that reaches `Finish` still needs a valid fence; pin 19
  covers it.
- **Claim gate read:** if it reads without a lock, a non-trial row claimed in the same instant a hold opens runs
  once more. That is benign: one extra run, never a loop. No fix needed.
- **Never-terminal rows:** R2-1 (all rows), and risk 3 (accepted).

## Q3: accepted risks

- **F2 / risk 3** (over budget, no call in flight): acceptable as recorded. The row waits k·3 h at row scope, opens
  no hold, and its exit (resume, P6) is binding on the resume unit. Pre-existing in nature: today it would end
  `exhausted`, which strands the row. v2 trades that for a thinning wait.
- **F14 / risk 4** (trial slot until stale): acceptable as recorded. It only slows pacing (about 3 h 16 min worst
  case), never speeds it, and freeing the slot earlier would allow two trials.

## Remaining risks

| Risk | Regression or pre-existing | Binding on |
|---|---|---|
| R2-1 multi-hold release deadlock | Regression in v2 (FIFO rule) | U3, before code |
| R2-2 stale `ok` closes an outage | Regression in v2 (count journal) | U2/U3 |
| R2-3 tiny-call success closes the hold | Carried from v1, newly visible | U2/U3, or §15 |
| R2-4 lock order, absent row, deadlock victim | v2 design gap (F8 remainder) | U2/U3 |
| R2-5 fence token reuse after re-arm | v2 design gap; `rearmRow` reset is pre-existing code | U2 |
| R2-6 in-flight not cleared on swallowed failure | Regression in v2 (observer) | U1/U2 |
| Risk 3, risk 4 | Accepted | resume unit / none |
| Shutdown hand-back unverified; U0 fact 6 | Pre-existing, open gates | U2, U0 |
| D2 | Operator decision, one boolean | operator |

## Verified clean

- Fence plus row lock make a replaced handler's `Finish` a no-op, including its record write.
- Claim on a 0.01 row never runs. Redelivery cannot start a second child.
- Reconcile on stamp = expected has one outcome at `Claim`, `Finish` and `SweepRow`.
- Code re-arm cannot bounce between two builds (`tried`).
- `trial_row` liveness covers purge and `supersede` without a record write.
- The dry-run refusal of the resource route matches every other write.

## Tests touched

None. Design review; no build or test run.

## Verdict

**SHIP WITH FIXES.** Fold R2-1 through R2-6 into the design text, or into the U1-U3 briefs as binding rules with
their pins. Each fix is local to one rule (rule 3, rule 4, §5.2, §3.2, §4.2) and needs no new round. R2-1 must be
fixed before U3 is written: as written, it stops all enrichment permanently once two holds are open.
