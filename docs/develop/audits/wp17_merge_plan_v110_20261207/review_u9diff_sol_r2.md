# U9 diff review sol r2 (final, capped): commit 6f7c74152a (sol r1 F1-F5)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.177.0, `-s read-only`, exit 0). Every finding and
pass verdict below was re-checked by the reviewing agent against the cited code. Scope: `git show 6f7c74152a`
only. No builds or tests were run. Mutant results are the implementer's committed logs, read, not re-run.

## Impact checked

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `PipelineExecutor.runPipelineWithDSL` | codegraph callers (CLI) + Codex codegraph impact | `NewPipelineExecutor` default (`pipeline_executor.go:297`, `svc.runPipelineFunc`); tests `TestPipelineExecutorRunPipelineWithDSLForwardsSink`, the new `TestRunPipelineWithDSL_PreviewInputsReachTheRun`. S6 = `labPreparePreviewInputs` (`preview_lab.go:143`), called at `pipeline_executor.go:1591` |
| `NewDebugTaskContext` | Codex codegraph callers; read `preview_lab.go:63` | handler preview path, the integration page-cap test, the new unit pin |
| `runtime.SetDefaultFactory` / `DefaultFactory` | Codex codegraph; read `component.go:162-199`, `pipeline.go:245` | `Pipeline.Run` resolves components through the runtime default (no instance factory), canvas `node_body.go:230`; no `t.Parallel()` in `internal/ingestion/task`, so the swap cannot race in-package |
| `agentbotLogsGate` (test helper) | read | only `TestAgentbotLogs_PreviewGateOpenForCanvasRows` |
| `DownloadAgentFile` (file service) | grep for literal + read | `extractChatDebugFile` (`agent_pipeline_preview_lab.go:182`, called at `:86`), attachment and download handlers (unchanged) |
| `useRunDataflow` | codegraph callers (CLI) | `PipelinePreview` (`pipeline-preview-lab.tsx:69`); `uploadedFileData` read by `PipelineLogSheet` "View result" (`pipeline-log-sheet/index.tsx:55-69`) |
| `pipelinePreviewResultUrl`, `readPipelinePreviewSearchParams` | codegraph callers (CLI) + read | log sheet (`pipeline-log-sheet/index.tsx:12`), result page (`pipeline-preview-result-lab.tsx`), result-lab test |

`.serena/`: worktree `.serena/project.yml` md5 `8b7fde42…` before and after the run (unchanged); main checkout
`26876eb1…` (unchanged). `git status --short` after the run: only the pre-existing untracked `.codegraph/` and
`.serena/`. Codex left the tree alone.

## Per-fix verdicts

| Fix | Verdict | Evidence |
|---|---|---|
| F1a | PASS | `preview_pages_integration_lab_test.go:114-118` reads the tracked `internal/ingestion/forkrun/testdata/thirty-pages.pdf` (`git ls-files` confirms; not ignored) and calls `t.Fatalf` on read error. The capped and uncapped comparison at `:212-218` is unchanged |
| F1b | PASS (non-vacuous) | The test calls the real `runPipelineWithDSL` on `NewDebugTaskContext` (KB.ID "" → `isPreviewRun`), with no `WithRunPipelineFunc`. S6 (`preview_lab.go:147-160`) sets `binary`/`name`/`file_type`, the chunk cap and the Parser page override. The real File component runs behind the probe. Reverting S6 fails the run-error `Fatalf` (`preview_run_inputs_lab_test.go:101`): without `binary`, File tries to resolve the synthetic doc id. Committed M32 r2 log: KILLED at the unit tier |
| F2 | PASS | `pipeline_preview_lab_test.go:64`: `passed` only on `CodeSuccess` or the kvrocks-located panic. CodeForbidden and CodeDataError now fail. M8 r2: KILLED |
| F3 | PASS | `fileBody` (`agent_pipeline_preview_pins_lab_test.go:109`) carries file id `f1`, so a download would happen if R3 ran after extraction. The mixed subtest asserts `downloads == 0` (`:148-151`). P-H3 requires `CodeDataError` with `"component not found: missing"`, which matches `agent_component.go:295`. M35 and M7 r2: KILLED |
| F4 | PASS for the dispositions' scope, with one new defect (finding 1) | `use-run-dataflow.ts:39` stores the upload before `send`. The success path is unchanged: the message id is set and returned. W-pin (c) asserts `uploadedFileData` after a failed run (`pipeline-preview-lab.test.tsx:145-146`). W-M7: KILLED |
| F5 | PASS | `pipeline-preview-url-lab.ts` imports only `@/routes`. `routes.tsx` eagerly imports `react`, `react-router`, `fallback-component`, `query-preserving-navigate` and `pages/admin/utils`. `@/pages/dataflow-result` is imported lazily (`routes.tsx:454`). The log sheet imports the URL module. No agent-page file imports `pipeline-preview-result-lab` or `./view` (only `dataflow-result/index.tsx` does) |

