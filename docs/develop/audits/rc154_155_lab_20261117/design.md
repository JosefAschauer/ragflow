# Unit 4 design v2: enrichment failure handling (lab counterpart of RC-154)

2026-11-17. Design only, no code. Branch `spike/go-qdrant-rc1`. Inputs: `enumeration.md` r2 (`1c573d0b9`, defects
L1-L6, questions Q1-Q11), `enumeration_review_r1_sol.md`, register RC-154/RC-155, the earlier design
`audits/vision_critical_path_20261018/artifact_enrichment/design.md` (Q8, Q10, §3.2) and
`s6_backfill_marker_design.md` §3a.

v2 applies the strong reviewer's round 1 (`design_review_r1_astra.md`, `a78e000a4`, SHIP WITH FIXES, F1-F16) and
three coordinator decisions (§10). I checked each finding against the code or the v1 text before applying it;
all sixteen hold. §17 lists how each was resolved.

Claims are marked **[read]** (I read the source), **[obs]** (observed today, lab MySQL SELECT only), or
**[explorer]** (reported by a read-only lookup agent with file:line, not re-read by me).

## 0. Summary

- A failed run gets a class from a **structured cause**, never from text: a resource was unavailable (wait), the
  run is deterministic for its inputs (stop), or the run ended without a usable result (wait, row scope).
- No retry cap. `MaxEnrichmentRetries`, `exhausted` and the marker's attempt cap are removed. A waiting row or
  marker is paced by **equal-time yield**: it may run again only after as much time has passed as its failed
  executions took. Per shared resource, one trial run at a time while an outage is unresolved.
- No health probe. The shared runtime's `/health` does not report RC-154's state and queues behind a running
  encode (§5.4).
- Go observes each resource call of the child through the gateway (begin / ok). That gives the resource in
  flight when a run is killed, and the evidence that a resource works.
- Real executions are counted in `Claim`, the only place a run starts.
- A deterministic failure is re-run when the code that produced it changes, or (decision D2, open) when a user
  writes the configuration. The 26 `exhausted` rows are recovered without a re-parse.
- A row whose document already carries its expected version is done, at claim, at finish and in the sweep.
- GROUP resume and the heading-prefix refusal (L6) are deferred, with reach evidence (§8, §10).

## 1. Impact checked

CodeGraph CLI `callers` for every symbol this design changes; literal sweep for constants (CodeGraph misses the
marker's use of `MaxEnrichmentRetries`).

| Symbol | Non-test callers / referencers | Tests that pin today's behaviour |
|---|---|---|
| `ClassifyEnrichment` (`forkrun/enrich.go:415`) | `runForkEnrichment` (`service/fork_enrichment.go:167`) | `enrich_test.go:111, :261, :448, :465`; `failure_message_test.go:107`; `admission_entries_test.go:865-872` |
| `EnrichmentRows.Claim` (`enrichment.go:415`) | `handleForkEnrichment` (`:115`) | claim tests; old pin P60 (resume, `retry_count` unchanged) |
| `EnrichmentRows.Finish` (`:460`) | `handleForkEnrichment` (`:137`) | `fork_enrichment_test.go:489, :557`; `enrichment_test.go:479, :494` |
| `writeTerminal` (`:257`, `WHERE id = ?` only) | `supersede`, `PublishUnpublished`, `Finish`, `Claim`, `SweepRow` | through the above |
| `SweepRow` (`:623`), `SweepCandidates` (`:518`), `sweepKinds`, `sweepEligible` | `sweepEnrichmentRow` (`:217`), `sweepForkEnrichment` (`:183, :191`) | `enrichment_test.go:375, :445, :490, :570, :729, :775, :828` |
| `Create`, `rearmRow`, `supersede` (`:150, :207, :237`) | `createEnrichmentRow` (`fork_enrichment.go:33`), `queueSource` (`enrichment.go:828`) | `enrichment_marker_test.go:552-579` |
| `PublishUnpublished` (`:290`) | `publishPendingEnrichment` (`:64`), `SweepRow` (`:629`), `queueSource` (`:837`) | `enrichment_test.go:256, :272, :475` |
| `MaxEnrichmentRetries` (`:466`) | `SweepRow` (`:653-671`); `ResolveMarker` (`enrichment_marker.go:175, :180`) | `admission_entries_test.go:851`; `large_source_test.go:329, :356` |
| `EnrichmentExhausted`, `EnrichmentExhaustedRow`, `EnrichmentRetryable`, `LaneError`, `MarkerExhausted` | `enrichment.go:509, :583, :631, :654, :657`; `enrich.go:428-483`; `enrichment_marker.go:176`; `fork_enrichment.go:204, :279` | 30+ assertions [explorer]; no reference under `web/` [explorer] |
| `ResolveMarker`, `dropMarker`, `DueMarkers`, `Queue`, `queueSource` (`enrichment_marker.go:89, :138, :191`; `enrichment.go:754, :801`) | `sweepForkEnrichmentMarkers` (`fork_enrichment.go:260, :274`) | 20 tests (CodeGraph list) |
| `EnrichmentStaleAfter` (`:482`) | `staleRow`, `SweepCandidates`, `SweepRow` | `enrichment_test.go:775, :801` |
| `visioncanonical.FailureCode`, `boundaryCode` (`caller.go:143, :203`) | `ClassifyEnrichment` only (non-test). The regex serves every sidecar mode; the new codes match `[a-z_]{1,64}`, so it does not change | `visioncanonical/enrich_test.go:211-215` |
| Python `failure_code` (`canonical.py:410`) | `main` of canonical, validate, admit, query, probe, answer | `test_canonical.py:538-547` |
| `bounded_adjudicator`, `EnrichRun`, `VLM_STAT_KEYS`, `serialize_enrich_result`, `EnrichGateway`, `EnrichStorage` (`canonical_enrich.py`) | `EnrichRun.install` (`:650-665`) | `test_canonical_enrich.py:654, :715, :725, :814, :820` |
| Go result validation (`visioncanonical/enrich.go:72, :200`) | `CallEnrich` | `visioncanonical/enrich_test.go` |
| Gateway `serveEnrichment` routes, `recordBackend` (`forkindex/enrichment.go:457`, `gateway.go:565`) | every gateway attempt kind calls `recordBackend` (index, enrichment, visual graph) | gateway tests |
| Vendored `cv_model.py` `async_chat` handlers (`:284-317` `Base`, and the overrides) | every IMAGE2TEXT call of the sidecar, all modes | the hunk only notes the exception when a caller armed a cell (§4.2) |
| `handleForkEnrichment` (`fork_enrichment.go:77`) | `handleAndExecute` (`ingestion_service.go:557`) | `fork_enrichment_test.go` |

v1 planned a hunk in `chat_model._exceptions*`. It is dropped: the lane never reaches those functions (F1).

Writers of enrichment row state: `Create`/`rearmRow`/`supersede`, `PublishUnpublished`, `Claim`, `Finish`,
`SweepRow`, purge (`purge.go:149`, delete only).

Writers of `document.artifact_enrichment_version` [explorer; spot-checked at `forkindex/enrichment.go:554-578`,
`enrichment.go:389`; confirmed by the review]: the gateway route W8 is the only writer of a non-empty value, and
it writes only the row's expected version while the document is current. The only clear is the parse reset
(`ingestion_task_service.go:345`).

## 2. Facts that decided the design

1. **The health probe is not usable for the shared runtime** [explorer, `ragflow_p1/docker/jina_runtime/server.py`]:
   on CUDA OOM the server falls back to CPU (`:295-300`) and `/health` stays 200; the handlers encode on the
   event loop with one worker (`:372, :492`), so `/health` queues behind a running encode. The VLM is a paid
   endpoint.
2. **The lab's embedding and vision client raises typed errors** [read
   `vendor/rag/llm/huggingface_retrieval_runtime.py:136-142`; obs: 26 of 27 lab datasets use
   `jinaai/jina-embeddings-v4@...@HuggingFace`]: `requests.post(..., timeout=120)` then `raise_for_status()`.
