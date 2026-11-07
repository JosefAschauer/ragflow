# RC-119 design review r2 (TIER regular, round 2 of 2)

Reviewer: codex gpt-6.1-sol (profile: default). Scope: the delta `2a096e46e..5b4cec46b` of
`rc119_parent_child_design.md` (v2). The invoking reviewer agent re-checked every finding against the code and the
design text. It added the OFF5 round-trip cell to R2-3, the runtime direction of R2-5 and the fixture list in R2-4.
Read-only: Codex left the tree clean (`git status`: only the untracked `.codegraph/` and `.serena/`).

## Impact checked

CodeGraph is initialized in the worktree. Codex ran `codegraph impact/callers/callees`, and the agent re-ran
`codegraph callers GetParserConfig`.

| Symbol | Tool | Reach |
|---|---|---|
| `GetParserConfig` (forksettings) | `codegraph callers` | `DatasetParserConfig` (create.go:18) ← `CreateForkDataset`, `backfillForkDataset` (migration.go:1488); `DatasetChunkMethodBlock` (dataset.go:391); `chunkMethodSteps` (document.go:573); `goldenRunners` (golden_test.go:457); tests ports_test.go:18, reset_config_test.go:41, create_test.go:47, fork_routes_test.go:341. `internal/common` `GetParserConfig` has no callers. |
| `DatasetParserConfigBlock` | `codegraph impact` | `planForkDatasetConfig` → `updateForkDatasetPass`; golden runner |
| `mergeInto` / `deepMerge` | `codegraph impact` | dataset and document merges, defaults (recursive, confirmed) |
| `migrateForkSettingsBackfill` / `backfillForkDataset` | `codegraph callees` | marker check → `UpdateConfig` → `DatasetParserConfig` per profile |
| fork `get_parser_config`, `deep_merge`, update block | grep + read (outside the index, a labelled gap) | p1 api_utils.py, dataset_api_service.py:725-744/778, document_api_service.py:121, knowledgebase_service.py:530 |
| Web senders of `enable_children`/`children_delimiter` | grep (literals) | only `fork-profile/request-body.ts:80-82,128-134`. It always sends both keys, and `parent_child` only when enabling. `pages/agent/*` is the upstream component path. |
| Golden fixtures built through `get_parser_config` | read | `gen_fork_settings_golden.py:1080` `naive_snapshot`, `:1240` update-block `stored`/`pc_on`, `:1405` chunk-method `vision_kb`, `:1439`, `:1515`, `call_update_chunk_method` (`:870-876`) |

## r1 findings

| r1 | Resolved? | Evidence |
|---|---|---|
| F1 | Yes | design:91, pin 6 :158-159 |
| F2 | Partly: the cited case, its stored shape and its delimiter are right now, but the golden list is incomplete (R2-4) and `:1249`'s expected nested delimiter contradicts §3 (R2-2) | design:88-89, :168-171 |
| F3 | Partly: create and backfill rows were added, and normalized create outputs are fixed points. The backfill still does not preserve runtime truth for OFF5, so "backfill = §5 repair, no ordering" is false (R2-3) | design:108-125 |
| F4 | Yes: the cell is explicit, and §5 is declared required | design:100, :197-198 |
| F5 | Partly: the predicate is full, the delimiter comes from the row and booleans are cast to JSON. A JSON-null delimiter is misclassified (R2-5) | design:205-231 |
| F6 | Yes (at design level): LAB_CHANGES, pyright, vendor verify and test_vendor are in U1; the throwaway container is in U2 | design:180-190 |

## Findings

