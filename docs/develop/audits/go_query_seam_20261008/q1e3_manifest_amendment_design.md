# Q1-e3 manifest amendment (F-SET-6 re-stamp) — design

Date: 2026-10-18. Operator decision 2026-10-18 (session brief, decision 1): Run R `r20261018t082302` stopped at the data
gates; option 1 approved — a recorded, dated amendment that `against_manifest` accepts for exactly those values and
nothing else. Then Run R in a fresh run id and a new block index file.

## 1. Facts (verified 2026-10-18 in this session)

- Stop: `q1e3/r20261018t082302/data_gates.json` (committed in `e303d3e02`), `stop` holds 31 entries, all
  `document <id>: {...} != snapshot_after {...}` from `against_manifest` (`vision_sidecar/harness/q1e_data_gates.py:705`).
  Every other gate passed.
- Cause: `ragflow_p1/scripts/repair_parser_config_ext.py --apply` (F-SET-6, operator, production, 2026-10-16). It
  updates `parser_config` through Peewee, which re-stamps `update_time`.
- Read-only probe (this session, `q1e3/fset6_probe.py`, output recorded in the amendment file): for all 31 documents
  `run`, `progress`, `chunk_num` equal `snapshot_after`; the new `update_time` lies in
  1792142012575..1792142012618 (2026-10-16 09:13:32.575–.618 UTC); production's `parser_config` has no `ext` key; the
  lab's still has it; sha256 of production's `parser_config` == sha256 of the lab's with `ext` folded (top level wins,
  the repair's `_flatten`) for 31/31.
- Manifest: `/mnt/backup/ragflow-go-lab/exports/2026-10-11-prod4/manifest.json`, sha256 `f725a3d5…f71f`
  (`drv.MANIFEST`, `q1e_driver.py:119`). Not changed by this design.

## 2. Impact (CodeGraph)

- `against_manifest` ← `phase_snapshot` (`q1e_data_gates.py:822`), `data_gates` (`:898`), test
  `test_production_matches_the_manifest_and_a_change_is_named` (`test_q1e3.py:766`).
- `manifest()` (`:110`) ← `phase_snapshot` (`:833`, when `m` is None — the only live call, driver `default_snapshot`
  `:1317`, for both `before` and `after`), `data_gates` (`:907`, when `m` is None — driver `:4429`) and the evidence
  probe `q1e3/fset6_probe.py:25` (it must read the raw manifest: `manifest(amendments=None)`). The driver's own manifest read (`q1e_driver.py:1188`) is the
  case builder's (selection, chunk_counts): it never reads `snapshot_after`.
- `snapshot_after` readers: `against_manifest`, `lab_selection_problems` (`:748`, chunk_num/progress only),
  `data_gates` (`:931`, visual_graph_sources). Nothing else in `vision_sidecar/` (grep).
- `run_references` (`:864`) ← driver `snapshotted` `:1295` (P1-P4, prod-rerun, probe-rerank; CodeGraph misses it,
  aliased import; found by grep) and ReferenceTests (`test_q1e3.py:1269-1335`).
- `data_gates.json` readers: `gates_record` `:852`, `run_references`, driver `:2295/:2297` (P3), `:3831` (compare,
  graph_gate), `run_gates_row` `:3919` (stop, graph_gate, snapshot). None reads `["manifest"]`; nothing iterates the
  keys of `m`, so the new keys break no reader.
- Writers this guard reaches: no production or lab data writer. It can stop the harness's own result writers: the
  data-gates record and every phase's stores/results of P1-P4, prod-rerun and probe-rerank (through `run_references`
  and `phase_snapshot`). That is the intended effect.

## 3. Design

New tracked file `docs/develop/audits/go_query_seam_20261008/q1e3/manifest_amendments.json`:

```json
{"manifest": {"path": "<drv.MANIFEST>", "sha256": "f725a3d5…"},
 "amendments": [{"id": "F-SET-6-restamp", "date": "2026-10-18",
                 "ruling": "operator 2026-10-18: Run R data-gate stop, option 1",
                 "reason": "...", "evidence": {"stopped_run": "...", "probe": "q1e3/fset6_probe.py", "at": "...",
                                               "documents": {"<id>": {digests, flags}}},
                 "documents": {"<id>": {"update_time": {"from": "1791559875620", "to": "1792142012575"}}}}]}
```

`q1e_data_gates.py`:

- `AMENDMENTS = <repo>/docs/develop/audits/go_query_seam_20261008/q1e3/manifest_amendments.json`.
- `manifest(path=drv.MANIFEST, amendments=AMENDMENTS)` loads the manifest as now, then `apply_amendments(m, sha,
  amendments)`, which returns the record and rewrites `m["snapshot_after"]["documents"][id][field]` from `from` to `to`.
  `m["amendments"]` = `{"path": <repo-relative>, "sha256": <file sha>, "ids": [...], "documents": <n>}` or `None` when
  the file is absent. Returned `sha` stays the raw manifest's.
- `amendment_record(path)` (file only, no manifest load): `None` when the file is absent, else `{"path":
  <repo-relative>, "sha256": <file sha>, "ids": [<amendment ids>], "documents": [<sorted doc ids>]}`. Malformed JSON
  or a duplicate key anywhere (`object_pairs_hook`) → DriverAbort.
