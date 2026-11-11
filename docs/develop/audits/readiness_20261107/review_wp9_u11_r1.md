# Review WP9 U11 design v1 (commit 01f6653d1), round 1

Reviewer: codex gpt-6.1-sol (profile: default). Codex exited 0; I checked each finding against the code and added four of my own (marked "in-model"). Codex changed no files (`git status --short` shows only the untracked files that were there before).
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/codex_u11.out (the final report starts at line 11331).

## Impact checked
CodeGraph was initialized, and Codex used the CLI (impact, callers, callees, node, explore).
- forkindex.Attempt / New: called by ProcessSidecar.Enrich, VisualGraph, newGateway, tools/golabforkindex and the gateway harnesses. The scope check is at gateway.go:274-276 and still requires TaskID and an ordinary Collection.
- Gateway.ServeHTTP, serveObjectGet, serveObjectExists, dryRunRead: every route was enumerated (qdrant, state, task/chunk_ids, objects get/put/delete/exists, llm_cache, document/status, enrichment, vg-lease). Both admitted readers check the exact (bucket, key) against objectKeys (visiongateway.go:465; enrichment.go:437).
- ProcessSidecar.Enrich / Runner.Enrich: callers are runForkEnrichment and tests. Not reused; enrich.go:243-282 confirms the point-id preflight, the exclusive lock and the fence.
- Image2TextConfig, ChatEndpoint (chatmodel.go:378-396), install_model_construction, allow_endpoint (canonical_bootstrap.py:104-112, connect allow-list by resolved IP).
- ListByKBIDWithOptions (document.go:150-235); new DocumentIngestionStatus has no callers yet.
- SQLStore.ObjectInventory (store.go:134, doc-scoped) has one dynamic caller, runner.go:144. DatasetObjectInventory is a new sibling read.
- JSONDumps has 4 non-test callers; JSONDumpsIndent is a new sibling. pyvalue has no Python-equality helper (pyvalue.go and json.go API listed).
- Sidecar main / request_schema / BUDGETS / isolate: one new dispatch branch.
- Guards: S4 writers are the export and the human editor. S4 readers are the export, the A/B and R8. The S5 writer is the A/B only. The record guard reaches the A/B only.
- Serena: Python is not indexed in the active Go project. The method values at AE:1260/1263 were read directly. This is a gap, and it stays assigned to the code-time step the design names (K15).

## Findings (severity-ranked)

### 1. Medium. The U11b merge oracle contradicts the specified merge
UNIT: U11b. VERDICT: FAIL. VERIFIED (codex; checked against gold:207-219).
REASON: §3.3 (design:167) builds `prior_by_key` from all prior records, but design:163 and U11b (:324) generate the goldens from vendored `merge_exported_candidates(prior', fresh)`, where prior' has the scanned-but-unrefreshed records removed. When two prior records share a candidate_key and the last one belongs to a dropped document, the two give different label carry-over. Codex executed the vendored body: the all-prior lookup leaves fresh A unlabelled, and the prior' oracle carries "merge".
EVIDENCE: design:163,167,324; vendor/.../artifact_gold_service.py:207 (`prior_by_key` over the argument list) and :215-217.
SCOPE: the U11b golden generator and its pins. Build the oracle from prior_by_key over the full prior and from the S5(a) retention filter. Add the cell "duplicate key + a zero-fresh scanned document" next to AE-8.

### 2. Medium. NaN/±Infinity in labelled records cannot cross the A/B request as specified
UNIT: U11c/U11d. VERDICT: FAIL. VERIFIED.
REASON: design:251-253 sends `records` as a `json.RawMessage` produced by `pyvalue.JSONDumps`, and JSONDumps writes NaN/Infinity by name (K17). The sibling caller marshals the whole request with `json.Marshal` (visioncanonical/enrich.go:131). Go's encoder validates RawMessage output, so a NaN literal fails, and enrich.go:131 maps that failure to ErrLimit. A hand-edited labelled record carrying NaN (the design accepts this shape: Decision 15, AX-22) therefore fails the A/B with a misleading code.
EVIDENCE: design:122,251-253,379,426; internal/visioncanonical/enrich.go:131-134; internal/pyvalue/json.go:445.
SCOPE: the abstain envelope encoding in visioncanonical, and abstain_frames.json. Specify how the frame is assembled: a hand-built envelope around the JSONDumps bytes, or refuse non-finite values with `abstain_record`. Extend AG-8 with a NaN/Infinity cell through the real Go caller and the Python reader.

### 3. Medium. The Abstain attempt (and the export's dry-run attempt) under-specify New's required fields
UNIT: U11d. VERDICT: FAIL. VERIFIED (codex for TaskID; in-model for Collection and the export).
REASON: `New` rejects an empty TaskID and a non-ordinary Collection (gateway.go:274-276). §3.5 points 1-3 are called "the whole diff" and relax only DocID. §3.5 :272-274 gives neither the A/B Abstain attempt nor the export's dry-run enrichment attempt a TaskID, and does not give the A/B a Collection. The implementer must invent them; AG-2 "DocID "" → accepted" cannot pass with only the stated fields.
EVIDENCE: design:262-266,272-274; gateway.go:274-276; ProcessSidecar.Enrich passes TaskID: rowID (enrich.go:170,256).
SCOPE: §3.5 text plus AG-2. Name the values: for example Collection = ragflow_<kb.tenant_id> and TaskID = the request_id (not persisted, no ingestion task, no lease), for both the export and the A/B attempts. Pin them in AG-2.

