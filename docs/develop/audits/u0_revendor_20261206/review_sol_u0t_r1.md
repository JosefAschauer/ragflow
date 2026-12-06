# U0-T review r1 (commit 864b2bba7, parent 572450e8f)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app binary 0.174.0, `-s read-only`; findings verified against the code by the codex-code-reviewer agent.
Codex left the tree untouched (`git status --short`: only .codegraph/, .serena/ and this file are untracked).

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `plan_update` | codegraph callers/impact (Codex), grep for literal script callers | `update`; read-only: `revendor_enum_20261205/dryrun.py:15` (kw `retire=`), `u0_revendor_20261206/dryrun_all.py`, `u0t_dryrun.py` |
| `update` | codegraph + grep | `main`, `RepoTests.run_update`/`refuses` (test_vendor.py), prc267 `u4_trial_vendor/recipe.py:76` (positional up to MANIFEST, `retire=` by keyword). New params are keyword defaults after `retire`; no binding change |
| `record_lab_changes` | codegraph | test_vendor.py helper + record test, `test_q1e3_prodbug.py` fixture, `r1_revendor_20261206/scripts/record_lab_changes.py`, prc267 recipe. Condition and message unchanged (extracted to `check_lab_change_record`) |
| `check_lab_change_record` | codegraph | `plan_update`, `record_lab_changes` |
| `closure_message` / `key_text` | codegraph + grep for refusal-text parsers | `plan_update` only. Text parsers: `dryrun_all.py:10` (decision message only, unchanged); `u0t_dryrun.py:32` (the new suffix parser); `revendor_enum dryrun.py` stores lines without parsing |
| `main` | codegraph | script entry, `RepoTests.cli` |

## Verified clean (the brief's questions)

- (a) Closure over landed re-port bytes: `blobs[name] = data` (vendor_tool.py:1012) is written into the scratch tree (:1063-1066); pin `test_a_re_port_is_closed_over_the_bytes_that_land`.
- (b) Re-port landing: `fork_sha256 = digest` of the fork blob at head, commit = head, record built fresh from the supplied one (:1009-1011); path in `re_ported` and `changed` (:1058); pins check entry, bytes, `tests_required`.
- (c) §2.1 item 1 refusals all present and pinned: two flags (:980-983), not taken (:977-979), not vendored (:985-986), FILE == fork blob (:1006-1007), missing/empty record (:987, five record shapes pinned).
- (d) N2: unmoved retire lands fork blob, plain entry, `retired`, `changed` (:1023-1026); refusals for moved (:1036-1038), plain/absent (:1055-1057), not taken, and twice — all pinned; pin 6b (`nothing to retire`, test_vendor.py:923, 1017) unchanged.
- (e) Accept: compares to excess (:1086), exact text match, module keys refused before the closure (:989-991), absent key refused (:1094-1095), mismatch refusal carries key and excess; accepted keys stay in residue. Pinned incl. excess-vs-total.
- (f) CLI: PATH=FILE parsing, duplicates, records-set equality, `--path` membership for all three flags, KEY=COUNT via `rpartition`; pinned with "no write on refusal" snapshots.
- Existing callers: no argument binding change; the only behaviour change for them is the intended `[key: KEY=COUNT]` suffix on closure refusals (design item 3).
- Re-ran `python3 -B -m unittest discover -s vision_sidecar -p test_vendor.py`: 70 tests OK (skipped=1).

## Findings

| # | UNIT | VERDICT | Sev | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|---|
| 1 | U0-T re-port record | FIX | Medium | A record whose `register` is a JSON string passes `check_lab_change_record` (truthiness only) and lands as `list("RC-49")` = `['R','C','-','4','9']`; the `--re-port-records` JSON CLI makes this a new, easy input path. (Codex also showed a Python caller passing a non-JSON-serialisable value, e.g. a set as `reason`, reaches the blob writes in `update` before `render_manifest` raises: new bytes with the old manifest. Not reachable from the CLI.) | vendor_tool.py:1011, 1129-1130, 1116-1119 | Re-port record validation in `plan_update` (and/or `main`): `register` a non-empty list of non-empty strings, `reason`/`plan` strings. Keep `record_lab_changes` behaviour as is (its identical `list()` shape is pre-existing) unless the operator widens scope. One pin. |
| 2 | U0-T CLI count | FIX | Low | `count.isdigit()` accepts characters `int()` rejects (e.g. `²`), giving a traceback instead of the `KEY=COUNT` usage error; nothing is written. | vendor_tool.py:1202-1205 | `main` parsing (e.g. `re.fullmatch(r"[0-9]+", count)`). |
| 3 | U0-T unmoved-retire pin | NOTE | Low | `tests_required == [TEST_B]` holds whether `changed` contains `rag/b.py`, `test_b.py` or both, so the pin does not by itself prove each retired path is in `changed`. Realistic risk is low (`changed` takes the whole `retired` set), but the two commit-position cells are not independently pinned. | test_vendor.py (`test_an_unmoved_lab_change_is_retired_only_by_its_own_flag`), vendor_tool.py:934-939, 1058 | Test only: assert per path, e.g. a fixture where the retired file has a test importer of its own. |
| 4 | U0-T accept pin | NOTE | Low | Every positive acceptance is at excess 1; no pin accepts at excess >= 2. A wrong "excess == 1" implementation would pass. Contrived; the U0 keys are at 1. | test_vendor.py:1497, 1510, 1521 | Test only. |
| 5 | U0-T §2.4 dry-run script | NOTE | Low | `u0t_dryrun.py` selects acceptances by importer filename and checks only the count of keys, not the exact two §2.4 keys at 1. The committed `u0t_dryrun_de13.json` holds exactly the right two keys at 1, so the record is correct; the script would not catch a different key. | u0t_dryrun.py:32-39; u0t_dryrun_de13.json:18-21 | Audit script: assert the exact key texts and counts. |
| 6 | U0-T mutation runner | NOTE | Low | `u0t_mutants.py` exits 0 even when mutants survive. The committed result shows 25/25 KILLED, so the record stands; re-runs need the result read, not the exit code. | u0t_mutants.py:50-67 | Audit script exit status. |
| 7 | U0-T refusal key format | NOTE | Low | A prompt key is built from the literal `load_prompt` argument; a literal containing a newline makes the `[key: …]` line-split, breaking line-based parsing. No real vendored prompt name contains a newline. The "names no violation" refusal carries the key and the accepted count but no excess, which is correct (there is none) — Codex's "missing suffix" half is not a defect. | vendor_tool.py:858-861, 1092-1095 | None needed now. |
| 8 | U0-T CLI abbreviation | NOTE | Low | `--retire` (argparse prefix) used to resolve to `--retire-lab-change`; it is now ambiguous and exits 2. No caller in the repo or docs uses the abbreviation (grep). | vendor_tool.py:1163-1165 | Optional `allow_abbrev=False`; no fix required. |

## Tests touched

`vision_sidecar/test_vendor.py`: helpers `run_update`/`refuses` gain `**decisions`, new `cli` helper; 14 closure refusal regexes gain the exact `[key: …=N]` suffix with `$` kept (not weakened); new pins for re-port, unmoved retire, accept, and both CLIs. Pin 6b unchanged.

## Verdict

APPROVE WITH CHANGES — fix #1 (validate the re-port record's types before landing) and #2 (strict digit parse) with a pin each; #3-#8 are notes (#3/#4 optional pin tightening). The core §2.1 items 1-3 and N2 are implemented as specified and existing callers keep their behaviour apart from the intended refusal suffix.
