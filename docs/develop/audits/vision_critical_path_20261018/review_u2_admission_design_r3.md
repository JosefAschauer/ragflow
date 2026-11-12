Reviewer: codex gpt-6.1-sol (profile: default); every codex finding re-verified in-model; findings marked [in-model] were added by the in-model pass
Raw codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/codex.out (exit 0, codex session 01a1cebe-585f-7592-8776-e474fad3f410)
Scope: docs/develop/audits/vision_critical_path_20261018/p5_u2_fewer_workers_design.md v3 at 27e70f6b7. Round 3 (new design round, operator 2026-11-12). Narrow questions Q1-Q4 of the brief only; no wording review.
Tree after codex: unchanged (git status shows only the pre-existing untracked entries and this file).

## Impact checked
- codegraph callers ChildExclusion.Shared: ProcessSidecar.Plan sidecar.go:171, Canonical :187, Index :212, Enrich enrich.go:241, VisualGraph visualgraph.go:174 + tests (exclusion_test.go, exclusion_entries_test.go).
- codegraph callers ChildExclusion.Exclusive: Runner.Run runner.go:282-292 + tests; the updateForkDatasetVision match is the slotted lock's Exclusive, a name match only (codex and the designer agree).
- codegraph callers holdLargeSource: Runner.Run runner.go:277, EnrichmentBackfill.Queue enrichment.go:786.
- codegraph callers runProcess: CallPlan plan.go:128, Call caller.go:46, CallIndex index.go:198, CallEnrich enrich.go:135, CallVisualGraph visualgraph.go:165, CallAbstain abstain.go:121 (standalone process), reportProcess (test).
- codegraph callers lookahead.fill: take/start + budget_test/lookahead_test. Runner.Run: runForkDocument only (codex).
- codegraph callers ClassifyEnrichment: runForkEnrichment fork_enrichment.go:167 + tests. Read: VG outcome handling fork_visual_graph.go:425-450.
- Serena (by codex): Sidecar -> Runner.Sidecar; canonicalFunc -> lookahead + budget tests. Serena was not callable in the in-model session.
- Error/settlement readers the new errors reach: runTask ingestion_service.go:941-975, settleMessage :1072-1117 (Nack on non-terminal DB status), NatsMessageHandle.Nack nats.go:482-483 (plain Nak), consumer nats.go:278-286 (MaxDeliver 16), startup recovery ScheduleCreatedTasks ingestion_task_service.go:991-998 (CREATED only), ResolveMarker enrichment_marker.go:158-180, ClassifyEnrichment enrich.go:409-440, enrichment sweep exhaustion enrichment.go:653 (MaxEnrichmentRetries 3, :466), VisualGraph wait-error switch visualgraph.go:174-185.

## Findings (UNIT, VERDICT, REASON, EVIDENCE, SCOPE)

F1 High. UNIT Q2, §3.3 progress rule / §3.5 error mapping / §3.7 row 4. VERDICT FAIL (design gap; new trigger on a pre-existing settlement property).
REASON: the "transient" ErrNoHeadroom outcome has an unnamed terminal state: settlement Nacks with a plain Nak, which redelivers instantly (no BackOff), and after MaxDeliver 16 the message is never redelivered while the task row stays non-terminal; startup recovery reschedules CREATED tasks only.
EVIDENCE: design :206-210, :256-257, :286. nats.go:482-483 `m.message.Nak()`; nats.go:281-285 MaxDeliver 16; nats.go@v1.52.0 jetstream/message.go:60-63 ("Nak does not adhere to AckWait or Backoff ... triggers instant redelivery"); settleMessage ingestion_service.go:1110-1116; ingestion_task_service.go:998 ListByStatus(CREATED). Scenario: a foreign process (abstain export, a probe) holds U high; the head hits the idle rule, Nacks, is redelivered within milliseconds, re-reads its source, hits the same idle state; 16 cycles pass in minutes while the foreign process lives, then the task is RUNNING forever. Reachability is raised by F6 below. No reaper for non-terminal tasks was found (literal search of ingestion/service and service; absence SUSPECTED, settlement path VERIFIED). The same property already applies to the lost-lease path: pre-existing, bug-register candidate.
SCOPE: §3.3/§3.5/§3.7 text and V4: name the exhausted state; either keep the head waiting on the clock instead of Nacking (the progress rule then only skips ahead), or Nak with a delay and turn delivery exhaustion into a named terminal outcome. Delaying the Nak alone does not remove the finite-delivery end. Pin per choice.

