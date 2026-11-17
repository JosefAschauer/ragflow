# Unit 4 design v1: enrichment failure handling (lab counterpart of RC-154)

2026-11-17. Design only, no code. Branch `spike/go-qdrant-rc1`. Inputs: `enumeration.md` r2 (`1c573d0b9`, defects
L1-L6, questions Q1-Q11), `enumeration_review_r1_sol.md`, register RC-154/RC-155, the earlier design
`audits/vision_critical_path_20261018/artifact_enrichment/design.md` (Q8, Q10, §3.2) and
`s6_backfill_marker_design.md` §3a.

Claims are marked **[read]** (I read the source), **[obs]** (observed today, lab MySQL SELECT only), or
**[explorer]** (reported by a read-only lookup agent with file:line, not re-read by me). Review route: this document is prose and
goes to the standard reviewer (sol), two rounds at most. The strong reviewer gets one narrow pass on the U2/U3
code diff (state machine, compare-and-set), not on this text.

## 0. Summary

- A failed run gets one of three classes from a **structured cause**, never from text: the resource was
  unavailable (wait), the run is deterministic for its inputs (stop), or the run was interrupted (wait).
- The retry cap (`MaxEnrichmentRetries = 3`) and the `exhausted` state are removed from enrichment rows. Nothing
  is retried a fixed number of times. A waiting row is paced by **equal-time yield**: it may run again only
  after as much time has passed as its failed executions took. The same rule applies per shared resource, with
  one trial run at a time while the resource has an unresolved failure.
- A health probe is **not** used. The shared jina runtime's `/health` does not report RC-154's state and queues
  behind a running encode (§5.4).
- Real executions are counted in `Claim`, the only place a run starts.
- A deterministic failure is re-run when the code that produced it changes (a fingerprint), or when a user
  changes the configuration (a marker). This recovers the 26 `exhausted` rows without a re-parse.
- A row whose document already carries its expected version is finished as done, at claim and in the sweep.
- GROUP resume and the heading-prefix refusal (L6) are deferred, with reach evidence (§8, §10).

## 1. Impact checked

CodeGraph CLI `callers` for every symbol this design changes; literal sweep for constants (CodeGraph missed the
marker's use of `MaxEnrichmentRetries`).

| Symbol | Non-test callers / referencers | Tests that pin today's behaviour |
|---|---|---|
| `ClassifyEnrichment` (`forkrun/enrich.go:415`) | `runForkEnrichment` (`service/fork_enrichment.go:167`) | `enrich_test.go:111, :261, :448, :465`; `failure_message_test.go:107`; `admission_entries_test.go:865-872` |
| `EnrichmentRows.Claim` (`enrichment.go:415`) | `handleForkEnrichment` (`:115`) | `enrichment_test.go` claim tests; old pin P60 (resume, `retry_count` unchanged) |
| `EnrichmentRows.Finish` (`:460`) | `handleForkEnrichment` (`:137`) | `fork_enrichment_test.go:489, :557`; `enrichment_test.go:479, :494` |
| `writeTerminal` (`:257`) | `supersede`, `PublishUnpublished`, `Finish`, `Claim`, `SweepRow` | through the above |
| `SweepRow` (`:623`), `SweepCandidates` (`:518`), `sweepKinds`, `sweepEligible` | `sweepEnrichmentRow` (`:217`), `sweepForkEnrichment` (`:183, :191`) | `enrichment_test.go:375, :445, :490, :570, :729, :775, :828` |
| `Create`, `rearmRow`, `supersede` (`:150, :207, :237`) | `createEnrichmentRow` (`fork_enrichment.go:33`), `queueSource` (`enrichment.go:828`) | `enrichment_marker_test.go:552-579` (`TestEnrichmentMarkerLeavesAFailedRow`) |
| `PublishUnpublished` (`:290`) | `publishPendingEnrichment` (`:64`), `SweepRow` (`:629`), `queueSource` (`:837`) | `enrichment_test.go:256, :272, :475` |
| `MaxEnrichmentRetries` (`:466`) | `SweepRow` (`:653-671`); **`ResolveMarker` (`enrichment_marker.go:175, :180`)** | `admission_entries_test.go:851`; `large_source_test.go:329, :356` |
| `EnrichmentExhausted`, `EnrichmentExhaustedRow`, `EnrichmentRetryable`, `LaneError` | `enrichment.go:509, :583, :631, :654, :657`; `enrich.go:428-483`; `fork_enrichment.go:204` | 30+ assertions [explorer]; no reference under `web/` [explorer] |
| `EnrichmentStaleAfter` (`:482`) | `staleRow`, `SweepCandidates`, `SweepRow` | `enrichment_test.go:775, :801` |
| `visioncanonical.FailureCode`, `boundaryCode` (`caller.go:143, :203`) | `ClassifyEnrichment` only (non-test). The regex serves every sidecar mode; this design adds codes that already match `[a-z_]{1,64}`, so the regex does not change | `visioncanonical/enrich_test.go:211-215`; `failure_test.go:54` |
| Python `failure_code` (`canonical.py:410`) | `main` of canonical, validate, admit, query, probe, answer | `test_canonical.py:538-547` and vision/toc tests |
| `bounded_adjudicator`, `EnrichRun.outcome`, `VLM_STAT_KEYS`, `serialize_enrich_result` (`canonical_enrich.py:493, :667, :29, :755`) | `EnrichRun.install` (`:663`) | `test_canonical_enrich.py:654, :715, :725, :814, :820` |
| Go result validation (`visioncanonical/enrich.go:72, :200`) | `CallEnrich` | `visioncanonical/enrich_test.go` |
| Vendored `_adjudicate_candidate` (`artifact_enrichment.py:1047`) | `adjudicate_abstain_candidates` (`:1208`), `adjudicate_decisions_for_eval` (`:1263`) | not changed; wrapped |
| Vendored chat adapter `_exceptions` / `_exceptions_async` (`chat_model.py:590, :609`) | every chat call of the sidecar (all modes) | the change only records facts; no behaviour change (§4.2) |
| `handleForkEnrichment` (`fork_enrichment.go:77`) | `handleAndExecute` (`ingestion_service.go:557`) | `fork_enrichment_test.go` |
| `ResolveMarker` (`enrichment_marker.go:138`) | `sweepForkEnrichmentMarkers` (`fork_enrichment.go:274`) | 20 tests [read: CodeGraph list] |

Writers of enrichment row state (every one is reached by the new guards, §9): `Create`/`rearmRow`/`supersede`,
`PublishUnpublished`, `Claim`, `Finish`, `SweepRow`, purge (`purge.go:149`, delete only).

Writers of `document.artifact_enrichment_version` [explorer, spot-checked at `forkindex/enrichment.go:554-578`
and `enrichment.go:389`]: the gateway route W8 is the only writer of a non-empty value, and it writes only the
row's expected version while the document is current. The only clear is the parse reset
(`ingestion_task_service.go:345`). The fork's `begin2parse` is not on the lab path.

## 2. Facts that decided the design

1. **The health probe is not usable for the shared runtime** [explorer, `ragflow_p1/docker/jina_runtime/server.py`]:
   - On CUDA OOM the server moves the model to CPU and reruns (`:295-300`). `RUNTIME_FAULT` is set only when the
     move back fails (`:304`), so `/health` stays 200 in RC-154's state.
   - The handlers are `async def` and encode on the event loop with one worker (`:372, :492`). `/health` queues
     behind a running encode. A probe would wait as long as the stuck encode and add a request.
   - The VLM is a paid cloud endpoint; a real-request probe costs money.
2. **The lab's embedding and vision client raises typed errors** [read `vendor/rag/llm/huggingface_retrieval_runtime.py:136-142`;
   obs: 26 of 27 lab datasets use `jinaai/jina-embeddings-v4@...@HuggingFace`]: `requests.post(..., timeout=120)`
   then `raise_for_status()`. A timeout is `requests.exceptions.Timeout`; a 4xx or 5xx is `requests.HTTPError`
   with `response.status_code`. Other embedding classes use `ModelException(retryable=bool)`
   (`embedding_model.py:70-74`) or a bare `Exception` (`:1061`).
