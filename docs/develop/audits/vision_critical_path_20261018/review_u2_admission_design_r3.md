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
