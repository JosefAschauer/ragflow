# Unit 4 design v1: review round 1 (strong reviewer)

2026-11-17. Scope: `design.md` at `0bdf7283e`. Read-only review, round 1 of 2. Inputs: `enumeration.md` r2,
`enumeration_review_r1_sol.md`, register RC-154/155.

Reviewer: codex gpt-6-astra (profile: default). The invoking reviewer agent re-opened each Codex finding's cited
code and added findings of its own, marked "agent". Codex left the tree unchanged: `git status --short` showed
only the untracked paths that were there before.

Routing note (does not block): design.md lines 9-11 route this prose to the standard reviewer and reserve the
strong reviewer for the U2/U3 code diff. The brief asked for a complex-tier pass, and this pass follows the brief.

## Impact checked

CodeGraph is initialized for this checkout. Codex used the CLI (`explore`, `node`, `callers`, `callees`,
`impact`) and Serena `find_referencing_symbols` for Go callbacks. Serena's language server covers Go only, so the
Python monkey-patched callbacks were traced through their install sites and consumers. The agent re-read the
cited source.

| Symbol / contract | Tool | Callers, writers, readers found |
|---|---|---|
| `ClassifyEnrichment`, `runForkEnrichment`, `Runner.Enrich` | CodeGraph + read | Handler, then setup and admission, then gateway and child, then classification, then `Finish` (`service/fork_enrichment.go:77-170`, `forkrun/enrich.go:415-483`) |
| `Claim`, `Finish`, `writeTerminal`, `handleForkEnrichment` | CodeGraph + Serena + read | Broker dispatch; the run lease, a Kvrocks lock with TTL (`lease.go:33-39`); `renewDuplicateHandle` (InProgress, no ack); `nackHandle`. `writeTerminal` updates `WHERE id = ?` with no state predicate (`enrichment.go:257-268`) |
| `SweepCandidates`, `sweepKinds`, `sweepEligible`, `SweepRow`, `EnrichmentStaleAfter` | CodeGraph + read | Ticker sweep, then per-kind LIKE scan, then per-document lease, then `SweepRow`, which publishes before it updates (`enrichment.go:688-708`) |
| `Create`, `rearmRow`, `supersede`, `queueSource`, `PublishUnpublished` | CodeGraph + read | Parse completion, marker backfill (`queueSource`, `enrichment.go:801-840`), unpublished sweep. `Create` returns no row when stamp = expected (`:163-166`) |
| `ResolveMarker`, `dropMarker`, `MaxEnrichmentRetries` | CodeGraph + literal sweep | Marker pass. CodeGraph misses the constant's use at `enrichment_marker.go:175-180` |
| W8 `serveEnrichmentVersion`, `WriteVersion` | CodeGraph + Serena + read | `internal/ingestion/forkindex/enrichment.go:528-585`. Readers: `Claim` and `SweepRow` reconcile. Clear: parse reset |
| `failure_code`, `FailureCode`, `boundaryCode` | CodeGraph + read | Every sidecar mode entry point, then the stderr code, then the Go classifier |
| `bounded_adjudicator`, `_adjudicate_candidate`, `_parse_adjudication`, `EnrichRun.install` | CodeGraph + read | `canonical_enrich.py:493-527`; `artifact_enrichment.py:990-1093, :1200-1226` |
| `_exceptions`, `_exceptions_async` (`chat_model.py:590, :609`) | CodeGraph + read | Chat `Base` retry paths only. The VLM lane resolves IMAGE2TEXT (`artifact_enrichment.py:1039`), which dispatches to `cv_model.py`, and that path never calls them |
| `_bind_embedding_model`, `LLMBundle.encode` / `async_chat` | read | `task_handler.py:435-436`; `llm_service.py:168, :620-640` |
| `EnrichStorage.get/obj_exist/put`, `EnrichGateway._answer` | CodeGraph + read | `canonical_enrich.py:530-562`. The lane reads crops through `thread_pool_exec` |
| Result key sets (`STAT_KEYS`, `VLM_STAT_KEYS`, Go `validateEnrichResult`) | CodeGraph + read | `serialize_enrich_result`, `dry_run`, `CallEnrich` |
| Admission OOM observation | read | `admission.go:680-702`: `ChildTooLarge` only when `alone`; otherwise an OOM kill without refusal |
| Proposed `fork_resource_hold`, declared resources, `uses` | Design text checked against the writers above | Written by `Finish` and `SweepRow`; read by `Claim` and release. Purge and `supersede` reach it only through the trial-liveness read |
| NATS consumer | read | `nats.go:278-286`: MaxDeliver 16, BackOff 5/15/30/60 s |

