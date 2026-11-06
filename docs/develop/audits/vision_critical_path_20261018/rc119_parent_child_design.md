# RC-119 design: parent_child / enable_children / children_delimiter on the dataset settings path

Date 2026-11-06. Branch `fix/rc119-parent-child` (from `spike/go-qdrant-rc1` 1e1809bd6). Design only; no
code changed. Register entry: `docs/develop/production_bug_register.md` RC-119. Lines below are of this
worktree unless prefixed `p1:` (= `/home/jo/rf/ragflow_p1`, read-only).

## 0. Hard facts

- Runtime authority is `children_delimiter` alone. Readers on the parse path: `p1:rag/app/naive.py:1166`
  (`child_deli = parser_config.get("children_delimiter")`), `p1:rag/utils/element_grouping.py:47,56-57`,
  `p1:rag/svr/task_executor_refactor/artifact_enrichment.py:108`; sidecar copies
  `vision_sidecar/vendor/rag/app/naive.py:1265`, `.../element_grouping.py:47`, `.../artifact_enrichment.py:108`.
  Nothing on the parse path reads `enable_children` or `parent_child.use_parent_child`.
- The config that reaches the chunker is the document snapshot (fork: `p1:api/db/services/file_service.py:591`
  copies `kb.parser_config` at upload, `p1:rag/svr/task_executor.py:1809` chunks with the task's doc config; lab:
  `internal/dao/fork_profile.go:282` `SnapshotDocumentConfig` → `forksettings.UploadSnapshot`
  (`internal/forksettings/create.go:35`), `internal/ingestion/forkrun/runner.go:693-705` `planConfigs` prefers
  the doc config). A dataset change therefore affects documents uploaded or re-snapshotted after it.
- The Go port must equal the vendored fork block byte-for-byte in behaviour: `internal/forksettings/golden_test.go:74`
  pins piece `update_dataset parent_child + merge block` (sha of the cut at
  `vision_sidecar/vendor/api/apps/services/dataset_api_service.py:725-744`) to `DatasetParserConfigBlock`; the
  golden `vision_sidecar/testdata/fork_settings_golden.json` is generated from the vendored code
  (`vision_sidecar/harness/gen_fork_settings_golden.py:354,1225-1262`).
- The merge after the flatten is recursive for object-valued keys (`internal/forksettings/parser_config.go:170-180`
  `mergeInto`; `p1:api/utils/api_utils.py:704` `deep_merge`): today's off write `parent_child: {}` over a stored
  `{use_parent_child:true, …}` is a no-op. **This is the origin of the TCM shape**: ON × page-off writes `""`, `false`
  and leaves `use_parent_child: true` behind. Every dataset ever switched off through the page has it.
