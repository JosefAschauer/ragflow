Reviewer: codex gpt-6.1-sol (profile: default); every codex finding re-verified in-model; findings marked [in-model] were added by the in-model pass
Raw codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/codex_u2_adm_r2.out
Scope: docs/develop/audits/vision_critical_path_20261018/p5_u2_fewer_workers_design.md v2 (untracked, 273 lines). Round 2 of 2 (final).
Reviewed bytes: blob c76bc0cfa (git hash-object of the file on disk at handback; unchanged during review).
Tree after codex: unchanged by the review. wp3_acceptance.md and wp9_acceptance.md show M, but codex ran in a read-only sandbox and made 0 apply_patch calls, so those edits come from the running acceptance agent.

## Impact checked
- codegraph callers runProcess: CallPlan, Call, CallIndex, CallEnrich, CallVisualGraph, CallAbstain, reportProcess (test only).
- codegraph callers Call --file caller.go: the only non-test caller is ProcessSidecar.Canonical sidecar.go:177. admit.go:108 and validate.go:166 call worker-pool Call methods, not visioncanonical.Call.
- CallPlan -> ProcessSidecar.Plan sidecar.go:162 -> Runner.run :307, EnrichmentBackfill.Queue enrichment.go:704 (codex: queueSource :828 -> Queue -> ResolveMarker -> marker sweep).
- CallIndex -> ProcessSidecar.Index sidecar.go:256 -> indexRange -> run :414. CallEnrich -> ProcessSidecar.Enrich enrich.go:306 -> EnrichSidecar.Enrich -> Runner.Enrich :196 -> runForkEnrichment fork_enrichment.go:165 -> handleForkEnrichment :126. CallVisualGraph -> ProcessSidecar.VisualGraph -> visualGraphBuilder.VisualGraph -> sweep build fork_visual_graph.go:347 (under the forkvg_<kb> build lease).
- CallAbstain -> callAbstain -> AbstainExport/AbstainAB -> forkeval/abstain/command.go:285,361 -> cmd/fork_abstain.go:40 runForkAbstain. This is a standalone process (cmd/ragflow_server.go:282 forbids combining it with a mode) that wp9_u11_design.md:30 says runs in the ingestor container.
- codegraph callers Runner.Run: one non-test caller, runForkDocument (codex: -> defaultRunDocumentTask :1293).
- Pool constructors: worker.NewPool is called only under internal/server/api (fork_admission.go:53,118, fork_retrieval.go:179,210, fork_answer.go:44 via forkanswer.NewPool). API vs ingestor dispatch is at cmd/ragflow_server.go:680.
- Process-spawn literal grep (exec.Command / StartProcess): forkquery/worker/process.go:78 is a second spawn point, but it is API-only. The other hits (harness, sandbox, whatsapp, psql, cli, version.go git) are not sidecar children.
- Python descendants (read): canonical_index.py:816 -> task_executor.run_vision_sidecar :1728 -> build_vision_points :1352 -> _build_vision_units :1372 -> _render_vision_units :1025/1038 -> pdf_render_isolated.py:127-128 (spawn ProcessPoolExecutor). canonical_bootstrap.py:24-26 explicitly allows subprocesses (Tesseract and others).
- Serena find_referencing_symbols (by codex): Sidecar -> Runner.Sidecar; EnrichSidecar -> Runner.Enricher; canonicalFunc -> lookahead and budget tests. Serena was not callable in the in-model session, so CodeGraph covered the interface sites there (visualGraphBuilder, EnrichSidecar).
- Read-only lab probe (timeout, ingestor container): memory.max 21474836480, memory.swap.max 0, memory.high max, memory.oom.group 0, oom_kill 0, /tmp is a 1 GiB tmpfs, GOMEMLIMIT/GOGC unset.

## Findings (UNIT, VERDICT, REASON, EVIDENCE, SCOPE)