Lab DB, SELECT only:
- Enrichment rows: 30 done, 26 `exhausted`, 7 lane `capped`. No `refused` or `retryable` rows today.
- 0 knowledge bases and 0 documents carry `artifact_heading_prefix_enabled: true`.

## Findings

Codex found 7 (F1, F3, F4, F5a, F9, F11, F15). The agent added 9 (F2, F5b, F6, F7, F8, F10, F12, F13, F14, F16; F5
combines one Codex part and one agent part).

| # | Severity | Unit | Issue | Status |
|---|---|---|---|---|
| F1 | High | U1/U2 | VLM facts capture is not on the lane's model path | VERIFIED |
| F2 | Medium | U2/U3 | Deadline or no-code death carries no resource | VERIFIED (text) |
| F3 | Medium | U2/U3 | No signal closes a `memory` hold | VERIFIED (text) |
| F4 | Medium | U3 | `objects` is not among the declared resources | VERIFIED (text) |
| F5 | Medium | U1/U2 | Malformed reply and unreadable crop become terminal | VERIFIED |
| F6 | Medium | U3 | In a quiet system one misclassified row grows the hold without bound | VERIFIED (text, reasoning) |
| F7 | Medium | U3 | Fresh rows that do not use r can take every trial | VERIFIED (text, reasoning) |
| F8 | Medium | U2/U3 | Hold CAS contention unspecified; unconditional handler writes | (a) VERIFIED (text); (b) SUSPECTED |
| F9 | Medium | U4 | One marker can re-arm the same failed row twice | VERIFIED (code path) |
| F10 | Medium | U4 | Fingerprint includes the ingestor binary digest | (b) VERIFIED (text); (a) latent with one ingestor |
| F11 | Medium | §10/D3 | Marker-cap deferral misses transient source reads | VERIFIED |
| F12 | Low | U2 | Handler nacks that bypass classification become endless cheap waits | VERIFIED |
| F13 | Low | U2 | No state or writer for the settings-generation re-queue | VERIFIED (text) |
| F14 | Low | U3 | Trial-slot liveness inherits `EnrichmentStaleAfter` | VERIFIED (text) |
| F15 | Low | U4 | A migration failure can strand a row | VERIFIED |
| F16 | Low | U2/U3 | Reconcile contradicts the stamp-mismatch rule | VERIFIED (text) |

### F1 (High): the VLM facts capture is not on the lane's model path
- UNIT: U1/U2 (§4.2, §4.3). Source: Codex.
- VERDICT: FIX before U1.
- REASON: The lane calls an IMAGE2TEXT bundle. That bundle's `cv_model.Base.async_chat` catches every exception
  and returns `**ERROR**` without calling `chat_model._exceptions*`. No facts are recorded, so every VLM outage
  becomes `lane_local`, which ends `failed` and is terminal. L4 stays unfixed.
- EVIDENCE:
  - The design places the capture at design.md:187-192.
  - `artifact_enrichment.py:1039` resolves `get_model_config_by_id(..., LLMType.IMAGE2TEXT, ...)`.
  - `cv_model.py:284-317` is `Base.async_chat` (`class Base` at :122). It ends `except Exception as e: return "**ERROR**: " + str(e), 0`.
  - `GptV4` (:415) and `OpenRouterCV(GptV4)` (:794) do not override `async_chat`. `OpenRouterCV` defines only
    `__init__` and helpers.
  - The lab's VLM is qwen3-vl via OpenRouter according to project memory. This session did not confirm it in the DB.
  - `_adjudicate_candidate` maps the string to `error` (`artifact_enrichment.py:1085-1089`).
