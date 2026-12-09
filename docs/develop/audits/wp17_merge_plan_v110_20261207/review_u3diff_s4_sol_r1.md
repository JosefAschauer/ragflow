## Impact checked

CodeGraph (`codegraph callers`, main checkout `/home/jo/rf/ragflow_go`, pre-merge index, initialized: 7,651 files),
then each symbol re-read at the worktree `/home/jo/rf/ragflow_go-wp17` (T3).

| Symbol | Callers / readers (CodeGraph, main tree) | Re-read at T3 |
|---|---|---|
| `ModelTypeMap` (`components/model-tree-select.tsx`) | 17 importers (llm-select/next, use-unavailable-value-validation, agent card, parser-form fields, ...) | `img2txt_id: ['vlm']` (tag), `vision_retrieval_id`, `scoring_id` both kept |
| `MarkdownRemarkPlugins` (`constants/markdown-remark-plugins.ts`) | 4 renderers (floating-chat-widget-markdown, highlight-markdown, markdown-content, next-markdown-content) | tag `[remarkGfm,{singleTilde:false}]` + lab `remarkDisplayMath` + `remarkBreaks` |
| `useSelectLlmOptionsByModelType` (`hooks/use-llm-request.tsx`) | 1 production reader: `VisionRagSettings` (`fork-profile/configuration/common-item.tsx:291`), plus its own test | reader indexes only `allOptions[LlmModelType.VisionRetrieval]` (`:292`); dropped `image2text`/`speech2text` groups have no reader (rulings Q-6, Q-12) |
| `ChangeParserDialog` | `DatasetTable` (`dataset-table.tsx:55`), its test harness | fork branch keeps `ChunkMethodDialog` and now also sits in the tag's `ModelResourceAccessUserIdContext.Provider` |
| `DatasetActionCell` | `useDatasetTableColumns` | lab enrichment-override moved into the tag's dropdown menu |
| `ParsingStatusCell` / `ParseCell` (ParseCell not indexed by CodeGraph; read in file) | `useDatasetTableColumns`, test `renderCell` | lab `DocumentIngestOption` + `ArtifactGroupingMark` + STOPPING overlay kept; tag `documentEditButtonDisabled` kept |
| `useChangeDocumentParser` | `DatasetTable`, change-parser-dialog test harness, own test | |
| `useCommitArtifact` | `useWikiDetailContent` | C46 files byte-identical to `refs/wp17/u3-c46d` (see named question) |
| `WikiHistoryDetailContent` | not in the main-tree index (lab C46, added after the index); read in the worktree | |

## Provenance and scope: U3 diff review, unit S4 (web/**), sol round 1 (2026-12-09)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app binary 0.175.0, `-s read-only`, `-C /home/jo/rf/ragflow_go-wp17`,
exit 0). The codex-code-reviewer agent re-checked every finding at T3.