3. **Vision GROUP writing makes no runtime call** [read `artifact_enrichment.py:1718-1737, :1803`]: it pools stored
   late vectors locally. The runtime is called by the ordinary GROUP writer (one title encode without retry and
   one content batch with 3 attempts per group, `task_executor.py:2375, :2386`) and by the heading-prefix
   re-embed.
4. **The chat adapter classifies by keywords** [read `chat_model.py:450-471`]: `_classify_error` scans the message
   text, and the `**ERROR**` reply is a string. Neither may carry a cause code. The structured facts exist one
   level lower: the SDK exception's status code, and `ProviderReplyError.code` (`:74-83`).
5. **The 26 `exhausted` rows are genuinely unenriched for their expected version** [obs]: for all 26, the stored
   stamp differs from the row's `expected_version`; the generation is current, the parse COMPLETED, the document
   done. The 30 done rows have stamp = expected. The 7 lane rows are `capped` with stamp ≠ expected. So
   reconciliation (Q11) does not explain the 26; they need a re-run (Q5 closed).
6. **GROUP points are not retrieved as units; the member stamp only drives the hover panel** [explorer,
   `vendor/rag/nlp/search.py:581, :1223, :1265-1321, :2728`]. Not re-read by me; unit U0 verifies it before the
   deferral in §8 is relied on.
7. **Heading prefix is not reachable in the lab** [obs]: 0 datasets and 0 documents carry
   `artifact_heading_prefix_enabled`; plan mode refuses the flag (old design Q10, `design.md:554-564`).
8. **One ingestor container runs in the lab** [obs]. The design still assumes several.

## 3. Row state machine

All row writes happen under the document's run lease (`HoldRunLease`), as today. The verdict is the row's
`chunk_ids` JSON.

### 3.1 Before (today) [read]

| State | Row | Entered by | Left by |
|---|---|---|---|
| queued, unpublished | 0, `published:false` | `Create`, `rearmRow` | `PublishUnpublished` (parse run, sweep, marker) → queued or abandoned |
| queued | 0, `published:true` | `PublishUnpublished`, `SweepRow` re-queue | `Claim` → claimed / abandoned; stale re-send |
| claimed | 0.01 | `Claim` (also re-claims a 0.01 row, uncounted) | `Finish`; `SweepRow` stale-claimed after `EnrichBudget` + 15 min |
| done | 1 | `Finish` | marker `rearmRow` |
| retryable | -1 | `Finish` (every setup, child, backend error) | `SweepRow` at the next 30 s pass, `retry_count + 1`; `exhausted` at 3 |
| exhausted | -1 | `SweepRow` | never (new generation or different version only) |
| lane | -1, lane `capped` / `error` / `unresolvable_model` | `Finish` | `capped`: `SweepRow` on a cap raise; others never |
| refused, abandoned, superseded | -1 | `Finish`, `Claim`, `SweepRow`, `supersede` | `superseded`: marker `rearmRow`; others never |

### 3.2 After

| State | Row | Entered by (writer) | Left by (writer) |
|---|---|---|---|
| queued, unpublished | 0, `published:false` | `Create`, `rearmRow`, `SweepRow` re-arm | `PublishUnpublished` |
| queued | 0, `published:true` | `PublishUnpublished`; `SweepRow` release of a waiting row; handler shutdown hand-back | `Claim` |
| claimed | 0.01, `executions = n` | `Claim` (`executions + 1` in the same UPDATE) | `Finish`; `Claim` or `SweepRow` when no terminal write followed (→ waiting, class `interrupted`) |
| done | 1 | `Finish`; `Claim` and `SweepRow` reconcile (stamp = expected) | marker `rearmRow` |
| **waiting** | -1, cause `waiting`, with `class` (`unavailable` or `interrupted`), `resource`, `failed_seconds`, `last_end` | `Finish`; `Claim` (resource gate, or interrupted predecessor); `SweepRow` (stale claimed) | `SweepRow` when due (§5) → queued; marker never |
| **failed** | -1, cause `failed`, with `code` and `fingerprint` | `Finish` | `SweepRow` when the live fingerprint differs → queued unpublished; marker `rearmRow` |
| refused | -1, cause `refused`, with `fingerprint` | `Finish` | same two as failed |
| lane | -1, lane `capped` or `unresolvable_model` | `Finish` | `capped`: cap raise (unchanged); marker `rearmRow` |
| abandoned, superseded | -1 | `Claim`, `PublishUnpublished`, `SweepRow`, `supersede` | marker `rearmRow` |