- SCOPE:
  - List every producer of `**ERROR**` and every `except` on the VLM path: `cv_model` classes and `LLMBundle.async_chat`.
  - Capture the facts at the IMAGE2TEXT boundary, either with a lab wrapper of `bundle.async_chat` or with a
    vendored hunk in `cv_model`.
  - Use a mutable cell placed in the context variable before the call, so that a thread hop cannot lose it.
  - Run pins 7 and 8 through `OpenRouterCV`.
- STATUS: VERIFIED.

### F2 (Medium): a deadline or no-code death carries no resource
- UNIT: U2/U3 (§4.3, §5.3 rule 5). Source: agent.
- VERDICT: FIX in the design.
- REASON:
  - The register observed RC-154 as 120 s read timeouts (register `:3226-3227`). Those are `requests.Timeout`,
    which classifies as `resource_unavailable_embedding`, so that case is throttled.
  - §4.3 also names a slower shape: "a slow runtime (RC-154's CPU fallback) reaches the deadline without any
    error". Here every call finishes under 120 s but the run hits `EnrichBudget` (3 h 1 min, `enrich.go:25`).
  - §4.3 maps that shape to `interrupted`, and rule 5 makes `interrupted` "row scope only; no hold". No resource
    hold opens. Every document keeps running budget-length runs in parallel against the single-slot shared runtime.
  - Each row is still thinned on its own (its k-th wait is k·3 h), but there is no per-resource single trial.
  - A document that always exceeds the budget is never terminal (Q3).
- EVIDENCE: design.md:221, :288-290; `enrich.go:25`.
- SCOPE:
  - Attribute an interrupted run to the resource whose call was in flight. A structural way to do it: the boundary
    wrapper emits a `canonical: calling <r>` progress line before each call, and Go keeps the last one it saw.
    A kill during a call to r then becomes waiting(r) and follows rule 1.
  - For the over-budget deterministic case, either get the operator to accept the risk explicitly or give it a
    structural exit.
- STATUS: VERIFIED against the design text. The live frequency of the slow shape is not measured.

### F3 (Medium): no signal closes a `memory` hold
- UNIT: U2/U3 (§4.2, §5.3). Source: Codex.
- VERDICT: FIX.
- REASON:
  - Every row declares `memory`. An OOM kill that is not proven alone opens that hold.
  - `uses` counts only embedding, vision, vlm, objects and store. Rule 4 closes a hold only after a successful use,
    so the memory hold never closes.
  - After one such OOM, all enrichment passes through one trial per sweep pass, and that survives restarts.
- EVIDENCE: design.md:195-197, :220, :274-286. `admission.go:680-702` shows the not-alone branch (no refusal).
- SCOPE: Define close evidence for `memory`, for example a run whose child completed without an OOM observation.
  Add a pin.
- STATUS: VERIFIED against the design text.

### F4 (Medium): `objects` is not among the declared resources
- UNIT: U3 (§5.3 rules 2-3). Source: Codex.
- VERDICT: FIX.
- REASON: `waiting(objects)` opens a hold, but the declaration list (store, memory, embedding, vision, VLM) omits
  `objects`. Neither the gate nor release checks that hold, so several rows run against an unresolved object-store
  failure.
- EVIDENCE:
  - design.md:163, :173, :274-275, :279-282.
  - `EnrichStorage.get/obj_exist/put` call the gateway (`canonical_enrich.py:541-562`).
- SCOPE: Derive the declared set from the `<r>` code list so that every classified resource is declared.
- STATUS: VERIFIED against the design text.

### F5 (Medium): two transient lane errors without chat facts become terminal
- UNIT: U1/U2 (§4.2, §4.3). Source: (a) Codex, (b) agent.
- VERDICT: FIX.
- REASON:
  - (a) A reply with no JSON object or no decision is `error` from `_parse_adjudication`. The transport
    succeeded, so no facts exist, and the error is classified `lane_local`, which is terminal. A second call could
    succeed. This also settles design risk 3: the parser returns `error`, not `abstain`.
  - (b) A crop that exists but cannot be read is `error`. The fork's comment calls this "a transient failure
    (retry)". design.md:191 lists "unreadable crop" as `local`. It is an `objects` failure that the fork turns into
    `None` before any wrapper can raise.