3. **Vision GROUP writing makes no runtime call** [read `artifact_enrichment.py:1718-1737, :1803`]. The runtime is
   called by `_bind_embedding_model`'s `encode(["ok"])` (`task_handler.py:435-436`), the ordinary GROUP writer
   (`task_executor.py:2375, :2386`) and the heading-prefix re-embed.
4. **The lane's model path swallows every exception** [read]: the lane resolves `LLMType.IMAGE2TEXT`
   (`artifact_enrichment.py:1038-1039`). `cv_model.Base.async_chat` ends
   `except Exception as e: return "**ERROR**: " + str(e), 0` (`cv_model.py:284-317`). `GptV4` and `OpenRouterCV`
   do not override it. `LLMBundle.async_chat` re-raises and swallows nothing (`llm_service.py:636-645`).
   `chat_model._exceptions*` is not on this path, and `_classify_error` there is a keyword list (`:450-471`).
5. **The 26 `exhausted` rows are unenriched for their expected version** [obs]: stamp ≠ expected, generation
   current, parse COMPLETED, document done. The 30 done rows have stamp = expected; the 7 lane rows are `capped`.
6. **GROUP points are not retrieved as units; the member stamp only drives the hover panel** [explorer,
   `vendor/rag/nlp/search.py:581, :1223, :1265-1321, :2728`; the review's Codex pass reports the same]. U0
   verifies it.
7. **Heading prefix is not reachable in the lab** [obs]: 0 datasets, 0 documents; plan mode refuses the flag.
8. **One ingestor container runs in the lab** [obs]. The design assumes several.
9. **A reply without a JSON object or a decision is `error`**, and so is a crop that exists but cannot be read
   [read `artifact_enrichment.py:990-1011, :1068-1077`]. Neither has a transport failure.
10. **The sidecar manifest lists every vendored file with its sha256** [read `vision_sidecar/manifest.json`,
    1331 entries]; Go already hashes the manifest at start (`fork_document.go:135`).

## 3. Row state machine

All row writes happen under the document's run lease, as today. The verdict is the row's `chunk_ids` JSON.

### 3.1 Before (today) [read]

| State | Row | Entered by | Left by |
|---|---|---|---|
| queued, unpublished | 0, `published:false` | `Create`, `rearmRow` | `PublishUnpublished` → queued or abandoned |
| queued | 0, `published:true` | `PublishUnpublished`, `SweepRow` re-queue | `Claim`; stale re-send |
| claimed | 0.01 | `Claim` (also re-claims a 0.01 row, uncounted) | `Finish`; `SweepRow` stale-claimed |
| done | 1 | `Finish` | marker `rearmRow` |
| retryable | -1 | `Finish` (every setup, child, backend error) | `SweepRow` next 30 s pass, `retry_count + 1`; `exhausted` at 3 |
| exhausted | -1 | `SweepRow` | never |
| lane | -1, `capped` / `error` / `unresolvable_model` | `Finish` | `capped`: cap raise; others never |
| refused, abandoned, superseded | -1 | `Finish`, `Claim`, `SweepRow`, `supersede` | `superseded`: marker; others never |

### 3.2 After

| State | Row | Entered by (writer) | Left by (writer) |
|---|---|---|---|
| queued, unpublished | 0, `published:false` | `Create`, `rearmRow`, `SweepRow` code re-arm, `Finish` on a settings change (§4.3) | `PublishUnpublished` |
| queued | 0, `published:true` | `PublishUnpublished`; `SweepRow` release; handler shutdown hand-back | `Claim` |
| claimed | 0.01, `executions = n` | `Claim` | `Finish`; `Claim` or `SweepRow` when no terminal write followed (→ waiting, `interrupted`) |
| done | 1 | `Finish`; reconcile in `Claim`, `Finish`, `SweepRow` | marker `rearmRow` |
| **waiting** | -1, cause `waiting`, `class`, `resource`, `failed_seconds`, `last_end`, `waiting_since` | `Finish`; `Claim` (gate, or interrupted predecessor); `SweepRow` (stale claimed) | `SweepRow` when due (§5) → queued; marker never |
| **failed** | -1, cause `failed`, `code`, `tried` | `Finish` | `SweepRow` code re-arm (§7.1); marker `rearmRow` if D2 |
| refused | -1, cause `refused`, `code`, `tried` | `Finish` | same as failed |
| lane | -1, lane `capped` or `unresolvable_model` | `Finish` | `capped`: cap raise (unchanged); marker `rearmRow` if D2 |
| abandoned, superseded | -1 | `Claim`, `PublishUnpublished`, `SweepRow`, `supersede` | `superseded`: marker `rearmRow` (unchanged); `abandoned`: marker if D2 |

Removed: `retryable`, `exhausted`, lane `error`.

`class` of a waiting row: `unavailable` (resource scope applies, §5.3), or row scope only: `interrupted` (no
terminal write, or killed outside a resource call) and `unusable` (a call returned, its reply was not usable).

**Fence for handler writes (F8b).** The run lease is a Kvrocks TTL lock and does not fence database writes.
`Claim` writes the column `retry_count = executions − 1` with the claim. Every later write of that handler
(`Finish`, hand-back, the resource record in the same transaction) is conditional on
`progress = 0.01 AND retry_count = n − 1`. Zero rows affected means another claim took the row: the transaction
rolls back, nothing is charged or closed, and the message is acked.

## 4. Failure classification (Q1, Q4)

### 4.1 Principle

The class comes from **where** a failure happened and from **protocol facts**, never from a message:

- A failure of a call to an external resource belongs to that resource.
  - The resource answered HTTP 400-499 other than 408 and 429: it rejected this request. **Deterministic.**
  - Anything else (no answer, timeout, connection error, 5xx, 408, 429, an error without a status):
    **unavailable**.
- A run killed while a resource call was in flight belongs to that resource: **unavailable** (F2).
- A failure outside every resource call is computation on fixed inputs: **deterministic**.
- A run that left no terminal write, or was killed outside every resource call: **interrupted**.
- A call that returned a reply the caller cannot use: **unusable** (F5).

No outage is labelled deterministic unless the resource itself answered 4xx. A deterministic failure mistaken
for unavailable waits at row scope and opens no hold by itself (§5.3 rule 1); the reverse error cannot happen
without a 4xx. "A failure that repeats is deterministic" is rejected: an outage repeats identically.

### 4.2 What the child reports, and how

Resources: `embedding`, `vision`, `vlm`, `store`, `objects`, `memory`. This one list is the code suffix set,
the declared set of every row (§5.3 rule 2) and the key set of the resource record (F4).

**Go observes resource calls through the gateway.** New enrichment route `POST /enrichment/resource` with body
`{resource, event}`, `event` ∈ `begin`, `ok`. The lab's boundary wrappers call it around each resource call
(loopback, one request each). The gateway keeps, per attempt: the resource in flight (set by `begin`, cleared
by `ok` or by the next `begin`) and the count of `ok` per resource. Go reads both after the call, also when the
child was killed. `store` and `objects` need no events from the child: the gateway serves those calls itself
and counts its completed forwards. `memory` is the admission's observation (§5.3 rule 4).

A dry-run attempt refuses the route like every other write.

**Process-ending failures** keep the existing stderr line `canonical: <code>`, with two new code families
inside the grammar `[a-z_]{1,64}`:

| Code | Raised by | Class |
|---|---|---|
| `resource_unavailable_<r>` | the boundary wrapper | unavailable |
| `resource_rejected_<r>` | the wrapper, status 4xx except 408/429 | deterministic |

Wrappers (lab code, installed by `canonical_enrich.py` with its other adapters):

- `embedding`, `vision`: the boundary is the bundle class, not the object a bind returns, because
  `_bind_embedding_model` calls `encode(["ok"])` inside its own `try` (fact 3) and `resolve_vision_runtime`
  builds its bundle in the executor's namespace (`task_executor.py:489`). The lab replaces the name `LLMBundle`
  in both namespaces by a wrapper class whose network methods are the boundary. Pooling is local, not wrapped.
- `vlm`: below.
- `store`, `objects`: `EnrichGateway._answer`, `EnrichStorage`. A gateway 502 is already recorded by Go
  (`recordBackend`). Go's record gains the resource (`store` or `objects`) as a typed field; the object-get
  route records a failed read like the exists route does (`forkindex/enrichment.go:449`) (F5b).

One lab function reads the facts from the exception chain by type and attribute only:
`requests.HTTPError.response.status_code`, `requests` `Timeout` / `ConnectionError`, builtin `TimeoutError` /
`ConnectionError`, the OpenAI SDK's `APIStatusError.status_code` and `APIConnectionError`,
`ProviderReplyError.code`, `ModelException.retryable`.

The embedding batch retry (`task_executor.py:2386`) stays; the wrapper is outside it. The first resource
failure ends the run (the fork already propagates it; only the lane catches, `task_handler.py:814-821`).

**VLM lane (F1, F5).** Every producer of the lane's `error` decision [read]:

| Producer | Site | Facts available | Counter |
|---|---|---|---|
| model call raised (SDK error, `ProviderReplyError`, empty choices) | swallowed in `cv_model` `async_chat` (`:316` `Base`; overrides at `:527`, `:965`, `:1114`, `:1137`, `:1288`, and the other `async_chat` definitions) | the exception object | `errors_unavailable` or `errors_rejected` |
| call returned, no JSON object or no decision | `_parse_adjudication` (`:990-1011`) | none; the call itself completed | `errors_unusable` |
| crop exists but cannot be read | `:1068-1077` | Go's gateway recorded the failed object read | none in the child; Go sees `objects` backend failure |
| call refused by the cap or the fork's bound | `take_call` | — | not an error (unchanged) |
| any other exception in the adjudicator | `:1091-1093` | none | local (`errors` minus the three) |

- **Vendored hunk (fork code, §14 P1), in `cv_model.py` only:** a module-level context variable holding an
  optional list, and a three-line helper that appends the exception to the list when one is set. Each
  `async_chat` handler that turns an exception into `**ERROR**` calls the helper first. With no list set (every
  other caller, every other mode) nothing happens. The list is a mutable cell created by the caller before the
  call, so a context copy across a thread hop still writes into the caller's object.
- Lab `bounded_adjudicator` sets a fresh list before the fork's adjudicator and reads it after an `error`
  decision. It posts `begin` / `ok` for `vlm` around a call that was not refused (`ok` when the list is empty).
- The result's `stats.vlm` gains `errors_unavailable`, `errors_rejected`, `errors_unusable`. This changes the
  strict key sets on both sides (`VLM_STAT_KEYS`, `visioncanonical/enrich.go:200`); golden G0 (§12).

### 4.3 Go mapping

Order: lease, reconcile, refusal, process result, lane. "waiting(r)" = cause `waiting`, class `unavailable`,
resource `r`.

| Input (structured) | Today | After |
|---|---|---|
| lease ended | nil (nack) | nil; a shutdown with the lease still held hands the row back (§6) |
| the gateway wrote the stamp (`call.Stamp` = expected), whatever the outcome says | done, or refused "stamp mismatch" | **done**: the document carries the expected version (§7.3). A disagreeing outcome is logged (F16) |
| outcome `done` without a gateway stamp | refused "stamp mismatch" | refused, code `stamp_missing` |
| `ErrChildTooLarge` | refused | refused, code `child_too_large` |
| error loading the runner or the document context after the claim; a handler panic (F12) | nack | through `Finish` like a setup error: backend read → waiting(`store`); anything else → failed, code per site (`runner`, `panic`) |
| setup error from a backend read (profile, document config, tenant defaults, inventory, recorded settings, Qdrant scroll or collection check, collection lock) | retryable | waiting(`store`); each site wraps its error in a typed `ResourceError{Resource}` |
| setup error from validation (no fork profile, model resolved to another ref, object outside the bucket, VLM flags disagree, vision settings unrecorded, no sidecar) | retryable | failed, fixed code per site (typed `SetupError{Code}`) |
| settings generation changed | retryable | `Finish` writes queued, **unpublished**, with the live generation; the sweep's unpublished kind publishes it (F13). Each re-queue needs a new settings write |
| child admission ended by the context | retryable | waiting, `interrupted` |
| gateway refusal | refused | refused, code `gateway_refused` |
| child code `document_stale` | abandoned | abandoned |
| gateway backend failure (with or without a child error) | retryable | waiting(`store`) or waiting(`objects`) by the record's resource |
| child code `resource_unavailable_<r>` | retryable | waiting(`r`) |
| child code `resource_rejected_<r>` | retryable | failed, code as reported |
| other boundary code, `missing_dependency:*`, `runtime_failure:*` | retryable | failed, code as reported |
| child OOM-killed, not proven alone (`admission.go:680-702`) | retryable | waiting(`memory`) |
| child killed at the deadline, or dead without a code, **resource `r` in flight** | retryable | waiting(`r`) (F2) |
| the same, no resource in flight | retryable | waiting, `interrupted`, cost = the run's duration |
| child output over a transport limit (`ErrLimit`) | retryable | failed, code `limit` |
| `lane_failed`, `errors_unavailable > 0` | lane `error` | waiting(`vlm`) |
| `lane_failed`, `errors_unusable > 0` | lane `error` | waiting, class `unusable`, resource `vlm` (row scope) |
| `lane_failed`, `errors_rejected > 0` / local errors | lane `error` | failed, code `lane_rejected` / `lane_local` |
| `lane_failed`, capped / unresolvable model | lane | lane (unchanged) |
| outcome `lease_lost` while Go's lease is held, unknown outcome | retryable | failed, code `outcome` |

Rejected: class-name lists from `runtime_failure:<Class>:<module>`; the adapters' `LLMErrorCode` and the
`**ERROR**` text; `stats.uses` in the result (v1; it is lost when the child dies, the gateway journal is not).

## 5. Pacing: equal-time yield, no probe, no cap (Q2)

### 5.1 Principle

*A consumer whose work on a shared resource fails gives the resource back at least the time its failures took.*
The only inputs are measured durations. There is no constant.

`due(last_end, failed_seconds) = now ≥ last_end + failed_seconds`, at two scopes:

- **Row**: `failed_seconds` sums the durations of the row's executions that ended `waiting`, since its last done
  or re-arm. After k failures of length d the next wait is k·d. Attempts thin out; a row is never stranded.
- **Resource**: while an outage is unresolved, at most one row runs against the resource (the trial), and the
  next trial is due by the same function over the outage's own sum.

Estimate for RC-154's shape (4 books; assumed: a failing trial lasts about 3 minutes, one batch with its three
60 s attempts): about 20 trial runs in 11 hours in total, each ending at its first failed request, against the
observed 53-63 full runs per book. After the outage ends, recovery waits at most as long as its failures cost.

