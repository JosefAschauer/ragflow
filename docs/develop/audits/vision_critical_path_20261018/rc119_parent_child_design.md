# RC-119 design v2: parent_child / enable_children / children_delimiter on the dataset settings path

Date 2026-11-06, v2 after review r1 (`review_rc119_design_r1.md`, OK WITH FIXES; F1-F6 folded in, F3 brings
create and the backfill into scope). Branch `fix/rc119-parent-child` (from `spike/go-qdrant-rc1` 1e1809bd6).
Design only; no code changed. Register: `docs/develop/production_bug_register.md` RC-119. Lines are of this
worktree unless prefixed `p1:` (= `/home/jo/rf/ragflow_p1`, read-only).

## 0. Hard facts

- Runtime authority is `children_delimiter` (cd) alone. Parse-path readers: `p1:rag/app/naive.py:1166`,
  `p1:rag/utils/element_grouping.py:47,56-57`, `p1:rag/svr/task_executor_refactor/artifact_enrichment.py:108`; sidecar
  copies `vision_sidecar/vendor/rag/app/naive.py:1265`, `.../element_grouping.py:47`, `.../artifact_enrichment.py:108`.
  Nothing on the parse path reads `enable_children` (ec) or `parent_child.use_parent_child` (pc) — review r1 Q2 confirms.
- The config that reaches the chunker is the document snapshot (fork `p1:api/db/services/file_service.py:591`,
  `p1:rag/svr/task_executor.py:1809`; lab `internal/dao/fork_profile.go:282` → `forksettings.UploadSnapshot`
  (`create.go:35`), `internal/ingestion/forkrun/runner.go:693-705`). A dataset change affects documents uploaded after it.
- The merge after the update flatten is recursive for object-valued keys (`internal/forksettings/parser_config.go:170-180`
  `mergeInto`; `p1:api/utils/api_utils.py:704` `deep_merge`): today's off write `parent_child: {}` over a stored
  `{use_parent_child:true,…}` is a no-op. **Origin of the TCM shape**: ON × page-off writes `""`, `false` and leaves
  `use_parent_child:true` behind. Every dataset ever switched off through the page has it.
- Create has its own flatten with no stored value: `GetParserConfig` (`parser_config.go:122-154`; naive defaults carry
  `parent_child {false,"\n"}` at `:95-98`, no flat keys) → `DatasetParserConfig` (`create.go:17-26`) ← `CreateForkDataset`
  (`fork_routes.go:236`) and the one-time backfill `backfillForkDataset` (`internal/dao/migration.go:1487-1489`, behind the
  marker `forkSettingsBackfilled`, `:1416-1430`). Fork: `p1:api/utils/api_utils.py:550-555` ← `knowledgebase_service.py:530`
  (create, `exclude_unset` body, `p1:dataset_api.py:153-157`); the method-switch callers pass `None`
  (`p1:dataset_api_service.py:778`, `document_api_service.py:121`; lab `dataset.go:391`, `document.go:573`).
- Golden parity: `golden_test.go:64` pins `get_parser_config` → `GetParserConfig`, `:74` pins
  `update_dataset parent_child + merge block` → `DatasetParserConfigBlock`; the golden is generated from the vendored
  code (`vision_sidecar/harness/gen_fork_settings_golden.py:288,354,1103-1138,1225-1262`).