Removed: `retryable`, `exhausted`, lane `error`. A lane error becomes `waiting` (resource `vlm`) or `failed`
(§4.3). The verdict gains `executions`, `class`, `resource`, `failed_seconds`, `last_end`, `epoch`, `code`,
`fingerprint`.

Leases: unchanged. `Claim`, `Finish`, `SweepRow`, `Create` and `PublishUnpublished` run under the document's run
lease. The resource record (§5.2) is written by compare-and-set in the same database transaction as the row
write that causes it; it needs no extra lease.

## 4. Failure classification (Q1, Q4)

### 4.1 Principle

The class comes from **where** a failure happened and from **protocol facts**, not from its message:

- A failure that escapes a call to an external resource belongs to that resource.
  - If the resource answered with an HTTP status in 400-499 other than 408 and 429, it rejected this request:
    **deterministic** (HTTP semantics: the request must change).
  - Anything else (no answer, timeout, connection error, 5xx, 408, 429, or an error without a status):
    **unavailable**. A deterministic error mistaken for unavailable only waits (§5); it never loops fast and
    never blocks other documents for long (§5.3).
- A failure outside every resource call is computation on fixed inputs: **deterministic**.
- A run that left no terminal write (crash, lost lease, failed terminal write) is **interrupted**.

So no resource outage is labelled deterministic unless the resource itself answered 4xx; a run that dies
without a code or at its deadline is treated as interrupted, not as deterministic (§4.3). The earlier idea
"a failure that repeats is deterministic" is rejected: an outage repeats identically.

### 4.2 Child → Go codes

The child reports a process failure as the last stderr line `canonical: <code>` (`canonical.py:533`). New codes,
inside the existing grammar `[a-z_]{1,64}`:

| Code | Raised by | Meaning |
|---|---|---|
| `resource_unavailable_<r>` | a lab boundary wrapper around the resource call | unavailable |
| `resource_rejected_<r>` | the same wrapper, status 4xx except 408/429 | deterministic |

`<r>` is one of `embedding`, `vision`, `vlm`, `store`, `objects`. The wrappers are lab code (`canonical_enrich.py`
installs them, as it installs its other adapters at `:650-665`):

- `embedding`, `vision`: the boundary is the model bundle class, not the object a bind returns.
  `_bind_embedding_model` itself calls `encode(["ok"])` inside its own `try` (`task_handler.py:435-436`) [read],
  and `resolve_vision_runtime` builds its bundle in the executor's namespace (`task_executor.py:489`) [read].
  The lab replaces the name `LLMBundle` in both namespaces with a wrapper class whose network methods
  (`encode`, `encode_queries`, the vision encode methods) are the boundary; the resource follows the bundle's
  model type. Pooling methods are local (fact 3) and are not wrapped.
- `store`: the gateway client `EnrichGateway._answer` for a 502 from the gateway (Go also has `call.Backend`).
- `objects`: `EnrichStorage.get` / `obj_exist` / `put`.
- `vlm`: see below; a VLM failure does not end the process.

One lab function reads the facts from the exception chain (`__cause__` / `__context__`), by type and attribute
only: `requests.HTTPError.response.status_code`, `requests` `Timeout` / `ConnectionError`, builtin
`TimeoutError` / `ConnectionError`, the OpenAI SDK's `APIStatusError.status_code` and `APIConnectionError`,
`ProviderReplyError.code`, `ModelException.retryable`. No message is read.

The embedding batch retry (`task_executor.py:2386`) stays; the wrapper sits outside it, so the code is raised
after the fork's own attempts. The wrapper sets "fail fast": the first resource failure ends the run.

VLM lane. The fork's lane turns every failure into the reply string `**ERROR**` and then into the decision
`error` (`artifact_enrichment.py:1082-1093`). The cause must be captured below that:

- Vendored change (fork code, reported in §14): `_exceptions` and `_exceptions_async` (`chat_model.py:590, :609`)
  record the failing exception's facts (status code or "no status") in a context variable when they give up.
  Nothing else changes there; the keyword classifier keeps deciding the adapter's own retries.
- Lab `bounded_adjudicator` clears the variable before the fork's adjudicator and reads it after an `error`
  decision. An `error` with recorded facts is `unavailable` or `rejected` by §4.1. An `error` without facts
  (unreadable crop, local exception, refused call) is `local`.
- The result's `stats.vlm` gains two integers: `errors_unavailable` and `errors_rejected`
  (`errors − both` = local).
- The result's `stats` gains `uses`: per resource, the number of calls the wrappers saw **succeed**
  (`embedding`, `vision`, `vlm`, `objects`). §5 needs it: a run that never called a resource is no evidence
  that the resource works. Go counts `store` itself (forwards the gateway completed).
- Both additions change the strict key sets on both sides (`STAT_KEYS`, `VLM_STAT_KEYS`,
  `visioncanonical/enrich.go:200`); one golden file is tested by both (§12, G0).

### 4.3 Go mapping (`ClassifyEnrichment`)

Order as today (lease first, then refusal, then process result). "waiting(r)" means cause `waiting`, class
`unavailable`, resource `r`.

