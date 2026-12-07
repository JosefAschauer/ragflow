# Lab handover 2026-12-07zzzz → next lab session

This file supersedes `handover_20261207zzz_lab_next.md`. The following stay binding in full:
- 07w's binding line and the process notes of 07w, 07x, 07y, 07z, 07zz and 07zzz;
- 07w "Next" item 4 (D5 `REPORT.md`) and every D5 list that 07w, 07y, 07z, 07zz and 07zzz added to it.

This file replaces 07zzz "Done" and "Next". **07w item 3 is closed for causes; R-del has 37 open keys (Next 1).**

## Done this session (WP17 step 1, 07w item 3; `audits/upstream_delta_v110_20261207/`)

The DESIGN entry is "07w item 3: the other 185 changes caused; R-del gap keys (07zzz)".

- **All 208 changes in `rescore_diff.tsv` have a cause.**
  - The new `d3_change_causes.py` writes `d3_change_causes.tsv` from coded rules (K1/K2 kind, L1/L2/L3
    lab_conflict) plus `d3_change_manual.tsv` (9 rows).
  - `rescore_diff.py` takes several causes files and exits 1 on any uncaused change, not only on flips.
  - The cause list gains `tooling` (the `--no-renames` rerun; `79dc4c749` U4).
- **D2b's kind trigger had never been applied.**
  - `d3_rdel_check.py` now derives the R-del keys: listed, kind trigger (both `merged.tsv` files), the sibling
    rows of each `rdel-yes` sha, and the **in-place rows** (below).
  - New classes: `cond3-excluded` and `carrier-no-package`.
- **New `yes`: `64bc9f3f4` U1 and U5. The v1.0.0 WPS routing is removed outright.**
  - Nothing at the tag takes these files, and `RegisterExtensionFileType` has no non-test caller there.
  - The fork-profile `.dps` → book pin is a per-fork gate, so it does not exclude.
  - U4 stays `no` (`carrier-no-package`). Unverified: whether the office parsers read WPS content.
- **Four `test-only` classes were wrong** (in-place deletions). `551ef9272` → `cond2-fails`, `50c63934d` →
  `no-ce-capability`, `60d466f44` → `relocation` (an access change), `a1f71b8fd` → `relocation`.
- **`d3_rdel_dellines.tsv`** covers all 58 R-del shas (502 rows). The 156 earlier rows all reproduce.
- **Counts: 26 `yes`**: P-DEPLOY 6, P-PARSERS 8, P-RFCHAT 16, P-SYNC 2, P-XLANG 2. All five packages are still
  **WAIT/ADOPT**.
- **Checks.** Exit 0:
  - the `out_*.jsonl` assert;
  - `d3_overrides.py`: 172;
  - `merge.py`: 738/738;
  - `d3_change_causes.py`: 185/185;
  - `rescore_diff.py`: 208/208 caused;
  - `d3_sweep_check.py`;
  - `d3_adjacency_check.py`: 22 rows, 0 failing;
  - `d3_sites.py`: only the 18 lines of the new U1 key changed.

  **`d3_rdel_check.py` exits 1 on purpose: 115 keys, 78 classed, 37 open in-place keys.**
- **Mutation controls all exit 1:**
  - `rescore_diff.py` with flips-only causes;
  - `rescore_diff.py` with one cause line dropped;
  - `d3_change_causes.py` with a manual line dropped;
  - `d3_change_causes.py` with a K2 class dropped;
  - `d3_rdel_check.py` with a kind-trigger class dropped.
- **Gate order** (all from the repository root, with `D=docs/develop/audits/upstream_delta_v110_20261207`):
  1. `git diff --quiet HEAD -- $D/out_*.jsonl`
  2. `d3_overrides.py $D`
  3. `merge.py $D`
  4. `d3_change_causes.py $D`
  5. `rescore_diff.py $D/../upstream_delta_20261201/merged.tsv $D/merged.tsv $D/rescore_diff.tsv $D/d3_causes.tsv
     $D/d3_change_causes.tsv`
  6. `d3_sweep_check.py $D`, `d3_adjacency_check.py $D`, `d3_rdel_check.py $D`
  7. `d3_sites.py $D`