### 5.2 Resource record

Go-owned table `fork_resource_hold` (no Peewee model, as `fork_enrichment_decision`). Key `resource`: for a model
endpoint the `host:port` of its configured base URL alone (embedding and vision on one runtime are one
resource); otherwise the kind (`store`, `objects`, `memory`). Columns: `suspect_doc`, `open`, `failed_seconds`,
`last_end`, `trial_row`.

- Writers: `Finish` and `SweepRow`. Each locks the record's row (`SELECT … FOR UPDATE`) inside the transaction
  of the task-row write that causes the change, so concurrent finishes at the start of an outage queue up and
  none loses its cost (F8a). No compare-and-set, no retry loop.
- `trial_row` is never trusted alone: a release treats the slot as free unless that row exists and is queued or
  claimed. Purge and `supersede` therefore need not write the record.

### 5.3 Rules

1. **A run ends waiting(r), duration d** (`Finish`). Row: `failed_seconds += d`, `last_end = now`. Record:
   - hold open → `failed_seconds += d`, `last_end = now`;
   - hold closed, `suspect_doc` empty or this document → `suspect_doc` = this document. Row scope only;
   - hold closed, `suspect_doc` is another document → **open**: two documents failed on `r` with no success
     between them. `failed_seconds` = both rows' costs, `last_end = now`.

   One document alone never opens a hold, however often it fails (F6). "More than one" is corroboration, not a
   tunable.