| Input (structured) | Today | After |
|---|---|---|
| lease ended | nil (nack) | nil; a shutdown with the lease still held hands the row back to queued (§6) |
| `ErrChildTooLarge` | refused | refused (unchanged) |
| setup error from a backend read (profile, document config, tenant defaults, inventory, recorded settings, Qdrant scroll or collection check, collection lock) | retryable | waiting(`store`): each site wraps its error in a typed `ResourceError{Resource}`; `errors.As` decides |
| setup error from validation (no fork profile, model resolved to another ref, object outside the bucket, VLM flags disagree, vision settings unrecorded, no enrichment sidecar) | retryable | failed, code = a fixed identifier per site (typed `SetupError{Code}`) |
| settings generation changed (`checkSettingsGeneration`) | retryable | queued again at once with the live generation: the input changed by definition, and each re-queue needs a new change |
| child admission ended by the context | retryable | interrupted |
| gateway refusal | refused | refused |
| child code `document_stale` | abandoned | abandoned |
| `call.Backend != ""` (with or without a child error) | retryable | waiting(`store`) |
| child code `resource_unavailable_<r>` | retryable | waiting(`r`) |
| child code `resource_rejected_<r>` | retryable | failed, code as reported |
| any other boundary code, `missing_dependency:*`, `runtime_failure:*` | retryable | failed, code as reported |
| child OOM-killed, not proven alone (`admission.go:680-691`) | retryable | waiting(`memory`): the admission's observation is the structured signal |
| child killed by the deadline, or dead without a code | retryable | waiting, class `interrupted`, cost = the run's duration: a slow runtime (RC-154's CPU fallback) reaches the deadline without any error, so this is never terminal |
| child output over a transport limit (`ErrLimit`) | retryable | failed, code `limit` |
| stamp mismatch | refused | refused |
| outcome `lane_failed`, `errors_unavailable > 0` | lane `error` | waiting(`vlm`) |
| outcome `lane_failed`, `errors_rejected > 0` or local errors | lane `error` | failed, code `lane_rejected` / `lane_local` |
| outcome `lane_failed`, capped / unresolvable model | lane | lane (unchanged) |
| outcome `lease_lost` while Go's lease is held, or an unknown outcome | retryable | failed, code `outcome` |

Rejected alternatives: mapping exception class names from `runtime_failure:<Class>:<module>` (a wordlist of
class names); reading the adapter's `LLMErrorCode` (derived from keywords); a single "transient" class without
a resource (the pacing in §5 needs the resource).

## 5. Pacing: equal-time yield, no probe, no cap (Q2)

### 5.1 Principle

*A consumer whose work on a shared resource fails gives the resource back at least the time its failures took.*
The only inputs are measured durations. There is no constant.

`due(last_end, failed_seconds) = now ≥ last_end + failed_seconds`, applied at two scopes:

- **Row**: `failed_seconds` is the sum of the durations of the row's executions that ended `waiting`, since its
  last done or re-arm. After k failures of length d the next wait is k·d, so attempts thin out without a bound
  on their number, and a row is never stranded.
- **Resource**: while a resource has an unresolved failure, at most one row that needs it runs (the trial), and
  the next trial is due by the same function over the resource's own sum.

Estimate for RC-154's shape (4 books; assumed: each failing trial lasts about 3 minutes, which is one title
encode or one batch with its three 60 s attempts): over 11 hours about 20 trial runs in total, each ending at its first failed request, against the observed 53-63 full runs per book.
After the outage ends, recovery waits at most as long as the failures have cost so far.

### 5.2 Resource record

A Go-owned table `fork_resource_hold` (no Peewee model, as `fork_enrichment_decision`): `resource` (primary key:
for a model endpoint the `host:port` of its configured base URL alone, so embedding and vision on one runtime
are one resource; for the others the kind: `store`, `objects`, `memory`), `open`, `epoch`, `failed_seconds`, `last_end`, `trial_row`.

- `epoch` counts runs that **used** the resource successfully (`uses[r] > 0`, no failure on `r`), whether the
  hold was open or closed: evidence that the resource works.
- Writers: `Finish` (open, add cost, close, epoch), `SweepRow` (take the trial slot at release). All by
  compare-and-set inside the row write's transaction.
- `trial_row` is never trusted alone: a release reads the trial row and treats the slot as free unless that
  row exists and is queued or claimed. Purge (deletes rows) and `supersede` (ends rows) therefore need not
  write the record, and cannot strand it.

### 5.3 Rules

1. **A run ends `waiting(r)` with duration d** (`Finish`): row `failed_seconds += d`, `last_end = now`.
   - If no run was done on `r` since this row's previous failure (`row.epoch == hold.epoch`, or the row's first
     failure): outage evidence. The hold opens (or stays open), `hold.failed_seconds += d`, `hold.last_end = now`.
   - Otherwise another document succeeded on `r` in between: the failure is this row's. The hold is not touched;
     the row keeps its own pacing. One document cannot keep the resource closed for the others.
   - `row.epoch = hold.epoch`.
2. **Claim gate.** A row declares its resources before the run: `store`, `memory`, the embedding endpoint, the
   vision endpoint when `VisionForDoc`, the VLM endpoint when `VLMModel` is set. If any has an open hold and the
   row is not its trial, `Claim` writes the row `waiting(r)` with no execution and no cost, and the handler
   **acks** (a nack would burn `MaxDeliver`). Over-holding a document that would not have called the resource
   only delays it.
3. **Release** (`SweepRow`, new candidate kind `waiting`): a waiting row is re-queued and published when its own
   `due` holds and, for each declared resource, either the hold is closed, or the hold is open, has no trial,
   its `due` holds, and this row has the smallest `failed_seconds` among the candidates of the pass (it becomes
   `trial_row`).
4. **Trial end** (`Finish`): a run that used `r` successfully and did not fail on it → the hold closes,
   `epoch + 1`, `failed_seconds = 0`. `waiting(r)` → rule 1. Any other end proves nothing about `r` (failed,
   refused, abandoned, lane, or done without a call to `r`, such as a vision document, fact 3): the slot is
   freed, no cost added, the next trial may start at once; that row has left the waiting set, so this
   terminates.
5. **Interrupted** runs (no terminal write): the next `Claim` of a 0.01 row, or the sweep's stale-claimed rule,
   writes `waiting`, class `interrupted`, resource `ingestor`, cost = time since the row's `begin_at` (an upper
   bound: it includes downtime). Row scope only; no hold. A graceful shutdown is not an interruption (§6).

