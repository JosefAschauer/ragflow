# WP3 mutation record (U1-U9)

Date 2026-11-10. Branch `lab/wp3-adapter`. Design `wp3_design.md` v2.1, pin table §6.

Method: each mutant is one textual edit applied to a scratch copy of the file, overlaid read-only on the source
tree inside the offline builder (`BUILDER_EXTRA="--mount type=bind,src=<mutant>,dst=/src/<file>,readonly"
docker/go-lab-test.sh -run <pins> <pkg>`). The worktree is never edited. A mutant is KILLED when a named pin fails,
SURVIVED when the run passes. Build root `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-budget`.

Totals: 84 mutants run, 82 killed, 1 equivalent (M3-5), 1 survived without a pin cell (M6-14); review round 1 adds
5 mutants, all killed (section "Review r1"), so 89 run, 87 killed. Two first attempts did
not compile (M1-6 and M3-7) and were rewritten, then killed. M2-4 and M4-2 were not run (reasons below).

## U1 route typed entry (`internal/forkquery/route`)

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M1-1 | P5 (C-7) | `APIKeys["kb_id"]` → `"datasetid"` | KILLED: `TestKeyMappingAndVector`, `TestGoldens` |
| M1-2 | P6 | `pyvalue.Native`: `*big.Int` → `x.String()` | KILLED: `TestRetrieveEqualsServe`, `TestRetrieveKeepsEngineNamesAndNumberKinds` |
| M1-3 | P6 | `ranked.answer` renames the chunks by `APIKeys` (API names on the typed path) | KILLED: `TestRetrieveKeepsEngineNamesAndNumberKinds` |
| M1-4 | P6 | `ranked.render` skips the rename | KILLED: `TestGoldens`, `TestRetrieveEqualsServe` |
| M1-5 | P6 | whitespace question answers `Answer{}` (nil lists) | KILLED: `TestRetrieveWhitespaceQuestion` |
| M1-6 | P7 | `errorOf`: every lab error marked a refusal | KILLED: `TestRetrieveWithoutUser` (first attempt did not compile) |
| M1-7 | P7 | `errorOf`: code always 100 | KILLED: `TestRetrieveErrorsEqualTheEnvelope` |
| M1-8 | P7 | `errorOf`: `tryExc` unwrapped (lost) | KILLED: `TestRetrieveErrorsEqualTheEnvelope` |
| M1-9 | P12 (R-7) | empty-user check removed | KILLED: `TestRetrieveWithoutUser` |
| M1-10 | R-7 deadline | a given deadline replaced by `Deadline(now)` | KILLED: `TestRetrieveDeadline` |

## U2 classifier (`internal/dao`)

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M2-1 | P4e | compare with `len(kbIDs)` instead of the distinct ids | KILLED: `TestForkProfileClassify` |
| M2-2 | P4 | mixed answers `ForkAll` | KILLED: `TestForkProfileClassify` |
| M2-3 | failure state | DB error swallowed as `ForkNone` | KILLED: `TestForkProfileClassify` |
| M2-4 | collation guard | `len(profiled) == 0` → `matched == 0` | not run: sqlite compares ids byte-wise, so a row matched under another spelling (MySQL collation) cannot be built in the unit tier |