2. **Claim gate.** Every row declares every resource of §4.2, with the endpoints of its own models (`vision`
   when `VisionForDoc`, `vlm` when `VLMModel` is set). If one has an open hold and the row is not its trial,
   `Claim` writes the row waiting(r) with no execution and no cost, and the handler **acks** (a nack would burn
   `MaxDeliver`).
3. **Release** (`SweepRow`, kind `waiting`). A waiting row is re-queued and published when its own `due` holds
   and, for each declared resource: the hold is closed; or it is open, has no live trial, its `due` holds, and
   this row is the first by `waiting_since` among the waiting rows whose `resource` is that one (FIFO, F7). It
   becomes `trial_row`. All slots a row needs are taken in one transaction.
4. **Evidence that `r` works** (`Finish`, any run): the gateway journal shows at least one `ok` on `r` and the run
   did not fail on `r`. For `memory`: the child exited without an OOM observation (F3). Then `suspect_doc` is
   cleared and an open hold closes (`failed_seconds = 0`, slot freed).
5. **A trial that proves nothing** (failed, refused, abandoned, lane, or done without a call to `r`): the slot is
   freed, no cost added. The row has left the waiting set, so the next trial goes to the next row in FIFO
   order; rows that failed on `r` earlier come first, so arriving documents cannot starve them.
6. **Row-scope classes.** `interrupted`: the next `Claim` of a 0.01 row, or the stale-claimed sweep rule, writes
   waiting with cost = time since `begin_at` (an upper bound). `unusable`: cost = the run's duration. Neither
   touches a resource record.

Termination, per re-entry path:

| Path | Why it cannot loop fast |
|---|---|
| resource failure, several documents | rules 1-5: one trial per resource, the yield grows with every failure |
| resource failure, one document | rule 1 row scope: wait k·d after k failures |
| run killed during a resource call | attributed to the resource (F2), same two rows |
| deterministic failure | terminal; one re-run per code identity (§7.1) or user marker (§7.2) |
| crash, lost lease, failed terminal write, stale claimed row, unusable reply | rule 6 |
| broker redelivery of one message | reaches `Claim`: counted, then gate or rule 6 |
| settings changed | needs a new settings write each time |
| cap raise, stale queued re-send | unchanged |
| marker attempt | §7.2: the same `due` on the marker |

### 5.4 Rejected alternatives

- **Health probe as the gate**: fact 1. Green in the failing state, and it competes for the single slot.
- **Minimal real request as probe**: a tiny encode can pass where a real batch runs out of memory.
- **Age threshold growing with `retry_count`**: needs a base delay and a factor.
- **Keep the cap of 3**: a numeric cap; strands rows (L3); the old design gives no reason for the value.
- **Resource scope only / open on the first failure** (v1): one misclassified document grows the hold in a quiet
  system and delays the next document by hours (F6).
- **Smallest-sum trial selection** (v1): fresh rows that never call the resource win every trial (F7).

## 6. Execution counting across redelivery (Q8, L5)

- `Claim` is the only start of a run. Its UPDATE writes `executions + 1` in the verdict, `retry_count`
  (`executions − 1`, the fence of §3.2), 0.01 and `begin_at`.
- A 0.01 row at `Claim` means the previous execution left no terminal write: rule 6, not a silent resume. This
  replaces old pin P60.
- **Shutdown hand-back (unverified; U2 checks it first).** Intent: when the ingestor stops, the handler writes
  the row back to queued under the fence, only if `LeaseLost` is false, before it releases the lease. Not
  verified: `stopActiveLeases` marks the broker lease abandoned and `nackHandle` returns early
  (`ingestion_service.go:668-676, :715-727`) [read]; whether the run lease is still held and the database
  writable then was not traced. If not, a deploy is an interruption (risk 1).
- **Failed terminal write.** The handler nacks. The redelivery reaches `Claim`: reconcile (§7.3), else rule 6.
- The stale rule stays as the detector for a claimed row whose message is spent; its outcome is rule 6.

## 7. Recovery at the same expected version (Q3, Q10, Q11)

### 7.1 Code re-arm (actor: the row sweep, under the run lease)

A `failed` or `refused` row is re-run once when **the code that produced its code** changes (F10):

- Child codes (boundary codes, `missing_dependency`, `runtime_failure`, `lane_local`, `limit`, `outcome`): the
  **enrichment code identity**, a sha256 over the sha256 of a fixed list of sidecar files. Vendored, from the
  manifest: `task_handler.py`, `artifact_enrichment.py`, `task_executor.py`, `llm_service.py`, `cv_model.py`,
  `chat_model.py`, `embedding_model.py`, `huggingface_retrieval_runtime.py`, `vision_retrieval_model.py`. Lab:
  `canonical.py`, `canonical_bootstrap.py`, `canonical_enrich.py` and the adapter module they install from.
  Computed once at ingestor start, next to the manifest hash (`fork_document.go:135`).