Termination, per re-entry path:

| Path | Why it cannot loop fast |
|---|---|
| resource failure | rules 1-4: one trial per resource, yield grows with every failure |
| deterministic failure | terminal; one re-run per code change or user marker (§7) |
| crash, lost lease, failed terminal write, stale claimed row | rule 5: each interrupted run adds its occupied time to the row's wait |
| broker redelivery of one message | reaches `Claim`, which counts it and applies rule 5 or the gate; `MaxDeliver: 16` is no longer the only bound |
| settings changed | needs a new settings write each time |
| cap raise | unchanged: needs a configured cap above the cap used |
| stale queued re-send | not an execution; unchanged |

### 5.4 Rejected alternatives

- **Health probe as the gate** (the brief's example): fact 1. It is green in the failing state and competes for
  the single request slot. It can be added later as an extra "not before" condition if the runtime gains a
  truthful health route (fork step, §14); it cannot be the pacing.
- **Minimal real request as probe** (`encode(["ok"])`): a tiny encode can succeed where a real batch runs out of
  memory, so the probe passes, the trial fails, and the cycle repeats every pass.
- **Age threshold growing with `retry_count`**: needs a base delay and a factor, both magic numbers.
- **Keep the cap of 3**: a numeric cap; it also strands rows (L3) and burnt 26 rows on a deterministic error.
  The old design gives no reason for the value (`design.md:499`) [explorer].
- **Resource-scope pacing only**: one document with a misattributed deterministic failure would reopen the hold
  in a loop; hence the row scope and the epoch rule.

## 6. Execution counting across redelivery (Q8, L5)

- `Claim` is the only start of a run. Its UPDATE writes `executions + 1` in the verdict together with 0.01 and
  `begin_at`. The column `retry_count` is written by `Claim` as `executions − 1` and reset by `rearmRow`; the
  sweep no longer writes it.
- A 0.01 row at `Claim` means the previous execution left no terminal write: rule 5 applies instead of a silent
  resume. This replaces old pin P60 (resume, `retry_count` unchanged).
- **Shutdown hand-back (unverified, U2 checks it first).** Intent: when the ingestor stops while the run lease
  is still held, the handler writes the row back to queued (`published:true`) before it releases the lease, so
  a deploy costs nothing. Not verified: `stopActiveLeases` marks the broker lease abandoned and `nackHandle`
  then returns early (`ingestion_service.go:668-676, :715-727`) [read]; whether the run lease is still held and
  the database still writable at that point was not traced. If it is not, a deploy is an interruption and
  in-flight rows wait their elapsed time (risk 1). A lost lease or a crash cannot write and is caught by rule 5.
- **Failed terminal write.** The handler nacks as today. The redelivery reaches `Claim`: reconciliation first
  (§7.3), else rule 5.
- The stale rule (`EnrichmentStaleAfter`) stays as the detector for a claimed row whose message is spent; its
  outcome changes from "retry up to 3, then exhausted" to rule 5.

## 7. Recovery at the same expected version (Q3, Q10, Q11)

### 7.1 Fingerprint re-arm (actor: the row sweep, under the run lease)

A `failed` or `refused` row stores a fingerprint of the code that produced it: the sidecar's
`Provenance.ManifestSHA256` and `ForkCommit` (`runner.go:181`) and a digest of the ingestor executable, computed
once at start. New sweep kind `failed`: a row whose fingerprint differs from the live one is re-armed (queued,
unpublished, `executions` kept) once. If it fails again under the new code it is terminal again with the new
fingerprint. One execution per failed row per code change. Exception: a `refused` row from `ErrChildTooLarge`
is not re-armed by the fingerprint. Its cause is the cgroup limit, not the code, and a re-run would start a
child already proven too large; the marker re-arms it.

A deploy re-arms every failed row of current documents in the sweep's existing batches. They run like a batch of
fresh parses; if the resource is down, §5 takes over after the first failure.

### 7.2 Marker re-arm (actor: the marker pass)

`rearmRow` re-arms every **terminal** row: 1, and -1 with any cause except `waiting`. Today it re-arms only done
and superseded rows.

- Why the change: `s6_backfill_marker_design.md:162-164` kept failed rows as no-ops "so a config round trip
  never re-runs a failed row or spends VLM calls" [explorer]. That left the operator no handle short of a
  re-parse (L3). A marker is written only by a user's configuration write (`fork_document_update.go:526`,
  `fork_vision_settings.go:494`), is consumed by one pass, and so buys exactly one execution. VLM answers are
  reused through the decision store.
- A waiting row is not re-armed: a configuration write must not bypass the yield.
- `TestEnrichmentMarkerLeavesAFailedRow` (`enrichment_marker_test.go:552-579`) is replaced.

### 7.3 Stamp reconciliation

W8 is the only writer of a non-empty stamp; it writes the row's expected version, only while the document is
current, after the fork's last write step; a re-parse clears it (§1). So *stamp = expected on the row's current
generation* means the enrichment is complete.

- `Claim`: before taking the row, if the live document is current and its version equals the row's expected
  version, write done ("reconciled") and report a duplicate. No run.
- `SweepRow`: the existing case `live.Version == v.ExpectedVersion` (`enrichment.go:650`) writes done instead of
  -1 `superseded`. One outcome for one fact. It applies to every candidate kind.
- The handler needs no extra step: after a failed `Finish` the redelivery reconciles at `Claim`.

### 7.4 Existing rows (data migration, not a shim)

The `--migrate` step rewrites the verdict of enrichment rows by decoding and re-encoding it in Go (no SQL string
replace): -1 `retryable` or `exhausted` → `failed`, code `legacy`, empty fingerprint; lane `error` → the same.
The code then knows no legacy cause. The sweep re-arms them through §7.1 (an empty fingerprint differs from any
live one). Lab today [obs]: 26 `exhausted` rows are re-run; 30 done and 7 `capped` rows are untouched.

## 8. GROUP completeness, partial state, resume (Q6, Q9)