## U3 adapter (`internal/forkquery/retrieval`)

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M3-1 | P7b (R-5) | a Go `int` in the payload | KILLED: `TestRetrieveThroughTheShell` |
| M3-2 | C-2 | `lexical_only` refusal removed | KILLED: `TestAdapterRefusals` |
| M3-3 | P7b/P11 (Q12) | `page_size` refusal removed (101 reaches the route's ValueError, code 100) | KILLED: `TestAdapterRefusals` |
| M3-4 | forward rule | an empty `conditions` list forwarded | KILLED: `TestForwardForRefusal` |
| M3-5 | forward rule | a `disabled` meta_data_filter forwarded | EQUIVALENT: the route serves a disabled filter (`route.go`, `case "disabled"`), so no behaviour differs |
| M3-6 | P13 | the context deadline ignored | KILLED: `TestDeadlineIsTheEarlier` |
| M3-7 | P3 | nil adapter answers another error | KILLED: `TestNilAdapter` (first attempt did not compile) |
| M3-8 | Q17 | route refusal mapped without `Refusal` | KILLED: `TestForwardForRefusal` |
| M3-9 | P7b (C-4) | `knn_num_candidates` dropped | KILLED: `TestRetrieveThroughTheShell` |
| M3-10 | Q13 | scope refusal only for `document` | KILLED: `TestAdapterRefusals` |

## U5 agent (`internal/agent/tool`)

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M5-1 | P1a | branch taken on `ForkNone` (`!= ForkMixed`) | KILLED: `TestAgentPlainSetTakesTheUpstreamPath` |
| M5-2 | P3a | nil adapter falls through to upstream | KILLED: `TestAgentForkSetRefusals`, `TestNLPRetrievalAdapterRefusesForkProfileDatasets`, `TestAgentToolsCarryTheForkRefusal` |
| M5-3 | P4a | mixed refusal removed | KILLED: `TestAgentForkSetRefusals` |
| M5-4 | P2a (i) | enhancer `RetrieveByChildren` called on the fork branch | KILLED: `TestAgentForkSetIsServed` |
| M5-5 | P8 (R-8) | k nil mapped to weight 1.0 | KILLED: `TestAgentForkRequestMapping` |
| M5-6 | P8 | `1-k` dropped (`k` sent) | KILLED: `TestAgentForkRequestMapping`, `TestAgenticSearchToolsOverAForkSet` |
| M5-7 | P8 | TopK default `3*TopN` | KILLED: `TestAgentForkRequestMapping` |
| M5-8 | P8 | `OnlyOriginalText` no longer excludes compilation | KILLED: `TestAgentForkRequestMapping` |
| M5-9 | P8 (C-2) | `>= 0.99` refuses k = 0.99 | KILLED: `TestAgentForkRequestMapping` |
| M5-10 | P12 | tenant id passed as the user | KILLED: `TestAgentForkIdentity` |
| M5-11 | P14 | `CitedContent` read from `content_with_weight` | KILLED: `TestAgentForkSetIsServed`, `TestAgentReferencesShowTheCitedText` |
| M5-13 | P8 | `DocScope` dropped | KILLED: `TestAgentForkRequestMapping` |
| M5-14 | P8 | `RerankID` dropped | KILLED: `TestAgentForkRequestMapping` |
| M5-15 | P14 | reference content reads `Content` | KILLED: `TestAgentReferencesShowTheCitedText` |
| M5-16 | P14 | prompt reads the cited text | KILLED: `TestAgentReferencesShowTheCitedText` |
| M5-17 | P4n (C-3) | navigation uses `Classify == ForkAll` instead of the any-profile check | KILLED: `TestDatasetNavigationIsRefusedBeforeTheNavSearch` |
| M5-18 | P4n | navigation answers `ErrForkRetrieval` | KILLED: `TestDatasetNavigationIsRefusedBeforeTheNavSearch` |

(M5-12 was not assigned.)

## U6 RetrievalTest family (`internal/service/chunk`, `internal/service`)

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M6-1 | P1b | branch on `ForkNone` | KILLED: `TestRetrievalTestForkScopes` |
| M6-2 | P2b | labels nil | KILLED: `TestRetrievalTestForkSetIsServed` |
| M6-3 | P3b | nil adapter falls through to upstream | KILLED: `TestRetrievalTestForkScopes`, `TestRetrievalTestRefusesForkProfileDatasets` |
| M6-4 | P4b | mixed refusal removed | KILLED: `TestRetrievalTestForkScopes` |
| M6-5 | P9 | resolver skipped (config ignored, searchbot defaults sent) | KILLED: `TestRetrievalTestForkSearchApp` |
| M6-6 | P9 (R-1) | branch before the search_id block (64 candidates, no rerank, request filter) | KILLED: `TestRetrievalTestForkSearchApp`, `TestRetrievalTestForkRefusals` |
| M6-7 | P9 | `tenant_rerank_id` passed as `rerank_id` | KILLED: `TestRetrievalTestForkRefusals` |
| M6-8 | P9 | refusal swallowed (empty success) | KILLED: `TestRetrievalTestForkSearchApp`, `TestRetrievalTestForkRefusals` |
| M6-9 | P12 | tenant id passed as the user | KILLED: `TestRetrievalTestForkSetIsServed` (team-member cell) |
| M6-10 | P15 (R-3) | Ask ignores `*forkretrieval.Error` | KILLED: `TestAskServiceNamesTheForkRefusal` |
| M6-11 | P14 | `ChunksFormat` content reads `Content` | KILLED: `TestAskOverForkChunks` |
| M6-12 | P14 | the prompt reads the cited text | KILLED: `TestAskOverForkChunks` |
| M6-13 | P2b (i, C-6) | `RetrievalByChildren` on the fork branch | KILLED: `TestRetrievalTestForkSetIsServed` |
| M6-14 | §2 hoist step 1 | Go embedding-agreement check kept on the fork branch | SURVIVED: no design cell pins the skip; it differs only where Go's and the route's model agreement disagree, a world the unit fixtures do not build |
| M6-15 | P15 (R-3) | Ask ignores `ErrForkMixedRetrieval` | KILLED: `TestAskServiceNamesTheForkRefusal` |

## U7 SearchDatasets family (`internal/service/dataset`)

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M7-1 | P1c | branch on `ForkNone` | KILLED: `TestSearchDatasetsForkScopes`, `TestSearchDatasetsRefusesForkProfileDatasets` |
| M7-2 | P2c (iv) | API rename skipped (engine names on E9) | KILLED: `TestSearchDatasetsForkSetIsServed` |
| M7-3 | P3c | nil adapter falls through | KILLED: `TestSearchDatasetsRefusesForkProfileDatasets` |
| M7-4 | P4c | mixed refusal removed | KILLED: `TestSearchDatasetsForkScopes`, `TestSearchDatasetsRefusesForkProfileDatasets` |
| M7-5 | P10 | saved values ignored | KILLED: `TestSearchDatasetsForkRequestMapping` |
| M7-6 | P10 (C-4, U7 binding) | candidates not raised to `knn_top_k` | KILLED: `TestSearchDatasetsForkRequestMapping` |
| M7-7 | P10 (Q11) | dataset ids appended to the documents | KILLED: three `TestSearchDatasetsFork*` |
| M7-8 | P10 | scope ignored | KILLED: `TestSearchDatasetsForkRefusals` |
| M7-10 | P10 (R-2) | saved meta filter not forwarded | KILLED: `TestSearchDatasetsForkRefusals` |
| M7-11 | P10 | `metadata_condition` not forwarded | KILLED: `TestSearchDatasetsForkRefusals` |
| M7-12 | P2c | labels nil | KILLED: `TestSearchDatasetsForkSetIsServed` |
| M7-13 | P10 | saved rerank not sent | KILLED: `TestSearchDatasetsForkRequestMapping` |

(M7-9 was not assigned.)

## U8 dify and MCP (`internal/handler`)

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M8-1 | P1d | `ForkNone` branched | KILLED: `TestDifyRetrievalPlainDatasetTakesTheUpstreamPath` |
| M8-2 | P3d | nil adapter falls through | KILLED: `TestDifyRetrievalRefusesForkProfileDatasets` |
| M8-3 | P11 (R-6) | `top_k <= 0` no longer 400 | KILLED: `TestDifyRetrievalForkRequestMapping`, `TestDifyRetrieval_TopKOutOfRange` |
| M8-4 | P11 | threshold default 0.2 | KILLED: `TestDifyRetrievalForkRequestMapping` |
| M8-5 | P11 | `top_k > 100` capped silently | KILLED: `TestDifyRetrievalForkRequestMapping`, `TestDifyRetrievalForkErrors` |
| M8-7 | P16 | refusal answered 500 | KILLED: `TestDifyRetrievalForkErrors` |
| M8-8 | P2d | metadata enrichment on the fork branch | KILLED: `TestDifyRetrievalForkDatasetIsServed`, `TestDifyRetrievalForkRequestMapping` |
| M8-9 | P11 | `use_kg` not forwarded | KILLED: `TestDifyRetrievalForkRequestMapping` |
| M8-10 | P16 | fork code 102 (not a refusal) answered 500 | KILLED: `TestDifyRetrievalForkErrors` |
| M8-11 | P11 | `metadata_condition` not forwarded | KILLED: `TestDifyRetrievalForkRequestMapping` |
| M8-12 | P12 | another identity sent | KILLED: `TestDifyRetrievalForkRequestMapping` |
| M8-13 | MCP P4c | (`search.go`) mixed refusal removed | KILLED: `TestMCPRetrievalOverForkDatasets` |
| M8-14 | MCP P2c | (`search.go`) API rename skipped | KILLED: `TestMCPRetrievalOverForkDatasets` |

(M8-6 was not run: an empty `conditions` list is dropped by the adapter, M3-4.)

## U4 wiring (`internal/server/api`)

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M4-1 | P17 | one owner left out | KILLED: `TestWireForkRetrieval` |
| M4-2 | P17 | `shell` not stored in `forkGateway` by `startForkRetrieval` | not run: `startForkRetrieval` needs the sidecar and the workers, so this is left to U10's acceptance run |
| M4-3 | P17 | a gateway without a shell gives a typed-nil adapter | KILLED: `TestWireForkRetrieval` |
| M4-4 | P17 | one adapter per owner instead of one shared | KILLED: `TestWireForkRetrieval` |

## U9

The flipped pins are the P3 cells above: `TestNLPRetrievalAdapterRefusesForkProfileDatasets`,
`TestAgentToolsCarryTheForkRefusal`, `TestAgentHybridSearchCarriesTheForkRefusal`, `TestCanvasRunCarriesTheForkRefusal`,
`TestRuntimeAdapterCarriesTheForkRefusal`, `TestRetrievalTestRefusesForkProfileDatasets`,
`TestSearchDatasetsRefusesForkProfileDatasets` and `TestDifyRetrievalRefusesForkProfileDatasets` now hold "query
workers off". The P2 cells were added beside them (`TestRuntimeAdapterCarriesTheForkRefusal` served half,
`TestCanvasRunServesAForkDataset`, the `*Fork*` tests above). Every mutant on a P3 cell above also names the flipped
pin it killed.

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M9-1 | P18 | nlp backstop guard checks no dataset (`guardFork(ctx, nil)`) | KILLED: `TestRetrievalSearchBackstopRefusesForkProfileDatasets` |

