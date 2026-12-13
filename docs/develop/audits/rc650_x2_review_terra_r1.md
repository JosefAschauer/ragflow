Reviewer: codex gpt-6.1-terra (profile: default; codex 0.177.4, exit 0, 51,916 tokens) + reviewer verification and own checks

## Impact checked (codegraph CLI in /home/jo/rf/ragflow_go-rc650x2, index current)
- TemplateGroupIDs (normalise.go:67): callers normalizeTemplateGroupIDs (:94), templateGroupIDsChanged (:105), ReadCompileBinding (compile_binding.go:59), goldenRunners (golden_test.go:682), wantStoredIDs (compile_binding_writers_test.go:37).
- ReadCompileBinding (compile_binding.go:38): test callers only (P1, P6_DBErrors, P5). No production caller (X5/X6), as the brief says.
- resolveTemplateIDs (compile_binding.go:76): ReadCompileBinding, TestRC650X2P6_ResolveCells.
- Literal sweep of `templateGroupIDs` across the repo (not templateGroupIDsChanged): only docs/develop/audits/rc650_fix_design_20261213.md:216, which describes the rename. No leftover code caller.

## Findings
1. UNIT llm_id pin. VERDICT MINOR. REASON: no cell has a document row without a string llm_id while the profile has one. A per-key fallback (document llm_id, else the profile's) passes every P1/P5 cell; prod and PlanConfigs use the document row's whole config. EVIDENCE: compile_binding_test.go P1 cells "llm_id absent" and "llm_id not a string" have a nil profile; "llm_id of the profile when the document has no row" has no document row. Code is correct (compile_binding.go:66-68 reads `effective` only). SCOPE: add one P1 cell to compile_binding_test.go: profile {group g1, llm_id "pm"}, doc {group g1} -> llm "". VERIFIED.
2. UNIT dedupe pin (Codex). VERDICT NIT, accepted design. REASON: the cell repeats g2 and calls resolveTemplateIDs directly. A template has one group_id, so cross-group template dedupe is unreachable through the public read. The lead already accepted this. EVIDENCE: compile_binding_test.go:~187. SCOPE: none.
3. UNIT QueryShapes. VERDICT NIT. REASON: "id = ?" is a substring of "tenant_id = ?", so that check cannot fail. A dropped id predicate is still caught by the P6 foreign-tenant and invalid-group cells. EVIDENCE: compile_binding_test.go QueryShapes. SCOPE: match "`id` = ?" or a word boundary (optional).
4. UNIT comment. VERDICT NIT. REASON: the bindingDB doc comment says "five tables", but four are migrated and the read touches four (fork_dataset_profile, fork_document_config, compilation_template_group, compilation_template). SCOPE: fix the comment wording.

## Process note
- Codex's run created an untracked /home/jo/rf/ragflow_go-rc650x2/.serena/ (project.yml, project.local.yml, cache, memories; all newer than the review start; before the run only .codegraph/ was untracked). No tracked file changed. Do not stage it; delete it or leave it untracked.

## Verified clean (reviewer read)
- Effective config is identical to forkrun.PlanConfigs (runner.go:1090-1103): doc row wins even when empty, nil -> {}. GetDocumentConfig and ForkProfileDAO.Get use bound Where(...).First, and no row -> nil,nil.
- Group resolution matches compilation_template_group_service.py:221-241: id + tenant_id + status=valid, otherwise [] with no error; templates are group_id + status=valid, ordered create_time ASC. The cross-group seen-set and first-position rule match chunk_post_processor.py:479-491.
- Tie order: prod orders by create_time only, so Go matches. Not a finding.
- llm_id: string + pyvalue.Strip, as prod's `.strip()`. Whitespace-only gives "", which leaves the fallback to X5, as briefed.
- GORM: both queries bind every value, Order is a constant, Pluck("id"), no Take/First with an id. MySQL: status is size:1 varchar compared with "1", create_time is bigint.
- The id.(string) assertion is safe: normalizeGroupIDList only appends strings.
- Order pins are real: BaseModel.BeforeCreate (entity/base.go:112) keeps an explicit CreateTime.
- The P3 dataset-update cell is not tautological: DatasetParserConfigBlock replaces req["parser_config"] with mergeParserConfig(stored, incoming) (dataset.go:292).
- The rename is complete: three in-package call sites plus the golden label and call.

## Tests touched
compile_binding_test.go (P1, P6), compile_binding_mysql_integration_test.go (P5), compile_binding_writers_test.go (P3), golden_test.go (label/call). Not run by the reviewer (build.sh is lab-runner only).

## Verdict
SHIP WITH FIXES: test-only, add the llm_id cell (finding 1). The NITs are optional. No production-code defect.