- Go codes (setup codes, `gateway_refused`, `stamp_missing`, `runner`, `panic`): an integer
  `enrichmentRulesVersion` in `forkrun`. A unit test hashes the classifier, setup and gateway-admission source
  files and compares with a digest recorded beside the constant, so a change to those files fails the test
  until the version is raised.
- **Never the ingestor binary.** A rebuild that touches neither set re-runs nothing.
- **Never re-armed by code**: `resource_rejected_*` and `lane_rejected` (credentials, quota, request shape: a
  configuration matter, and for the VLM a paid call), `child_too_large` (the cgroup limit).
- The row keeps `tried`: the identities under which it already failed. The sweep re-arms only when the live
  identity is not in `tried`. Two builds running side by side cannot bounce a row between them (F10a).

Legacy rows have an empty `tried` and are re-armed once. They run like a batch of fresh parses; if a resource is
down, §5 takes over.

### 7.2 Marker (actor: the marker pass)

**One decision point (D2).** `rearmRow` asks one predicate, `markerRearms(row)`:

- always: done, and -1 `superseded` (today's rule);
- **if `markerRearmsFailed`** (one boolean constant): also every other terminal row except `waiting`.

Both answers of D2 are that one constant; there is no second path. **Recommendation: true.** Reasons:

- With false, a row that failed on a rejected credential or quota (401/402/403) or on `child_too_large` has no
  recovery short of a re-parse, because §7.1 deliberately excludes those codes. L3 would stay open for them.
- A marker is written only by a user's configuration write (`fork_document_update.go:526`,
  `fork_vision_settings.go:494`), so the trigger is a person, not a loop.
- S6 §3a's concern was spending VLM calls on a round trip (`s6_backfill_marker_design.md:162-164`) [explorer].
  Settled answers are reused through the decision store; only failed calls are asked again.

A waiting row is never re-armed: a configuration write must not bypass the yield.

**One execution per marker (F9).** `queueSource` re-arms and publishes; `dropMarker` deletes the marker in a
separate write (`enrichment.go:828-839`, `enrichment_marker.go:191-200`). The marker's revision is passed to
`Create` and stored in the verdict (`marker_revision`) inside the re-arm transaction; a re-arm for a revision
the row already carries is a no-op.

**Marker attempts: the cap is removed (D3 reversed, F11).** `queueSource` reads the source and the document
config before it plans, so three transient store failures delete a marker today.

- An attempt's failure is classified with the same typed errors as §4.3: `ErrNotAdmitted` and typed validation
  errors drop the marker (as `MarkerRefused` today); a lost lease, shutdown or busy large-source gate leaves it
  untouched (today's rule); **every other failure leaves the marker and adds the attempt's duration** to the
  marker row's `process_duration`.
- The pass skips a marker until `due(update_time, process_duration)`. The comparison token in `chunk_ids` is
  unchanged; a new configuration write resets the sum with the revision.
- `MaxEnrichmentRetries`, `MarkerExhausted` and `MarkerRetried`'s counter are deleted. A marker is never dropped
  for a transient failure.

### 7.3 Stamp reconciliation

W8 is the only writer of a non-empty stamp; it writes the row's expected version, only while the document is
current, after the fork's last write step; a re-parse clears it. So *stamp = expected on the row's current
generation* means the enrichment is complete. **One outcome for that fact: done.**

- `Claim`: before taking the row. No run.
- `Finish`: when the gateway wrote the stamp in this call, whatever the outcome says (§4.3, F16).
- `SweepRow`: the existing case (`enrichment.go:650`) writes done instead of -1 `superseded`, for every kind.

### 7.4 Existing rows (data migration, not a shim)

`--migrate` decodes and re-encodes the verdict of enrichment rows in Go: -1 `retryable` or `exhausted`, and lane
`error` → `failed`, code `legacy`, empty `tried`. The conversion is idempotent. After it, the step counts the
rows that still carry a legacy cause and **fails if any remain** (F15); it can be repeated. The code knows no
legacy cause. Lab today [obs]: 26 rows converted and re-run; 30 done and 7 `capped` untouched.

## 8. GROUP completeness, partial state, resume (Q6, Q9)

- **Completeness** of one GROUP: the parent point exists with the current member list; every member carries the
  parent id and its ordinal; for a vision GROUP the text twin is absent. For the document: also no stale GROUP
  point, no stale member stamp, then the version stamp.
- **Decision: restart, no resume, no cleanup in this unit.** The fork's run is idempotent (group id = hash of the
  ordered members, upserts, merges, GC by keep set). Every re-run rewrites each parent before its members, so
  the gateway's attempt-local rule (`forkindex/enrichment.go:338`) holds without an admission change. A partial
  GROUP has no effect on ranking or membership (fact 6, U0). One reader keys on the member stamp outside the
  hover: the `[Region N]` header dedupe of the grounding prompt (`vision_pipeline.py:4152`); a stale stamp can only
  keep one extra header, never drop or reorder a chunk. Accepted by the coordinator (2026-11-17, `u0_group_readers.md`).
- **Cleanup on a terminal failure** is rejected: a second writer of GROUP state in Go.
- **Resume is deferred.** It removes the remaining repeated encodes (a waiting VLM row re-encodes every ordinary
  GROUP per trial) and is the structural exit for a document that always exceeds the budget (risk 3). Fork code;
  goes with §14 P6.

## 9. New guards and every writer they reach

| Guard | Writers reached | In scope |
|---|---|---|
| Resource gate in `Claim` | every publisher whose message reaches `Claim`: first publish after the parse (`publishPendingEnrichment`), marker (`queueSource`), sweep (unpublished, waiting release, code re-arm, cap raise, stale re-send) | all; one gate |
| Handler write fence (`progress = 0.01 AND retry_count = n − 1`) | `Finish`, hand-back, the resource-record write in the same transaction | all. `Claim`, `SweepRow`, `supersede`, `PublishUnpublished` keep their own predicates |
| Interrupted rule | broker redelivery, sweep stale-claimed | all |
| Reconcile | `Claim`, `Finish`, `SweepRow` | all |
| Verdict causes (`sweepKinds` LIKE over compact JSON) | `writeTerminal`, `Create`, `rearmRow`, `PublishUnpublished`, `SweepRow`, the migration | all; a pin fixes the encoded field order |
| Result key set (three VLM counters) | `serialize_enrich_result`, the dry-run result, Go validation | all; golden G0 |
| `/enrichment/resource` route | lab wrappers only; refused on index, abstain, visual-graph and dry-run attempts | all |
| `recordBackend` resource field | every caller of `recordBackend` (index, enrichment, visual graph: `gateway.go:806-1016`, `enrichment.go:449-634`, `visualgraph.go:392-461`) passes a resource | all call sites change signature; only enrichment reads the field |
| `fork_resource_hold` writes | `Finish`, `SweepRow`. Purge and `supersede` end a trial row without writing the record; the liveness read covers both | all |
| `marker_revision` in `Create` | `createEnrichmentRow` (no revision), `queueSource` (revision) | both |
| Marker `due` | `DueMarkers` / `ResolveMarker`; `MarkEnrichmentDue` resets the sum (`fork_document_update.go:526`, `fork_vision_settings.go:494`) | all |
| `cv_model` note helper | every `async_chat` handler in `cv_model.py`; inert without a caller's list | all handlers get the call |