F2 High. UNIT Q2, §3.5 error mapping (Enrich and VisualGraph rows of §1). VERDICT FAIL (gap).
REASON: the mapping covers runTask and ResolveMarker only; on the enrich path ErrNoHeadroom becomes a persisted retryable failure that consumes the row's retry budget, ErrChildTooLarge becomes retryable instead of permanent, and on the VG path both become VisualGraphShutdown (ended "shutdown", progress -1).
EVIDENCE: design :234-237, :254-258. enrich.go:241-244 returns the Shared error; runForkEnrichment fork_enrichment.go:167-169 -> ClassifyEnrichment enrich.go:416-417 `failed("setup: "+..., EnrichmentRetryable)`; sweep exhaustion enrichment.go:653 at MaxEnrichmentRetries = 3 (:466). visualgraph.go:174-185 default case -> VisualGraphShutdown; fork_visual_graph.go:440-441 writes VisualGraphEndedShutdown. VERIFIED (codex F2 for enrich; VG in-model).
SCOPE: §3.5 error mapping and V4: add the enrich classifier (transient not counted; too-large permanent) and the VG outcome switch; pins for both.

F3 Medium. UNIT Q2/Q3, §4 expected gain, §7 pin "Run of a large document", §8 R-A pass criterion. VERDICT FAIL (prediction and pin contradict the rule).
REASON: take(0) starts head canonical 0 and fill starts look-ahead canonical 1 at once, both cold; canonical 1 is a cold tryOnce and misses, so it reruns as the head after index 0; the first overlap is canonical 2 beside index 1, not canonical 1 beside index 0.
EVIDENCE: design :176-178 (cold tryOnce misses), :298-301 and :306 (claimed first overlap), :382 (pin), :411 (R-A: "look-ahead wait or noHeadroom after range 0 = 0"). lookahead.go:117-125 (take starts i, then fill), :238-246 (wanted = next+1). Codex recomputes the cold-start floor from steps.tsv as 26,916.6 s (canonical 1's 81.3 s added) versus 26,835 s; still under the 27,000 s claim. R-A's noHeadroom criterion fails deterministically on range 1. VERIFIED (codex F3 + in-model).
SCOPE: §4 numbers, §7 pin, §8 R-A criterion ("after range 1", or count range 1 explicitly).

F4 Medium. UNIT Q2, §3.3 cold take bound and §3.2 restart cost. VERDICT FAIL (stated bounds understated, contradictory).
REASON: a cold child holds exclusive from Admit, which precedes the vision-lease wait (VisionWait = IndexBudget) and the tenant lock, so a cold index can hold exclusive for up to the lease wait plus its call, not "≤ 3 h"; and §3.2 prices the process-local record at "minutes of serialisation per restart" while §3.3 says a cold enrich is hours and a cold VG up to 24 h, each again after every restart.
EVIDENCE: design :149-150 vs :179-182; sidecar.go:212 (Shared) before :222-223 (vision lease, Wait: VisionWait) and holdTenant :360; sidecar.go:87 VisionWait = IndexBudget; caller.go:70 (the process timeout starts at spawn). VERIFIED (codex Q2 note + in-model).
SCOPE: §3.2/§3.3 text, Q2/Q5 framing (the operator answers on the real cost). No mechanism change required unless the operator rejects that cost.

F5 Medium. UNIT Q2, §3.2 R3 and the one-paragraph proposal; §8 R-B/R-C. [in-model] VERDICT PARTIAL.
REASON: R3 sets est = p_max of the kind for every n ≤ n_max, independent of n, which (a) contradicts the proposal paragraph ("the largest peak observed ... at a request no smaller than this one", :16) and (b) makes one large document's tree peak the reservation of every later ordinary child of that kind until restart, so the queue-throughput claim (ordinary documents beside a large run, :321-323) and R-B/R-C depend on record history that their preflight does not fix.
EVIDENCE: design :16, :133-142, :412-413. Scenario: after 69f1d25c's canonical is observed (tree peak inferred from the 9.12 GiB composite minus the Go process, roughly 6-7.5 GiB, SUSPECTED), each ordinary canonical reserves that plus parent bytes, so about two fit beside a Go baseline where M ran five; R-C then measures this coupling, not the rule's best case. Rule text VERIFIED; magnitudes SUSPECTED.
SCOPE: §3.2 text (pick one rule and state the coupling), §8 R-B/R-C preflight (record contents, not only "empty"). Not a hard cap, not a deadlock.

F6 Low. UNIT Q1/Q2, §3.2 R4 "fits alone". [in-model] VERDICT PARTIAL.
REASON: R4 checks est + parent(n) ≤ L and omits the irreducible in-process use (the Go runtime, about 1.6 GB, plus this run's own source and b64 held during the wait), so a child that passes R4 but cannot fit L − U_min ends only in ErrNoHeadroom and enters F1's loop instead of a permanent refusal.
EVIDENCE: design :143-147, :201-212; runner.go:305, :315 (source + b64 held for the run). Reachable only with p_max within about U_min of L (a near-OOM observation made under a smaller U). VERIFIED (logic).
SCOPE: §3.2 R4 text: subtract the process's own floor read at the check, or state the case and route it to ErrChildTooLarge.

F7 Low. UNIT Q2, §3.2 OOM backstop. [in-model] VERDICT PARTIAL (unspecified behaviour).
REASON: an OOM-killed child's tree peak is stored as p_max "with the underrun flagged", but the flag has no stated effect: the kind becomes warm with an estimate that is only a lower bound, so the next child of that kind is reserved at an understated cost.
EVIDENCE: design :154-159. SUSPECTED (design text only; no code yet).
SCOPE: §3.2/§3.7: define the flag's effect (kind stays cold, or R4 refusal).

F8 Low. UNIT Q1 (F7 carry-over), §3.3 reservation. [in-model] VERDICT PARTIAL.
REASON: Docling's /tmp copy is tmpfs shmem, charged to the cgroup and counted in U, but not in VmRSS of the group nor in res, so the copies of concurrently admitted warm canonicals are unreserved against L (they are reserved only against statfs /tmp).
EVIDENCE: design :101-105, :183-187. Bound: the 1 GiB tmpfs (r2 probe). VERIFIED (logic).
SCOPE: §3.3 fit condition: add tmpBytes to res until the copy lands.

## Q1: r2 F1-F5 against the v3 rule
- F1 (two source holders queued, nothing fits): the local cycle is broken (idle -> GC -> head, skip-ahead, else ErrNoHeadroom); admitted-not-spawned reservations count as in flight. CLOSED locally; end-to-end recovery broken by F1 above.
- F2 (garbage still in anon at the decision): GC + FreeOSMemory before every idle decision; no permanent refusal from lag. CLOSED.
- F3 (L 20, U 12, est 10 under load): the pre-purge check is fits-alone only; contention waits at the child. CLOSED (residual F6).
- F4 (small-first observation extrapolated above L): n > n_max is cold and observed, never extrapolated. CLOSED (residual coupling F5).
- F5 (render grandchild): process-group sum via /proc pgid; Setpgid and the group kill verified at process_linux.go:11, :26-28. CLOSED, subject to the stated sampling miss.

## Verified clean
- Q3 citations: runner.go:277, 282-292, 296-297, 305, 315, 322, 335, 360, 391, 395-399, 401, 429; lookahead.go:83, 164, 180, 193, 257-270; sidecar.go:34, 37, 87, 168-212, 222-223, 281; enrich.go:237, 241; visualgraph.go:163, 174; enrichment.go:786; enrichment_marker.go:171-174; large_source.go:26, 30; caller.go:66-102 (cmd.Run at :84, WaitDelay :76); process_linux.go:11. Small offsets only (LockRenewEvery at fork_document.go:112 not :111; LeaseLost branch at ingestion_service.go:944-947; marshal at index.go:194); none changes the behaviour traced.
- Hard facts: codex reproduced the probes (cgroup v2 ro, no delegation, memory.max 20 GiB, kernel 5.15, no GOGC/GOMEMLIMIT) and the r1 numbers (102 ranges, 34,736.2 s, averages, 8.838 GiB, 9.121/6.379 GiB composites). Section 4 arithmetic (26,835 = Σ index + c0; 0.773; 3.3x) reproduces for the as-written assumption (see F3 for the corrected start).
- Q2: no new lock cycle from removing the run-level exclusive or lookahead.go:83: look-ahead takes are tryOnce, the head never waits on its own look-ahead's admission, in-flight reservations release without re-entering the admission, and a cancelled pending cold take clears writer preference.
- Q4: no hard cap in disguise. 3.75x / 1x are copy counts on the code path (caller.go:42, validate.go:98-99/133, plan.go:128, index.go:194-198); 0.75 x b64 is the base64 ratio; maxResult (64 MiB), largeSource, K/B/C and the budgets are pre-existing; child_sample_interval is a required cadence setting, not a bound (note: it is safety-relevant, since a member shorter than the interval is missed); the wake clock reuses LockRenewEvery (a coupling, not a cap); 14 GiB / 16 GiB / 27,000 s are harness criteria.

## Tests touched
none (design review)

## Verdict
SHIP WITH FIXES (codex: DO NOT SHIP). The mechanism changes r2 demanded (F1-F5) are closed; no new deadlock or cap was found. F1 and F2 change the error contract of the transient and too-large outcomes and must be fixed in §3.3/§3.5/§3.7 before implementation; F3-F8 are text, prediction and pin corrections. In-model reason for differing from codex: none of F1-F8 requires reworking the admission mechanism; all are local to the error mapping and the stated numbers. One sol check of the amended §3.3/§3.5/§3.7 is advisable; the round cap is the operator's call.

## Remaining risk
- F1 exhausted delivery: new trigger in v3; the underlying instant-Nak/MaxDeliver/no-reaper property is pre-existing (lost-lease path) and belongs in production_bug_register.md.
- F2 enrich/VG mapping: design gap (new).
- F3-F5 predictions and bounds: design gaps (new); F5's magnitudes are inferred, to be measured by M-B.
- Runtime memory safety (sampled group peaks, historical estimates) is not established by a prose review; M-B is the evidence.

## Round 2 (v3.1, f21c609e3)

Reviewer: codex gpt-6.1-sol (profile: default); every codex finding re-verified in-model; additions marked [in-model].
Raw codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/codex_r2.out (exit 0, codex session 01a1cece-3e52-7312-b741-2631a5087b5f). Tree unchanged after codex.
Scope: `git diff 27e70f6b7 f21c609e3 -- p5_u2_fewer_workers_design.md` only (453-line patch). Last round.

### Impact checked
- CodeGraph initialized. codex: `codegraph impact/callers/callees` for `ProcessSidecar.Index`, `ChildExclusion.Shared`, `SlotLock.Shared`, lookahead `take`/`start`/`fill`, `NatsMessageHandle.Nack`, `holdSplit`, `DistributedLock.Renew`; Serena for interface/callback references. `ChildAdmission` exists only as design text (the existing `Admitter.Admit` is document admission, unrelated).
- Paths read: five entries -> Shared -> vision lease (sidecar.go:212 -> :222-223) -> holdTenant (:253, :360-378); Enrich Shared (enrich.go:241) before the tenant lock; VG wait switch (visualgraph.go:174-185); `ClassifyEnrichment` (enrich.go:409-440) and the sweep's cause-based re-queue (enrichment.go:583, :594, :631: only `retryable` and capped lanes re-queue); `runForkEnrichment` leaseEnded (fork_enrichment.go:167-169); settlement Nak nats.go:483, MaxDeliver :281; worker dispatcher ingestion_service.go:353-361 (a task is pulled only when a worker is free); lookahead.go:113-145 (take), :176-236 (fill), :241-251 (wanted), :259 (started set in start).
- In-model: lab `canonical_parallel` 2 (design :399), so `wanted` = next+1 only; lab `vision_slots` 3 (design :399; code default 1, fork_sidecar_config.go:357).

### Findings

R2-1 High. UNIT F1 progress rule (3.3) with F6/F8 (3.2 R4, 3.3 res). VERDICT FAIL.
REASON: the indefinite wait is an absorbing state with no in-process exit in two cases: (i) every waiter holds the payload whose release the others need (nothing in flight, no waiter fits, GC cannot free live payloads, lease renewal never lapses, and with all `concurrent_workers` occupied no new task is pulled); (ii) a single waiter that passed R4 but can never fit alone, because R4 checks `est + parent + floor` while the warm reservation is `est + parentBytes + tmpBytes` (tmpBytes missing from R4), and `floor` excludes the process's live heap objects (the Go baseline outside this call) [in-model, SUSPECTED for the baseline's composition]. The Warn per tick makes it visible but nothing resolves it except an operator stop; a waiting large run also keeps the lab-wide large-source gate (runner.go:277) for that time [in-model].
EVIDENCE: design :163-171, :222-232, :244-259; ingestion_service.go:353-361; runner.go:277 (gate), :305, :315 (source and b64 held for the run); vg_lease.go:161-175 (the renew ticker runs until stop or the hold ends; renewal success keeps it alive). Arithmetic for (ii): L 20, est+parent+floor 19.75, tmpBytes 0.5 -> R4 passes, the take never fits. Reachability in the lab is low for (i) (the large-source gate limits big payloads to one run); (ii) needs a near-L estimate. VERIFIED (logic and code).
SCOPE: 3.2 R4: use the same terms as the reservation (add tmpBytes; floor = U's irreducible in-process part, not only non-object runtime classes). 3.3 progress rule: a structural progress transition that frees a waiter's payload without the Nak loop (the youngest waiter releases its payload and re-reads it when woken), and a named terminal outcome only when releasing payloads provably cannot help (the shortfall exceeds every waiter's payload, i.e. U minus all waiters' payloads still leaves no room for the head); no tick-count cap. Pin both. Regression: introduced by v3.1 (replacing the Nak); the delivery-exhaustion property it avoids is pre-existing.

R2-2 Medium. UNIT F5 staircase + R4 (3.2). VERDICT FAIL.
REASON: R4 applies the reservation estimate `max(upper(n), lower(n))` as proof of "cannot fit alone": a request that already completed can be permanently refused because a smaller request of the same kind peaked high.
EVIDENCE: design :154-171; :24-25 (only observed inability refuses). Counterexample: (n1, 17.5 GiB, parent 1, floor 1) completed at 19.5 of 20; (n2 > n1, 4 GiB, parent 2, floor 1.5) completed at 7.5; next n2 request: est 17.5 + 2 + 1.5 = 21 > 20 -> ErrChildTooLarge. The design names "observation within parent+floor of L" as a near-OOM refusal, but here the refused size itself completed. VERIFIED (formula).
SCOPE: 3.2 R4: refuse only on evidence at this n (a refusal observation or the observation(s) at >= n failing alone); when only the estimate fails R4, run the child cold (alone) instead of refusing. Durability: on the enrich path the false refusal is an `EnrichmentRefused` row the sweep never re-queues (enrichment.go:583, :594, :631), and a run is FAILED, so it outlives the process-local record and a restart. Not a v3.1 regression: present in v3 with p_max, kept by the staircases.

R2-3 High. UNIT F7 refusal observation (3.2 OOM bullet, 3.7 row). VERDICT FAIL.
REASON: a cold child is alone among admitted children, not alone in the cgroup (queued runs' payloads, the Go baseline, foreign processes), so an OOM kill under contention becomes a permanent refusal, and the refusal is extended to every n >= n_killed, a monotonicity inference the design itself rejects. [in-model] The refusal is also durable beyond the process-local record: an enrich refusal maps to `EnrichmentRefused`, which the sweep never re-queues (enrichment.go:583, :594, :631), and a run is FAILED, so a restart that empties the record does not undo it.
EVIDENCE: design :182-189 (refusal observation), :168 (other payloads are not floor), :201-203 (exclusive = no in-flight reservation), :74-79 (foreign processes); enrich mapping design :228-230. Scenario: an 8 GiB cold child killed while 13 GiB is retained by waiting runs and a probe -> every later child of that kind at that size or larger FAILED until restart, enrich rows refused for good. VERIFIED (logic + code for the sweep).
SCOPE: 3.2 OOM bullet: a kill while alone becomes a refusal only when the kill's U minus the child's group was at most the floor (the child was the cgroup), else the size goes cold again; apply it to n_killed only, not to every larger n; 3.5: state that a refusal persisted as FAILED / EnrichmentRefused outlives the record. Regression: introduced by v3.1.

R2-4 Low (codex Medium; downgraded in-model). UNIT F5 record + F7 rollback (3.2). VERDICT PARTIAL.
REASON: the dominance-pruned staircases cannot perform the stated rollback "n_max drops to the largest completed observation below the killed n": with (1,10), (2,8), (3,5) the pruned record keeps (1,10) and (3,5) only, so n=2 is not stored. A conservative implementable reset exists (n_max = the largest retained step below n_killed, making the lost sizes cold), hence Low: the text is unimplementable as written, not unsafe.
EVIDENCE: design :154-161, :185-186. VERIFIED (rules applied).
SCOPE: 3.2: state the rollback in terms of retained steps (or keep n_max's predecessor). Regression: introduced by v3.1.

R2-5 Medium. UNIT F3 scheduling explanation, pin, R-A criterion (4, 7, 8). VERDICT FAIL.
REASON: the cited code never retries look-ahead canonical 1: `start` sets `started[1]` (lookahead.go:259), `fill`/`wanted` skip started ranges (:241-251), and a miss classified beside `preempted` reruns as the head in `take(1)` (:132-145). So the "race at canonical 0's end" branch (canonical 1 admitted warm, index 0 waits) and its pin do not exist, and `noHeadroom` 2 cannot arise from it. [in-model] In the remaining order, `take(1)` calls `fill` (:126) before the head rerun, so canonical 2 is started as look-ahead before canonical 1 reruns: canonical 2 runs beside (or, if both do not fit, before) canonical 1, not beside index 1; the first canonical/index overlap is canonical 3 beside index 2. Wall is unaffected in substance (c2 serial: 26,990.7 s from steps.tsv, still under 27,800); but the pin "canonical 2 is admitted beside index 1" is wrong, and a c1 || c2 admission (two canonical trees of the large document) is a cell R-A's "composite <= 14 GiB" claim does not account for [SUSPECTED whether it fits under L].
EVIDENCE: design :361-373, :390-391, :449; lookahead.go:113-145, :241-251, :259. VERIFIED (source trace); memory fit SUSPECTED.
SCOPE: 4 text, the 7 pin ("Run of a large document"), 8 R-A criteria (noHeadroom exactly 1; name the c1 || c2 cell and its memory claim or its serialisation). Regression: introduced by v3.1's revised explanation (v3's original claim was already wrong, r3 F3).

### F1-F8 closure against v3.1
| F | Status | Scenario |
|---|---|---|
| F1 | PARTIAL | No Nak, no delivery exhaustion; replaced by an absorbing wait (R2-1). |
| F2 | CLOSED | `ErrChildTooLarge` -> `EnrichmentRefused` (not re-queued, verified) / `VisualGraphFailed`; stop and lost lease keep the deployed paths (leaseEnded fork_enrichment.go:167). |
| F3 | PARTIAL | Canonical 1 serial and the floor correct; the race branch, pin and first-overlap claim wrong (R2-5). |
| F4 | CLOSED | Cost stated (VisionWait 3 h + tenant wait 3 h + call). Cycle argument for the alternative correct (a cold index holding the only slot while pending exclusive, a warm index admitted and waiting for that slot). Keeping exclusive at Admit adds no new cycle: a slot holder already holds an in-flight reservation and needs no further Admit; a pending cold drains it. Note: the lab runs `vision_slots` 3 (design :399), the argument at 1 is the worst case. |
| F5 | PARTIAL | Ordinary sizes no longer inherit the large peak (pin arithmetic at :433 checked: est(37)=est(97)=4.1, est(150)=6.5, after (50,6.0) est(50..97)=6.0, est(37)=4.1). Below the smallest observation `upper` is empty and est = the smallest peak at or above n: a warm estimate by downward extrapolation, less conservative than v3, counted by the underrun measurement [in-model note, not a separate finding]. False permanent refusal remains (R2-2); rollback representation (R2-4). |
| F6 | PARTIAL | Own payload enters R4; tmpBytes and the live baseline do not (R2-1 ii). |
| F7 | PARTIAL | A killed warm child is no longer a warm estimate; the refusal inference is wrong (R2-3). |
| F8 | CLOSED for L | tmpBytes in res until landed; R4 mismatch in R2-1. |

### Numbers
Recomputed from steps.tsv (codex and in-model, `u2v31_floor.py`): Σ index 26,714.9 s, c0 120.4, i0 110.5, c1 81.3, floor 26,916.6 s (0.775), 0 ranges with c_{n+1} > i_n for n >= 1; serial 34,736.0 from the steps (34,736.2 in result.json:112). 0.80 x 34,736.2 = 27,789 -> 27,800 is rounding up, consistent. −7,819 s correct. CORRECT.

### Verdict
Binding: V3/V4 do not start until R2-1 and R2-3 are fixed in the design text; R2-2, R2-4 and R2-5 may be recorded as gaps by the operator. Label: SHIP WITH FIXES (codex: DO NOT SHIP). No finding requires a new mechanism; all are text-level corrections to R4, the OOM bullet, the progress rule's exit and section 4/7/8. In-model reason for differing from codex: the blockers are local rule corrections with stated fixes, not a redesign; the astra pass on V3+V4 covers the code.

### Remaining risk (round cap reached; operator decides)
- R2-1 absorbing no-progress wait: regression of v3.1 (trade for the pre-existing Nak/MaxDeliver/no-reaper defect, which stays a lab defect row).
- R2-2 false permanent refusal from the estimate: pre-existing in v3 (p_max), kept by v3.1.
- R2-3 contention-dependent, monotone and durable refusal: regression of v3.1.
- R2-4 rollback text: regression of v3.1, low.
- R2-5 schedule/pin/R-A cells: regression of v3.1's text; wall prediction unaffected.
- Not established by prose: memory safety of sampled group peaks and estimates; M-B is the evidence.