### 4. Medium. Acceptance step 3 does not prove that the crops are inventoried (G-a)
UNIT: U13 acceptance (§6, G-a). VERDICT: FAIL. VERIFIED.
REASON: "At least one decision is not no_crop" (design:438) is also met by `lane_off` (AE:1256-1258, which returns before any storage read) and by `error` (an existing but unreadable crop, AE:1074-1076, with no model call). G-a (:447) is closed on this signal.
EVIDENCE: design:437-441,446-448; vendor artifact_enrichment.py:1256-1258,1074-1076.
SCOPE: §6 step 3 and §7 G-a only. Require at least one decision in {merge, split, abstain} and a stub transcript line for that candidate's crop-order member_ids. Report the inventory coverage per candidate.

### 5. Low. Canonical equality in the Go merge has no stated semantics (in-model)
UNIT: U11b. VERDICT: FAIL (spec gap). VERIFIED.
REASON: The fork carries a label on `old.get("canonical") == fresh.get("canonical")`, which is Python `==`: dict equality ignores key order, 1 == 1.0 == True, and NaN != NaN. pyvalue has no equality helper. Decoded values are ordered `*pyvalue.Dict`, so an implementer may compare JSONDumps bytes, which is key-order sensitive. AE-2/AE-3 do not kill that mutant. A hand-edited canonical with reordered keys would then lose its label.
EVIDENCE: gold:216; internal/pyvalue/json.go:19-65 (Dict API, no Equal); design:351-353.
SCOPE: U11b. Specify a Python-equality helper over the pyvalue domain, and add an AE cell "canonical keys reordered → label carried".

### 6. Low. Decision 2/6 DONE re-check: an undeclared deviation (in-model)
UNIT: U11f. VERDICT: FAIL (doc). VERIFIED.
REASON: The fork's per-document re-check is `str(doc.run) != TaskStatus.DONE.value` on document.run (ragflow_p1/scripts/export_abstain_candidates.py:66-68), and its list filter is `run=DONE`. Decision 2/6 instead applies the lab status expression: the task status first, `run` only when there is no task (document.go:163-177). It is called "Fork parity" (design:113) but is not listed as a D-row. Where the newest task's status and document.run disagree, the lab and the fork scan different sets.
EVIDENCE: design:109,113; fork script :66-68; internal/dao/document.go:163-177.
SCOPE: §3.7. Add a D-row stating the source of the status (lab parses write ingestion_task, K13). No code change.

### 7. Low. No pin for "A/B gateway refusal → no S5" (in-model)
UNIT: U11f. VERDICT: FAIL (pin gap). VERIFIED.
REASON: §3.4 A/B step 8 (:221-222) ends the command on a gateway refusal with no write. AX-23 pins this for the export only. AG-3 pins the gateway recording, not the command outcome. A mutant that ignores Refusal() in AbstainAB survives.
EVIDENCE: design:221-222,380,421.
SCOPE: §5. Add an AB cell: the fake sidecar asks for an out-of-set key → 403 → exit 1, the S5 bytes are unchanged, and the lock is released.

### 8. Low. The Abstain exclusion list omits VisionCollection (in-model)
UNIT: U11d. VERDICT: FAIL (hardening). VERIFIED.
REASON: §3.5 point 1 (:263) makes Abstain exclude Enrichment, VisualGraph, Chunks, Objects and Chat, but not VisionCollection/VisionSettings, so `initVision` would still run (gateway.go:319-323). The choke still blocks every vision route, so no write opens; the rule is incomplete only for AG-2.
EVIDENCE: design:262-263; gateway.go:319-323.
SCOPE: §3.5 point 1 plus one AG-2 cell.

## Answers to the brief's questions
(a) No write path and no cross-tenant read. The choke admits only GET /objects/get and GET /objects/exists. Both check the exact (bucket, key) against objectKeys, which is built from the KB-bucket ∩ dataset inventory. ObjectExists and GetObject are read callbacks. Qdrant, state, enrichment, put and delete are all behind the choke. Findings 3 and 8 are construction gaps, not openings.
(b) Yes. crop_member_ids sits outside `canonical` and generator_version is not in canonical_descriptor (gold:59-79,172-194), so candidate_key and carry-over are unchanged. S5(a) is pinned by AE-5, AE-6 and AX-5b; S11 by AX-6, AB-5 and AB-5b. The oracle mismatch (finding 1) and the equality gap (finding 5) remain.
(c) Mostly. indent/ensure_ascii (K16 vs AB-10/AX-22), the isoformat (K22, AB-7b) and missing collection → [] (AE:155-159 via the dry-run exists route, AX-17) are correct. The exceptions are the merge oracle (1), the NaN wire (2) and the run-status source (6).
(d) No path found. An empty model sends no slot, so the endpoints are the gateway only. vlm_unresolvable sends no slot. A construction exception requires a slot, and Go guards that slot before the spawn. allow_endpoint enforces a socket connect allow-list by resolved IP (canonical_bootstrap.py:104-112). A factory that ignores api_base therefore fails to connect (decision `error`) and does not reach a paid host. SideEffectDenied is a BaseException (canonical.py:42), so a 403 is not swallowed by id2image's `except Exception`.
(e) The unit graph is coherent. The pin gaps are 1, 5 and 7.
(f) The implementer would have to guess at findings 2, 3 and 5.

## Verified clean
- K4/K5 match enrichment.go:107-129,193-298 and gateway.go:395-398.
- K7 matches gateway.go:529-540 (500 is not recorded), visiongateway.go:455-476 and enrichment.go:423-450.
- The chat stub keys adjudications by list equality on the locator member_ids (chat_stub.py:209), which is consistent with S11.
- The fork scripts' flows, exit codes and stdout match §3.2 (run_abstain_ab.py, export_abstain_candidates.py).

## Tests touched
None (design review).

## Verdict
SHIP WITH FIXES. Fix 1-4 in v2. 5-8 are small text or pin additions. None is Critical or High.
