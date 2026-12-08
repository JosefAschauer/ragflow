# Layer-7 Neon review r2 (2026-12-08): round 2d diff `2e9e2e0ae..99d12454f` (test-only, 3 files)

- Run: agy `gemini-4-neon-high`, read-only settings (scratchpad copy of r1's, paths re-pointed), brief below.
  146 s, rc 0, 23 tool calls, 0 `search_web`, empty stderr. Tree and `status --porcelain` count unchanged
  (`99d12454f`, 3607) before and after.
- Last round of the cap. Verdict SHIP: F1, F2, F3(3) closed, no new holes, no findings.
- Lead check: the `@/ee` -> `src/ee-stub` alias (jest.config.ts:23, vite.config.ts:101) re-read and confirmed; the
  F1/F2 mutant tables in `inputs/u3/report_layer7_r1.md` "Round 2d" already prove the pins bite.

## Brief
You are a read-only code reviewer. Review one test-only diff with a narrow question set. Do not edit anything.

Tool limits: you may not execute bash, sh, python, node or any script or `-c` snippet (a denied command ends your run
with no output); reason from the source; mark behavioural claims as INFERRED. grep and rg are allowed: use them for
literal sweeps. Prefer your own file tools (read_file) for reading. Do NOT read any `.git` file or directory (the
worktree's `.git` points outside the allowed paths; a denied read ends your run). Web search only for public
third-party documentation (Jest, Testing Library, the Go standard library). Queries contain no repository identifiers,
paths or code. Cite the URL and mark the claim EXTERNAL; where it conflicts with the repo, the repo wins.

Hard facts:
- The diff: /tmp/claude-1000/s/885705030627/scratchpad/neon/r2d.diff = `git diff 2e9e2e0ae 99d12454f` (two trees of an
  uncommitted v1.1.0 upstream merge into the lab fork; test files only, no production change). The after-state is
  checked out in the worktree /home/jo/rf/ragflow_go-wp17; read files there.
- Reference copy of the before-state (byte-exact, hash-checked; `git show` fails in your sandbox):
  /tmp/claude-1000/s/885705030627/scratchpad/neon/start/ = tree 2e9e2e0ae, complete `web/src/` and `internal/entity/`.
- This diff answers three findings of your previous review (r1) of the 2e9e2e0ae diff:
  - F1 `internal/entity/model_type_names_test.go`: the golden had no exhaustiveness sweep over `ModelType` bits.
    Fix asked: sweep every bit position (`ModelType(1) << k`, k in 0..62); a bit whose `HumanReadable()` is non-empty
    must be in `bits`; every `bits` value must be a single bit. Golden compare unchanged.
  - F2 `web/src/hooks/__tests__/use-select-llm-options-by-model-type.test.tsx`: single-type fixture and a computed
    expected value. Fix asked: a second model of another type, asserted absent from `vision_retrieval` and present in
    its own group; the composite `value` as the literal string `buildModelValue` produces today.
  - F3(3) `web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx` header comment citing `db1cd5929`:
    reworded (lead). Facts behind the wording: v1.1.0's `onSubmit` adds `parser_config` from the `@/ee` hook
    `useDatasetCreatingParserConfig` and returns early while it loads; this tree builds the community edition, where
    `@/ee` resolves to `web/src/ee-stub/` and that hook returns `{ loading: false }` with no `parserConfig`.
  - F3(1) and F3(2) were ruled "no change" and are not open.
- Mutants run by the implementer (scratch copies, worktree untouched; the lead has the logs): F1: a 12th named constant `ModelTypeProbe` in a copy
  of types.go -> red "bit 1<<11 is named [probe] by HumanReadable but not listed in bits"; a multi-bit `bits` entry ->
  red "want a single bit"; identity control green. F2: drop the type filter line -> red (vision_retrieval length 2);
  drop the `buildModelValue` import in use-llm-request.tsx -> red ReferenceError; reorder `buildModelValue`'s format
  in llm-util.ts -> red on the literal; point `chat` at another type -> red; identity control green.
- Gates passed on 99d12454f (lead-verified, do not re-run): the touched suites, full jest red set within the known
  upstream-stale set, tsc, oxlint/oxfmt on the touched files, the Go golden.
- This is the last review round. Do not reopen production code or earlier rulings.

Questions (only these):
1. Did F1, F2 and F3(3) close as asked? For each: what the new assertion checks, and whether the test now goes red for
   the gap r1 named (an unlisted named bit; a dropped type filter; a changed `buildModelValue` format).
2. New holes in these three pins only: a way each stays green while the behaviour it names breaks (a vacuous loop or
   `not` assertion, a range that misses a bit, a fixture that the filter would pass either way, a literal that does not
   match what `buildModelValue` produces from the fixture). Check the literal against `buildModelValue` in
   `web/src/utils/llm-util.ts` (called from `web/src/hooks/use-llm-request.tsx`) and the fixture fields.
3. Is the reworded F3(3) comment true? Compare the create paths' request bodies (every field) of
   `web/src/pages/datasets/dataset-creating-dialog.tsx` in the worktree, with the ee-stub hook, against what the test's
   goldens hold, and check that `@/ee` resolves to `web/src/ee-stub` in the jest and vite config.

Report: a verdict (SHIP, SHIP WITH FIXES, or REVISE), then each finding as UNIT, VERDICT, SEVERITY, REASON, EVIDENCE
(file:line), SCOPE (what a fix may touch). List the files that pass. Nothing else.

## Review (verbatim)

VERDICT: SHIP

- UNIT: F1 — [model_type_names_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/entity/model_type_names_test.go)
  VERDICT: PASS
  SEVERITY: none
  REASON: Closed as asked, with no new holes found. The test checks that every `bits` entry is a positive single bit (`bit <= 0 || bit&(bit-1) != 0`), records each in `listed`, checks that `bit.HumanReadable()` returns exactly one name, sweeps every positive 64-bit `ModelType` bit position (`ModelType(1) << k` for `k` in `0..62`) and fails if `len(bit.HumanReadable()) != 0 && !listed[bit]`, and keeps the `reflect.DeepEqual(got, golden)` comparison unchanged. An unlisted bit named by `HumanReadable()` now fails the sweep, and a zero, negative, or multi-bit `bits` entry fails the single-bit guard (INFERRED). The `0..62` range misses no representable positive `ModelType` constant (`ModelType` is signed `int`, so `1 << 63` overflows a 64-bit `ModelType` constant and `bit <= 0` rejects non-positive entries) and the loop is non-vacuous across all 63 positive bit positions (INFERRED).
  EVIDENCE: [model_type_names_test.go:39-75](file:///home/jo/rf/ragflow_go-wp17/internal/entity/model_type_names_test.go#L39-L75), [types.go:29-60](file:///home/jo/rf/ragflow_go-wp17/internal/entity/types.go#L29-L60), [types.go:112-151](file:///home/jo/rf/ragflow_go-wp17/internal/entity/types.go#L112-L151), [model_type_names.json:1-13](file:///home/jo/rf/ragflow_go-wp17/internal/entity/testdata/model_type_names.json#L1-L13)
  SCOPE: none

- UNIT: F2 — [use-select-llm-options-by-model-type.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/__tests__/use-select-llm-options-by-model-type.test.tsx)
  VERDICT: PASS
  SEVERITY: none
  REASON: Closed as asked, with no new holes found. The test removes the `buildModelValue` import, adds a disjoint second fixture `chatModel` (`model_type: ['chat']`) alongside `visionModel` (`model_type: ['vision_retrieval']`), mocks `listAllAddedModels` to return both, waits for `result.current.vision_retrieval` to have length 1, and asserts `toStrictEqual` on both `result.current.vision_retrieval` (only `visionModel`, so `chatModel` is absent) and `result.current.chat` (only `chatModel`, so `visionModel` is absent) with hardcoded literal `value` strings. In `useSelectLlmOptionsByModelType`, `buildModelValue` is called with `{ model_name: model.name, model_instance: model.instance_name, model_provider: model.provider_name }` and no `tenant_id`, producing `${model_name}@${model_instance}@${model_provider}`: `'jinaai/jina-embeddings-v4@jina-runtime@HuggingFace'` for `visionModel` and `'example/chat-model@chat-runtime@ExampleProvider'` for `chatModel`, with `getRealModelName` leaving both names unchanged and no collision suffix added because each provider has one option (INFERRED). Dropping the `model.model_type.includes(modelType)` filter leaks both models into both groups (failing `toHaveLength(1)` and `toStrictEqual`), and changing `buildModelValue`'s field order or separator breaks both literal `toStrictEqual` checks since all three segments per fixture are distinct (INFERRED). Neither fixture can pass the other's type filter (`'vision_retrieval'` and `'chat'` are disjoint) and no vacuous `not` assertions are used.
  EVIDENCE: [use-select-llm-options-by-model-type.test.tsx:1-3](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/__tests__/use-select-llm-options-by-model-type.test.tsx#L1-L3), [use-select-llm-options-by-model-type.test.tsx:26-48](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/__tests__/use-select-llm-options-by-model-type.test.tsx#L26-L48), [use-select-llm-options-by-model-type.test.tsx:61-93](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/__tests__/use-select-llm-options-by-model-type.test.tsx#L61-L93), [use-llm-request.tsx:871-931](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-llm-request.tsx#L871-L931), [llm-util.ts:23-25](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/llm-util.ts#L23-L25), [llm-util.ts:57-65](file:///home/jo/rf/ragflow_go-wp17/web/src/utils/llm-util.ts#L57-L65)
  SCOPE: none

- UNIT: F3(3) — [dataset-creating-dialog.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx)
  VERDICT: PASS
  SEVERITY: none
  REASON: Closed as asked; the reworded header comment is true. Both Jest (`'^@/ee/(.*)$': '<rootDir>/src/ee-stub/$1'` ahead of `'^@/(.*)$'`) and Vite (`'@/ee': path.resolve(__dirname, './src/ee-stub')` ahead of `'@'`) resolve `@/ee` to `web/src/ee-stub` (matching `tsconfig.json` as well). In that stub, `useDatasetCreatingParserConfig` returns `{ loading: false }` with `parserConfig` undefined, so `InputForm.onSubmit` does not return early on `parserConfigLoading` and does not attach `parser_config` (`parser_config` is also absent from `defaultValues` and has no registered form field) (INFERRED). Comparing every field of both create paths in `dataset-creating-dialog.tsx` (forwarded unchanged by `DatasetKindCreatingDialog`) against the goldens (INFERRED): (1) Built-in path (`parseType === ParseType.BuiltIn === 1`) omits `pipeline_id` and `pipeline_version_id`, submitting `{ embedding_model: "jinaai/jina-embeddings-v4@jina-runtime@HuggingFace", name: "New manuals", parse_type: 1, parser_id: "general" }`, matching all 4 fields of `upstream_create_builtin.json`; (2) Pipeline path (`parseType === ParseType.Pipeline === 2`, via `useParserSelectHandler` setting `parse_type`, `pipeline_id`, `pipeline_version_id`, and clearing `parser_id`) omits `parser_id`, submitting `{ embedding_model: "jinaai/jina-embeddings-v4@jina-runtime@HuggingFace", name: "New manuals", parse_type: 2, pipeline_id: "1234567890abcdef1234567890abcdef", pipeline_version_id: "fedcba0987654321fedcba0987654321" }`, matching all 5 fields of `upstream_create_pipeline.json`.
  EVIDENCE: [dataset-creating-dialog.test.tsx:16-24](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx#L16-L24), [dataset-creating-dialog.test.tsx:36-38](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx#L36-L38), [dataset-creating-dialog.test.tsx:155-190](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx#L155-L190), [dataset-creating-dialog.tsx:1](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/dataset-creating-dialog.tsx#L1), [dataset-creating-dialog.tsx:40-59](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/dataset-creating-dialog.tsx#L40-L59), [dataset-creating-dialog.tsx:79-129](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/dataset-creating-dialog.tsx#L79-L129), [use-dataset-creating-parser-config.ts:10-15](file:///home/jo/rf/ragflow_go-wp17/web/src/ee-stub/pages/datasets/use-dataset-creating-parser-config.ts#L10-L15), [use-parser-select-handler.ts:33-43](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/use-parser-select-handler.ts#L33-L43), [knowledge.ts:158-161](file:///home/jo/rf/ragflow_go-wp17/web/src/constants/knowledge.ts#L158-L161), [dataset-kind-creating-dialog.tsx:79](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/dataset/setting/fork-profile/dataset-kind-creating-dialog.tsx#L79), [upstream_create_builtin.json:1-6](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/testdata/upstream_create_builtin.json#L1-L6), [upstream_create_pipeline.json:1-7](file:///home/jo/rf/ragflow_go-wp17/internal/service/dataset/testdata/upstream_create_pipeline.json#L1-L7), [jest.config.ts:23-24](file:///home/jo/rf/ragflow_go-wp17/web/jest.config.ts#L23-L24), [vite.config.ts:101-102](file:///home/jo/rf/ragflow_go-wp17/web/vite.config.ts#L101-L102), [tsconfig.json:24-25](file:///home/jo/rf/ragflow_go-wp17/web/tsconfig.json#L24-L25)
  SCOPE: none

Files that pass:
- [internal/entity/model_type_names_test.go](file:///home/jo/rf/ragflow_go-wp17/internal/entity/model_type_names_test.go)
- [web/src/hooks/__tests__/use-select-llm-options-by-model-type.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/hooks/__tests__/use-select-llm-options-by-model-type.test.tsx)
- [web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx](file:///home/jo/rf/ragflow_go-wp17/web/src/pages/datasets/__tests__/dataset-creating-dialog.test.tsx)