## Next (lab)

1. **Class the 37 open in-place keys** (`d3_rdel_check.py` lists them as "missing class").
   - They are (sha, unit) rows of the scanned shas, outside OUT, that lost v1.0.0 lines in their own unit and have
     no class. This is how WPS hid.
   - **Start with `60d466f44` (U2, U3, U5).** Cross-user access, 173 files; only `memory.go` was read. Extend
     `d3_rdel_permlines.tsv` to its deleted permission lines, and to those of the other newly scanned shas, and
     pair each one with its counterpart at the tag.
   - Also: `0976cf30e` U5 is a `yes` with no class; `085dc5e88`, `d913e2dab` and `2c15dfcda` have several units.
   - Read with an explorer for the volume, then check each "removed" or "replaced" claim at the tag yourself. This
     session, two of the explorer's four verdicts changed on the lead's tag reads.
2. **Tree-level difference for the commits outside the key set** (DESIGN "Open, binding on D5").
   - Find what is present at `db1cd5929` and HEAD but absent from the tag's non-test, non-stub tree: routes, top-level
     functions, and case-label and list literals per file.
   - Attribute each hit with `git log -S`, then apply the three-item test.
   - Positive controls: it must surface `dps`, the Timeline kind and `StartHeartbeat`.
   - Do not use a per-sha `v100_present` count: it does not discriminate.
3. **07w item 4, D5 `REPORT.md`.** On top of the earlier D5 lists, it also names:
   - **WPS formats removed outright** (`64bc9f3f4`), not moved to ee.
     - The merge drops them without conflict in `utility/file.go`, `parser_dispatch.go` and
       `document_parser_selection.go`, because none of them is lab-modified.
     - Only `document_dataset_update.go` is an overlap file.
     - The lab template still lists dps and dpt. Keeping them or accepting the loss is the operator's call.
   - **Access change `60d466f44`**: the canvas-scoped memory list becomes `access_user_id` scoping. The lab web
     still sends `canvas_id`.
   - **`0d202fac1`'s `permission/policy.go` rewrite** (U3, no package). The lab's `fork_eval.go` relies on dataset
     `CheckResource`; whether that changes is unread.
   - **`551ef9272`**: markdown, text and html chunker payloads are refused; only testdata used them.
   - **The L3 limit**: a `semantic` label is cause-checked, not claim-checked.
   - **The carrier rule** has been checked on two precedents only.

   Then one Neon round, then WP17 step 2 (astra on the merge plan).

## Process notes

- **Advisor: 4 calls** (start, WPS ruling, close, plus one mid-call before the flip).
  - Start: give each cause as a predicate; split `semantic` ↔ `none` by direction; the kind trigger was never
    applied.
  - WPS: read the loss at the tag and the exclusion-3 config before flipping.
  - Close:
    - the `RegisterExtensionFileType` path;
    - the fork pin;
    - the wrong `0d202fac1` row;
    - the conflict sentence (I had claimed U1/U5 conflicts; the U1 overlap is empty);
    - unclassed in-place rows;
    - drop the per-sha count in favour of a tree-level difference.
- **Explorer**: one run, four in-place reads. Two of its four verdicts changed on the lead's tag reads:
  - `60d466f44` "removed" → replaced by `access_user_id` (tag web);
  - `551ef9272` "removed" → `cond2-fails` (only testdata uses the formats).
- **L3 basename trap.** `types.go` matched 16 files. Only names that resolve to a single file attribute now.
- **RTK:** `grep -h` over several files printed RTK's help text. Use `/usr/bin/git`, `/usr/bin/grep` or Python for
  evidence. This is still not written to `feedback_shell_wait_traps.md`.
- `AGENTS.md` in the working tree is not ours, so stage named paths only.
- **Register sweep:** audit work only. The WPS loss and the access changes are upstream changes at the tag, and lab
  HEAD keeps the v1.0.0 behaviour, so nothing goes to the register. No prod relay arrived.