- **Completeness** of one GROUP: the parent point exists in its collection with the current member list; every
  member carries `artifact_group_id` = the parent and its ordinal; for a vision GROUP the text twin is absent.
  Completeness of the document adds: no stale GROUP point and no stale member stamp (the two GC steps), then the
  version stamp.
- **Decision: restart, no resume, no cleanup in this unit.**
  - The fork's run is idempotent: the group id is a hash of the ordered members, inserts are upserts, stamps are
    merges, GC removes what is not in the keep set (old design §3.3). Every re-run rewrites each parent before
    its members, so the gateway's attempt-local rule (`forkindex/enrichment.go:338`) is met without an admission
    change. Q9 needs no decision while resume is deferred.
  - Query-side effect of a partial GROUP (fact 6, to be verified in U0): none on ranking or membership. A stamped
    member shows the group panel, an unstamped one does not.
  - Under §5 the cost of a restart is paid once per trial, and a trial ends at its first failed request.
- **Cleanup on a terminal failure** is rejected: it would be a second writer of GROUP state in Go, and a `failed`
  row is re-run on the next code change or marker anyway.
- **Resume is deferred**, not rejected. It is what removes the remaining repeated encodes (a held VLM row
  re-encodes every ordinary GROUP per trial) and the `deadline` case. It needs the completeness check above in
  the fork's writers and a gateway rule that admits a member stamp for a parent verified complete in Qdrant.
  Recorded as a follow-up unit; it is fork code and goes with the production steps (§14, P6).

## 9. New guards and every writer they reach

| Guard | Writers reached | In scope |
|---|---|---|
| Resource gate in `Claim` | every publisher whose message reaches `Claim`: first publish after the parse (`publishPendingEnrichment`), marker (`queueSource`), sweep (unpublished, waiting release, fingerprint re-arm, cap raise, stale re-send) | all; one gate, in `Claim` |
| Interrupted rule in `Claim` / stale sweep | broker redelivery, sweep stale-claimed | all |
| Reconcile in `Claim` and `SweepRow` | all of the above | all |
| `executions` in `Claim` | the handler only | yes |
| Verdict causes (`sweepKinds` LIKE patterns over compact JSON) | `writeTerminal`, `Create`, `rearmRow`, `PublishUnpublished`, `SweepRow`, the migration | all; a pin fixes the encoded field order |
| Result key set (`errors_unavailable`, `errors_rejected`) | `serialize_enrich_result`, `dry_run` result, Go validation | all; golden G0 |
| `fork_resource_hold` writes | `Finish`, `SweepRow` | all. Purge and `supersede` end or delete a trial row without writing the record; the liveness check in §5.2 covers both |

Not reached, with evidence: the range ledger readers and the purge candidates filter on other task types
(`enrichment.go:25-28`); purge deletes rows by document and does not read causes (`purge.go:149`). The visual
graph rows (`visual_graph`, `visual_graph_due`) have their own sweep (`fork_visual_graph.go:103`) and are out of
scope.

## 10. Scope: L1-L6

| Defect | Decision | Where | Evidence for a deferral |
|---|---|---|---|
| L1 deterministic errors labelled retryable | **in** | §4 | — |
| L2 no back-off or health hold | **in** | §5 | — |
| L3 no same-version recovery | **in** | §7.1, §7.2, §7.4 | — |
| L4 lane `error` never retried, cause mixed | **in** | §4.2 (VLM), §4.3 | — |
| L5 executions uncounted | **in** | §5.3 rule 5, §6 | — |
| L6 heading-prefix refusal (W10) | **deferred** | follow-up: admit W10 (old design Q10) | 0 datasets and 0 documents enable the flag [obs]; plan mode refuses it (`design.md:554-564`). Under this design a W10 refusal is `refused` with a fingerprint, so the slice that admits W10 re-runs those rows by itself |
| RC-155 / Q7 VRAM after an OCR-heavy parse | **deferred** (measurement) | U5 live check takes one `nvidia-smi` reading after a run | no lab process held CUDA memory at the idle probe (enumeration B.1) |
| Marker attempt cap (`MaxEnrichmentRetries` in `ResolveMarker`) | **deferred**, constant renamed to the marker (`EnrichmentMarkerAttempts`), behaviour unchanged | register note | a marker attempt runs plan mode, which admits no model endpoint (`canonical_bootstrap.py:67-69`), so it cannot load the shared runtime. It is still a numeric cap and drops a backfill silently: recorded as a known gap |
| GROUP resume (Q6, Q9) | **deferred** | §8 | fact 6; idempotent re-run |

## 11. Answers to Q1-Q11

| Q | Answer | Rejected |
|---|---|---|
| Q1 | Three classes from the call boundary and HTTP status facts; codes `resource_unavailable_<r>` / `resource_rejected_<r>`; VLM facts captured in the chat adapter (§4) | class-name lists; `LLMErrorCode`; "repeats = deterministic" |
| Q2 | Equal-time yield at row and resource scope, one trial per resource (§5) | health probe, minimal-request probe, growing age threshold, the cap |
| Q3 | Yes for both actors: the sweep on a code change, the marker on a user write (§7.1, §7.2) | leaving failed rows to a re-parse |
| Q4 | A lane error from an unavailable VLM is a waiting row on resource `vlm`; a rejected or local one is `failed` (§4.3) | re-queueing every lane error |
| Q5 | Done [obs]: all 26 have stamp ≠ expected on the current generation; they are unenriched and are re-run (§7.4) | — |
| Q6 | Not in this unit; completeness defined (§8) | skip by parent existence |
| Q7 | Deferred to one measurement in U5 | — |
| Q8 | `executions` counted in `Claim`; interrupted runs are classified, not resumed silently (§6) | counting in the sweep; relying on `MaxDeliver` |
| Q9 | No admission change while runs restart; partial state has no retrieval effect (§8) | cleanup on failure |
| Q10 | The row sweep (fingerprint) and the marker pass, both under the document's run lease (§7) | an operator CLI (dropped before, old design `:50-64`) |
| Q11 | `Claim` and `SweepRow` finish the row as done when stamp = expected on the current generation (§7.3) | `superseded` for that case |

## 12. Units