## Review r1 fixes (`review_wp3_code_r1.md`)

Multi-site mutants were applied with a Python edit of the scratch copy (same overlay method).

| Mutant | Finding | Edit | Result |
|---|---|---|---|
| MR-1 | F2 (U6) | workers-off check moved back below the search_id block (into `retrievalTestFork`) | KILLED: `TestRetrievalTestForkScopes` (no workers, unknown search_id: "failed to get search app ... resource not found") |
| MR-2 | F2 (U7) | workers-off check moved back into the branch after the search_id block | KILLED: `TestSearchDatasetsForkScopes` (no workers, unknown search_id: "resource not found") |
| MR-3 | F5 (P1b) | the plain set routed into the fork branch (`fork := scope != dao.ForkMixed`) | KILLED: `TestRetrievalTestForkScopes` (got `lab refused fork_profile`, want the Go embedding-model lookup) |
| MR-4 | F5 (P1c) | the same in `SearchDatasets` | KILLED: `TestSearchDatasetsForkScopes` |
| MR-5 | F3 | `formatDatasetSearchChunks` lets the API twin win | KILLED: `TestFormatDatasetSearchChunksTwinKeys` |

MR-3/MR-4 were already caught by the old P1b/P1c through their `*forkretrieval.Error` check; the cells now assert the
upstream-only observable (the Go embedding-model lookup) rather than "any non-fork error". F6 deleted an unreachable
branch (`dataset_navigation.go`); no mutant applies. F1 is a comment on the pin.