- `apply_amendments(m, sha, path)` raises `drv.DriverAbort` (never skips) when: the file's `manifest.sha256` != the
  loaded manifest's; an amendment lacks `id`, `date`, `ruling` or `reason`, or has empty `documents`; a document is
  not in `snapshot_after.documents`; a field other than `update_time`; `from` != the current `snapshot_after` value;
  `to` missing, not a string, or equal to `from`; a document appears in two amendments (or twice in one, caught by the
  duplicate-key hook).
- Outcomes of a DriverAbort: in `cmd_data_gates` the command exits (DriverAbort is not GateFailure, `:4430`), no
  `data_gates.json` is written, the rundir stays usable after the file is fixed; in `phase_snapshot` it becomes a
  "snapshot failed" problem (`:842-843`), which stops the phase. Both are safe stops; both pinned.
- `against_manifest` unchanged: it compares against the amended `snapshot_after`, so an amended document passes only
  when production holds exactly `to` (the old `from` value now fails; every other field is compared as before; every
  non-amended document as before).
- `data_gates` record: `"manifest": {"path", "sha256", "amendments": m.get("amendments")}`.
- `run_references(rundir, amendments=AMENDMENTS)`: DriverAbort when the data-gates record's `manifest.amendments`
  (absent key read as `None`) != `amendment_record(amendments)` (file edited, added or removed between data gates and a
  phase). File-only: no manifest load. The `after` snapshot is not behind this check; it fails safe (its own
  `manifest()` applies the current file and `before_after` compares production's `update_time` with the `before`, so
  an edited `to` can only add stops).
- `fset6_probe.py` reads `manifest(amendments=None)` so `from` stays the manifest's value.
- Module docstring "Re-snapshot" paragraph names the amendment file.

Not done: no change to the manifest file; no wildcard or range acceptance; no lab-side change (the lab's
`update_time` is not compared with the manifest).

## 4. Pins (shape table; one pin per cell, `test_q1e3.py`, `DataGateTests`)

| # | Shape | Path | Expected |
|---|---|---|---|
| A1 | no amendment file | `manifest()` | record `None`, `snapshot_after` untouched |
| A2 | valid file | `manifest()` + `against_manifest` | `update_time` replaced; prod at `to` → no problem |
| A3 | manifest sha differs | `apply_amendments` | DriverAbort |
| A4 | id not in `snapshot_after` | `apply_amendments` | DriverAbort |
| A5 | `from` != snapshot value | `apply_amendments` | DriverAbort |
| A6 | field other than `update_time` | `apply_amendments` | DriverAbort |
| A7 | id in two amendments | `apply_amendments` | DriverAbort |
| A8 | amendment lacks `id`/`date`/`ruling`/`reason`, or empty `documents` | `apply_amendments` | DriverAbort |
| A9 | the same doc id twice in one `documents` object | loader (duplicate-key hook) | DriverAbort |
| A10 | `to` missing / not a string / equal to `from` | `apply_amendments` | DriverAbort |
| A11 | malformed JSON | loader | DriverAbort |
| B1 | amended doc, prod at old `from` | `against_manifest` | problem |
| B2 | amended doc, prod at a third value | `against_manifest` | problem |
| B3 | amended doc, `chunk_num` differs | `against_manifest` | problem |
| B4 | non-amended doc, `update_time` differs | `against_manifest` | problem (existing pin) |
| C1 | data gates | `data_gates` | record's `manifest.amendments` equals the loaded record |
| C2a | record without the key, file absent | `run_references` | passes |
| C2b | record without the key, file present | `run_references` | DriverAbort |
| C2c | record's sha differs (file edited) | `run_references` | DriverAbort |
| C2d | record present, file removed | `run_references` | DriverAbort |
| C2e | equal | `run_references` | references returned |
| C3 | DriverAbort from `manifest()` inside `phase_snapshot` | `phase_snapshot` | "snapshot failed" problem, file written |
| C4 | DriverAbort from `manifest()` inside `cmd_data_gates` | driver | no `data_gates.json` written |
| D1 | the committed file (skip unless both the manifest and the file exist; never in the mutation tree) | `apply_amendments` on the real manifest | the doc ids == the stop ids of the committed `r20261018t082302/data_gates.json`; every (from, to) == `r20261018t082302/fset6_evidence.json` and == the stop strings' values |

All pins except D1 inject the amendment path (a temp fixture) and `m`; the mutation tree copies no `docs/`, and the
ReferenceTests pass `amendments=<absent temp path>` (or a fixture) so they never read the mount.

Mutants (`q1e3_mutation_check.py`, G24..): sha check removed (A3), unknown-id check removed (A4), `from` check removed
(A5), field check removed (A6), cross-amendment duplicate check removed (A7), required-keys check removed (A8),
duplicate-key hook removed (A9), `to` check removed (A10), `to` not applied (A2/B1), `run_references` amendment check
removed (C2c), record not written into the data-gates record (C1).

## 5. After merge

Run R (session brief runbook) in a fresh run id with a new block index `q1e3/blocks_runr2.json`; `r20261018t082302`
stays as evidence. Ledger entry in `go_migration_execution.md`. No register entry: a harness change, not a production
bug (F-SET-6 itself is registered).
