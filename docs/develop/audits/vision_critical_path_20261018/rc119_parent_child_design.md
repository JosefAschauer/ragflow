# RC-119 design v3 (narrow fix): echo guard + off-branch object + data repair — v3 r1 (sol) OK WITH FIXES, F1-F4 folded

Date 2026-11-06. Operator decision after sol r2 (`review_rc119_design_r2.md`, 94847d7df): NARROW FIX. v2 (create,
backfill, precedence) is in git history (5b4cec46b) and is not pursued. Design only; no code; lab untouched.
Branch `fix/rc119-parent-child`; lines are of this worktree unless prefixed `p1:` (`/home/jo/rf/ragflow_p1`).

## 0. Hard facts (unchanged from v2, verified)

- Runtime authority is `children_delimiter` (cd) alone (`p1:rag/app/naive.py:1166`, `element_grouping.py:47`,
  `artifact_enrichment.py:108`; sidecar copies `vision_sidecar/vendor/rag/app/naive.py:1265` etc.). `enable_children` (ec)
  and `parent_child.use_parent_child` (pc) are read by no parse-path code.
- The merge after the flatten is recursive for objects (`internal/forksettings/parser_config.go:170-180` `mergeInto`;
  `p1:api/utils/api_utils.py:704` `deep_merge`): today's off write `parent_child: {}` over a stored object is a no-op.
  This made the TCM shape (ON × page-off keeps `use_parent_child:true`).
- The block: `internal/forksettings/dataset.go:251-279` `DatasetParserConfigBlock` = `p1:api/apps/services/dataset_api_service.py:725-744`;
  only caller `planForkDatasetConfig` (`internal/service/dataset/fork_routes.go:708`) ← `updateForkDatasetPass` (`:469`);
  golden piece `golden_test.go:74` from the vendored block (`vision_sidecar/harness/gen_fork_settings_golden.py:354,1225-1262`).
  `pyEqual` (`internal/forksettings/pyvalue.go:93`) is Python `==` over nested JSON.
- Web clients never send the round-trip body (plain `z.object` schemas without `parent_child`,
  `web/src/pages/dataset/setting/fork-profile/form-schema.ts:35-36`, `p1:…/python/form-schema.ts:35-36`); page-on sends
  `{ec:true, cd:D, pc:{true,D}}`, page-off `{ec:false, cd:D'}` (`request-body.ts:128-134`; D' = form value, `"\n"` after
  grouping-off, `""` after grouping-on). The round trip is an API/script shape.

## 1. The change (exactly three things)

1. **Echo guard** (update block only). When the trigger holds (request `parser_config` carries `parent_child` or
   `enable_children`, unchanged from today) **and** every chunking key the request carries — `parent_child` (deep
   `==`), `enable_children`, `children_delimiter` (`==`; an absent request key is not carried; an absent stored key
   is `None`) — equals the stored value, the block leaves all three keys untouched (the merge still applies the other
   keys). Otherwise it flattens exactly as today.
2. **Off-branch object.** The off branch writes `parent_child = {use_parent_child: false, children_delimiter: D}` instead
   of `{}`; D = the request's `parent_child.children_delimiter` if non-empty, else the stored one if non-empty, else
   `"\n"` (never `""`: `ParentChildConfig.children_delimiter` `min_length=1`, `p1:api/utils/validation_utils.py:470`).
   The on branch is unchanged.
3. **Data repair** (§4).

Out of scope, recorded as gaps (§6): create/`get_parser_config` and the backfill (`internal/dao/migration.go:1487-1489`)
flatten as today, so a GET-copied TCM body creates ON and a fresh-DB backfill turns a TCM row ON — run §4 before any
such backfill/cutover; `ext`-carried keys (`parser_config.go:280-283`); any precedence change between `ec` and `cd`
(a body carrying only `cd` still merges straight through, as today).

## 2. State table

Stored: **ON** `{pc:{true,"\n"}, ec:true, cd:"\n"}`; **OFF** `{pc:{false,"\n"}, ec:false, cd:""}`; **OFF0**
`{pc:{false,"\n"}, cd:"", no ec}` (create default); **TCM** `{pc:{true,"\n"}, ec:false, cd:""}`; **ASTRO** `{no pc, ec:true, cd:"\n"}`;
**OFF5** `{pc:{false,"\n"}, ec:true, cd:""}`. Requests: **echo** = GET body, one unrelated key changed; **page-on** `{ec:true, cd:D, pc:{true,D}}`;
**page-off** `{ec:false, cd:D'}`; **SDK off** `{pc:{use_parent_child:false}}`; **SDK pc = stored** (pc-only, equal); **partial** (no trigger).
Cell = runtime (cd) and, where it differs, the stored bytes. "same" = proposed equals today.