F1 High. UNIT A3 termination rule. VERDICT FAIL (design gap).
REASON: "no run holding a source other than the waiter's own" counts a source-holder as possible progress even when that holder is itself queued, so it can never release.
EVIDENCE: design :116-119. Scenario: runs R1 and R2 each hold their source (runner.go:290/300), no child is in flight, and neither head child fits. Each sees another source-holder, so neither terminates, and no exit or run-end event ever comes. The same holds when one of them holds the large-source gate. The lock-order paragraph (:134-139) does not cover this cycle. VERIFIED (codex F1 + in-model).
SCOPE: A3 rule text + pins. Terminate (or let a fitting later waiter through) when every source-holder is itself waiting and nothing is in flight. Define "in flight" to include admitted-but-not-yet-spawned reservations (an index child admitted and waiting up to VisionWait for the lease).

F2 High. UNIT A3/A4, the false refusal from Go heap lag. VERDICT FAIL (design gap). [in-model]
REASON: the design concedes that U drops only when the GC and scavenger run (:130-133), but then lets the termination rule declare "nothing can change". The result is a permanent ErrChildTooLarge, counted toward MaxEnrichmentRetries (:173).
EVIDENCE: design :130-133, :116-119, :173. Probe: GOMEMLIMIT unset, so the heap may hold up to GOGC slack of garbage. Scenario: a run ends, the lone waiter re-reads U, sees the old run's freed garbage still in anon, and terminates; a GC a few seconds later would have made it fit. VERIFIED (logic against the stated rule).
SCOPE: A3. Before any termination verdict, call runtime.GC + debug.FreeOSMemory and re-read; or derive GOMEMLIMIT from memory.max (a structural signal, not a cap).

F3 High. UNIT A4 pre-purge check. VERDICT FAIL (design gap).
REASON: it tests against U_now and refuses at once, so temporary contention becomes a permanent refusal.
EVIDENCE: design :148-152, :173; runner.go:320 vs purge :344. Scenario (codex): L=20 GiB, U_now=12 GiB with four ordinary runs in flight, est=10 GiB. The check refuses, although the child fits alone once the in-flight children retire. That is exactly M-A's B3 situation (a large run admitted beside a four-deep load). On a cold record there is no estimate to check at all. VERIFIED (codex F2 + in-model).
SCOPE: A4. Check "fits alone": L − (U_now − Σ in-flight child RSS) or the process baseline. Treat "fits now" as wait, not refuse. Define the cold-record case.

F4 High. UNIT A2 estimate rule R1. VERDICT FAIL (design gap). [in-model]
REASON: R1 extrapolates through the origin (p_max × n/n_max). Child peaks carry a large fixed baseline (interpreter, models, Docling), so one small-document observation makes any larger document's estimate enormous. A refused child produces no observation, so the record never corrects; the refusal is "permanent for this sidecar version" (:173).
EVIDENCE: design :80-82, :91, :173. M analysis_final.json: the "ordinary" child median HWM is 2676 MiB over 18 children, i.e. mostly baseline. Arithmetic: first canonical observation a 37 MB doc at about 3.7 GiB; a 270 MB source then gets est = 3.7 × 360/49 ≈ 27 GiB > L, so it is refused before the purge. The same holds for plan: about 0.4 GiB at 1 MB -> about 108 GiB at 270 MB, refused at the plan, which is the first child of every run. The R1 table's "self-corrects on the next observation" (:91) holds only if the child is admitted. Row 1's input (4.1 GiB "after a 97 MB child") is M's pooled "ordinary" kind (n=18, kind not split; hwm_max_step null). Design :75 itself counts 4.1 GiB among the ordinary *index* peaks, so the cold ×2.1 claim is mis-sourced for canonical. The arithmetic of all three rows reproduces (11.71 / 6.17 / 11.48). VERIFIED.
SCOPE: A2. Never refuse on an extrapolation beyond the observed range; treat it as cold (run alone) and observe. Or fit affine (R2) with an intercept only after two sizes. Pins: small-first observation order.

