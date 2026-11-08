# Review: p5_index_concurrency_design.md (in progress; own verification while Codex runs)

## F1 (U2, High, VERIFIED) — ensure path DOES mutate a complete collection
REASON: every index call runs create_idx; on an existing, ready text collection it calls
_ensure_text_indexes, which sends PUT /collections/<c>/index (content_with_weight) unconditionally and
swallows any error as a WARNING.
EVIDENCE: vision_sidecar/canonical_index.py:792 (create_idx every call); vendor/rag/utils/qdrant_conn.py:1089-1091
(ready path: _ensure_sparse_schema + _ensure_text_indexes), :869-884 (no existence check, except->warning),
TEXT_INDEX_FIELDS=("content_with_weight",) :61; gateway admits it as a mutation: forkindex/gateway.go:575 checkPayloadIndex :705-729.
SCENARIO: as written, every shared call is refused on PUT /index -> either the range fails (U2 failure state,
100% failure) or, since the fork swallows it, the call proceeds to point writes and the "refusal fails the range
before any point write" contract is false; "0 schema refusals" verification fails on every call.
SCOPE: U2 gateway: under shared, answer PUT /index locally (no forward) iff the live payload_schema already has that
field with the identical schema (precedent: internal/forkquery/gateway.go:585-603 answerIndex); refuse otherwise.
Hard-fact "INFERRED: no mutation" must be corrected. _ensure_sparse_schema (GET first, :858-867) and the vision path
create_vision_idx on existing (:1157-1173, GET only; ensure_filter_indexes only after create) send none.

## F2 (U2, Medium, VERIFIED) — predicate source does not exist as described
earlySettingsCheck runs only for vision ranges (sidecar.go:173-201), reads only the vision collection's existence and
recorded settings, never the text collection or migration state, and maps every error/missing case to nil (:436-447).
Text-only ranges have no early read at all. U2 needs a new predicate function: text collection exists AND state
phase complete (+ for vision ranges: vision collection exists AND recorded settings non-empty); any read error ->
exclusive (fail closed).

## F3 (U1/U3, High, VERIFIED) — slot count n is per-process config; a mismatch silently breaks exclusion
Three independent constructions of the key: ingestor fork_document.go:98-101, API settings route
fork_vision_settings.go:71-74, tools/golabforkindex/main.go:187 (own Kvrocks client and own config). An exclusive
holder with n=1 (old binary during a rolling deploy, API not restarted, or the tool's config) takes only slot 0 while
shared holders keep running on key#1, key#2 -> the settings fence (sidecar.go:210-214) and enrichment/VG exclusion are
void. SCOPE: U1/U3: exclusive must cover a fixed MaxSlots (or a slot count stored in Kvrocks next to the key), not a
locally configured n; deploy note: API + ingestor + tool restart together.

## F4 (U1, Medium, VERIFIED design-level) — exclusive starvation / timeouts
Shared callers take any free slot; an exclusive holder that has slots 0..k waits on k+1 while new shared callers take
k+2.., so each step can wait a full shared call. Waits are bounded per acquire (IndexBudget for Index/VG,
visualgraph.go:350; SettingsLockWait 5 s; tool 30 s). Enrichment is a separately queued per-document task
(fork_enrichment.go:126-165) with the whole-call hold (enrich.go:278); under 5 workers / 3 slots a continuous P5 stream
can keep it waiting past its bound -> ErrLeaseUnavailable / busy. No deadlock (consistent order), but add a writer
intent (exclusive takes an intent key first; shared does not start a new hold while it is set) and a pin.

## F5 (U1, Medium, VERIFIED) — one hold over n renewals: loss of any slot must cancel the whole hold
hold/holdSplit (lease.go:67, vg_lease.go:149-198) cancels its context only for its own lock. An exclusive hold built
from n holdSplit calls must cancel the combined context (errLeaseLost) when ANY slot is lost, else a shared caller
enters the lost slot while the exclusive holder still writes. Release must release all slots even when one renew
failed. Pin it.

## F6 (U2, Low, VERIFIED) — "Exclusive holders never take the vision lease" is false
An exclusive Index call of a vision range (predicate false) takes a vision slot first (sidecar.go:173-176) then all
tenant slots. Order is still run -> vision -> tenant everywhere, so no cycle; but while it waits for all tenant slots it
holds a vision slot (cross-tenant head-of-line, as today). Correct the deadlock paragraph.

## F7 (U2, Medium, VERIFIED) — TOCTOU: re-check the predicate under the shared hold
Predicate read before the lock; settings route (exclusive) can drop the vision collection between (fork_vision_settings.go:420-434).
Backstops that DO hold: checkSettingsGeneration under the lock (sidecar.go:212) fails such a range with ErrSettingsChanged;
create_vision_idx / create_collection / /state writes raise on refusal (qdrant_conn.py:1094-1108, 1174-1180), and
vision create comes after the text insert, whose points Compensate removes by own ids (state.go:248-330, checkDelete
gateway.go:1118-1138). Writers that drop collections without the tenant lock (purge.go:283-295 DropDatasetVision under
the dataset Guard, crud.go:585,  admin/user_delete.go) are pre-existing and unchanged.
Cheap fix: re-read the predicate after taking shared; downgrade (release, take exclusive) on false.

## Q1 verified clean
Compensate and the sidecar rollback delete by journalled ids only (state.go:248-330; gateway.go:1118-1138); group
deletes only on enrichment attempts (exclusive). Checkpoint per task (state.go:124-166), TOC per attempt
(sidecar.go:244), LLM cache keyed by model (production runs 5 concurrently), /state reads under shared cannot race an
exclusive writer (exclusion), visionSettingsGate on an existing collection only compares (sidecar.go:395-409);
the Record branch needs a missing collection, i.e. exclusive or the F7 TOCTOU (then refused on create).
TextWriteFence reads state outside any lock (unchanged).

## Codex (gpt-6.1-sol, default profile) merged
- Codex U2 FAIL High == F1 (independently found; also: ensure_filter_indexes checks existing fields, qdrant_conn.py:903;
  TextLexicalMigrator.ensure_schema sends the marker index unconditionally but only on the resumable branch, :1077).
- Codex U1 RISK High: slot 0 can expire while an exclusive acquirer waits for slot 1 (TTL 5 min, wait up to IndexBudget
  181 min; holdSplit starts renewal only after its own AcquireWithin, vg_lease.go:149-160). Merged into F5: each slot must be
  renewed from the moment it is acquired, and the combined hold fails if any slot lapsed during acquisition.
- Verified: TOC id includes doc_id (forkindex/toc.go:62-67); DropChunkStore refuses whole-collection drop and deletes by kb_id
  (engine/qdrant/docengine.go:628-638) -> removed from F7's unlocked-drop list.
- Additional U2 note: under shared, the refusal of PUT /collections/<vision> must run before the visionSettings Record step
  (create keeps body check first, gateway.go:555-560; Record on missing collection, sidecar.go:395-398).

## Verdict: BLOCK (amend the design first: F1, F2, F3; F4/F5/F7 as named requirements + pins). Hard-facts INFERRED line is false.