- EVIDENCE: `artifact_enrichment.py:990-1011`, `:1068-1077`; design.md:190-192, :225.
- SCOPE: No message text is needed for either part.
  - (a) Count "call returned, reply unusable" separately from local errors. The `uses[vlm]` success is known.
  - (b) Have the objects wrapper record the facts when a read is turned into `None`.
- STATUS: VERIFIED.

### F6 (Medium): in a quiet system one misclassified row grows the hold without bound
- UNIT: U3 (§5.3 rule 1). Source: agent.
- VERDICT: FIX, or narrow the claim in §4.1.
- REASON:
  - Take a deterministic failure classified unavailable: a 5xx caused by the input, or an unknown type, which
    defaults to unavailable (risk 5). If no other document uses r, the row keeps `row.epoch == hold.epoch`.
  - Every failure then adds to `hold.failed_seconds`, which only resets on close.
  - After time T the sum is about √(2T·d). With d = 10 min, one week gives about 7.5 h.
  - The next new document is gated until the hold is due. This contradicts §4.1, "never blocks other documents for
    long".
- EVIDENCE: design.md:144-145, :268-273, :283-284.
- SCOPE: Use a structural outage test. For example, open or extend the hold only on failures from more than one
  document since the last success, so that one row's failures stay at row scope. Otherwise state the bound.
- STATUS: VERIFIED against the design text. The number is the design's own formula, not a measurement.

### F7 (Medium): fresh rows that do not use r can take every trial
- UNIT: U3 (§5.3 rules 3-4). Source: agent.
- VERDICT: FIX.
- REASON:
  - Rows gated at Claim have `failed_seconds = 0`, and release picks the smallest sum, so fresh rows win the trial.
  - Vision documents declare the shared endpoint (one host:port resource) but do not call it (fact 3). Their
    trial ends "done without r", which frees the slot and leaves the hold open.
  - While such documents keep arriving, the hold never closes, and rows that actually need r never get a trial.
- EVIDENCE: design.md:76-79, :255, :276-286.
- SCOPE: Choose the trial from rows whose last run used r, order trials by first wait (FIFO), or declare the
  embedding endpoint only for rows that write ordinary GROUPs.
- STATUS: VERIFIED against the design text. The arrival pattern is assumed.

### F8 (Medium): handler writes and the hold CAS need conditions and retry
- UNIT: U2/U3 (§3.2, §5.2, §6). Source: agent.
- VERDICT: FIX in the design.
- REASON:
  - (a) When an outage begins, several in-flight Finishes fail on the same resource at once. The design specifies
    compare-and-set but no retry. A lost CAS fails the transaction and the handler nacks. Rule 5 then makes the
    row `interrupted`: the resource and the cost are lost and the hold is undercounted.
  - (b) `writeTerminal` updates `WHERE id = ?` with no state predicate. The run lease is a Kvrocks TTL lock that
    does not fence DB writes.
  - (b, today) `Finish` runs on `held`, which is cancelled on lease loss, so the window is narrow.
  - (b, added by the design) The design adds two writers on this window. The shutdown hand-back (§6) writes after
    the context is cancelled. The hold writes let a stale handler close or charge a hold.
- EVIDENCE: `enrichment.go:257-268`; `lease.go:33-39, :57-69`; `fork_enrichment.go:155-168`; design.md:130-132,
  :260, :324-329.
- SCOPE:
  - `Finish` re-reads the hold and retries its CAS inside the transaction.
  - Every handler row write is conditional on `progress = 0.01` and `executions = n` in the verdict.
  - The hand-back is written only when `LeaseLost` is false.
- STATUS: (a) VERIFIED against the design text. (b) SUSPECTED; the interleaving was not reproduced.