F5 High. UNIT A2 Maxrss / A3 rss_i, the descendants. VERDICT FAIL (hard fact wrong).
REASON: "none known" (:69-70) is false. The vision index child spawns a render grandchild. wait4 ru_maxrss folds reaped descendants as a max, not a sum, and /proc/<pid>/status VmRSS of the child excludes the grandchild. So both est(index) and est_i − rss_i under-count while both processes are alive, and "estimates err high, never low" (:72-73) fails for index.
EVIDENCE: pdf_render_isolated.py:127-128 <- task_executor.py:1372/1038 <- build_vision_points :1352 <- run_vision_sidecar :1728 <- canonical_index.py:816; canonical_bootstrap.py:24-26 (subprocesses allowed: Tesseract and others); file_utils.py:179 (ghostscript), reach SUSPECTED. M's sampler selects a child by a cmdline containing /sidecar/canonical.py (p5_u2_measurement_m/scripts/sampler200.py:3) and records no ppid. A CPython multiprocessing spawn worker runs `python -c 'from multiprocessing.spawn import spawn_main…'`, so the renderer was most likely never sampled as a child (SUSPECTED; standard CPython behaviour, not observed). M's per-kind index peaks (3.3 GiB) then exclude it, while M's cgroup composite included it. VERIFIED for the chain and the sampler selection (codex F4 + in-model).
SCOPE: A2/A3. Process-tree accounting: a sum over the process group via /proc, sampled, or a per-child cgroup. This enlarges A2.