## Findings

### 1. Overlapping preview runs can pair one run's trace with another run's upload (Medium)

- UNIT: F4 (`web/src/pages/agent/hooks/use-run-dataflow.ts`)
- VERDICT: FAIL (narrow). VERIFIED. REGRESSION introduced by 6f7c74152a. The underlying lack of request
  sequencing is pre-existing.
- REASON: The upload is now set when run B is submitted, but the message id is still set by whichever response
  arrives. A stale run A that completes after B therefore publishes A's message id next to B's upload. Before
  the commit, the success branch set the upload and the message id together, so a success response was always
  self-consistent. (Pre-commit, the failure branch was the inconsistent one: that was r1 F4.)
- EVIDENCE: The run sheet stays open after submit. `pipeline-preview-lab.tsx:99-104` never hides it on run, and
  the submit button's `loading` is the graph-save `loading` only (`use-run-dataflow.ts:19,77`;
  `uploader.tsx:47-50`), so a second submit is possible while run A's synchronous preview is in flight. Example
  sequence: submit A.pdf, then submit B.pdf, which sets upload=B. Then either (a) B returns first with id B
  and A returns later with id A, or (b) A succeeds and B ends with `!res`, a rejection, or no `message_id`. The
  sheet ends at msgId=A with upload=B. "View result" (`pipeline-log-sheet/index.tsx:55-69`) then builds a URL
  with A's trace and B's `doc_id`, name, size and extension.
- SCOPE: `use-run-dataflow.ts` only, plus one two-submission pin in `pipeline-preview-lab.test.tsx`. Example
  fix: a run-sequence ref, so a superseded response neither sets the message id nor returns it. A run-pending
  flag on the submit button would also work. Prod reach: none. Prod runs no Go server and its web takes the
  success branch with Python's queued `message_id` (per the dispositions' F4 trace). No register entry.

Severity rationale: lab-only, read-only view. No data is written. The wrong document metadata shows next to a
real trace, and only after a concurrent double submit. Codex rated it Medium, and the reviewing agent keeps
Medium because the out-of-order case (a) needs no network failure.

## Observations (not findings)

- F1b: the full S6 revert is killed at the run-error assertion, before the per-field checks (name/file_type,
  chunk cap, `"pages":[[1,2]]`) execute. Those checks bite only on partial S6 mutants, and none were run. The pin is
  non-vacuous, but its per-field coverage is unevidenced by a mutant.
- F4: on `!res`, or when `send` rejects, the new upload is set and the message id stays `''`. "View result" is
  gated on `isCompleted`, and the trace query is disabled for an empty id (`hooks/use-agent-request.ts:695`,
  `enabled: !!queryId && !!messageId`), so no link renders. Verified by reading the code, not by a test.

## Tests touched

`agent_pipeline_preview_pins_lab_test.go` (P-H1 mixed download counter, P-H3 exact error),
`preview_pages_integration_lab_test.go` (tracked fixture, Fatalf), `preview_run_inputs_lab_test.go` (new unit S6
pin), `pipeline_preview_lab_test.go` (P-S1 pass condition), `pipeline-preview-lab.test.tsx` (W-pin (c) upload
assertion, URL-module mock removed), `pipeline-preview-result-lab.test.tsx` (import split). All unit tier. No
service tags needed.

## Remaining risk (round 2, final)

- Finding 1: a REGRESSION introduced by this commit, of narrow reach (concurrent double submit in the lab
  preview UI). Either fix it in `use-run-dataflow.ts` with a two-submission pin, or record it as a gap binding on
  the next U9 step. The operator decides. No further review round is authorised by default.
- Pre-existing: preview runs are not sequenced or cancelled, so a stale response can still replace the polling
  key (`setMessageId`) regardless of F4.
- F1b per-field coverage relies on assertions that no mutant has exercised (see Observations).

## Verdict

SHIP WITH FIXES (Codex). F1a, F1b, F2, F3 and F5 meet the dispositions with no new defect. F4 meets its stated
disposition but introduces finding 1 (Medium, regression, lab-only). The fix is local to one hook, or the
finding is recorded as a binding gap.
