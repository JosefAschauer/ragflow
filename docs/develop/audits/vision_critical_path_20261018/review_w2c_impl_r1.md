# W2c implementation review, round 1 (2026-10-23)

Reviewer: codex gpt-6-astra (profile: default), verified in-model by the codex-code-reviewer agent.
Scope: worktree /home/jo/rf/ragflow_go-w2c, branch lab/w2c, `git diff 2c7f26259..51a664698` (7 files, 851-line patch).
Design: w2c_audit.md r1 §3-§6 (after review_w2c_audit_r1.md). Raw Codex output: session scratchpad `codex-w2c-impl-r1.out`.

## Verdict

SHIP. No verified defects. Two non-blocking notes below (one doc-wording nit, one W2d residual).

## Impact checked

CodeGraph CLI from the worktree (index present); Codex additionally used Serena find_referencing_symbols for
Registry.build and serveChecked (closure sites).

| Symbol | Tool | Callers / readers / writers |
|---|---|---|
| Registry.build | CodeGraph + Serena | Register <- route/frame.go <- route/route.go:590 (query mode only). Writes e.collections; read only by serveQdrant (gateway.go:156). labdata's same-named helpers are a different package. |
| serveQdrant | CodeGraph | ServeHTTP only. Kind switch sites: :161 (new doc-meta gate), :210 (vision), :227, :464; answerIndex :559 (text only). |
| serveScroll | CodeGraph | serveQdrant only; calls checkScroll, chainKey, restartChain/useOffset/settleChain, serveChecked. |
| serveChecked | CodeGraph + Serena | serveQdrant (S17/S26 closure) and serveScroll (scrollPoints/remember closures); calls checkPoints. |
| checkScroll | CodeGraph | serveScroll; test helper shapeOf (gateway_test.go:501). |
| checkMetaFilter | CodeGraph | checkScroll only. |
| matchValueClause | CodeGraph | checkMetaFilter only. |
| checkRetrieve | CodeGraph | serveQdrant only (shared S17/S26 envelope). |
| checkPoints | CodeGraph | serveChecked, serveNeighbours (the latter unchanged, documents=false). |

Fork readers re-checked against the vendored tree: get / get_document_metadata_or_raise (S26), get_flatted_meta_by_kbs
(S27, condition {"kb_id": list} -> always match.any, metadata index skips the dataset_ids merge in _build_filter),
get_metadata_for_documents -> _search_metadata (S28, kb_id str -> match.value; the answer-path caller
enrich_chunks_with_document_metadata always passes a non-empty id list), filter_doc_ids_by_meta_pushdown (exists
only). Writers (insert/update/delete/_drop_empty/batch_update/create_doc_meta_idx/delete_idx) all stay RefusalRoute.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| - | - | - | No verified defects. | - | - |

Notes (not findings):
- N1 (doc nit, Low): vision_sidecar/ANSWER.md:163 "which Go serves (W2c)" carries a workstream tag; the file already
  uses W-tags throughout, so it is consistent with its convention. Optional.
- N2 (W2d residual, pre-existing design, SUSPECTED reachability): restartChain (gateway.go:510) lets a second
  identical first page invalidate a concurrent run's pending offset. If answer mode ever runs two identical S27
  scrolls (same kbs) concurrently under one token, the slower one's continuation is refused (RefusalContinuation,
  fails the turn). Not reachable today (no answer mode in Go); record for W2d's concurrency check.

## Verified clean

- Gate ordering: route allow-list -> collection membership (RefusalCollection for another tenant's doc-meta) -> doc-meta
  route gate (GET info, POST /points/query, PUT /index -> RefusalRoute) -> query-string and body checks for the
  admitted routes.
- S26: checkRetrieve envelope (one id, with_payload true, with_vector ["dense"], no filter); answer checked on payload
  kb_id only (documents=false), empty result admitted, non-200 relayed (serveChecked only checks 200).
- S27/S28 (checkMetaFilter): filter must be exactly {"must": [...]}; S27 = one kb_id match.any clause, every value a
  non-empty delegated string; S28 = exactly kb_id match.value (delegated string) + id match.any (non-empty strings),
  either order; nulls, duplicate clauses, non-string kb, kb as list with ids, extra must_not/is_empty/third clause all
  refused. Envelope via readEnvelope + limit 256. Pages checked on kb_id only (documents=false).
- Continuation: unchanged chain machinery, keyed on collection + first body; doc-meta chains pinned (no preceding page,
  forged offset, replay, restart, cleanup after refused page).
- Cross-kind: S27/S28 on text fall to documentScrollLeaf/hydrationLeaf and are refused; on vision to groupLeaf and are
  refused; S16/S18/S25 bodies on doc-meta refused. S17's envelope on doc-meta is identical to S26 and is admitted
  as S26 — correct (audit §3 item 3 states the envelopes are identical; §6 P-K4's "S17 refused" cell was not
  satisfiable); the S25 replacement rows exercise cardinality and vector refusals.
- Registry collision check: tenant ids are sorted/distinct and dataset ids distinct and underscore-free, so add()
  fires only on genuine cross-kind coincidences (tenant "doc" + dataset "meta" vs tenant "vision"); pinned both ways.
- testdata/doc_meta_requests.json `cases` equals recorded_doc_meta.json (verified by JSON comparison).
- Pins vs §6: every cell P-S26a..P-K6 has an assertion; refusal rows assert 403, code, zero forwarding and ledger.
- Docs/comments (registry.go package comment S1-S25 + S26-S28, shapes.go, gateway.go, QUERY.md, ANSWER.md) match the
  code.

## Tests touched

internal/forkquery/gateway_test.go (TestRefusals rows, TestDocMetaRequestsAreAdmitted,
TestDocMetaScrollsContinueByTheChainRule, TestDocMetaByIDIsCheckedByDataset, TestDocMetaPagesAreScopedByDataset,
TestVisionCollectionsAreDerived, TestRegisterValidates); testdata/doc_meta_requests.json. Not run by the reviewer
(shared native build root); mutants m01-m18 not re-run.