| Stored | echo | page-on | page-off | SDK off | SDK pc = stored | partial |
|---|---|---|---|---|---|---|
| ON | on; same | on D; same | off; today → TCM shape, **proposed pc `{false,"\n"}`** (off-object row) | off; today → TCM, **proposed `{false,"\n"}`** (off-object) | on; same | untouched; same |
| OFF | off; same (echo: untouched; today rewrites the same bytes) | on D; same | off; same bytes | off; same | off; same | same |
| OFF0 | off; today gains `ec:false`, **proposed untouched** (echo row, bytes only) | on D; same | off, gains `ec:false`; same | off; same | off; **proposed untouched** (today gains `ec:false`; bytes only) | same |
| TCM | today **on `"\n"`** (the bug); **proposed off, untouched** (echo row; stays TCM until §4) | on `"\n"`; same | off; D'=`""` (toggle) is an echo → untouched; D'=`"\n"` (grouping-off) → **proposed pc `{false,"\n"}`** (off-object, repaired); runtime same | off; today stays TCM, **proposed `{false,"\n"}`** (off-object) | today **on**; **proposed off, untouched** (echo row: the F4 ambiguity, resolved by §4) | same |
| ASTRO | today **off** (ec present, pc `{}`); **proposed on, untouched** (echo row) | on D; same | off; today pc `{}`, **proposed `{false,"\n"}`** (off-object) | off; today pc `{}`, **proposed `{false,"\n"}`** (off-object) | n/a (no stored pc; any pc differs → as today) | same |
| OFF5 | off; today writes `ec:false`, **proposed untouched** (echo row, bytes only) | on D; same | off, `ec:false`; same bytes | off; same | off; **proposed untouched** (bytes only) | same |

Runtime changes: TCM × echo (on → off, the bug), ASTRO × echo (off → on, the reverse bug), TCM × SDK pc = stored
(on → off; a pc-only body equal to the stored one is indistinguishable from an echo; §4 removes the ambiguity).
Every other changed cell changes bytes only (the off-object rows and the untouched echo rows); page-on and page-off
runtime results are identical to today in every row.

## 3. Pins, golden, route

Pins (Go, `internal/forksettings/dataset_test.go` or `ports_test.go`; route level in `fork_routes_test.go`):
1. Echo over every stored shape (six cases): the three keys byte-identical after the write; route level for TCM via
   `UpdateForkDataset` with one unrelated key flipped (the register pin). ASTRO asserts `cd "\n"` explicitly.
2. TCM × SDK pc = stored → untouched (documents the F4 cell).
3. Off-object: ON × page-off → `pc {false,"\n"}`, `cd ""`, `ec false` after the merge (today `use_parent_child:true` survives).
4. Off-object D order: ON (stored pc delimiter `"\n\n"`) × SDK off → `{false,"\n\n"}`; ASTRO × page-off → `{false,"\n"}`
   (fallback); request pc delimiter `"|"` with `use_parent_child:false` → `{false,"|"}`.
5. Unchanged behaviour: page-on over all six shapes → on D; page-off over all six → `cd ""`, `ec false`.
6. Existing partial pin (`fork_routes_test.go:306-309`) stays.
Mutation: remove the echo guard → 1 (TCM, ASTRO), 2 fail; restore `{}` in the off branch → 3, 4 fail.

