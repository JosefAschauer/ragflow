# Review r7: vg_followup_design.md §10 v7 (HEAD e2b421140), TIER regular, operator-authorised seventh round

Reviewer: codex gpt-6.1-sol (profile: default; TIER regular, astra suspended by the operator on 2026-11-05). The reviewing agent re-checked every Codex claim against the code and ran its own pass; findings the agent added are marked [agent].
Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/0753e1a5-7311-4683-9a78-278f0fcfa33f/scratchpad/codex_r7.out (report from line 4302; exit 0). Prompt: same directory, `prompt_r7.txt`. The tree was not changed by Codex: `git status --short` shows only the untracked files that were already there (plus this file).
Scope: §10 only (design:353-415), against the code it relies on and against what it keeps of §1-§9 (precedence §10 > §9 > §8 > §7 > §6 > §1-§3). Operator decisions listed in the brief are not reopened.

## Impact checked
CodeGraph is initialized here. Codex used the `codegraph impact`/`node` CLI; the agent used `codegraph callers`. Interface and func-field reach was settled by reading the call sites.
- `EnginePurger.PurgeDocument` (purge.go:66): `Guard.Purge` purge.go:386, `Runner.Run` runner.go:298, `purgeForkDocument` fork_document.go:382 (through `Purger`), plus forkrun tests.
- `Guard.Purge`: the 7 sites of r1 (dataset delete crud.go:511, admin delete, document delete document_crud.go:292, keep-file delete :349, parse-result clear, fork reset, connector).
- `purgeForkDocument` (fork_document.go:365): only `sweepForkPurges` :354.
- `forkPurgeCandidates` (fork_document.go:319): `sweepForkPurges` :338, `purgeForkDocument` :371 (recheck under the lease), tests `TestForkPurgeZeroesCountsBeforeTheLedgerGoes`, `TestEnrichmentRowNeverMakesAPurgeCandidate`.
- `HoldRunLease` (lease.go:43): `HoldGuard` purge.go:298, `leaseForkRun` fork_document.go:280, `purgeForkDocument` :366, enrichment (`ResolveMarker`, `sweepEnrichmentRow`, `handleForkEnrichment`), a manual test.
- `NewLock`/`AcquireWithin` (kvrocks/redis.go:1040, :1092): `RunLocks` lease.go:38, runner, metadata and settings locks. `AcquireWithin` polls `SET NX` every 100 ms (`lockPollInterval`, redis.go:1086) until `blockingTimeout` or ctx; no queue, no hand-off.
- `CollectionLock` (sidecar.go:201, enrich.go:278): taken inside the sidecar call, after `Runner.Run`'s purge (runner.go:298), so no purge holds it.
- `lockDocumentParse` (document_parse.go:45-55, untimed in-process mutex): taken before the guard in `deleteDocumentFull` document_crud.go:281→287 and `RemoveDocumentKeepFile` :334→344.
- `convertFiles`: goroutine on `context.Background()` (file2document.go:166-168), reaches `RemoveDocumentKeepFile` :208.
- `deleteDataset`: `cleanupCtx` 5 min (crud.go:500), but the guard and therefore `Guard.Purge` run on the request `ctx` (:506, :511), not on `cleanupCtx`.
- `ApplyDocCounts` (document_crud.go:155): absolute counts plus KB delta under a row lock, idempotent; relevant to the OR branch.
- Qdrant payload writes in this repo are filter-scoped (`SetPayloadFields` connector.go:576 uses `scopedPointFilter`); `DetachDocumentOwner` does not exist yet.

## Findings

### 1. Low. P25d's "at most 90 s" is not a bound: the fence lock has no hand-off
- UNIT: §10 P25d (design:406-407) and the "fence lock on every purge's path" claim (design:413)
- VERDICT: FAIL (Low; Codex rated Medium, downgraded: no correctness effect)
- REASON:
  - `AcquireWithin` polls `SET NX` every 100 ms; `Release` deletes the key. A waiting purge gets the lock only if its poll lands in the gap between one build mutation's release and the next one's `SET NX`.
  - During the write window the fork sends batches back to back, so the gap is a sidecar round trip. The purge's wait is a sum over successive holders, not one forward's 90 s, and not bounded by the 2 min TTL either (that bounds a dead holder only).
  - Correctness is unaffected: every mutation before the bump lands before the detach scroll (§10(1)), and the first mutation after the bump is refused, after which the build stops issuing writes. The cost is latency, and its worst case is large: a request purge can in principle wait for the whole write window (claimed ≤ 1 h, V4) while it holds `forkrun_<doc>` and, on the keep-file path, `lockDocumentParse`. Design:413's "a few ms per purge" holds only when no build is writing. P25d's bound is false as stated.
  - The fence wait the purge uses (`blockingTimeout`) is not specified at all in §10; §10(2) gives a wait rule only for the detach mutex.