### F9 (Medium): one marker can re-arm the same failed row twice
- UNIT: U4 (§7.2). Source: Codex; Codex rated it High, downgraded here.
- VERDICT: FIX.
- REASON:
  - `queueSource` re-arms and publishes. `dropMarker` then deletes the marker in a separate write.
  - If the delete fails or the process crashes in between, and the row runs and fails again before the next pass,
    the same marker revision re-arms the failed row again.
  - This breaks "one execution per marker". It needs a failed delete plus a full failed run, hence Medium.
- EVIDENCE: `enrichment.go:828-839`; `enrichment_marker.go:158-165, :191-200`; design.md:356-358.
- SCOPE: Record the consumed marker revision in the row's verdict inside the `Create`/`rearmRow` transaction, and
  refuse a second re-arm for the same revision.
- STATUS: VERIFIED as a code path. Not reproduced.

### F10 (Medium): the fingerprint includes the ingestor binary digest
- UNIT: U4 (§7.1). Source: agent.
- VERDICT: FIX, or narrow.
- REASON:
  - (a) The design assumes several ingestors (fact 8). With two builds live, for example during a rolling deploy,
    each one sees the other's fingerprint as different. They re-arm each other's failed rows without pacing until
    one build remains. This is latent: the lab runs one ingestor today.
  - (b) Every rebuild re-runs every failed row. That includes 401/402/403 rows, which §15.8 says only a
    configuration change fixes, and paid `lane_rejected` VLM calls, because errors are not stored in the decision
    store. These re-runs reach the shared runtime that production queries use (register `:3231-3233`).
- EVIDENCE: design.md:92, :339-348, :556-557.
- SCOPE:
  - Fingerprint only the code that produced the classified code: the sidecar manifest and fork commit for child
    codes, and a Go classifier/setup version for Go codes.
  - Do not re-arm `resource_rejected_*` by fingerprint.
- STATUS: (b) VERIFIED against the design text. (a) latent.

### F11 (Medium): the marker-cap deferral misses transient source reads
- UNIT: §10 / D3. Source: Codex.
- VERDICT: FIX, or record the gap against D2.
- REASON:
  - The deferral argues that plan mode cannot load the shared runtime. But `queueSource` reads the source bytes and
    the document config before it plans.
  - Three transient store failures delete the marker. The failed row that D2 promises to re-run is then never re-armed.
- EVIDENCE: `enrichment.go:803-817`; `enrichment_marker.go:175-176`; design.md:431.
- SCOPE: Classify marker failures with the same typed `ResourceError`, leaving the marker in place on unavailable.
  That removes the cap's reach.
- STATUS: VERIFIED.

### F12 (Low): handler nacks that bypass classification become endless cheap waits
- UNIT: U2 (§6). Source: agent.
- VERDICT: FIX in U2.
- REASON:
  - A `forkRunner` or `LoadFromIngestionTask` error after Claim, or a panic, is nacked. Redelivery about 5 s later
    hits rule 5 at a cost of a few seconds.
  - A permanent error of this kind is never terminal. It re-runs at a thin, slowly growing pace.
- EVIDENCE: `fork_enrichment.go:79-84, :125-129, :145-158`; design.md:288-290.
- SCOPE: Route these errors through typed setup errors and `Finish`, the way the §4.3 setup rows are handled.
- STATUS: VERIFIED.

### F13 (Low): the settings-generation re-queue has no state or writer
- UNIT: U2 (§4.3, §3.2). Source: agent.
- VERDICT: FIX in the design text.
- REASON:
  - Pin 27 names paths C and S, but §3.2 lists no writer or sweep kind that moves the row to queued.
  - If `Finish` writes queued with `published:true` but publishes nothing, the row waits for the stale re-send
    (3 h 16 min).
- EVIDENCE: design.md:212, :116-117, :510.
- SCOPE: Write the row as queued and unpublished; the unpublished sweep kind publishes it.
- STATUS: VERIFIED against the design text.

### F14 (Low): trial-slot liveness inherits `EnrichmentStaleAfter`
- UNIT: U3 (§5.2). Source: agent.
- VERDICT: Record in §15, or fix.
- REASON:
  - A trial row can be queued or claimed while its message is spent (MaxDeliver after lease contention, or a
    dropped publish). It then holds the slot until the stale rule fires, about 3 h 16 min.
  - Pacing therefore depends on a constant. This is relevant to Q2.