- Both web clients cannot send the round-trip body: plain `z.object` schemas with `enable_children`, `children_delimiter`
  and no `parent_child` (`web/src/pages/dataset/setting/fork-profile/form-schema.ts:35-36`,
  `p1:web/src/pages/dataset/setting/python/form-schema.ts:35-36`; no passthrough), so zod strips the GET's `parent_child`.
  The round-trip shape is an API/script shape (the lab test's PUT, SDK clients, GET→create cloning).

## 1. Enumeration

Go, fork settings path (`fork_dataset_profile.parser_config`):

| Site | Role |
|---|---|
| `internal/forksettings/dataset.go:251-279` `DatasetParserConfigBlock` | update flatten + `mergeParserConfig` (`parser_config.go:278-285`). **Changes.** |
| `internal/forksettings/parser_config.go:122-154` `GetParserConfig` | create / backfill / method-switch flatten. **Changes** (same rule, stored = nothing). |
| `internal/forksettings/create.go:17-26` `DatasetParserConfig` | create + backfill wrapper; `fork_routes.go:236`, `migration.go:1488`. Unchanged code, new behaviour via `GetParserConfig`. |
| `internal/dao/migration.go:1416-1489` backfill | feeds each stored profile through `DatasetParserConfig` once behind a marker. §2 backfill rows. |
| `dataset.go:381-400` `DatasetChunkMethodBlock`, `document.go:562-581` `chunkMethodSteps` | `GetParserConfig(method, nil)`: defaults only, no echo. Output gains `ec:false` for naive (§2). |
| `parser_config.go:293-308` `mergeDocumentParserConfig` | document update: no flatten (fork parity, `p1:api/` has none). Unchanged. |
| `fork_routes.go:707-735` `planForkDatasetConfig`, `:469-532` `updateForkDatasetPass` | the only update caller (CodeGraph + Serena: 2 references + `golden_test.go:493`). |
| `fork_routes.go:181-188`, `:367-377`, `crud.go:386` | GET: `fork_parser_config` = stored config verbatim. |
| `fork_profile.go:282` `SnapshotDocumentConfig` → `UploadSnapshot` | document propagation: whole copy, no flatten. |
| `forkrun/runner.go:693-705,712-743` | run-time reader: doc config (else profile), handed to the sidecar whole. |

Upstream component-scoped path (not fork-profile): `internal/service/dataset/crud.go:290-311`, `helpers.go:388-446,486-498`,
`internal/service/document/document_dataset_update.go:372-384`, `internal/ingestion/pipeline/pipeline_params.go:211-218,398-425`,
`internal/dao/ingestion_parser_config_migration.go:1002-1071`: `parent_child` inside chunker nodes only; fork-profile
datasets refuse component keys (`fork_routes.go:420-421`). Out of scope.

Fork (prod): `p1:api/apps/services/dataset_api_service.py:725-744` (update block), `:426-428` `_merge_parser_config`,
`p1:api/utils/api_utils.py:550-555` (create flatten), `p1:api/utils/validation_utils.py:469-470,580-582`
(`ParserConfig`: all three optional; `ParentChildConfig.children_delimiter` `min_length=1`), `:626-654` `get_dataset` verbatim.

Web send sites (lab = fork): `web/src/pages/dataset/setting/fork-profile/request-body.ts:80-82,128-134`
(`p1:web/src/hooks/parser-config-utils.ts:88-`): always `enable_children` + `children_delimiter` from the form;
`parent_child {children_delimiter, use_parent_child:true}` only when enabling. Toggle-on with an empty delimiter sets
`"\n"` (`p1:web/src/components/children-delimiter-form.tsx:93-95`); element-grouping patches
`.../configuration/element-grouping.ts:21-34` (on: `cd ""`, `ec false`; off: `cd "\n"`, `ec false`). Form load:
`fork-profile/hooks.ts:26` from `fork_parser_config`.

Request shapes: **page-on** `{ec:true, cd:D, pc:{true,D}}`; **page-off** `{ec:false, cd:D'}` (D' = form value, `"\n"` after
grouping-off, `""` after grouping-on); **API round trip** = GET body, one unrelated key changed (stored pc/ec/cd echoed);
**SDK pc-only** `{pc:{…}}`; **partial** = no chunking key.

## 2. State table

Consistent := `truthy(pc.use_parent_child) == (cd != "") == truthy(ec)` (absent = false). Stored shapes:
**ON** `{pc:{true,"\n"}, ec:true, cd:"\n"}`; **OFF0** `{pc:{false,"\n"}, cd:"", ec absent}` (today's create default, the
most common prod shape); **OFF** `{pc:{false,"\n"}, ec:false, cd:""}` (the proposed fixed point); **TCM**
`{pc:{true,"\n"}, ec:false, cd:""}` (prod 415b…, 92a5…, lab TCM, and every page-switched-off dataset); **ASTRO**
`{pc absent, ec:true, cd:"\n"}` (prod bacba…); **OFF5** `{pc:{false,"\n"}, ec:true, cd:""}` (what create makes of an
ASTRO body today, F3b). Cells: runtime result (cd) and stored triple after the write. **→** marks a changed runtime.

Update (`DatasetParserConfigBlock`):

| Stored × request | Today | Proposed |
|---|---|---|
| ON × round trip | on | on, unchanged |
| ON × page-on, delimiter D2 | on D2 | on D2 |
| ON × page-off | off; **stored becomes TCM** (`{}` merges to nothing) | off, `{false,D'}`, false, `""` |
| ON × SDK `pc:{false}` (golden `:1249`) | off, stored TCM | off, `{false,"\n"}` |
| ON × `ec:true` alone (golden `:1255`, stored delimiter `"\n\n"`) | **off**, stored TCM | **→ on `"\n\n"`** (stored delimiter kept) |
| ON × partial | untouched (F-SET-5) | untouched |
| OFF0 × round trip (pc echoed, no flat key) | off, gains `ec:false` | off, gains `ec:false` once; byte-identical from the second write (F1). New datasets are OFF already (create rule below) |
| OFF × round trip | off | off, byte-identical |
| OFF × page-on | on D | on D |
| OFF × page-off / grouping-off patch (`ec:false, cd:"\n"`) | off (`cd` cleared) | off, `""` (no ASTRO shape created) |
| OFF × `ec:true` alone | **off** | **→ on `"\n"`** |
| OFF × partial | untouched | untouched |
| TCM × round trip | **→ on `"\n"`** (the bug) | **off**, normalised to OFF |
| TCM × page-on (pc equal to stored, `ec:true`) | on | on `"\n"` (flat key present → decides) |
| TCM × page-off (`ec:false, cd:""`) | off, stays TCM | off, normalised |
| TCM × SDK `pc:{true,"\n"}` alone, equal to stored (F4) | on | **→ off**: no flat key, pc unchanged = echo, stored truth `cd ""` keeps. The §5 repair is what makes this body mean "switch on" again; it is required, not cleanup |
| TCM × SDK `pc:{true}` (differs) | on | on `"\n"` |
| TCM × partial | untouched | untouched (repair in §5) |
| ASTRO × round trip | **→ off** | **on `"\n"`**, normalised to ON |
| ASTRO × page-on / page-off | on / off | on / off |
| ASTRO × SDK `pc:{false}` + echoed `ec:true` | off | off (pc differs → decides) |
| ASTRO × partial | untouched | untouched |

Create (`GetParserConfig`, naive; stored = nothing) and the backfill (stored profile fed as the body):

| Body | Today | Proposed (= update of the same body) |
|---|---|---|
| default (no keys) | `{pc:{false,"\n"}, cd:""}` (OFF0) | OFF `{pc:{false,"\n"}, ec:false, cd:""}` |
| TCM body (GET→create clone, F3a) | **on `"\n"`** (pc wins) | **→ off**, OFF (ec present → decides) |
| ASTRO body `{ec:true, cd:"\n"}` (F3b) | **off**, OFF5 | **→ on `"\n"`**, ON |
| `ec:true` alone (F3c) | **off**, OFF5 | **→ on `"\n"`**, ON |
| SDK `pc:{true,"\n\n"}` | on `"\n\n"`, no ec | on `"\n\n"`, ec true |
| SDK `pc:{true}` | on `"\n"` | on `"\n"`, ec true |
| `pc:{}` (naive; also `tag` + `{}` in `ports_test.go:18`) | naive: `cd ""`; tag: untouched | OFF triple (an object is present → resolved) |
| method without `parent_child` defaults, no keys (book/tag/qa…) | untouched | untouched (nothing to resolve) |
| backfill of a stored TCM row (F3d) | **→ on `"\n"`** | **off**, OFF (repair, runtime unchanged) |
| backfill of a stored ASTRO row | **→ off** | **on `"\n"`**, ON (repair, runtime unchanged) |
| backfill of OFF0 / ON rows | OFF0 / ON | OFF (gains `ec:false`) / ON; re-application is a fixed point |

Create, update and backfill now give the same answer for the same body. The backfill becomes the same repair as §5,
so no ordering between them is needed; the lab's marker is already set, so §5 is still required there.

## 3. The rule

One resolution for both blocks. Let the body be the request's `parser_config` (update) or the merged
defaults+request (create/backfill, where no stored value exists). Trigger: update — the body carries any of
`parent_child`, `enable_children`, `children_delimiter` (partial updates untouched, F-SET-5; today's trigger omits
`children_delimiter`, so a raw body `{children_delimiter:"\n"}` alone merges straight into an ASTRO-like shape — the
extension closes that); create — the merged config carries a `parent_child` object or a flat key (a method without
`parent_child` defaults and a body without the keys stays untouched). Resolution:
(1) if the body carries a flat key — `enable_children`, or a non-empty `children_delimiter` — the flat keys decide:
on = `enable_children` if present, else `cd != ""`; (2) else if the body's `parent_child` is an object that differs
from the stored one (always, on create) it decides: on = `truthy(use_parent_child)`; (3) else (pc equal to stored and
no flat key = a GET echo) the stored runtime truth `stored.cd != ""` keeps. D = the body's non-empty `cd`, else the pc's
non-empty `children_delimiter`, else the stored non-empty `cd`, else `"\n"`. Write the full triple: on →
`cd = D, ec = true, pc = {use_parent_child:true, children_delimiter:D}`; off → `cd = "", ec = false,
pc = {use_parent_child:false, children_delimiter:D}`. The full off object is required because the merge is recursive
(§0) and D is never `""` (`ParentChildConfig.children_delimiter` `min_length=1`); it is the create-default shape, so
created, switched-off and backfilled datasets converge on one OFF shape, which `GetParserConfig` (and the fork's
`elif pc:`) reads as off. Why the flat keys win over an echoed `parent_child`: `cd` is what runs (§0), so a round
trip must be idempotent on the running behaviour; `parent_child` is the SDK/page input alias and keeps its meaning
whenever it is the only thing sent or it actually changed. Rejected: the register's "flatten only when the keys differ
from stored" — it skips the grouping-off patch (`ec:false, cd:"\n"` over OFF, nothing differs) and the merge then
writes `cd "\n"`, creating the ASTRO shape. Pre-existing edge, out of scope: a raw body whose `ext` carries these
keys bypasses the rule (`ext` is lifted after the flatten, `parser_config.go:280-283`, `p1:…:426-428`); no client sends it.

## 4. Pins, golden, units

Pins (Go, `internal/forksettings`, plus route level). Update: (1) TCM × round trip — `cd ""`, `ec false` unchanged,
pc becomes `{false,"\n"}` on the merged result; route level via `UpdateForkDataset` with one unrelated key flipped
(the register pin, with "unchanged" meaning the runtime keys). (2) ASTRO × round trip → `"\n"`, true, `{true,"\n"}`.
(3) ON × `ec:true` alone → on with the stored delimiter. (4) Switch-off parity: ON × page-off `{ec:false, cd:"\n"}` →
`""`, false, `{false,"\n"}` after the merge (today `use_parent_child:true` survives). (5) OFF × grouping-off patch →
`""`; today's block passes this too — it guards the rejected diff rule. (6) OFF × round trip byte-identical; OFF0 ×
round trip gains only `ec:false`. (7) TCM × page-on → on. (8) TCM × SDK pc equal to stored, no flat key → off (F4).
(9) ASTRO × SDK `pc:{false}` + echoed `ec:true` → off. (10) existing partial-update pin stays (`fork_routes_test.go:306-309`).
Create/backfill: (11) TCM body → OFF; (12) ASTRO body and `ec:true` alone → ON `"\n"`; (13) default body → OFF with
`ec:false`; (14) `GetParserConfig` re-applied to its own output is a fixed point (backfill idempotence, the existing
golden case); (15) `ports_test.go:14-25` updated to the OFF triple; (16) update(create(body)) == create(body) for the
four create bodies (one table-driven test). Mutation: restore today's update block → 1, 2, 3, 4, 8 fail; restore
today's `GetParserConfig` → 11, 12, 13, 16 fail.

Golden cases whose output changes (the generator records what the patched vendored code emits):
- update block (`gen_fork_settings_golden.py:1236-1256`): `:1249` "parent_child off over stored on" (pc `{false,"\n"}`
  instead of the surviving `{true,"\n\n"}`); `:1253` "enable_children false without parent_child" (same); `:1255`
  "enable_children true without parent_child" (off → on `"\n\n"`). New cases: TCM/ASTRO/OFF0/OFF × round trip,
  grouping-off patch over OFF, TCM × SDK pc equal to stored, OFF × `ec:true` alone, ON × page-off asserting the merged pc.
- `get_parser_config` (`:1103-1138`): every naive-default case gains `ec:false` ("naive, no config", "None/empty method",
  "naive, empty config", "naive, partial config", "naive, raptor partial", "naive, vision on with model",
  "naive, ext kept as a key", "naive, env unset", the re-applied case, the naive `kb_shapes` cases); `:1119` and
  `:1121` gain `ec:true`; `:1123` "parent_child empty dict" becomes the OFF triple. New cases: TCM body, ASTRO body,
  `ec:true` alone. Cases of methods without `parent_child` defaults are unchanged. The sidecar's own asserts
  (`test_fork_settings_golden.py:186-191`, `(cd, ec)` only) still pass.

Units (U1 → U2 → U3; U1 has no dependency):
- U1 vendored patch: `vision_sidecar/vendor/api/apps/services/dataset_api_service.py:725-744` and
  `vision_sidecar/vendor/api/utils/api_utils.py:550-555` (same rule); `record_lab_changes` for both files (Python call,
  no CLI, as RC-49; `register ["RC-119"]`, `plan` = this file); `vision_sidecar/test_vendor.py:21` `LAB_CHANGES` gains the
  two entries (fork digest = the manifest's current sha, `["RC-119"]`; `go_lab_rebase_prompt.md:52`); host checks
  (`README.md:144-146`): `test_canonical.py test_vendor.py` pytest, `pyright --project vision_sidecar/pyrightconfig.lab.json`,
  `python3 -B vision_sidecar/vendor_tool.py verify`. Failure: any check red → stop, no golden.
- U2 golden: `python3 -B vision_sidecar/harness/gen_fork_settings_golden.py > vision_sidecar/testdata/fork_settings_golden.json`
  (host); diff the changed cases against the list above (any other change = U1 cut drift, stop); update the two shas
  in `golden_test.go:64,74`; run `test_fork_settings_golden` in a throwaway lab-image container with the **worktree's**
  `vision_sidecar` mounted at `/sidecar` (README `:166-173` form, not the ingestor's mounts; verify the mounted file's
  md5 inside equals the worktree's first). Failure: generator `SystemExit` → U1's `stmt_with_test` cut no longer matches.
- U3 Go: `GetParserConfig` + `DatasetParserConfigBlock` + pins;
  `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc3 bash docker/go-lab-test.sh ./internal/forksettings/... ./internal/service/dataset/... ./internal/dao/...`.
- Merge into the main checkout only after the 16 h TCM build: `vision_sidecar` is bind-mounted live.

## 5. Data repair

The fix normalises on every chunking-key write and the backfill, but partial updates leave inconsistent rows, GET
stays ambiguous, and cell F4 reads an SDK body wrongly until the row is consistent: repair every inconsistent row,
not only the three known ids. Runtime truth is `cd`; the repair rewrites `parent_child` and `enable_children` to
match it, delimiter from the row. One inventory SELECT with the full predicate (prod `knowledgebase.id`; lab
`fork_dataset_profile.kb_id`, after the build ends), then two guarded UPDATEs whose affected-row sum must equal the
SELECT count, then the SELECT again (expect 0). JSON functions over the longtext column, as the lab precedent
(`units5_7_tcm.md:9`). `P`, `C`, `E` are 0/1 (missing paths count as false):

```sql
-- P: pc.use_parent_child, C: cd non-empty, E: enable_children
SELECT id, JSON_EXTRACT(parser_config,'$.parent_child') AS pc,
       JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter')) AS cd,
       JSON_EXTRACT(parser_config,'$.enable_children') AS ec
FROM knowledgebase
WHERE NOT (
   COALESCE(JSON_EXTRACT(parser_config,'$.parent_child.use_parent_child') = CAST('true' AS JSON), 0)
 = (COALESCE(JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter')),'') <> '')
 AND (COALESCE(JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter')),'') <> '')
 = COALESCE(JSON_EXTRACT(parser_config,'$.enable_children') = CAST('true' AS JSON), 0));
-- expected on prod (2026-11-06 data): 415b…, 92a5… (TCM), bacba… (ASTRO), plus any unlisted TCM/OFF5 rows.

-- C true → ON triple (delimiter from the row)
UPDATE knowledgebase SET parser_config = JSON_SET(parser_config,
   '$.parent_child', JSON_OBJECT('use_parent_child', CAST('true' AS JSON),
                                 'children_delimiter', JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter'))),
   '$.enable_children', CAST('true' AS JSON))
WHERE <the predicate above> AND COALESCE(JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter')),'') <> '';
-- C false → OFF triple (delimiter = the pc's non-empty one, else "\n")
UPDATE knowledgebase SET parser_config = JSON_SET(parser_config,
   '$.parent_child', JSON_OBJECT('use_parent_child', CAST('false' AS JSON),
                                 'children_delimiter', COALESCE(NULLIF(JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.parent_child.children_delimiter')),''), '\n')),
   '$.enable_children', CAST('false' AS JSON),
   '$.children_delimiter', '')
WHERE <the predicate above> AND COALESCE(JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter')),'') = '';
```
Lab: the same with `fork_dataset_profile` / `kb_id`. Dry-run the SELECT and `SELECT JSON_OBJECT('d','\n')` (newline
under MySQL's default escapes) first; prod runs only with the operator's OK. The 25-KB "consistent" figure in the
register is a count, not this predicate; the SELECT replaces it. Documents: no repair (prod `document.parser_config`,
lab `fork_document_config` are read via `cd` only and never pass the dataset flatten; the fork propagates only vision
keys, `p1:dataset_api_service.py:166-220`). Before closing, one read-only check that no TCM document snapshot carries
`cd "\n"` (lab `fork_document_config` for kb 415b…; prod `document` likewise) — expected 0, since no parse ran between
the faulty PUT and the restore (`units5_7_tcm.md:8`).

## 6. Prod fix steps (register)

1. `p1:api/apps/services/dataset_api_service.py:725-744`: keep the `if req.get("parser_config"):` statement; the
   trigger line gains `or "children_delimiter" in req["parser_config"]`; replace the body with the §3 resolution:
```python
body = req["parser_config"]; stored = kb.parser_config or {}
stored_cd = str(stored.get("children_delimiter") or ""); pc_req = body.get("parent_child")
if "enable_children" in body or str(body.get("children_delimiter") or ""):
    on = bool(body["enable_children"]) if "enable_children" in body else bool(body.get("children_delimiter"))
elif isinstance(pc_req, dict) and pc_req != stored.get("parent_child"):
    on = bool(pc_req.get("use_parent_child"))
else:
    on = stored_cd != ""
pc_d = pc_req.get("children_delimiter") if isinstance(pc_req, dict) else None
delim = body.get("children_delimiter") or pc_d or stored_cd or "\n"
body.update({"children_delimiter": delim if on else "", "enable_children": on,
             "parent_child": {"use_parent_child": on, "children_delimiter": delim}})
```
2. `p1:api/utils/api_utils.py:550-555`: the same resolution over `merged_config` with `stored = {}` (the `else`
   branch cannot be reached: no stored value), guarded by "a `parent_child` object or a flat key is present".
3. The §5 SELECT + UPDATEs (operator OK), then one settings save and one upload+parse smoke on a repaired KB.
4. Deliberate semantic changes to record: `enable_children: true` without `parent_child` now enables (was: disabled);
   create and update agree on every body; a `parent_child` equal to the stored one with no flat key is an echo.

## 7. Impact checked

- `codegraph impact DatasetParserConfigBlock`: `planForkDatasetConfig` (`fork_routes.go:708`) → `updateForkDatasetPass`
  (`:469`), `goldenRunners`/`TestGoldenCases`. Serena `find_referencing_symbols`: the same two sites, no callback or
  method-value site. `codegraph callers GetParserConfig` (forksettings): `DatasetParserConfig` (`create.go:18`) ←
  `CreateForkDataset` (`fork_routes.go:236`), `backfillForkDataset` (`migration.go:1488`); `DatasetChunkMethodBlock`
  (`dataset.go:391`); `chunkMethodSteps` (`document.go:573`); golden runner and tests (`ports_test.go:18`,
  `reset_config_test.go:41`, `create_test.go:47`, `fork_routes_test.go:341`). Every reader of the new output is enumerated
  in §1/§2; the method-switch callers only gain `ec:false` on naive defaults.
- Untouched: `mergeParserConfig`/`mergeInto`, `UploadSnapshot`, the upstream component-scoped path, the sidecar readers,
  `internal/common/parser_config.go` `GetParserConfig` (upstream, no callers).
- Writers reached: `UpdateForkDataset`, `CreateForkDataset`, the backfill (once, behind its marker; already run in the lab).
- Not verified: the lab `dataset_update` validator passing echoed `parent_child` objects through unchanged (review r1:
  suspected-closed from structure, `validate.go:51`); the generator's `stmt_with_test` cut tolerating the longer block
  (U2's failure state); MySQL's JSON boolean comparison on the lab/prod server versions (hence `CAST('true' AS JSON)`
  and the count check); lab TCM's row still TCM-shaped (`units5_7_tcm.md:9` restored only the flat keys) — the §5
  SELECT settles it.
