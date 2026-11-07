# Review: readiness_plan.md v2, round 2 of 2 (cap) (2026-11-07)

Reviewer: codex gpt-6.1-sol (profile: default), TIER regular. Scope: the delta `ff9b381fa..HEAD` on
`readiness_plan.md` against the r1 findings F1-F13. Every Codex claim below was re-checked against the code by the
codex-code-reviewer agent. R2-5 is the agent's own finding. Raw Codex output:
`/tmp/claude-1000/-home-jo-rf-ragflow-go/a65a56b5-e316-4d81-b4ca-23edb48eaddb/scratchpad/codex_readiness_r2.out`.
Codex ran with `-s read-only`. `git status` was unchanged after the run.

## Impact checked

The CodeGraph index is initialized and up to date. Codex used the CLI `impact`/`callers`/`callees`/`node`/`explore`,
plus Serena references for the `runDocumentTask` callback. The agent cross-checked with Read and literal grep.

| Symbol / surface | Tool | Found |
|---|---|---|
| Qdrant `CreateChunkStore` | CodeGraph impact/callers | 4 production callers: tenant store (`service/tenant.go:334`), wiki map (`wiki_map_store.go:148`), skills (`skill_indexer.go:934`), memory (`memory_message_service.go:392`) |
| `InsertChunks` | CodeGraph impact/callers | 10 production callers: pipeline executor, compile writer/wiring, wiki contribution/map, `chunk.go:1574`, datasetnav, memory |
| `Search` / `DeleteChunks` / `UpdateChunks` | CodeGraph impact/callers | 60 / 20 / 14 production callers (retrieval, agentic RAG, graph, wiki, skills, memory, navigation, connectors, admin delete, rename) |
| All five WP1 methods | CodeGraph | 102 distinct production caller functions; 82 lie outside the files WP1 cites. WP1's enumeration-first deliverable covers them in principle. These are not 82 missing capabilities. |
| `RunSQL` | CodeGraph callers | 2 consumers: `ChatPipelineService.useSQL` (`chat_pipeline.go:3552,3567,3598`) and `fetchAggregateChunks` (`:4224`) |
| `SkillIndexerService` | CodeGraph node | Writes use `IndexDocument` (`skill_indexer.go:201`), which WP1 names |
| Both `datasetStructureSupported` guards | CodeGraph callers | Writer guard: 3 callers. Service guard: `GetDatasetStructure` (`dataset_structure_graph.go:986`) |
| `defaultRunDocumentTask` | CodeGraph + Serena | Fork branch `ingestion_service.go:1288-1294` (comment cites rebase invariant L19) |
| Custom-pipeline refusals | CodeGraph (Codex); grep (agent) | `dataset/fork_routes.go:210-212` **and** `forkrun/admit.go:146` `refuseCustomPipeline`, called at `forkrun/runner.go:239` and `admit.go:256` |
| Fork chat SQL path | Read (agent) | `chat_fork.go:230` frame → `canonical_answer.py:645` `dialog_service.async_chat` → `dialog_service.py:3975-3977` returns `None` on Qdrant |

## Q1: r1 findings

| # | Disposition | Evidence |
|---|---|---|
| F1 memory/skills | RESOLVED | `readiness_plan.md:47` names the non-dataset indexes, `IndexDocument`, search shapes and acceptance cells |
| F2 wiki/datasetnav | RESOLVED | `:47` names both paths, and the full CodeGraph enumeration comes first |
| F3 custom pipelines/`paper` | RESOLVED in scope; see R2-5 for a missed refusal site and invariant | `:52` |
| F4 completion options | RESOLVED | `:50` |
| F5 community reports | RESOLVED | `:27-29,48,50` |
| F6 R10 | RESOLVED | `:34-35,52,155` |
| F7 SQL | PARTIAL: back in scope and sized, but the design does not reach fork chat (R2-1) | `:62,154` |
| F8 detached generation | RESOLVED | `:50,150` |
| F9 second guard | RESOLVED | `:47` |
| F10 freeze gate | PARTIAL: every WP gates the freeze, but final acceptance can come before them (R2-2) | `:60,92-94,157` |
| F11 second chain | RESOLVED: 39 vs 31 after resizing, no longer equal; text is correct | `:87-88` |
| F12 upstream merges | PARTIAL: WP17 exists, but its scenario counts contradict its own cap (R2-3) | `:63,111-117,158` |
| F13 allowance | RESOLVED | `:65-67,109-115` |

## Findings