- Both web clients cannot send the round-trip body: the form schema is a plain `z.object` with
  `enable_children: z.boolean()`, `children_delimiter: z.string()` and no `parent_child`
  (`web/src/pages/dataset/setting/fork-profile/form-schema.ts:35-36`, `p1:web/src/pages/dataset/setting/python/form-schema.ts:35-36`;
  no `passthrough`/`catchall`), so zod strips the GET's `parent_child` before the body is built. The
  round-trip shape is an API/script shape (the lab test's PUT, SDK clients).

## 1. Enumeration

Go, fork settings path (fork-profile datasets; `fork_dataset_profile.parser_config`):

| Site | Role |
|---|---|
| `internal/forksettings/dataset.go:251-279` `DatasetParserConfigBlock` | update: flatten when request carries `parent_child` or `enable_children`; then `mergeParserConfig` (`parser_config.go:278-285`, ext lift + deep merge). **The block to change.** |
| `internal/forksettings/parser_config.go:122-154` `GetParserConfig` | create / chunk-method switch: method defaults (`:95-98` `parent_child {use_parent_child:false, children_delimiter:"\n"}`) merged with the request, then `parent_child` → `children_delimiter` (`"\n"` when on, `""` when `pc` non-empty and off). Request-only input, no stored echo: unchanged. |
| `internal/forksettings/dataset.go:381-400` `DatasetChunkMethodBlock` | method change without config → `GetParserConfig(method, nil)` + stored vision keys; no chunking key from storage: unchanged. |
| `internal/forksettings/document.go:562-581` `chunkMethodSteps` | document method switch → `GetParserConfig(method, nil)`: unchanged. Document update merge `mergeDocumentParserConfig` (`parser_config.go:293-308`) has no flatten (fork parity: `p1:api/` has no document-level flatten). |
| `internal/service/dataset/fork_routes.go:707-735` `planForkDatasetConfig`, `:469-532` `updateForkDatasetPass` | the only route caller (CodeGraph + Serena: 2 references, plus `golden_test.go:493`). |
| `internal/service/dataset/fork_routes.go:181-188` `forkDatasetKeys`, `:367-377` `forkDatasetResponse`, `crud.go:386` `GetDataset` | GET serialisation: `fork_parser_config` = stored config verbatim (both representations echoed). |
| `internal/dao/fork_profile.go:282` `SnapshotDocumentConfig` → `UploadSnapshot` | document-level propagation: whole dataset config copied at upload, override on top. No flatten. |
| `internal/ingestion/forkrun/runner.go:693-705,712-743` | run-time reader: doc config (else profile) as `parser_config`, profile as `kb_parser_config`, handed to the sidecar whole. |

Go, upstream component-scoped path (not fork-profile; `knowledgebase.parser_config` chunker nodes): `internal/service/dataset/crud.go:290-311`,
`helpers.go:388-446,486-498`, `internal/service/document/document_dataset_update.go:372-384`,
`internal/ingestion/pipeline/pipeline_params.go:211-218,398-425`, `internal/dao/ingestion_parser_config_migration.go:1002-1071`.
These read `parent_child` only inside a chunker node and never the flat keys; fork-profile datasets refuse
component-scoped keys (`fork_routes.go:420-421`, message const `:380-382`). Out of scope, untouched.

Fork (prod): `p1:api/apps/services/dataset_api_service.py:725-744` (the block), `:742` `_merge_parser_config`
(`:426-428` lifts `ext` after the flatten), `p1:api/utils/api_utils.py:550-555` (create flatten),
`p1:api/utils/validation_utils.py:469-470,580-582` (`ParserConfig`: `parent_child`, `enable_children`, `children_delimiter`
all optional; `UpdateDatasetReq` dumps `exclude_unset`, `p1:api/apps/restful_apis/dataset_api.py:310`),
`:626-654` `get_dataset` returns `kb.parser_config` verbatim.

Web send sites (lab = fork, same code): `web/src/pages/dataset/setting/fork-profile/request-body.ts:80-82,128-134`
(`p1:web/src/hooks/parser-config-utils.ts:88-...`): the body always carries `enable_children` and `children_delimiter`
from the form; `parent_child` is built only when `enable_children` is true (`{children_delimiter, use_parent_child: true}`),
`undefined` (dropped) otherwise. Toggle on with an empty delimiter sets `"\n"` (`p1:web/src/components/children-delimiter-form.tsx:93-95`).
Element grouping on/off patches: `.../configuration/element-grouping.ts:21-34` (on: `children_delimiter ""`, `enable_children false`;
off: `"\n"`, `false`). Form load: `web/src/pages/dataset/setting/fork-profile/hooks.ts:26` from `fork_parser_config`
(`p1:.../python/hooks.ts:30` from `parser_config`).

Request shapes, therefore: **page-on** `{enable_children:true, children_delimiter:D, parent_child:{use_parent_child:true, children_delimiter:D}}`;
**page-off** `{enable_children:false, children_delimiter:D', no parent_child}` (D' = whatever the form holds, `"\n"` after
grouping-off, `""` after grouping-on); **API round trip** = GET body with one unrelated key changed (carries the stored
`parent_child`, `enable_children`, `children_delimiter` as stored); **partial** = no chunking key.

## 2. State table

Consistent := `truthy(parent_child.use_parent_child) == (children_delimiter != "") == truthy(enable_children)` (absent = false).
Stored shapes: **ON** `{pc:{true,"\n"}, ec:true, cd:"\n"}`; **OFF** `{pc:{false,"\n"}, cd:"", ec absent}` (the create
default, `parser_config.go:95-98,152`; the most common prod shape) or `{pc:{}/absent, ec:false, cd:""}`;
**TCM** `{pc:{true,"\n"}, ec:false, cd:""}` (prod 415b…, 92a5…, lab TCM); **ASTRO** `{pc absent, ec:true, cd:"\n"}` (prod bacba…).
Cells give the runtime result (cd) after the write; "today" = fork block = lab port. Changed cells are marked **→**.

| Stored × request | Today | Proposed |
|---|---|---|
| ON × round trip | on, unchanged | on, unchanged |
| ON × page-on (delimiter edit D2) | on D2 | on D2 |
| ON × page-off | off at runtime, **stored becomes TCM** (`{}` merges to nothing) | off, stored `{false,"\n"}`, false, `""` |
| ON × partial | untouched (F-SET-5) | untouched |
| OFF (create default) × round trip (`pc` echoed, no `ec`) | off; `cd` `""` (pc off → else) | off, byte-identical fixed point |
| OFF × round trip (`ec:false` echoed) | off, unchanged | off, unchanged |
| OFF × page-on | on D | on D |
| OFF × page-off / grouping-off patch (`ec:false, cd:"\n"`) | off (`cd` cleared to `""`) | off, `""` (no ASTRO shape created) |
| OFF × partial | untouched | untouched |
| OFF × `enable_children:true` alone (golden case `:1254`) | **off** (pc `{}` → else branch) | **→ on `"\n"`** (deliberate: the flat key carries the intent; the golden case's output changes) |
| TCM × round trip | **→ on `"\n"`** (the bug) | **off**, stored normalised to OFF (`pc:{false,"\n"}`) |
| TCM × page-on | on `"\n"` | on `"\n"`, consistent |
| TCM × page-off (`ec:false, cd:""`) | off | off, normalised |
| TCM × partial | untouched (stays TCM) | untouched (stays TCM; repair in §5) |
| TCM × SDK `parent_child:{use_parent_child:false}` + echoed flat keys | off | off |
| ASTRO × round trip | **→ off** (ec present, pc `{}` → else) | **on `"\n"`**, stored normalised to ON |
| ASTRO × page-on | on | on |
| ASTRO × page-off | off | off |
| ASTRO × partial | untouched | untouched |
| ASTRO × SDK `parent_child:{use_parent_child:false}` + echoed `ec:true, cd:"\n"` | off | off (`parent_child` differs from stored → it decides) |

Cells that change: TCM × round trip, ASTRO × round trip, OFF (and ON/TCM/ASTRO) × `enable_children:true` without
`parent_child` (off → on). Every other cell keeps today's runtime result; the stored bytes gain a consistent triple.

## 3. The rule

Trigger stays presence-based (a request whose `parser_config` carries `parent_child` or `enable_children`; a partial
update is untouched, F-SET-5). Resolve the request's intent, then write all three keys: a `parent_child` object
that differs from the stored `parent_child` is a real edit and decides (`use_parent_child` on/off, its
`children_delimiter` or `"\n"`); otherwise (`parent_child` absent, or equal to the stored one = a GET echo) the flat
keys decide: `enable_children` if present, else the stored runtime truth (`children_delimiter != ""`), with the
delimiter D from the request's non-empty `children_delimiter`, else the stored non-empty one, else `"\n"`. On: write
`children_delimiter = D`, `enable_children = true`, `parent_child = {use_parent_child:true, children_delimiter:D}`;
off: `""`, `false`, `parent_child = {use_parent_child:false, children_delimiter:D}`. The off form must be a full
object: the merge is recursive (§0), so `{}` cannot clear a stored `use_parent_child:true`; D is never `""`
(`ParentChildConfig.children_delimiter` has `min_length=1`, `p1:validation_utils.py:470`, so an echoed `""` would
fail the next round trip); this is the create-default shape, so created and switched-off datasets converge on one
OFF shape, which `GetParserConfig`'s `elif pc:` reads as off (`parser_config.go:152`). The flat keys are authoritative over an echoed `parent_child` because `children_delimiter` is what runs (§0): a round
trip must be idempotent on the running behaviour, and `parent_child` is only the SDK/page input alias. The
alternative "flatten only when `parent_child`/`enable_children` differ from stored" (register wording) was rejected:
it skips the grouping-off patch (`ec:false, cd:"\n"` over OFF, nothing differs) and the merge would write
`cd:"\n"` — creating the ASTRO shape — and it leaves the inconsistent rows in place. Known edge, pre-existing and out
of scope: a raw body whose `ext` carries these keys bypasses the rule, because `mergeParserConfig` lifts `ext` after
the flatten (`parser_config.go:280-283`, `p1:…:426-428`); no client sends that.

## 4. Pins (Go, `internal/forksettings`, plus one route pin; golden regenerated)

1. TCM × round trip (the register pin): `children_delimiter` and `enable_children` unchanged (`""`, false),
   `parent_child` becomes `{false,"\n"}` (asserted on the merged result, not the pre-merge request); route level in
   `fork_routes_test.go` via `UpdateForkDataset` with one unrelated key flipped.
2. ASTRO × round trip: `"\n"`, true, `parent_child {true,"\n"}`.
3. OFF × `enable_children:true` alone: on `"\n"` with the full triple (the golden case whose output changes).
4. Switch-off parity: ON × page-off body `{enable_children:false, children_delimiter:"\n"}` → `""`, false,
   `parent_child {false,"\n"}` after the merge (today: `use_parent_child:true` survives).
5. OFF × grouping-off patch (`ec:false, cd:"\n"`): `""` (not `"\n"`). Today's block passes this too; it guards
   against the rejected diff-based rule, not against the current code.
6. OFF (create default) × round trip: byte-identical result.
7. TCM × page-on (`parent_child` equal to stored, `ec:true`): on `"\n"`.
8. ASTRO × SDK `parent_child:{use_parent_child:false}` with echoed `ec:true`: off.
9. Existing: partial update over ON leaves the keys alone (`fork_routes_test.go:306-309`), stays.
Mutation check: restore today's block → 1, 2, 3, 4 fail (4 on the `parent_child` assertion). Golden: regenerate
from the patched vendored block (the generator records what the code emits); the `portedPieces` sha at
`golden_test.go:74` moves; new generator cases for TCM/ASTRO/create-default × round trip, the grouping-off patch and
ON × page-off asserting the merged `parent_child`; the output of the case at `gen_fork_settings_golden.py:1254` changes.

Units: U1 vendored block patch + `record_lab_changes` (register `["RC-119"]`, plan = this file; Python call, no CLI,
as RC-49) + `python3 -B vision_sidecar/vendor_tool.py verify`; fails → no golden, stop. U2 golden regeneration
(`python3 -B vision_sidecar/harness/gen_fork_settings_golden.py > vision_sidecar/testdata/fork_settings_golden.json`,
host; `vendor_tool.py verify` first) + sha update; fails → U1 cut text wrong. U3 Go port + pins,
`GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc3 bash docker/go-lab-test.sh ./internal/forksettings/... ./internal/service/dataset/...`.
U1 depends on nothing; U2 on U1; U3 on U2 (golden). Merge into the main checkout only after the 16 h TCM build:
`vision_sidecar` is bind-mounted live.

## 5. Data repair

The code fix makes any chunking-key write self-healing, but a partial update leaves the inconsistent rows and the
GET stays ambiguous; repair the three known rows (and, since §0 shows every page-switched-off dataset has the TCM
shape, the prod SELECT should list all rows with `use_parent_child` true and `children_delimiter` `""`, not only
415b…/92a5…; the register's "every other KB is consistent" count was 25 KBs on 2026-11-06). Runtime truth is the
flat state, so the repair rewrites only `parent_child`, to the create-default off object. Documents: none (prod `document.parser_config`, lab `fork_document_config` carry copies, are read via
`children_delimiter` only and never pass through the dataset flatten) — an explicit non-goal.

Lab (after the build; `fork_dataset_profile`, longtext, guarded `json_set` as in `p5/vg_flag_on/units5_7_tcm.md`):
```sql
UPDATE fork_dataset_profile SET parser_config = JSON_SET(parser_config, '$.parent_child',
         JSON_OBJECT('use_parent_child', false, 'children_delimiter', '\n'))
 WHERE kb_id = '415b04a62bad11f1b4cf95d41b044d0b'
   AND JSON_EXTRACT(parser_config, '$.parent_child.use_parent_child') = true
   AND JSON_UNQUOTE(JSON_EXTRACT(parser_config, '$.children_delimiter')) = '';   -- expect 1 row
```
Prod (`knowledgebase.parser_config`; operator approval; SELECT the three rows first, then the same guarded form):
```sql
UPDATE knowledgebase SET parser_config = JSON_SET(parser_config, '$.parent_child',
         JSON_OBJECT('use_parent_child', false, 'children_delimiter', '\n'))
 WHERE id IN ('415b04a62bad11f1b4cf95d41b044d0b', '92a55eb44eb711f18addb1893da93722')  -- or every TCM-shape row
   AND JSON_EXTRACT(parser_config, '$.parent_child.use_parent_child') = true
   AND JSON_UNQUOTE(JSON_EXTRACT(parser_config, '$.children_delimiter')) = '';   -- expect 2 rows
UPDATE knowledgebase SET parser_config = JSON_SET(parser_config, '$.parent_child',
         JSON_OBJECT('use_parent_child', true, 'children_delimiter', '\n'))
 WHERE id = 'bacba444f77911f0aafaad5783f6bd40'
   AND JSON_EXTRACT(parser_config, '$.parent_child') IS NULL
   AND JSON_EXTRACT(parser_config, '$.enable_children') = true;                  -- expect 1 row
```
(`'\n'` is a newline under MySQL's default escapes; confirm with `SELECT JSON_OBJECT('d','\n')` before running.)
Alternative without SQL, after the prod code fix: one settings-page save per KB normalises the triple through
the fixed block (but rewrites the whole form).

## 6. Prod fix steps (register)

`p1:api/apps/services/dataset_api_service.py:725-744`: replace the block body with the §3 rule (same trigger line
`if "parent_child" in … or "enable_children" in …`; keep the `if req.get("parser_config"):` statement so the lab
generator cut still matches). Pseudocode of the replacement:
```python
pc_req = req["parser_config"].get("parent_child")
stored_pc = (kb.parser_config or {}).get("parent_child")
stored_cd = str((kb.parser_config or {}).get("children_delimiter") or "")
if isinstance(pc_req, dict) and pc_req != stored_pc:
    on = bool(pc_req.get("use_parent_child")); delim = pc_req.get("children_delimiter") or "\n"
else:
    on = bool(req["parser_config"]["enable_children"]) if "enable_children" in req["parser_config"] else stored_cd != ""
    delim = req["parser_config"].get("children_delimiter") or stored_cd or "\n"
req["parser_config"].update({"children_delimiter": delim if on else "", "enable_children": on,
                             "parent_child": {"use_parent_child": on, "children_delimiter": delim}})
```
(The full `parent_child` object is required: `_merge_parser_config` deep-merges, so `{}` would leave a stored
`use_parent_child: true` in place — the defect that produced the TCM shape.)
Then the §5 prod SQL (operator OK), then a settings save + parse smoke on one KB. Note the deliberate change:
`enable_children: true` without `parent_child` now enables (was: disabled).

## 7. Impact checked

- `codegraph impact DatasetParserConfigBlock`: 5 symbols — itself, `goldenRunners`/`TestGoldenCases`
  (`golden_test.go:451,201`), `planForkDatasetConfig` (`fork_routes.go:708`), `updateForkDatasetPass` (`:469`).
  Serena `find_referencing_symbols`: the same two reference sites (`golden_test.go:493`, `fork_routes.go:708`); no
  method-value or callback site.
- `GetParserConfig` (9 callers), `mergeParserConfig`, `UploadSnapshot`, the upstream component-scoped
  `parent_child` path, the sidecar readers: untouched.
- Writers reached by the rule: only `UpdateForkDataset` (PUT /datasets/<id>, fork-profile). Create and the
  document routes do not run this block.
- Not verified in this session: that the lab PUT validator (`internal/forksettings/validate`, kind `dataset_update`)
  passes `parent_child` objects through unchanged (the lab test's PUT did, per the register); the generator's
  `stmt_with_test` cut tolerates a longer block body (U2's failure state covers it); lab TCM's current row still
  has the TCM shape (restored flat keys only, `units5_7_tcm.md:9`) — re-SELECT before the repair.