| Unit | Job | Input | Output | Failure state | Depends on |
|---|---|---|---|---|---|
| G0 | Wire golden: the new stderr codes and the `stats.vlm` key set | §4.2 | one golden file under `vision_sidecar/`, read by a Go test and a Python test | golden disagrees with either side: stop, no code unit starts | — |
| U0 | Verify fact 6 (GROUP exclusion and stamp readers) by reading `search.py` and one lab retrieval on a document with groups | §2 fact 6 | a note in this directory | if a reader collapses by the member stamp: §8 is reopened before U3 merges | — |
| U1 | Sidecar: boundary wrappers, facts function, `bounded_adjudicator` cause, result keys; vendored chat-adapter capture | G0 | sidecar diff, manifest update, host pytest on named files, pyright, `vendor_tool.py verify` | a mode other than enrich changes behaviour (the capture is shared): revert the vendored hunk, keep VLM as `local` | G0 |
| U2 | Go: typed setup errors, `ClassifyEnrichment` mapping, verdict fields, `Claim` (count, interrupted, reconcile), `Finish`, shutdown hand-back, result validation | G0 | Go diff in `forkrun`, `visioncanonical`, `service` | partial: classification without the pacing is not deployable (waiting rows would never leave); U2 merges only with U3 | G0 |
| U3 | Go: `fork_resource_hold`, claim gate, sweep kinds `waiting` and release, removal of the cap and of `exhausted` from the row sweep | U2's verdict fields | Go diff, migration of the table | compare-and-set loses under contention: the pass leaves the row for the next pass (no partial write) | U2 |
| U4 | Go: fingerprint, sweep kind `failed`, `rearmRow` widening, verdict data migration | U2's verdict fields | Go diff, `--migrate` step | migration fails on a row: the row is logged and left; the sweep ignores an undecodable verdict as today (`sweepEligible`) | U2 |
| U5 | Deploy and live check | U1-U4 merged | ledger entry, register update | see below | U1-U4 |

U1 and U2 are written in parallel after G0, U3 and U4 after U2, each in its own worktree. **Nothing merges
alone**: the sidecar is bind-mounted live from the main checkout, so U1's result keys would fail the running
binary's strict validation, and the vendored `chat_model.py` hunk is byte drift for the running API workers.
U1-U4 land as one merge inside the U5 window, with the ingestor stopped.

U5 notes: stop the ingestor before the sidecar files change (bind mount; the strict key set would fail a
running old binary); one `--migrate` with the app stopped (new table); recreate api, ingestor and admin
(manifest change). Live check: the 26 rows re-run and end done or with a classified cause; one forced outage
with the chat stub or a closed egress port shows a waiting row, one trial, and release after recovery; no
`byte drift|traceback|panic`; one retrieval per test dataset; one `nvidia-smi` reading after a run (Q7).

## 13. Pins (shape × path; a mutant per pin)

Paths: C = `ClassifyEnrichment`, K = `Claim`, F = `Finish`, S = `SweepRow`/`SweepCandidates`, M = marker,
P = Python sidecar, H = handler. **I** = integration tier (real MySQL and NATS, `-tags integration`).

| # | Input shape | Path | Expected | Mutant that must fail it |
|---|---|---|---|---|
| 1 | `requests` timeout escaping `encode` in a GROUP write | P | stderr `resource_unavailable_embedding` | wrapper removed → `runtime_failure:*` |
| 1b | the same inside `_bind_embedding_model`'s `encode(["ok"])`, and in a vision bundle call | P | `resource_unavailable_embedding` / `_vision` | wrapper applied to the bind's return value only |
| 1c | successful calls | P | `stats.uses` counts them per resource; a vision-only run reports `embedding: 0` | counter incremented before the call |
| 2 | `HTTPError` 503 / 429 / 408 | P | `resource_unavailable_embedding` | 4xx rule widened to all 4xx |
| 3 | `HTTPError` 400 / 401 / 404 | P | `resource_rejected_embedding` | status rule removed |
| 4 | bare `Exception` escaping `encode` | P | `resource_unavailable_embedding` | default flipped to rejected |
| 5 | `KeyError` in discovery (no resource call) | P | `runtime_failure:KeyError:<module>` | wrapper around the whole handler |
| 6 | error text containing "401" on a timeout | P | `resource_unavailable_*` | any read of the message |
| 7 | VLM gives up with SDK status 500 / connection error | P | `errors_unavailable = 1` | context variable not read |
| 8 | VLM gives up with status 401 | P | `errors_rejected = 1` | — same, inverted rule |
| 9 | unreadable crop, refused call | P | `errors = 1`, both new counters 0; a capped lane keeps `errors = 0` | counters incremented on refusal |
| 10 | golden result and code list | P + Go | both sides accept the golden, refuse one key more or less | key added on one side |
| 11 | each row of §4.3 | C | cause, class, resource, code as in the table | one mapping swapped per row |
| 12 | backend read error vs validation error at setup | C | waiting(`store`) vs failed | `errors.As` replaced by a default |
| 13 | first claim; re-claim after a terminal | K | `executions` 1; duplicate | increment moved to the sweep |
| 14 | claim of a 0.01 row | K | waiting, class `interrupted`, cost = now − `begin_at`; acked | silent resume kept |
| 15 | claim with stamp = expected, current | K, S | done "reconciled", no run | S still writes `superseded` |
| 16 | claim while a declared resource is held, row not the trial | K, H | waiting(r), `executions` unchanged, message acked | nack instead of ack |
| 17 | `Finish` waiting(r), first failure / same epoch | F | hold open, both sums += d | hold sum not added |
| 18 | `Finish` waiting(r), epoch advanced since the row's last failure | F | hold untouched, row sum += d | epoch comparison removed |
| 19 | waiting row before / after its due time | S | left / re-queued | `due` ignores `failed_seconds` |
| 20 | two due waiting rows, open hold, no trial | S | exactly one re-queued, the smaller sum | trial slot not taken |
| 21 | trial ends done with `uses[r] > 0` / done with `uses[r] = 0` / waiting / failed | F | close + epoch + 1 / slot freed, hold stays open / stay open + cost / slot freed, no cost | close on any done |
| 21b | trial row purged or superseded | S | slot treated as free at the next release | `trial_row` trusted without the row read |
| 21c | child at the deadline or dead without a code | C | waiting, class `interrupted` | mapped to failed |
| 22 | hold closed, many waiting rows | S | all due rows re-queued within the pass batch | — batch bound removed |
| 23 | failed row, fingerprint equal / different | S | left / re-armed once | comparison inverted |
| 24 | marker on failed, refused, lane, abandoned, done, superseded / on waiting, queued, claimed | M | re-armed / left | waiting included |
| 25 | legacy verdicts (`retryable`, `exhausted`, lane `error`) | migration | `failed`, code `legacy`, empty fingerprint; other rows byte-identical | SQL replace touching done rows |
| 26 | encoded verdict | writers | field order and compact form the LIKE patterns expect | field reordered |
| 27 | settings generation changed | C, S | re-queued with the live generation, no cost | treated as failed |
| 28 | cap raise on a capped row | S | unchanged behaviour | — regression guard |
| 29 **I** | handler context cancelled, lease held | H | row back to queued, message nacked, next delivery runs with no wait | hand-back write removed |
| 30 **I** | `Finish` fails after W8 committed, message redelivered | H, K | row done by reconciliation, sidecar not started | reconcile removed from `Claim` |
| 31 **I** | redelivery of one message 3 times against a failing run | H, K | 1 execution, then waiting; no second run before due | gate bypass on redelivery |
| 32 **I** | two ingestors sweep the same held resource | S | one trial | compare-and-set replaced by read-then-write |
| 33 **I** | resource down for N rows, then up | H, K, F, S | executions during the outage follow the yield; all rows done after recovery | resource scope removed |