F6 Medium. UNIT A3/A4, unreserved parent allocations and the own-use count. VERDICT FAIL.
REASON: Admit reserves only the child estimate. The Go allocations made between Admit and spawn (bytes.Clone 4/3, the Unmarshal'd BytesB64 string 4/3, the decoded source 1, the re-encode for comparison 4/3) are unreserved, so concurrent canonical calls overrun the headroom they were promised. The "about 6×" count also omits the Unmarshal copy and the re-encode, and json.Marshal's buffer copy (runner.go:449-450, index.go:198, plan.go:128): it is a floor, not a total.
EVIDENCE: caller.go:42-44; validate.go:132 (json.Unmarshal into Request), :98-99 (DecodeString, then EncodeToString != s). Vision index requests carry the whole source too (index.go:102, :224), which the pre-purge index check (:150) ignores. VERIFIED (codex F3 + in-model).
SCOPE: A3/A4. Admit reserves est + the per-call parent bytes (structural: request length × the copy count of that path); recount the own-use.

F7 Medium. UNIT A3 /tmp. VERDICT FAIL.
REASON: tmp_avail ≥ source is checked per child with no reservation, so two canonical children admitted before either copy lands are both promised the same tmpfs bytes.
EVIDENCE: design :59, :112; probe: /tmp is a 1 GiB tmpfs (size=1048576k). Look-ahead runs up to B canonical children of sources ≤ largeSource. VERIFIED.
SCOPE: A3. Reserve the source bytes against tmp_avail until the child is reaped.

F8 Medium. UNIT A0 abstain row. VERDICT FAIL (chain wrong).
REASON: callAbstain is never called inside the ingestor process. Its only callers are the standalone --fork-abstain commands, which run in the ingestor *container* (same cgroup, a separate process), so a process-local queue neither sees nor admits them. Their memory shows in U without any wake event, and a lone waiter can terminate (F1/F2 rule) because of them.
EVIDENCE: forkeval/abstain/command.go:285,361; cmd/fork_abstain.go:40; cmd/ragflow_server.go:282; wp9_u11_design.md:30 ("Two operator commands run in the ingestor"). VERIFIED.
SCOPE: A0/A4. Move abstain to "same cgroup, other process". State that any other process in the container (operator docker exec probes included) is seen only through U, and give that case a wake path (re-read on a bounded event, e.g. the next exit or run end, or periodic re-read only while the head is blocked) or exclude it explicitly.

F9 Medium. UNIT A2/A3 pid hook. VERDICT FAIL (gap). [in-model, codex concurs in the size line]
REASON: the design only adds Observe(peak) at exit (:71), but rss_i needs each in-flight child's pid during the call. runProcess calls cmd.Run (caller.go:84), so no pid escapes; a start hook is needed. There is also a look-ahead/head inconsistency: A4 places Admit in ProcessSidecar.Canonical for every caller (:146), while A3 says look-ahead admission is a try-once in fill (:122-126). The look-ahead's Canonical runs in the start goroutine after fill returned, so the call site of try-once is unspecified, and so is the reservation handoff on take/adopt. ":126 a preempted look-ahead leaves the queue" contradicts "look-aheads never wait".
EVIDENCE: caller.go:72-84; lookahead.go:180-199; budget.go:94-114. VERIFIED.
SCOPE: A2/A3/A4 text.

F10 Medium. UNIT A1/failure table, the contradictions. VERDICT FAIL.
REASON: two behaviours are specified twice. (a) A runtime read error means "stays queued" (:62-64) vs "that admission fails" (:175). The queued variant has no wake if the read error hits the last event (codex F10). (b) An absent large_source_mib means "fail closed at startup" (:165) vs "no gate, logged" (:194).
EVIDENCE: design lines cited. VERIFIED.
SCOPE: the design text. Pick one each; A8 must also move lookahead.go:83 (the setting also turns look-ahead off for large docs) and enrichment.go:751.

F11 Medium. UNIT L26 lock-order step. VERDICT FAIL (wording with consequence).
REASON: ":135 a waiting child holds no lab-wide lease" is false. Waiters hold the document run lease (runner.go:274 path), the enrichment row's held lease (fork_enrichment.go:126-165), the forkvg_<kb> VG build lease (fork_visual_graph.go:347; visualgraph.go:151-155), and the backfill holds the gate it got by try-once (enrichment.go:786). All are per-document or per-KB keys, so no cross-process cycle was found. But the order must name these, and a VG or marker sweep goroutine blocks for the whole wait.
EVIDENCE: lines cited. VERIFIED.
SCOPE: A5 text.

F12 Medium. UNIT A4 "cannot be refused mid-run by size alone" (:152). VERDICT FAIL. [in-model]
REASON: mid-run admissions still apply the termination rule, which F2 (GC lag), F8 (other processes) and F4 (index est for a larger range) can trip after the purge. That leaves a purged document with a partial range set.
EVIDENCE: design :116-119 vs :151-152. VERIFIED (logic).
SCOPE: A3/A4, follows from the fixes for F2/F4/F8.

F13 Medium. UNIT A1 signal. VERDICT PARTIAL.
REASON: the composite is right in kind: swap.max 0 and memory.high max mean no throttling or swap before OOM, so anon is non-reclaimable. But it is not exhaustive: percpu and vmalloc (kernel ≥ 5.x memory.stat) are omitted. The MemTotal fallback (:58) uses the host total on a host that runs production containers too.
EVIDENCE: probe; kernel cgroup-v2 memory.stat list (codex F6). VERIFIED.
SCOPE: A1. Add the remaining non-reclaimable counters (an alternative formula from memory.current is an unverified option, not proposed here); the fallback should refuse to start or use MemAvailable.

F14 Medium. UNIT A2 persistence key. VERDICT PARTIAL.
REASON: ManifestSHA256 covers the vendor manifest, not the image venv (Docling and torch versions) or the /lab-hf weights, so an image bump that leaves the manifest unchanged inherits older peaks. This contradicts :98-99.
EVIDENCE: fork_document.go:77; README.md:101-104. VERIFIED (codex F7; manifest scope checked in-model).
SCOPE: A2. Add the image digest / interpreter fingerprint to the key.

F15 Low. UNIT settings table, the constants. VERDICT PARTIAL.
REASON: "the one internal constant on this path" (:17-18) is inexact. On the path are LargeSourceWait 48 h (large_source.go:26), VisionWait = IndexBudget (sidecar.go:87), WaitDelay 200 ms (caller.go:76), MaxSlots 8 (slot_lock.go:16, a ceiling on the "user-controlled" C slots) and maxSource 512 MiB (sidecar.go:34). All are pre-existing; list them in the "same class, pre-existing" row. No setting is proposed without a reason; K/B/C keep stated reasons.
EVIDENCE: lines cited. VERIFIED.
SCOPE: design table only.

F16 Medium. UNIT M-A. VERDICT PARTIAL.
REASON: (a) B2 is the first run after the deploy, so every kind is cold. Each cold child runs alone and serialises the four-deep load, so B2's docs/h and waits are not a steady-state control. B0 must record the persisted record's state (empty or seeded), because a small smoke document before B2 makes F4 decide B3. (b) With R1 seeded from 97 MB ordinary peaks, the large head canonical's est is about 11.7 GiB; beside a four-deep load it fits only after most load children exit, and F3 refuses it pre-purge. The stated prediction "completes beside a four-deep load" needs that stall named, or F3 makes B3 fail into its own failure state. (c) "every admission with H ≥ est" is enforced by the code, so it is tautological as a pass criterion. Actual/estimate per admission needs an admission event per child (kind, n, est, pid, Maxrss); the harness pools ordinary children as one kind, has no ppid (F5), and immediate admissions log nothing (:176) (codex F11). (d) Try-once look-aheads yield to any queued waiter, so ordinary throughput under load can collapse; name M's control-heavy docs/h as the comparison. Round-1 F1-F4/F6 are folded in correctly.
EVIDENCE: design :196-232; analyze_u2m.py:118; sampler200.py:43; m-mixed/analysis_final.json. VERIFIED.
SCOPE: M-A text + analyzer inputs.

## Verified clean
- API exclusion: admit/validate/query/answer pools are constructed only under internal/server/api, and API vs ingestor dispatch is separate (cmd/ragflow_server.go:680). The five ingestor sidecar kinds (plan, canonical head and look-ahead, index, enrich, VG) and their chains are right, apart from the abstain row (F8) and the descendants (F5).
- Runner.Run has one production caller; ChildBudget enter/tryAhead writers are as stated; holdLargeSource callers are Run and Queue.
- R1 table arithmetic reproduces. Own-use 1+4/3+4/3+4/3+1 = 6 and 11/3 as written (but see F6).
- FIFO priority over new look-aheads (try-once fails while a waiter is queued) is sound against starvation of the head.
- No swap and no memory.high throttle on the ingestor cgroup; memory.oom.group 0 (a child OOM kill does not kill the Go process by group).
- Round-1 F1 (fresh OUTDIR), F2 (target 4 then 5), F3 (one equation, est printed by the record), F4 (rows = ranges), F6 (absolute test) are folded in.

## Tests touched
none (design review)

## Size verdict
"Days, not hours" is honest, and the work is bigger than stated. Process-tree accounting (F5), pid/start/reap lifecycle hooks (F9), parent-allocation and tmpfs reservations (F6/F7), queue-progress detection and the GC step (F1/F2), a pre-purge "fits alone" model (F3), a non-origin estimate (F4), the fingerprint key (F14), and per-admission measurement events (F16) all add work. Each one needs pins.

## Verdict
DO NOT SHIP (the design, as written). F1-F5 change the mechanism; F6-F16 are accounting, wording or measurement discipline.

## Remaining risk (round 2 is the last)
- F1 deadlock, F2 GC false refusal, F3 pre-purge refusal under load, F4 origin extrapolation lock-out: design gaps in v2 (new), not pre-existing. Each one blocks.
- F5 descendants: the fact is pre-existing (the renderer grandchild exists today); its effect on the estimate is a design gap.
- F8 abstain in the container, F13 composite/MemTotal, F14 key: design gaps.
- F15 constants (MaxSlots 8, maxSource 512 MiB, LargeSourceWait, VisionWait): pre-existing; they belong in the bug register or the design's pre-existing row, not in a fix loop.
- F16 M-A: measurement design gap; fixable in text.