**R2-1**
- UNIT: §3 trigger + resolution (1), §6 step 1
- VERDICT: FAIL. SEVERITY: Medium. VERIFIED.
- REASON: the new trigger makes a body with only `children_delimiter` enter the rule. Resolution (1) counts only a **non-empty** `cd` as a flat key. So `{children_delimiter:""}` over ON falls through to (3) and keeps ON with the stored delimiter. Today the trigger misses it, `cd ""` merges, and the runtime goes off. That is a runtime regression for an API partial update that explicitly disables children. Codex probe: the result was `cd "\n", ec true`.
- EVIDENCE: design:130-139, :247-252; dataset.go:259-261 (today's trigger); p1 validation_utils.py:582 (`children_delimiter` `min_length=0`, so `""` is valid).
- SCOPE: §3/§6. One option: when `enable_children` is absent, a present `children_delimiter` (also `""`) decides as `cd != ""`. That creates a new conflict cell, `{pc:{true,D}, cd:""}` (SDK on plus an explicit empty cd). Add that cell with an explicit decision, and add the cells `{cd:""}` over ON, over ASTRO and over TCM. Other callers are not affected: the web form and both element-grouping patches always send `ec` (request-body.ts:128-129; design:65). Document propagation copies vision keys only (dataset_api_service.py:166-220) and does not touch these keys.

**R2-2**
- UNIT: §2 rows :88 and :105, pin 9 (:160), golden list :168
- VERDICT: FAIL. SEVERITY: Medium. VERIFIED.
- REASON: the expectations contradict the rule as written.
  - (a) ASTRO × `{pc:{false}, ec:true}`. §3 (1) lets the flat `ec:true` decide, so the result is **on**. Row :105 and pin 9 say off ("pc differs → decides").
  - (b) `:1249` `pc:{use_parent_child:false}` over `pc_on` (delimiter `"\n\n"`). D falls through to the stored `cd` `"\n\n"`, so the result is pc `{false,"\n\n"}`. The table and the golden list say `{false,"\n"}`.

  One implementation cannot satisfy both.
- EVIDENCE: design:88, :105, :135-139, :160, :168; gen_fork_settings_golden.py:1236-1250.
- SCOPE: decide the precedence for an explicit `pc` that differs from stored against an echoed flat key. The pin text, the table and the golden list then follow that decision. Correct (b) to `"\n\n"`, or change the D order.

**R2-3**
- UNIT: §3 shared resolver applied to stored rows (backfill, round trip); claim at design:124-125
- VERDICT: FAIL. SEVERITY: Medium. VERIFIED (algorithmic). No OFF5 row is known in prod.
- REASON: when both flat keys are present and disagree, (1) lets `ec` win over `cd`. For OFF5 `{pc false, ec true, cd ""}`, the runtime is off.
  - The backfill turns OFF5 **on** `"\n"`, while §5 repairs it **off**. So "the backfill becomes the same repair as §5, no ordering needed" is false for a shape the design itself enumerates (design:78).
  - The same holds for update: OFF5 × round trip (`ec:true` echoed) switches the runtime **on**. That is the very defect class RC-119 fixes ("a round trip must be idempotent on the running behaviour", design:144-145). There is no OFF5 update row.
- EVIDENCE: design:78, :124-125, :135-136, :144-145, :205-230; migration.go:1487-1489.
- SCOPE: decide the authority for an ec/cd conflict without breaking page-off. The page-off body `{ec:false, cd:"\n"}` conflicts in the opposite direction and must switch **off** (row :87, pin 4). TCM × page-on must stay on (row :98, pin 7). The constraints:
  - The backfill has no request, so `cd` (runtime truth) decides unambiguously there.
  - On update, the only discriminator the design already has is its echo test, "`pc` present and equal to stored". Page-off carries no `pc`; the OFF5 round trip carries an equal one.

  Add the OFF5 rows to update and backfill, and make §2 and §5 agree. Lab create can still produce OFF5 today (F3b), so the lab inventory may contain such rows.

**R2-4**
- UNIT: §4 golden change list, U2 stop rule ("any other change = U1 cut drift, stop"), create rule over `parent_child: null`
- VERDICT: FAIL. SEVERITY: Medium. VERIFIED (fixtures read; Codex simulated the generator).
- REASON: several generator fixtures are built through `get_parser_config`. With `ec:false` added to naive defaults, the outputs of nearly every case built on them change:
  - the update-block `stored`/`pc_on` (`:1240-1242`), so every update case changes, including "ext only", "no parser_config" and the UI saves;
  - the chunk-method block `vision_kb` (`:1405`) and its `-> naive` switches;
  - `naive_snapshot` (`:1080`), so propagation (`:1439`) and the document UI-dialog cases (`:1515`) change;
  - `update_chunk_method` defaults (`:870-876`).

  U2's stop rule would reject these legitimate changes. Separately, applying the create guard literally ("a `parent_child` **object** or a flat key") skips `parent_child: null` instead of raising. Golden `:1124` expects `AttributeError`, so the generator stops (Codex reproduced the SystemExit), and Go's `ErrNotObject` parity is lost.
- EVIDENCE: design:167-177, :186-190, :258-259; gen_fork_settings_golden.py:1080, :1124, :1240-1242, :1405, :1439, :1515, :870-876; parser_config.go:146-149.
- SCOPE: make the golden list "every case whose input fixture comes from `get_parser_config` naive", or regenerate and review the diff. Change the U2 stop rule to "outputs differ only by the §3 triple". State that a non-object `parent_child` still raises (Python) and returns `ErrNotObject` (Go).

**R2-5**
- UNIT: §5 inventory predicate and the ON UPDATE
- VERDICT: FAIL (for the claim "repair every inconsistent row"). SEVERITY: Low (no JSON-null delimiter is known in prod). VERIFIED for MySQL semantics; not run on the servers.
- REASON: `JSON_UNQUOTE(JSON_EXTRACT(pc,'$.children_delimiter'))` returns the text `'null'` for a JSON null, so C counts it as ON. The ON UPDATE then writes `pc {true,"null"}, ec true` and leaves the flat JSON null. At runtime, `str(None or "")` gives `""`, so the row runs **off**: the repair goes in the wrong direction. Count equality and the second SELECT both still pass. The same applies to a null `pc.children_delimiter` in the OFF UPDATE (`NULLIF('null','')`).
- EVIDENCE: design:213-214, :221, :227.
- SCOPE: define C as `JSON_TYPE(JSON_EXTRACT(parser_config,'$.children_delimiter'))='STRING' AND JSON_UNQUOTE(...) <> ''`, and guard the pc delimiter the same way. The rest of the SQL is sound for correctly typed rows:
  - missing paths become SQL NULL and are COALESCEd to 0;
  - `CAST('true' AS JSON)` compares and writes JSON booleans;
  - setting the whole `parent_child` object avoids missing-parent paths;
  - the two WHERE clauses partition the inventory;
  - every selected row really changes, so MySQL's changed-rows count equals the SELECT count.

  Rows with invalid JSON make the statement fail loudly rather than silently. `JSON_SET` reserialises the longtext (key order, spacing), as the lab precedent did. Both readers parse JSON, so this is harmless. The SQL is safe on prod `knowledgebase` and on lab `fork_dataset_profile` (longtext, entity/fork_profile.go:19) once C is fixed, with the operator's OK, as stated.

**R2-6**
- UNIT: pin 16
- VERDICT: PASS WITH GAP. SEVERITY: Low. VERIFIED.
- REASON: `update(create(body)) == create(body)` holds for every create cell in the table, including `tag + pc:{}` and methods without pc defaults, under both readings: echoing the normalized output, or re-sending the original body. Every create output is consistent, so the echo branch (3) agrees with it. However, the pin names "four create bodies" and the table has about ten cells.
- EVIDENCE: design:110-122, :163-164.
- SCOPE: make pin 16 table-driven over every §2 create cell. Add OFF5 and `{cd:""}` once R2-1 and R2-3 are decided.

## Verified clean

- Q2 feasibility: one resolver function can serve create, update and backfill. The signature is (body, stored, stored-present), and create/backfill pass "no stored", so branch (3) is unreachable there. `DatasetParserConfig` needs no change. The method-switch callers (`DatasetChunkMethodBlock`, `chunkMethodSteps`) replace the config with the defaults and only gain `ec:false` on naive.
- Q3, apart from R2-1: the web client and the element-grouping patch always send `ec` with `cd`, so the extended trigger does not change their behaviour. Document propagation and `mergeDocumentParserConfig` have no flatten and are unaffected.
- `ports_test.go:14-25` is correctly listed (pin 15).

## Tests touched

None. This is a design review. Codex ran in-memory probes of the design pseudocode and the generator. No repository suite was run, and no database was queried.

## Remaining risk

| Item | Class |
|---|---|
| R2-1 a `{children_delimiter:""}` clear keeps ON | regression introduced by v2 |
| R2-2 rule versus table, pins and golden contradictions | regression in the design (not shipped) |
| R2-3 OFF5 turned on by the backfill and by a round trip | regression introduced by v2 (today the backfill keeps OFF5 off) |
| R2-4 U2 stop rule misfires; `parent_child: null` raise lost | regression in the design |
| R2-5 JSON-null delimiter misrepaired | new in the §5 SQL; no known row |
| `ext`-carried keys bypass the rule (design:148-149) | pre-existing, deferred |
| TCM rows keep the F4 SDK-echo ambiguity until §5 runs | pre-existing, documented |

## Verdict

REWORK, bounded to these items:
- the §3 precedence: `cd` present decides when `ec` is absent; the authority when `ec` and `cd` disagree; an explicit differing `pc` against an echoed `ec`;
- the §2 rows and pins that follow from it;
- the golden list and the U2 stop rule;
- the `JSON_TYPE` guard in §5.

None of these needs new reach analysis. Round 2 is the cap, so the operator decides between folding them in without another review round and recording them as binding on U1-U3.