Before the pins are written, U2-U4 list the claim, finish and sweep input shapes against these rows once more;
a killed mutant proves a pin bites, not that the table is complete.

## 14. Production fork steps (RC-154)

The vendored sidecar is the fork's code. Changes made there by this unit, and the same defects in the fork's own
task executor:

| # | Fork location | Step |
|---|---|---|
| P1 | `rag/llm/chat_model.py` `_exceptions` / `_exceptions_async` | take the lab's facts capture (U1, the one vendored hunk); it changes no behaviour by itself |
| P2 | `rag/svr/task_executor.py:3516-3524` (task-level catch) and `_run_artifact_enrichment` | classify with the same facts function; write the class and resource on the task row instead of only `[Exception]: <text>` |
| P3 | `api/db/services/document_service.py:2074-2165` (`get_docs_needing_enrichment_resweep`, `_resweep_artifact_enrichment`) and `_maybe_queue_artifact_enrichment` (`:1924`) | apply equal-time yield before re-queueing: sum `process_duration` of the document's enrichment task rows that ended unavailable since its last success (each attempt is a new row there); one trial per resource through a Redis key |
| P4 | the same docstring | it says a failed task "is not a hot loop" because retries run at task-duration cadence. RC-154 measured the opposite: a -1 row does not block (skip #2 treats -1 as terminal), the poll runs about every 6 s (`api/ragflow_server.py:57-75`), and 4 books ran 53-63 attempts each in about 11 h [explorer; register `:3229`] |
| P5 | `rag/svr/task_executor.py:2386` (`batch_encode_with_retry`) | do not retry a rejected (4xx) batch; today every exception is retried twice |
| P6 | `artifact_enrichment.py` GROUP writers | resume by completeness (§8); design in a later unit, fork and lab together |
| P7 | `docker/jina_runtime/server.py` | `/health` is 200 after an OOM-to-CPU fallback and cannot answer during an encode (`:295-304, :355, :372`). Belongs with RC-155; a truthful health route would allow an extra gate later |

The lab is the only writer of the bug register; the register entry for RC-154 gets these steps when U5 lands.

## 15. Open risks

1. **Interrupted cost is an upper bound.** After a crash (and after a deploy, if the shutdown hand-back of §6
   turns out not to be possible) the row waits as long as it had been claimed, downtime included. Safe, but a long run that crashes late waits long. A row heartbeat would measure it exactly; it
   conflicts with the stale rule, which relies on no write during a run.
2. **Recovery latency after a long outage** is up to the accumulated failure time (about an hour after RC-154's
   11 h). A user marker does not shorten it by design.
3. **A local lane error may be non-deterministic** (a malformed model reply). It ends `failed` and waits for a
   code change or a marker. Whether `_parse_adjudication` returns `error` or `abstain` for it was not traced.
4. **Fact 6 is unverified by me** (U0). If a reader collapses by member stamp, a partial GROUP changes results
   and §8's "no cleanup" is reopened.
5. **The facts function names SDK types.** It is a type list, not a wordlist, and the default for an unknown
   type inside a resource call is `unavailable`; a new SDK error type therefore degrades to waiting, never to a
   wrong terminal state.
6. **Fail-fast changes the fork's run** for an ordinary-GROUP failure only in that the wrapper raises a typed
   error; the fork already propagates the exception (`task_handler.py:814-821` catches the lane only).
7. **ChildTooLarge** depends on the cgroup limit, not on code: the fingerprint does not re-arm it after a limit
   change. The marker does.
8. **A rejected credential or quota (401, 402, 403) is `failed`**, and is fixed without a code change. Only a
   marker (a configuration write) re-runs those rows; fixing the key alone does not.
9. Re-review is capped at two rounds; anything left after round two is recorded here as binding on U1-U4.

## 16. Decisions for the operator

- **D1 (needed).** Accept equal-time yield as the pacing principle in place of a health probe. The probe was the
  brief's example; §5.4 shows why it cannot gate the shared runtime today. The alternative that keeps a probe
  needs P7 in production first.
- **D2 (needed).** A user's configuration write re-runs a failed row once (§7.2). This reverses the S6 §3a
  decision that a configuration round trip never re-runs a failed row.
- D3 (default taken, say so if not wanted): the marker's attempt cap stays, renamed, as a recorded gap (§10).