| # | UNIT | VERDICT | Sev | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|---|
| R2-1 | WP16 SQL retrieval | FAIL | Medium | Implementing Go `RunSQL` and removing `RefuseSQLRetrieval` does not bring SQL to fork chat. Fork turns are answered by the vendored Python `dialog_service.async_chat`, whose `use_sql` returns `None` on Qdrant. WP16 has no bridge: neither a sidecar SQL path over the side table nor routing `field_map` dialogs to Go's `useSQL`. The upstream contract also covers an execution-error repair loop, the aggregate secondary chunk fetch and the multi-KB filter. A MySQL dialect needs its own text2sql/repair prompts and `addKBFilter`/`buildChunkFetchSQL` variants. The side-table mirror also has no update/delete/reparse lifecycle. A >2x error is not proven. Judgment: 8-10 days once the bridge is in. | `readiness_plan.md:62`; `chat_fork.go:230,355-356`; `canonical_answer.py:645`; `dialog_service.py:3975-3977`; `chat_pipeline.go:3543-3598,4224` | WP16 design and size: name the bridge, the query matrix and mirror lifecycle ownership; D10 text | VERIFIED |
| R2-2 | Final acceptance vs freeze | FAIL | Medium | WP14's dependencies (`WP2-WP7, WP5; WP10`) leave out WP8, WP11, WP12, WP16 and WP17. The freeze rule needs those merged *and* WP14 passed, but not WP14 passed *after* them. A connector change or an upstream merge can therefore land after the recorded A1-A12 run and still meet the rule. WP17 re-runs only the "touched goldens". This is a regression introduced in v2. | `readiness_plan.md:60,63,84,92-94,157` | WP14 dependency column, §3 and D13: the recorded A1-A12 run happens on the build that contains every required WP and the last merge | VERIFIED |
| R2-3 | WP17 merge counts | CONCERN | Low | The BP (D14) allows the next GA tag plus at most one later tag, which is 2 merges. The expected and pessimistic scenarios budget 3 and 5 merges and claim the cap limits them. Either use 2 merges (expected 212 → about 2027-04-18, pessimistic 212 → about 2027-07-26) or say that the larger counts assume the operator overrides the BP. | `readiness_plan.md:63,111-117,158` | §4 table and text | VERIFIED (arithmetic) |
| R2-4 | §3 chain length | CONCERN | Low | The 39/31 chain sums are correct but stop at the freeze inputs. With WP14 (and WP15) the first chain is 48 (55) agent-days. The "8-9 weeks even with unlimited parallelism" figure should name what it ends at. This has no effect on dates: the plan is throughput-bound. | `readiness_plan.md:87-89` | §3 text | VERIFIED (arithmetic) |
| R2-5 | WP6 custom pipelines and upstream chunkers on fork datasets | CONCERN | Medium | WP6 cites only the dataset-create refusal. The same refusal also sits in `forkrun.refuseCustomPipeline`, run by `Runner.Run` and by re-parse admission. Both slices also contradict rebase invariant L19 as currently written: "a fork-profile document never falls back to the canvas pipeline, and a custom pipeline in a fork-profile dataset is refused". The sidecar plan mode also refuses parser pairs other than `naive`/`general`. The plan does not schedule an L19 amendment in `go_lab_rebase_prompt.md` or a verifier update, so the next rebase verifier run would flag the change. | `readiness_plan.md:52`; `forkrun/admit.go:146,256`; `forkrun/runner.go:239`; `ingestion_service.go:1288-1289`; `go_lab_rebase_prompt.md:924-931` | WP6 enumeration list: every refusal site plus the L19 amendment (same commit, rebase-safe rule) | VERIFIED |

## Q2: sizing

The WP1 (14.5), WP2 (20), WP4 (16) and WP6 (34.5) blockers match the cited code. No >2x error is shown for any of them.
WP1's 2.5 days for non-dataset collections and match shapes is the thinnest part, given 102 production caller functions.
It holds only because the enumeration (0.5) decides the scope, and risk 12 records that. WP16's 5 days is not supported
until R2-1 is designed. WP17's 4 days per merge is a labelled judgment from D15 and is consistent with that history.

## Q3: arithmetic (checked independently by Codex and the agent)

WP0-WP16 = 177. 177 × 1.15 = 203.55 ≈ 204. WP1 parts sum to 14.5, WP2 parts to 20, and WP6 parts to 41.5, which the
plan reduces to 34.5 by judgment. Merges add 8, 12 and 20 days, giving 212, 216 and 224. At the stated rates that is
15.14, 21.6 and 37.33 weeks. Adding 0.5, 2 and 2 weeks gives 2027-02-24, 2027-04-21 and 2027-08-09, all correct.
Only R2-3 changes a number.

## Q4: scope gaps

The only remaining gap is SQL retrieval on fork chat (R2-1): it now has a WP, but the WP's design does not reach the fork
answer path. No other upstream capability or fork feature is left without a WP. The WP1 enumeration has not been done
yet, so full coverage is still a deliverable rather than evidence.

## Remaining risk

- R2-1 and R2-5 are gaps in the plan's design over **pre-existing** refusals: the Qdrant SQL bypass in the fork, and
  invariant L19. R2-2 is a **v2 regression** in the gate ordering. R2-3 is a **v2 inconsistency** with no schedule
  risk, because correcting it shortens the estimate.
- Net effect on the estimate: WP16 grows by about 3-5 days and the merge counts shrink by 4-12 days. The expected date
  stays at about 2027-04-21 ± 1 week.
- The 2.5-day budget for WP1's non-dataset slice depends on the enumeration's outcome (risk 12).

## Verdict

Codex: **REWORK**. Agent after verification: **OK WITH RECORDED GAPS**. This is the second round, the cap. All five
findings are bounded text and sizing edits, and none moves the expected date by more than about a week. R2-1, R2-2
and R2-5 are binding on the next step: on WP16's design, on the WP14/D13 wording before any WP14 work, and on WP6's
enumeration. The operator decides between merging v2 with these gaps recorded and a v3 edit.