- EVIDENCE: kvrocks/redis.go:1092-1118 (poll loop), :1086 (100 ms); design:161-166 (every build mutation under the fence), design:406-407.
- SCOPE: design text of §10(1) and P25d. Either state the wait honestly (bounded by the purge's fence `blockingTimeout`, which §10 names, e.g. 2 min + margin; on timeout the purge fails, and before any change only if the fenced step comes first, finding 6) or give the purge priority: before polling, the purge sets a short-TTL `forkvg_bump_pending_<kb>` key, and the gateway refuses (does not wait for) a build mutation while it exists. The build is about to be refused anyway, so refusing early changes no outcome. P25d becomes: back-to-back build mutations ⇒ the purge bumps within the stated bound.
- Regression if wrong (the bound claim is new in §10; the fence on the purge path is from V5). VERIFIED (lock code); starvation length INFERRED, not measured.

### 2. Low. "Bounded by the caller's context" is no bound for background callers
- UNIT: §10(2) detach-mutex wait (design:377-379), P25c
- VERDICT: FAIL (Low; Codex rated Medium, downgraded: the stall class is pre-existing)
- REASON:
  - `convertFiles` runs on `context.Background()`; the sweep and `Runner.Run` run on the ingestor context; HTTP handlers pass the request context, which has no deadline (`WriteTimeout` sets a socket write deadline only). For all of them "bounded by the caller's context" means unbounded.
  - The wait is finite in practice (the holder renews only while its own detach runs, and a dead holder's lease expires), but it queues behind every other detach of the dataset, with the same unfair polling as finding 1. A TCM detach of one document can take minutes (owner rows rewritten one by one).
  - r6 finding 3's shape survives at a smaller scale: `RemoveDocumentKeepFile` holds the untimed `lockDocumentParse` (document_crud.go:334) across its purge, so a same-document HTTP delete (`deleteDocumentFull` :281) blocks on the mutex while the background purge waits for the detach mutex. The mutex-across-purge stall exists today for slow engine steps; §10 adds the detach wait to it.
  - P25c sets an artificial deadline and so does not cover the real caller shapes.
- EVIDENCE: file2document.go:166-168, :208; document_crud.go:281, :334; document_parse.go:45-55; lease.go:62-75 (`hold` uses the caller's ctx for the wait); design:377-379, 404-405.
- SCOPE: design text of §10(2) and P25c. Give the detach mutex an explicit `blockingTimeout` (named, e.g. 10 min) in addition to the caller's ctx; a timeout fails the purge as §10(2) already describes. P25c gains a cell with a deadline-free ctx: held longer than the `blockingTimeout` ⇒ the purge fails, the purge-open row stays, the sweep completes it.
- Regression if wrong (wait rule new in §10); the stall class is pre-existing. VERIFIED (code paths); durations INFERRED.

### 3. Low [agent]. The build's own wipe writes the detached rows outside the detach mutex
- UNIT: §10(2), "the build never takes it" (design:379-380); V6 / state machine (design:107-109)
- VERDICT: PARTIAL (Low, SUSPECTED)
- REASON:
  - A purge's bump makes the build's next mutation refused; Go then wipes the dataset's `vg1` rows and verifies 0. During the write window that refusal comes milliseconds after the bump, so the wipe runs concurrently with the same purge's detach. Neither takes the detach mutex.
  - The outcome is benign (all rows go) **if** the detach's `set_payload`/delete is filter-scoped, as the repo's payload writes are (`SetPayloadFields` connector.go:576, `scopedPointFilter`): a wiped row matches nothing. If `DetachDocumentOwner` addresses rows by bare id list, Qdrant may answer "point not found" for an id the wipe removed after the scroll (behaviour not checked here), the purge fails, a request delete reports an error, and the sweep must finish it.
  - This was equally true under V5's purge lock (the wipe never took it); §10 does not introduce it, but §10's claim that the build needs nothing is only true with the filter-scoped write.
- EVIDENCE: connector.go:551-579; design:107-109, 138, 379-380.
- SCOPE: one sentence in V6/§10(2): the detach's per-row write is scoped by a filter (`id ∧ kb_id ∧ field ∋ doc`), so a row gone or changed since the scroll is a no-op, and the count verification decides. Pin: detach concurrent with the build's wipe ⇒ the purge succeeds, 0 rows.
- Pre-existing in the design (V5/V6). SUSPECTED (Qdrant missing-id behaviour not checked; the design does not fix the write form).

### 4. Low [agent]. The fence orders the gate and the purge only if the reads are fresh
- UNIT: §10(1) (design:363-368)
- VERDICT: PARTIAL (Low, spec gap)
- REASON: the fence lock is in Kvrocks; the bump, the purge-open row and the gate's reads are in MySQL. The ordering argument holds only if (a) the purge's transaction **commits before** it releases the fence lock, and (b) the gate's purge-open check and token read are taken **after** it acquires the fence lock, in a transaction that started after the acquisition. Under REPEATABLE READ, a gate that opens a transaction for its other conditions (active parse, enrichment rows, S6 markers) before taking the fence lock and reuses it reads a snapshot that predates a committed purge-open row, and snapshots inside the purge — the case r1 M2 forbids. The same holds for the build mutation's token read (V5 step 1).
- EVIDENCE: design:161-166, 363-368; the fence is a Kvrocks `NewLock` (redis.go:1040), so no DB lock links the two.
- SCOPE: two sentences in §10(1): commit-then-release for the purge; fresh transaction (or a locking read) after acquisition for the gate and for each mutation's token read. P11 gains a cell: the gate's transaction opened before a purge commits its purge-open row ⇒ no snapshot.
- Regression if wrong. VERIFIED as a gap in the text; no implementation exists yet.

### 5. Low. Pin cells missing for the §10 changes
- UNIT: §10 pins (design:398-409)
- VERDICT: PARTIAL (Low)
- REASON / missing cells (one per cell):
  - **Bump before the first engine delete** [agent]: an engine stub that, inside `DeleteChunks`, asserts the purge-open row and the new token are committed. P23 (failure at the vision delete) still passes if the bump is moved after the text delete, so the ordering is unpinned.
  - **r6 finding 8 (OR branch)**: §10 folds the text but not r6's pin: a failed delete-purge of a COMPLETED document (no FAILED/STOPPED task), then the sweep ⇒ purge-open row gone. `TestEnrichmentRowNeverMakesAPurgeCandidate` must still pass. Also: a purge-open row that vanished between selection and the recheck (fork_document.go:371) ⇒ skipped, no `ApplyDocCounts` [Codex].
  - **P21**: cells exist for shutdown, crash/empty, contended and failed; missing `superseded` ⇒ no retry, and `success` ⇒ reset to 0. §10 also does not say that arm counts **before** it checks exhaustion; "exhausted after 3 attempts" holds only in that order [agent].
  - **Dataset delete vs a running purge** [Codex]: a sweep or run purge holds `forkrun_<doc>` ⇒ dataset delete refused with nothing changed (guard at crud.go:506).
  - Findings 1-4's cells above.
- EVIDENCE: design:249, 279, 296, 330, 391-395, 398-409; fork_document.go:319-332, 365-383.
- SCOPE: §10 pin list only.
- Regression if wrong (unpinned behaviour of §10). VERIFIED against the design text.

### 6. Low [agent]. A purge that fails between object removal and the fenced step leaves no durable trace
- UNIT: §10(1), "Object removal may come before it" (design:364-366)
- VERDICT: FAIL (Low)
- REASON:
  - §6 R2-3 took the purge lock **before** object removal so that every purge that changed something left a purge-open row. §10(1) lets object removal (purge.go:100-104) precede the fenced bump-and-row transaction, and §10 puts a new failure point exactly there: the fence wait (findings 1 and 2), plus the transaction itself.
  - Scenario: a request purge (delete, reset, keep-file delete) of a COMPLETED document removes its chunk and vision images, then the fence wait or the transaction fails. No bump, no purge-open row, ledger intact. The text and vision rows now point at deleted images; the task is COMPLETED, so neither `forkPurgeCandidates` branch (FAILED/STOPPED ledger, purge-open row) selects it. Only a retry by the user, or a later re-parse (`Runner.Run` purges because the ledger has rows, runner.go:293-300), repairs it.
  - Build correctness is unaffected (images are not build inputs, V10); the gap is the sweep's coverage, which R2-3/R3-6 promise.
  - A storage failure during object removal has the same outcome today (pre-existing); the fence step is the new failure point after it.
- EVIDENCE: purge.go:100-104 (object removal, first change), :107 (first engine delete); fork_document.go:319-332 (candidate query); design:249, 279, 364-366.
- SCOPE: one sentence in §10(1): the fenced bump-and-row transaction is the **first** step of `PurgeDocument` that changes anything, before object removal (the reads at purge.go:68-98 may stay before it; they change nothing). P23 gains a cell: failure at object removal ⇒ the purge-open row exists, the sweep completes the purge.
- Regression if wrong (§10 licenses the order and adds the fence step as a failure point). VERIFIED (code order and candidate query).

## Verified clean
- **Purpose (a), snapshot vs purge.** Bump and purge-open row are one transaction under `forkvg_fence_<kb>`; the gate checks for purge-open rows and reads the token under the same lock. Snapshot before the bump: the token moved, later mutations and the publication are refused. Snapshot after: the row exists from before the first engine delete until the success transaction (purge.go:130-137 gains it, §7 R3-6). Concurrent purges of two documents keep two rows. Holds subject to finding 4.
- **Purpose (b), detach vs detach.** The mutex serialises the whole scroll, rewrite and verification of one document; two purges of A and B on a shared row end with no owner. Its key is per dataset, which is the right scope: `source_id` ⊆ the dataset's documents (V9).
- **Purge vs build mutation.** The fence serialises the bump with each forward; mutations before the bump returned (`wait=True`) before the detach scrolls. A forward that timed out and lands late is the recorded §4 item, unchanged by §10.
- **Purge vs purge of one document; sweep vs request purge.** Request guards (`HoldGuard` purge.go:282), `Runner.Run` (`leaseForkRun` :280) and the sweep (`purgeForkDocument` :366) all hold `forkrun_<doc>`; the loser gets `ErrLeaseUnavailable` after 1 s. The recheck runs under the lease with the same function (§9 row 7 kept).
- **Dataset delete (R2-5) vs a running purge.** The dataset guard leases every document first (crud.go:506); a running purge fails it before any change. The R2-5 bump and the `kb_id ∧ vg1` delete come after the per-document purges, all sequential.
- **Lock order and deadlock.** `forkrun_<doc>` → fence (held for one DB transaction) → released → detach mutex (nothing taken inside) → released → ledger transaction. The build holds `forkvg_<kb>` and the `CollectionLock`, and takes the fence per mutation; no fence holder waits for a run lease or for the detach mutex; `Runner.Run`'s purge happens before any `CollectionLock` (runner.go:298 vs sidecar.go:201). No cycle.
- **What the purge lock protected.** Text, vision, metadata and ledger steps are keyed by `doc_id` and disjoint between documents; the marker is upserted under the fence, so two bumps serialise. Object removal before the bump is safe for the build (images are not build inputs, V10); for the sweep's coverage see finding 6. The R2-2/R3-2 marker writers never write `digest` (§8 Notes), so they cannot undo a token. The build's success delete of the marker is guarded by the revision, which a bump changes.
- **Dataset delete's 5-min `cleanupCtx`** does not bound `Guard.Purge`: the guard and the purge run on the request ctx (crud.go:506-511). With a build running, only the first purge can wait on the fence (finding 1); its bump stops the build's mutations. Recorded gap unchanged.
- **OR branch and counts.** For an OR-branch candidate, `purgeForkDocument` still zeroes counts first (`ApplyDocCounts`, absolute and delta-based, idempotent), which matches the output the purge removes.
- **r6 closures.** Findings 1, 2, 5, 6, 7 and 9 have nothing left to apply to (no purge lock, wait classes, 409 contract, `convertFiles`/syncer changes or skill-space class). Finding 3's 10-min wait is gone; its residue is finding 2 here. Finding 4 is folded correctly: counting moves to arm time, `contended` and `superseded` are excluded, `failed` counts once; the `ended` values match V4, R3-5 and §8 row 3. Finding 8 is folded correctly in the text (OR branch, same function for the recheck); its pin is missing (finding 5).

## Verdict
NEEDS FIXES (all Low, design-text only; no change of approach). §10 meets both original purposes; the open items are two wait-bound statements (findings 1, 2), the detach write form (3), DB-read freshness under the Kvrocks fence (4), the pin list (5) and the order of object removal vs the fenced step (6).

## Remaining risk
- Regression if §10 is wrong:
  - the fence-bound claim of P25d (finding 1) and the detach wait for deadline-free callers (finding 2);
  - read freshness under the fence (finding 4);
  - object removal before the fenced step leaves a failed purge untracked (finding 6);
  - unpinned cells (finding 5);
  - snapshot, detach and recovery guarantees are design reasoning until the interleaving pins run.
- Pre-existing in the design (V5/V6), not introduced by §10: the detach vs build-wipe write form (finding 3, SUSPECTED).
- Still needing §4 runtime evidence (unchanged): a timed-out Qdrant write landing after `verify 0`; the ≤ 1 h `CollectionLock` claim.
- Pre-existing, recorded (not reopened): partial multi-document deletes, the 5-min `cleanupCtx`, the `lockDocumentParse`-across-purge stall class, R3-1, RC-116, RC-117, N2/N4/N5.