Not reached, with evidence: the range ledger readers and purge candidates filter on other task types
(`enrichment.go:25-28`); purge deletes by document (`purge.go:149`). Visual-graph rows have their own sweep
(`fork_visual_graph.go:103`).

## 10. Scope and decisions

| Defect | Decision | Where | Evidence for a deferral |
|---|---|---|---|
| L1 deterministic errors labelled retryable | **in** | §4 | — |
| L2 no back-off or health hold | **in** | §5 | — |
| L3 no same-version recovery | **in** | §7 | — |
| L4 lane `error` never retried, cause mixed | **in** | §4.2, §4.3 | — |
| L5 executions uncounted | **in** | §5.3 rule 6, §6 | — |
| Marker attempt cap | **in** (v1 deferred it) | §7.2 | — |
| L6 heading-prefix refusal (W10) | **deferred** | follow-up: admit W10 | 0 datasets, 0 documents enable the flag [obs, also the review's SELECT]; plan mode refuses it. A W10 refusal is `refused` / `gateway_refused`, so the slice that admits W10 raises `enrichmentRulesVersion` and those rows re-run |
| RC-155 / Q7 VRAM after an OCR-heavy parse | **deferred** (measurement) | one `nvidia-smi` reading in U5 | no lab process held CUDA memory at the idle probe |
| GROUP resume (Q6, Q9) | **deferred** | §8 | fact 6; idempotent re-run |

**Coordinator decisions (2026-11-17):**

- **D1 accepted.** Equal-time yield is the pacing principle; no health probe. The review confirms the formula
  has no constant.
- **D3 reversed.** The marker attempt cap is removed in this unit and replaced by the same pacing (§7.2), per F11.
- **D2 ruled yes by the operator (2026-11-17, after review r2):** a user's configuration write re-runs a failed,
  refused, lane or abandoned row once per write, so a failure is not hidden; never a waiting row.
  `markerRearmsFailed = true` (`forkrun/enrichment.go`); `markerRearms` reads it in one place and
  `TestMarkerRearmsBothDecisions` pins both values. S6 §3a's opposite rule is superseded.
- **F10 settled.** Code identity, never the ingestor binary digest (§7.1).
- **U0 accepted (2026-11-17).** The stale member stamp in the `[Region N]` dedupe key is acceptable (§8); §8 stands.
- **Marker pass in scope (2026-11-17).** `startForkEnrichmentMarkers` does not start off fork mode (rebase invariant
  L57), pinned by `TestForkEnrichmentMarkersOffForkModeDoNotStart`.
- **Code review r1 (astra, 2026-11-17), SHIP WITH FIXES, all six fixed:** F1 `ResourceCallFailed` is an
  `Exception` (the fork's `@timeout` wrapper forwards only those), and the run ends with its code when it is in the
  chain of the exception the handler raised; F2 store reads during model resolution wait on
  `store`, the gateway listener is local, `CodeRunner` re-arms once under the next built runner (its own family,
  not the rules family the review named: a deployment fix changes no rules version), `enrichmentRulesVersion` = 2;
  F3 `rearm {for, cause, code}` binds a re-arm to its identity (`Claim` → `foreign` elsewhere), and a stale foreign
  re-arm is retargeted to the live identity or put back to its failure, and only a run that ends with an outcome
  spends a re-arm; F4 a trial head no sweep could re-decide is
  skipped until one does; F5 one head scan per key per pass; F6 the adjudicator notes a raising `async_chat`.
  Rebase entry L58.

## 11. Answers to Q1-Q11

| Q | Answer | Rejected |
|---|---|---|
| Q1 | Classes from the call boundary and HTTP status facts; codes `resource_unavailable_<r>` / `resource_rejected_<r>`; VLM facts noted in `cv_model` (§4) | class-name lists; `LLMErrorCode`; "repeats = deterministic" |
| Q2 | Equal-time yield at row and resource scope; a hold needs two documents; FIFO trial (§5) | health probe, minimal-request probe, growing age threshold, the cap |
| Q3 | The sweep on a change of the code that produced the failure; the marker on a user write if D2 (§7) | the binary digest; leaving failed rows to a re-parse |
| Q4 | Unavailable VLM → waiting(`vlm`); unusable reply → waiting at row scope; rejected or local → failed (§4.3) | re-queueing every lane error |
| Q5 | Done [obs]: all 26 have stamp ≠ expected on the current generation; they are re-run (§7.4) | — |
| Q6 | Not in this unit; completeness defined (§8) | skip by parent existence |
| Q7 | One measurement in U5 | — |
| Q8 | `executions` counted in `Claim`; interrupted runs are classified (§6) | counting in the sweep; relying on `MaxDeliver` |
| Q9 | No admission change while runs restart (§8) | cleanup on failure |
| Q10 | The row sweep and the marker pass, both under the document's run lease (§7) | an operator CLI |
| Q11 | Done wherever stamp = expected on the current generation: `Claim`, `Finish`, `SweepRow` (§7.3) | `superseded`; refused "stamp mismatch" for a written stamp |

## 12. Units

| Unit | Job | Input | Output | Failure state | Depends on |
|---|---|---|---|---|---|
| G0 | Wire golden: the stderr codes, the `stats.vlm` key set, the `/enrichment/resource` body | §4.2 | one golden file under `vision_sidecar/`, read by a Go test and a Python test | the golden disagrees with either side: stop, no code unit starts | — |
| U0 | Verify fact 6 by reading `search.py` and one lab retrieval on a document with groups | fact 6 | a note in this directory | a reader collapses by member stamp: §8 is reopened before U3 merges | — |
| U1 | Sidecar: bundle wrappers, resource events, facts function, lane counters; the `cv_model.py` hunk | G0 | sidecar diff, manifest update, host pytest on named files, pyright, `vendor_tool.py verify` | a handler in `cv_model` is missed: its failures count as local → `lane_local`; the pin over all handlers (13 #8b) fails first | G0 |
| U2 | Go: typed setup and handler errors, mapping, verdict fields, fence, `Claim` (count, interrupted, reconcile), `Finish`, hand-back check, gateway route and journal, `recordBackend` resource, result validation | G0 | Go diff in `forkrun`, `forkindex`, `visioncanonical`, `service` | classification without pacing is not deployable (waiting rows would never leave): U2 merges only with U3 | G0 |
| U3 | Go: `fork_resource_hold`, claim gate, sweep kind `waiting` and release, removal of the cap and `exhausted` | U2's verdict fields | Go diff, table migration | the record's lock cannot be taken: the pass leaves the row for the next pass; no partial write | U2 |
| U4 | Go: code identity and `enrichmentRulesVersion`, sweep kind `failed`, `markerRearms`, `marker_revision`, marker pacing, verdict data migration | U2's verdict fields and typed errors | Go diff, `--migrate` step | a legacy row is left after the conversion: `--migrate` fails and is repeated; the app does not start on a half-converted table | U2 |
| U5 | Deploy and live check | U1-U4 | ledger entry, register update | below | U1-U4 |

U1 and U2 are written in parallel after G0, U3 and U4 after U2, each in its own worktree. **Nothing merges
alone**: the sidecar is bind-mounted live from the main checkout, so U1's result keys would fail the running
binary's strict validation and the `cv_model.py` hunk is byte drift for the running API workers. U1-U4 land as
one merge inside the U5 window, with the ingestor stopped.

Review: standard reviewer for prose and the U1/U4 diffs; one narrow strong pass on the U2/U3 diff (fence,
record locking, release). Two rounds at most.

U5: stop the ingestor before the sidecar files change; one `--migrate` with the app stopped; recreate api,
ingestor and admin. Live check: the 26 rows re-run and end done or with a classified cause; one forced outage
(chat stub, or a closed egress port) with two documents shows a hold, one trial and release after recovery; no
`byte drift|traceback|panic`; one retrieval per test dataset; one `nvidia-smi` reading after a run.

## 13. Pins (shape × path; a mutant per pin)

Paths: C = classification, K = `Claim`, F = `Finish`, S = row sweep, M = marker, P = Python sidecar,
G = gateway, H = handler. **I** = integration tier (real MySQL and NATS).

| # | Input shape | Path | Expected | Mutant that must fail it |
|---|---|---|---|---|
| 1 | `requests` timeout from `encode` in a GROUP write | P | `resource_unavailable_embedding` | wrapper removed |
| 2 | the same inside `_bind_embedding_model`'s `encode(["ok"])`; in a vision bundle call | P | `resource_unavailable_embedding` / `_vision` | wrapper on the bind's return value only |
| 3 | `HTTPError` 503 / 429 / 408 | P | unavailable | rule widened to all 4xx |
| 4 | `HTTPError` 400 / 401 / 404 | P | `resource_rejected_embedding` | status rule removed |
| 5 | bare `Exception` from `encode` | P | unavailable | default flipped |
| 6 | `KeyError` in discovery | P | `runtime_failure:KeyError:<module>` | wrapper around the whole handler |
| 7 | error text containing "401" on a timeout | P | unavailable | any read of the message |
| 8 | `OpenRouterCV.async_chat`: SDK status 500, connection error, in-body error code 502 | P | `errors_unavailable = 1`; reply still `**ERROR**` | helper call removed from `Base.async_chat` |
| 8b | every `async_chat` definition in `cv_model.py` (enumerated by the test from the module) | P | each notes its exception | one override without the helper |
| 9 | the same with status 401 | P | `errors_rejected = 1` | inverted rule |
| 10 | reply without JSON / without a decision | P | `errors_unusable = 1`, `vlm` `ok` posted | counted as local |
| 11 | call from another thread with a copied context | P | the caller's list receives the exception | a plain value in the context variable |
| 12 | call refused by the cap | P | no error counter, no `begin` | counters on refusal |
| 13 | no list armed (other modes) | P | helper is a no-op; reply unchanged | helper raises without a list |
| 14 | golden: codes, VLM keys, route body | P + Go | both sides accept it, refuse one key more or less | key added on one side |
| 15 | `begin` then kill; `begin`, `ok`, then kill | G, C | waiting(r); waiting `interrupted` | in-flight not cleared by `ok` |
| 16 | resource route on a dry-run or index attempt | G | refused | route open on every attempt |
| 17 | failed object get behind a lane `error` | G, C | waiting(`objects`) | `recordBackend` without the resource |
| 18 | each row of §4.3 | C | cause, class, resource, code as in the table | one mapping swapped per row |
| 19 | backend read vs validation error at setup; runner or context load error; panic | C, H | waiting(`store`) / failed; terminal write, not a bare nack | `errors.As` replaced by a default |
| 20 | gateway wrote the stamp, outcome not done; outcome done, no stamp | C | done; refused `stamp_missing` | old mismatch rule kept |
| 21 | settings generation changed | F, S | queued unpublished with the live generation, published by the next pass, no cost | written published without a publish |
| 22 | first claim; re-claim after a terminal | K | `executions` 1, `retry_count` 0; duplicate | increment in the sweep |
| 23 | claim of a 0.01 row | K | waiting `interrupted`, cost = now − `begin_at`, acked | silent resume |
| 24 | claim with stamp = expected | K, S | done, no run | sweep writes `superseded` |
| 25 | claim while a declared resource is held (each of the six), not the trial | K, H | waiting(r), `executions` unchanged, acked | `objects` or `memory` missing from the declared set; nack |
| 26 | `Finish` by a handler whose claim was replaced | F | zero rows, record untouched, ack | fence dropped from the record write |
| 27 | waiting(r): first document; same document again; second document | F | suspect only; suspect only; hold open with both costs | open on the first failure |
| 28 | N concurrent finishes on one resource | F **I** | the record's sum = the sum of all costs | lock removed |
| 29 | run with `ok` on r / child exit without OOM | F | suspect cleared, hold closed | close on any done |
| 30 | trial done without a call to r | F | slot freed, hold stays open | close on done |
| 31 | waiting row before / after its due time | S | left / re-queued | `due` ignores `failed_seconds` |
| 32 | open hold, an old row that failed on r and newer gated rows | S | the old row is the trial | smallest-sum selection |
| 33 | trial row purged or superseded | S | slot free at the next release | `trial_row` trusted |
| 34 | hold closed, many waiting rows | S | all due rows re-queued within the pass batch | — |
| 35 | failed row: child code with identity equal / new / already in `tried`; Go code with version equal / raised | S | left / re-armed once / left; left / re-armed | binary digest in the identity |
| 36 | `resource_rejected_*`, `lane_rejected`, `child_too_large` after an identity change | S | left | exclusion removed |
| 37 | source-file digest of the Go rules vs the recorded one | unit | equal | (the pin is the mutant detector) |
| 38 | marker on done, superseded / on failed, refused, lane, abandoned / on waiting, queued, claimed | M | re-armed / re-armed iff `markerRearmsFailed` / left | one test run per constant value |
| 39 | the same marker revision resolved twice (delete failed in between) | M | second re-arm is a no-op | `marker_revision` not compared |
| 40 | marker attempt: source read fails thrice; then succeeds | M | marker kept, `process_duration` grows, skipped until due, then queued | cap restored |
| 41 | marker attempt: `ErrNotAdmitted`, validation error / lost lease, busy gate | M | dropped / left without cost | every error counted |
| 42 | new configuration write on a waiting marker | M | sum reset with the revision | sum kept |
| 43 | legacy verdicts | migration | `failed`, `legacy`, empty `tried`; other rows byte-identical; a second run changes nothing | SQL replace |
| 44 | a legacy row left after the conversion | migration | the step fails | log and continue |
| 45 | encoded verdict | writers | field order and compact form the LIKE patterns expect | field reordered |
| 46 | cap raise on a capped row | S | unchanged | — |
| 47 **I** | handler stops, lease held / lease lost | H | row back to queued, next delivery runs at once / no write | hand-back without the `LeaseLost` check |
| 48 **I** | `Finish` fails after W8 committed, redelivery | H, K | done by reconcile, sidecar not started | reconcile removed from `Claim` |
| 49 **I** | redelivery of one message against a failing run | H, K | one execution, then waiting; no run before due | gate bypass on redelivery |
| 50 **I** | two ingestors release on one held resource | S | one trial | lock replaced by read-then-write |
| 51 **I** | resource down for N documents, then up | all | executions follow the yield; all rows done after recovery | resource scope removed |

Before the pins are written, U2-U4 list the claim, finish, sweep and marker input shapes against these rows
once more; a killed mutant proves a pin bites, not that the table is complete.

## 14. Production fork steps (RC-154)

| # | Fork location | Step |
|---|---|---|
| P1 | `rag/llm/cv_model.py`, every `async_chat` handler that returns `**ERROR**` | take the lab's note helper (U1, the only vendored hunk); inert until a caller arms a list |
| P2 | `rag/svr/task_executor.py:3516-3524` (task-level catch) and `_run_artifact_enrichment` | classify with the same facts function; write class and resource on the task row instead of only `[Exception]: <text>` |
| P3 | `api/db/services/document_service.py:2074-2165` and `_maybe_queue_artifact_enrichment` (`:1924`) | equal-time yield before re-queueing: sum `process_duration` of the document's enrichment task rows that ended unavailable since its last success (each attempt is a new row there); a hold after two documents; one trial per resource through a Redis key |
| P4 | the same docstring | it says a failed task "is not a hot loop". RC-154 measured the opposite: a -1 row does not block (skip #2), the poll runs about every 6 s (`api/ragflow_server.py:57-75`), and 4 books ran 53-63 attempts each in about 11 h [explorer; register `:3229`] |
| P5 | `rag/svr/task_executor.py:2386` | do not retry a rejected (4xx) batch |
| P6 | `artifact_enrichment.py` GROUP writers | resume by completeness (§8); a later unit, fork and lab together |
| P7 | `docker/jina_runtime/server.py` | `/health` is 200 after the OOM-to-CPU fallback and cannot answer during an encode (`:295-304, :355, :372`). Belongs with RC-155 |

The lab is the only writer of the bug register; RC-154's entry gets these steps when U5 lands.

## 15. Open risks

1. **Interrupted cost is an upper bound.** After a crash (and after a deploy, if the hand-back of §6 is not
   possible) the row waits as long as it had been claimed, downtime included.
2. **Recovery latency after a long outage** is up to the accumulated failure time (an estimate: about an hour
   after 11 h). A marker does not shorten it, by design.
3. **A document that always exceeds the budget with no call in flight is never terminal** (F2). It waits k·3 h
   after k runs, at row scope, and blocks no other document. Its structural exit is resume (P6). Accepted for
   this unit; binding on the resume unit.
4. **The trial slot depends on `EnrichmentStaleAfter`** (F14): a trial row that is queued or claimed with a spent
   message keeps the slot until the stale rule fires (`EnrichBudget` + 15 min). The constant is the existing
   stale detector, derived from the run budget; pacing during that window is slower, never faster. Freeing the
   slot earlier would allow two trials.
5. **Fact 6 is unverified by me** (U0).
6. **The facts function names SDK types.** An unknown type inside a resource call is `unavailable`; it degrades
   to waiting at row scope, never to a wrong terminal state.
7. **A rejected credential or quota (401, 402, 403) is `failed`** and is not re-armed by code. With D2 = no, only
   a re-parse recovers it.
8. **The file list of the code identity is maintained by hand.** A new enrichment-relevant file that is not
   listed does not re-arm child failures; the marker still does (if D2).
9. **Go's rules version is raised by hand**, forced by pin 37 for the listed source files only.
10. **The lab's VLM provider class was not confirmed in the database** (rows carry tenant model ids). Pin 8b
    covers every `async_chat` definition for that reason.
11. Re-review is capped at two rounds; what is left after round two is recorded here as binding on U1-U4.

## 16. Decision for the operator

**D2. Should a user's configuration write re-run an enrichment row that failed for the same expected version,
once?**

- **Yes (recommended)**: `markerRearmsFailed = true`. A document PATCH or a dataset vision-settings write re-runs
  the document's failed, refused, lane-failed or abandoned row once (never a waiting one). This reverses S6 §3a.
  Cost: one run per write; settled VLM answers are reused, failed ones are asked again.
- **No**: `markerRearmsFailed = false`. S6 §3a stands. Failed rows recover only through a code change (§7.1) or
  a re-parse; rows that failed on a rejected credential, a quota or the memory limit recover only by re-parse.

## 17. Review r1 (strong reviewer): resolution

| # | Verified against | Resolution |
|---|---|---|
| F1 | `cv_model.py:284-317`, `artifact_enrichment.py:1038-1039`, `llm_service.py:636-645` | Capture moved to `cv_model` `async_chat` handlers (vendored helper, mutable list in a context variable); the `chat_model` hunk is dropped; producers enumerated in §4.2; pins 8, 8b, 11, 13 |
| F2 | v1 §4.3; `enrich.go:25` | Gateway journal gives the resource in flight; a kill during a call is waiting(r) (§4.2, §4.3, pin 15). The over-budget case without a call in flight is accepted as risk 3 |
| F3 | `admission.go:680-702` | `memory` evidence: the child exited without an OOM observation (§5.3 rule 4, pin 29) |
| F4 | v1 §5.3 | One resource list for codes, declarations and records; every row declares all (§4.2, rule 2, pin 25) |
| F5 | `artifact_enrichment.py:990-1011, :1068-1077` | (a) `errors_unusable` → waiting at row scope; (b) the gateway records the failed object read with its resource → waiting(`objects`) (pins 10, 17). Old risk 3 closed |
| F6 | v1 rule 1 | A hold opens only when two documents fail with no success between; one document stays at row scope (rule 1, pin 27). The row epoch is removed |
| F7 | v1 rule 3 | FIFO by `waiting_since` among rows waiting on that resource (rule 3, pin 32) |
| F8 | `enrichment.go:257-268`; `lease.go` | (a) record row locked in the transaction, no CAS (§5.2, pin 28); (b) fence on `progress = 0.01 AND retry_count` for every handler write; hand-back only when `LeaseLost` is false (§3.2, §6, pins 26, 47) |
| F9 | `enrichment.go:828-839`; `enrichment_marker.go:191-200` | `marker_revision` in the verdict, compared in the re-arm transaction (§7.2, pin 39) |
| F10 | v1 §7.1; `manifest.json` | Code identity per code family, `tried` set, no binary digest, rejected codes never re-armed by code (§7.1, pins 35-37) |
| F11 | `enrichment.go:803-817`; `enrichment_marker.go:175-176` | Marker cap removed; typed classification; equal-time yield on the marker (§7.2, pins 40-42) |
| F12 | `fork_enrichment.go:79-84, :126-131, :153-163` | Those errors and a panic go through typed errors and `Finish` (§4.3, pin 19) |
| F13 | v1 §4.3 | `Finish` writes queued unpublished; the unpublished sweep kind publishes (§3.2, §4.3, pin 21) |
| F14 | `enrichment.go:482` | Recorded as risk 4, with the reason not to free the slot earlier |
| F15 | v1 §7.4 | `--migrate` fails while a legacy row remains; idempotent (§7.4, pins 43, 44) |
| F16 | `enrich.go:459-462` | A written stamp is done; only "done without a stamp" stays refused (§4.3, §7.3, pin 20) |