- EVIDENCE: design.md:262-264; `enrichment.go:482`; `nats.go:281`.
- SCOPE: State it in §15, or free the slot when the trial's own `due` is reached a second time.
- STATUS: VERIFIED against the design text.

### F15 (Low): a migration failure can strand a row
- UNIT: U4 (§7.4, §12). Source: Codex; Codex rated it Medium.
- VERDICT: FIX in the U4 failure state.
- REASON: "Log and leave" keeps a decodable `exhausted` or `retryable` row that no sweep kind selects any more.
  Under §7.2 only a marker can re-arm it.
- EVIDENCE: design.md:376-380, :459; `enrichment.go:507-512, :567-571`.
- SCOPE: `--migrate` fails if any convertible legacy row remains. The conversion is idempotent, so the run can be
  repeated.
- STATUS: VERIFIED.

### F16 (Low): reconcile contradicts the stamp-mismatch rule
- UNIT: U2/U3 (§4.3, §7.3). Source: agent.
- VERDICT: FIX in the design text.
- REASON:
  - §4.3 keeps "stamp mismatch → refused".
  - The `SweepRow` reconcile "applies to every candidate kind". A refused mismatch row whose stamp equals the
    expected version therefore becomes done once the sweep selects it (after a fingerprint change).
  - The design gives two outcomes for one fact.
- EVIDENCE: design.md:223, :371-372; `enrich.go:470-473`.
- SCOPE: Choose one outcome and pin it.
- STATUS: VERIFIED against the design text.

## Answers to the five questions

1. **State machine.** Row writes are serialised by the run lease. Release publishes before it writes, and that is
   safe: a delivery during `SweepRow` hits `ErrLeaseUnavailable`, then InProgress, and is redelivered. Defects:
   - F8: contended or stale writers.
   - F9: a marker can re-arm a row twice.
   - F13 and F15: a row can sit or be stranded.

   No double-run was found within one lease holder.
2. **Pacing.** The formula has no constant and thins attempts quadratically, consistent with §5.1. Gaps:
   - F2: it does not cover the sub-timeout deadline shape.
   - F3 and F4: it cannot close `memory` and does not gate `objects`.
   - F7: it can starve the rows that use r.
   - F6: it over-holds in a quiet system.
   - F14: liveness depends on `EnrichmentStaleAfter`.

   No deadlock was found: release takes all its slots in one transaction.
3. **Classification.** It is structural (types and status codes, no message text). Problems:
   - F1: the VLM capture misses the real path.
   - F5: transient lane errors become terminal.
   - F2: deterministic over-budget runs never become terminal.
   - F6: unknown types count as unavailable by design, at that finding's cost.
4. **Migration.** The conversion is idempotent and leaves the 30 done and 7 capped rows untouched. The empty
   fingerprint re-arms each converted row once. The failure policy is F15, and the mass re-run on every rebuild is F10.
5. **Deferrals.**
   - L6 is justified: 0 KBs and 0 documents enable the flag (lab SELECT today).
   - GROUP resume is justified pending U0. Codex reports that retrieval excludes GROUP points and does not collapse
     members; the agent did not re-read that.
   - The marker cap is not justified (F11).

## Verified clean

- Release by publish-then-write is protected by the document's run lease (`renewDuplicateHandle`).
- The epoch rule stops one document from keeping a hold open while other documents succeed.
- `trial_row` liveness makes purge and `supersede` safe.
- The stamp writer W8 writes only the expected version while the document is current.
- `Create` skips a row whose stamp already equals the expected version, so reconcile cannot fight the marker.
- The child reaches the database only through the gateway (`canonical_enrich.py:650-665` replaces the resolvers),
  so the resource list does not miss a direct MySQL path.

## Tests touched

None: this was a design review. No build or test was run.

## Verdict

**SHIP WITH FIXES.** The state machine and the pacing principle hold.
- Before U1-U3 start, design v2 must resolve F1-F8.
- D2's promise needs F9-F11.
- F12-F16 can go into the units together with their pins.