Golden cases whose output changes (`gen_fork_settings_golden.py:1236-1256`, stored `pc_on` = `{pc:{true,"\n\n"}, cd:"\n\n", ec:true}`):
`:1249` "parent_child off over stored on" → pc `{false,"\n\n"}` (today the stored `{true,"\n\n"}` survives);
`:1253` "enable_children false without parent_child (page off)" → pc `{false,"\n\n"}` (same reason);
`:1255` "enable_children true without parent_child" over `pc_on` → echo (ec equal, nothing else carried) → untouched,
on `"\n\n"` (today: off, `cd ""`). New cases: echo over TCM, ASTRO, OFF0, OFF5, ON, OFF; TCM × SDK pc = stored;
ASTRO × page-off. Also changed (v3 r1 F1, Codex re-ran all 725 cases: 16 change): `production KB shape 01-12, 14 <- UI
defaults save` (`:1266-1269`) → pc `{false,"\n"}` instead of `{}`, runtime still off. Expected unchanged: `:1236-1247`,
`:1251` (`parent_child: null` → off object `{false,"\n"}`, same bytes as today's merge). U2 stop rule: the regenerated
golden may differ only in those 16 cases plus the new ones; anything else is cut drift.

Route (one unit chain, as v2 F6): U1 patch `vision_sidecar/vendor/api/apps/services/dataset_api_service.py:732-740`,
`record_lab_changes` (Python call, `register ["RC-119"]`, `plan` = this file), `vision_sidecar/test_vendor.py:21`
`LAB_CHANGES` gains the entry (fork digest = the manifest's current sha), host pytest `test_canonical.py test_vendor.py`,
`pyright --project vision_sidecar/pyrightconfig.lab.json`, `python3 -B vision_sidecar/vendor_tool.py verify`, and the
vendored `test_settings_prodbug_fixes.py` (calls `update_dataset` directly) in the lab image (v3 r1 F4). U2
regenerate the golden (host), review the diff against the list above, update the sha at `golden_test.go:74`, run
`test_fork_settings_golden` in a throwaway lab-image container with the worktree's `vision_sidecar` at `/sidecar`
(keep the image's `/lab-python`, `/lab-assets`; md5 the mounted file inside first; not the ingestor's mounts). U3 Go
port of the two changes in `DatasetParserConfigBlock` + pins (the stored-pc fallback tests a non-empty delimiter
and an object type, v3 r1 F3 and the Q3 note; one golden case with a non-object stored `parent_child`),
`GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc3 bash docker/go-lab-test.sh ./internal/forksettings/... ./internal/service/dataset/...`,
then the mutation checks. Merge into the main checkout only after the 16 h TCM build (`vision_sidecar` is bind-mounted live).

## 4. Data repair

Runtime truth is `cd`; the repair makes `parent_child` and `enable_children` agree with it, delimiter from the row.
Inventory SELECT with the full predicate (C requires a JSON string, R2-5), two UPDATEs partitioning the inventory,
changed-row sum = SELECT count, SELECT again = 0. Prod `knowledgebase` (`id`; operator OK required), lab
`fork_dataset_profile` (`kb_id`; after the build). Longtext columns, JSON functions as in `units5_7_tcm.md:9`;
`JSON_SET` reserialises the text (harmless, both readers parse). Dry-run `SELECT JSON_OBJECT('d','\n')` first.

```sql
-- P = pc.use_parent_child is true; C = cd is a non-empty JSON string; E = enable_children is true. Each is
-- COALESCEd to 0 so a missing key is classified, never NULL (v3 r1 F2: a NULL C hid the row from all three).
SELECT id, JSON_EXTRACT(parser_config,'$.parent_child') AS pc,
       JSON_EXTRACT(parser_config,'$.children_delimiter') AS cd, JSON_EXTRACT(parser_config,'$.enable_children') AS ec
FROM knowledgebase
WHERE NOT (
   COALESCE(JSON_EXTRACT(parser_config,'$.parent_child.use_parent_child') = CAST('true' AS JSON), 0)
 = COALESCE(JSON_TYPE(JSON_EXTRACT(parser_config,'$.children_delimiter')) = 'STRING' AND JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter')) <> '', 0)
 AND COALESCE(JSON_TYPE(JSON_EXTRACT(parser_config,'$.children_delimiter')) = 'STRING' AND JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter')) <> '', 0)
 = COALESCE(JSON_EXTRACT(parser_config,'$.enable_children') = CAST('true' AS JSON), 0));
-- expected (prod, 2026-11-06 data): 415b…, 92a5… (TCM), bacba… (ASTRO), plus unlisted TCM/OFF5 rows.

-- C true → ON triple, delimiter from the row
UPDATE knowledgebase SET parser_config = JSON_SET(parser_config,
   '$.parent_child', JSON_OBJECT('use_parent_child', CAST('true' AS JSON),
                                 'children_delimiter', JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter'))),
   '$.enable_children', CAST('true' AS JSON))
WHERE <predicate> AND COALESCE(JSON_TYPE(JSON_EXTRACT(parser_config,'$.children_delimiter')) = 'STRING' AND JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter')) <> '', 0) = 1;
-- C false → OFF triple, delimiter = the pc's non-empty string, else "\n"
UPDATE knowledgebase SET parser_config = JSON_SET(parser_config,
   '$.parent_child', JSON_OBJECT('use_parent_child', CAST('false' AS JSON),
       'children_delimiter', CASE WHEN JSON_TYPE(JSON_EXTRACT(parser_config,'$.parent_child.children_delimiter')) = 'STRING'
                                   AND JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.parent_child.children_delimiter')) <> ''
                                  THEN JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.parent_child.children_delimiter')) ELSE '\n' END),
   '$.enable_children', CAST('false' AS JSON), '$.children_delimiter', '')
WHERE <predicate> AND COALESCE(JSON_TYPE(JSON_EXTRACT(parser_config,'$.children_delimiter')) = 'STRING' AND JSON_UNQUOTE(JSON_EXTRACT(parser_config,'$.children_delimiter')) <> '', 0) = 0;
```
Documents: no repair (snapshots are read via `cd` only and never pass the dataset flatten; the fork propagates only
vision keys, `p1:dataset_api_service.py:166-220`). One read-only check before closing: no TCM document snapshot with
`cd "\n"` (lab `fork_document_config` for kb 415b…, prod `document`), expected 0 (`units5_7_tcm.md:8`).

## 5. Prod fix steps (register)

`p1:api/apps/services/dataset_api_service.py:732-740`, inside the unchanged trigger `if "parent_child" in … or "enable_children" in …`:
```python
cfg, stored = req["parser_config"], (kb.parser_config or {})
echo = all(cfg[k] == stored.get(k) for k in ("parent_child", "enable_children", "children_delimiter") if k in cfg)
if not echo:
    pc = cfg.get("parent_child") or {}
    if pc.get("use_parent_child"):
        cfg["children_delimiter"] = pc.get("children_delimiter", "\n")          # unchanged
        cfg["enable_children"] = pc.get("use_parent_child", True)              # unchanged
    else:
        stored_pc = stored.get("parent_child")
        stored_pc = stored_pc if isinstance(stored_pc, dict) else {}   # v3 r1 F3: a non-object stored value
        delim = pc.get("children_delimiter") or stored_pc.get("children_delimiter") or "\n"
        cfg["children_delimiter"] = ""
        cfg["enable_children"] = False
        cfg["parent_child"] = {"use_parent_child": False, "children_delimiter": delim}
```
Then the §4 SELECT/UPDATEs with the operator's OK, one settings save + upload/parse smoke on a repaired KB. Record:
`enable_children:true` alone over a stored ON is now an echo (stays on; was: switched off); `create`/backfill untouched.

## 6. Impact checked

- `codegraph impact DatasetParserConfigBlock`: `planForkDatasetConfig` (`fork_routes.go:708`) → `updateForkDatasetPass`
  (`:469`), `goldenRunners`/`TestGoldenCases` (`golden_test.go:451,201`). Serena `find_referencing_symbols`: the same two
  sites (`golden_test.go:493`, `fork_routes.go:708`); no callback or method-value site. Writers reached: `UpdateForkDataset` only.
- Untouched: `GetParserConfig` (create, backfill, method switches), `mergeParserConfig`/`mergeInto`, `UploadSnapshot`,
  the upstream component-scoped path, sidecar readers, web clients.
- Gaps carried: create/backfill flatten as today (copied TCM body → ON; run §4 before a fresh-DB backfill); `ext`-carried
  keys; `cd`-only bodies merge through; TCM × SDK pc = stored reads as an echo until §4 runs.
- Not verified: the lab `dataset_update` validator passing echoed `parent_child` objects unchanged (r1: suspected-closed,
  `validate.go:51`); the generator's cut tolerating the longer block (U2 failure state); MySQL JSON semantics on the
  actual server versions (hence `CAST`, `JSON_TYPE`, count check); lab TCM's row still TCM-shaped (§4 SELECT settles it);
  the UI golden bodies being unchanged (U2 diff review).