- Scope: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/review/s4_web.diff` (93 paths, 22 remerge CONFLICT hunks), read
  at worktree `/home/jo/rf/ragflow_go-wp17` (T3 `3e38ece76`; `refs/wp17/u3-end` = `e18f828b2`).
- Tree after the review: `git -C /home/jo/rf/ragflow_go-wp17 diff --quiet` rc 0; `write-tree` =
  `3e38ece769197c678821e66a28105d976cd41188` (unchanged).

## Named question: C46 Neon r2 N1-N3 (agent-verified at T3)

- `git diff --name-only refs/wp17/u3-c46d refs/wp17/u3-end -- web/` is empty (0 paths). The C46 production and test
  files, and everything else under `web/`, are byte-identical to the c46d snapshot whose mutant logs exist. So the
  c46d mutant results carry to T3 without re-running.
- **N1: pins exist and bite.** `wiki-history-detail-content.test.tsx:1101-1146` (F2d slug-only, F2e page_type-only,
  `it.each` under the `Profiler` at `:350`) and `:1148-1166` (F2f counter-only). `sinceAction()` (`:1062-1081`, expected shape `NoVersionSince` `:1082`)
  asserts the exact key set `[newKey]` and no badge/diff panel on any recorded commit. Production key check
  `wiki-history-detail-content.tsx:39-51` (render-phase reset). Logs `l7/c46d/mut/N1m1|N1m2|N1m3-*.log` (tree
  `a8806fc1`, `mutate: replaced once`, `jest rc=1`) each fail exactly their own pin (F2d, F2e, F2f).
- **N2: pin exists and bites.** R2 (`:738-776`) now asserts that the dialog closes, that Commit and Cancel disappear and
  that the editor keeps `entity edit`, after awaiting B's second page read (`:766-775`). Production gate:
  `hooks/use-commit-artifact.ts:30-33,73-78`. N2m1 (ref cleared in a cleanup) and N2m2 (one-shot latch) both fail R2.
- **N3: pins exist and bite.** L1 (`:825-833`) serves two documents and asserts `[['doc-1','doc-2']]` from the URL
  (`documentIdSets` `:379-388` sorts the ids of each `/documents` read). D1/D2 (`:943-964`) assert zero reads and no
  reference document. The fake `KnownDocuments` (`:212-215`) now holds two documents. Production:
  `hooks/use-wiki-detail-content.ts:194`. N3m1 fails L1. N3m2 fails D1, D2 and L1. N3m3 (`?? ['doc-1']`) fails D1,
  and also D2 and L1. The log explains why: `pageData` is undefined while the page loads, so the fallback fires then
  too (`N3m3-default-doc.log:1092-1107,1035-1050`).
- Verdict on the named question: **N1-N3 closed on T3**, by reading the code plus the c46d mutant logs on byte-identical
  files. The mutants were not re-run in this review.

## package-lock check

`web/package-lock.json` `packages[""]` matches `web/package.json` for dependencies, devDependencies,
optionalDependencies and peerDependencies (0 mismatches). Every direct dependency has a `node_modules/<name>` entry.
No orphaned or missing direct dependency.

## Findings

Shape: UNIT | VERDICT | TAG | REASON | EVIDENCE | SCOPE | STATUS. All three are Codex findings that the agent
re-read at T3 (VERIFIED).

1. S4 | **Low** | **MERGE-INTRODUCED** | The migrated delete-confirmation pin mocks `useIsPipeline` itself. So the
   coverage HEAD had of the path from the URL's `?category=` to the delete-confirm text (the RC-192 pin) is gone. |
   T3 `web/src/pages/agent/version-history/index.test.tsx:44,50-52` (`jest.mock('../hooks/use-is-pipeline', () =>
   ({ useIsPipeline: () => mockIsPipeline }))`) and `:334` (`mockIsPipeline = true`). The real hook,
   `web/src/pages/agent/hooks/use-is-pipeline.ts:4-9`, reads `useSearchParams`. HEAD
   `web/src/pages/agent/version-dialog/index.test.tsx:35-40,257` mocked only `react-router.useSearchParams` and set
   `mockSearch` to `category=DataflowCanvas`, so it exercised the real hook. The tag's test uses the hook mock. No
   other test at T3 imports `use-is-pipeline`. The drop ledger (`dropped_final_explained.tsv` rows 3787-3796,
   RENAMED-OR-REWORDED) maps only the text assertions; the URL-to-hook leg is not mapped. | Test-only:
   `version-history/index.test.tsx` (mock `react-router` search params instead of the hook in the two delete-text
   cases). | VERIFIED
2. S4 | **Low** | **UPSTREAM-OWN** | The case 'hides both chunker variants once one is on the canvas' is vacuous: from a
   `TokenChunker` source no chunker is ever offered. So a mutant that drops the `chunkerSlotTaken` guard survives. |
   T3 `web/src/pages/agent/utils/pipeline-connection.test.ts:129-138`. Production
   `web/src/pages/agent/utils/pipeline-connection.ts:22-36` (`TokenChunker` → Extractor/Compiler/Tokenizer only) and
   `:47-54` (guard). The sibling `utils/__tests__/pipeline-connection.test.ts` has no Parser-source case with a
   chunker on the canvas either. Tag `pipeline-connection.test.ts:130-138` is identical. HEAD `:118-126` pinned the
   lab's earlier `showChunker`/`chunkerOperators` shape, which upstream's rewrite removed. | Test-only: add
   `buildPipelineNextOperators(Operator.Parser, hasTokenChunker)` → `[]`. Report to upstream if wanted. | VERIFIED
3. S4 | **Medium** | **PRE-EXISTING** | A wiki page with more than 100 `source_doc_ids` shows no reference documents.
   `useFetchDocumentsByIds` sends `page_size = ids.length`, the Go list handler rejects sizes above 100, and the hook
   maps the non-zero code to an empty list. | T3 `web/src/pages/dataset/compilation/wiki-history/hooks/use-wiki-detail-content.ts:194`;
   `web/src/hooks/use-document-request.ts:347-380` (`page_size: ids.length`, `code !== 0` → `{docs: []}`);
   `internal/router/router.go:437` → `internal/handler/document.go:586` `common.ParsePagination` →
   `internal/common/pagination.go:30` `MaxPageSize = 100`, validated at `:64-68`. HEAD: the same hook shape, and
   `pagination.go:14` `MaxPageSize = 100` with `ParsePagination` in `ListDocuments`. Not reachable by the merge;
   not run live. | Bug register entry (lab is the register writer). A fix may touch `useFetchDocumentsByIds` (chunk
   the ids by 100) and its tests. | VERIFIED by reading (the >100-id case was not exercised)

Counts: Medium 1 (PRE-EXISTING), Low 2 (1 MERGE-INTRODUCED, 1 UPSTREAM-OWN). No High or Critical. No CODEX-ONLY item.

## Verified clean (Codex, spot-checked by the agent)

- `model-tree-select.tsx`: `vision_retrieval_id` (lab) and `scoring_id` (tag) are both kept, and `img2txt_id: ['vlm']`
  follows the tag's rename. The `image2text`/`speech2text` groups removed from `useSelectLlmOptionsByModelType` are
  ruled drops (Q-6, Q-12; ledger rows 3783/3785). Their only production reader indexes `VisionRetrieval` alone
  (`common-item.tsx:292`).
- `markdown-remark-plugins.ts`: the tag's `singleTilde:false` and the lab's `remarkDisplayMath` are both kept.
- `interfaces/database/dataset.ts`: `ForkParserConfig` carries the lab's `raptor`/`graphrag` and the `Raptor.ext` field.
- `change-parser-dialog.tsx`: the fork branch keeps `ChunkMethodDialog` and gains the tag's owner-id provider.
  `use-change-document-parser.ts`: the fork PATCH path is unchanged; the upstream path gains `parserConfigDefaults`.
  `apply-parser-config-dialog.tsx`: the lab's skipped-count message is kept and the tag's defaults are passed.
- `dataset-action-cell.tsx`: the lab enrichment override moved into the tag's dropdown (`data-testid` kept).
  `parsing-status-cell.tsx`: `DocumentIngestOption`, `ArtifactGroupingMark`, the vision reparse option and the
  STOPPING overlay are kept, along with the tag's `documentEditButtonDisabled`. `dataset-table.tsx` and
  `use-dataset-table-columns.tsx`: both sides kept.
- `compilation-template-group/utils.test.ts` is a superset of HEAD (lab sort + tag locked-template case);
  `settings-form-container.tsx` is the tag blob.
- `pipeline-connection.test.ts`: the dropped `isSingleInstanceOperator(Extractor) === false` would contradict the
  tag's own `__tests__/pipeline-connection.test.ts` (`=== true`). Dropping it is correct.
- Locales: the resolution restores keys (`taskPageSize*`, `html4excel*`, `titleDescription`) that upstream deleted
  but lab code still uses (D3b html4excel ruling).
- package-lock: see the section above.

## Verdict: ACCEPT-WITH-FIXES

The only merge-introduced item is a Low, test-only pin gap (finding 1). Finding 2 is an upstream test weakness, and
finding 3 is a pre-existing defect for the bug register, not a reason to hold the merge. The N1-N3 named question is
closed on T3.
