# U0-T: `vendor_tool.py` decisions for the `--all` re-vendor (DESIGN §2.1 r3)

Branch `u0/revendor`, worktree `/home/jo/rf/ragflow_go-u0`. This changes only the tool, its pins and its docs. No
vendor byte or manifest moves before U0-B.

## What changed

- **`--re-port PATH=FILE` with `--re-port-records JSON`.** The JSON maps each re-ported PATH to
  `{reason, register, plan}`, and holds exactly one record per `--re-port`.
  - The entry moves to the commit. `sha256`/`bytes` are FILE's, `lab_change.fork_sha256` is the fork blob at the
    commit, and the record is the supplied one; any earlier record is replaced, never merged.
  - Closure runs over the landed bytes, and the path is reported under `re_ported` and counted in `changed`.
  - Refused:
    - the path is named by another decision flag;
    - the update does not take the path;
    - the path is not vendored;
    - FILE equals the fork blob ("that is a retire");
    - a record fails `check_lab_change_record`, the check `record_lab_changes` makes, extracted unchanged.
- **`--retire-unmoved-lab-change PATH`.** It accepts only a lab change whose fork blob still equals `fork_sha256`.
  - The fork blob is written, the entry turns plain, and the path is under `retired`, so it is changed and in
    `tests_required`.
  - Refused: a moved lab change, a plain entry, an absent entry, a path the update does not take, and a path named
    twice.
  - `--retire-lab-change` and pin 6b are unchanged.
- **`--accept-closure KEY=COUNT`.**
  - Every closure refusal line now ends with `[key: KEY=COUNT]`, where COUNT is the introduced excess.
  - An acceptance waives that key at exactly that count. The key is reported under `closure.accepted` (and in
    `introduced`), and it stays in the residue.
  - Refused: a different count, a key the update does not introduce (prefixes included), a count below 1, and any
    `module` key, refused by rule before the closure runs.

## Cells decided here (§2.1 left them open)

| Cell | Decision | Pin |
|---|---|---|
| `--re-port` of a plain entry | allowed: it becomes a lab change over the fork blob at the commit | `test_a_re_port_of_a_plain_entry_and_of_an_unmoved_lab_change_under_all` |
| `--re-port` of an unmoved lab change | allowed: the record is replaced; `fork_sha256` is the blob at the commit (equal to the old one) | same |
| `--retire-unmoved-lab-change` when the entry is already at the commit | the fork blob is still written; retired | `test_an_unmoved_lab_change_is_retired_only_by_its_own_flag` (`test_b.py`) |
| An absent entry under `--retire-unmoved-lab-change` | refused: "it carries no lab change" | `test_an_unmoved_retire_is_refused_for_anything_else` |

**Added guard, beyond §2.1's letter:** re-ported bytes pass `review_metadata`, the same review every fork blob passes.
These are the only non-fork bytes an update lands. Pin: `test_re_ported_bytes_pass_the_metadata_review`.

**Writers reached:**
- `plan_update`: its only caller is `update`. `dryrun_all.py` and `u0t_dryrun.py` call it read-only.
- `update`: called by `main`, by the `test_vendor.py` helpers, and by prc267 `u4_trial_vendor/recipe.py:76`, which
  passes arguments positionally up to `retire`. The new parameters are keyword defaults after `retire`, so every
  existing caller keeps today's behaviour.
- `record_lab_changes`: its message and condition are unchanged. Callers: `test_vendor.py` and `test_q1e3_prodbug.py:765`.
- `dryrun_all.py` parses only the decision message, which is unchanged.

**Existing pins edited** (forced by the refusal format, not weakened): fourteen `^…$`-anchored refusal patterns in
`ClosureTests` (pins 8-12) now end in their exact `[key: …=N]` suffix, with the `$` kept. The one-line pins 21a
and 21b hold unchanged.

## Verification

- `python3 -B -m unittest discover -s vision_sidecar -p test_vendor.py`: 70 tests, OK, with 1 skip. The skip
  predates the change; before it the suite ran 58 tests with the same skip.
- `vendor_tool.py verify`: `verified: true`, 1393 files.
- `pyright --project vision_sidecar/pyrightconfig.lab.json`: no diagnostic in `vendor_tool.py` or `test_vendor.py`.
  The 6 errors left are host import gaps in other files.
- Mutation check (`u0t_mutants.py` → `u0t_mutants_result.txt`, exit 0 only when every mutant dies): **28/28 killed** against
  `UpdateTests` + `ClosureTests`. One mutant was dropped as equivalent: `partition` vs `rpartition` when parsing
  `KEY=COUNT`, because no key text can contain `=`.
- Real-tree dry run (`u0t_dryrun.py` → `u0t_dryrun_de13.json`): read-only `plan_update --all` at `de13f98db`, with
  the eight retires of `dryrun_all_de13.json`.
  - Step 1 prints the three refusals with their keys.
  - Step 2 accepts the two test-file keys read from that output (DESIGN §2.4) and refuses with exactly refusal 1
    (`chunk_builder.py` → `merge_vision_indexes_parser_config`).
  - That refusal is what U0-B's `--re-port` of `task_executor.py` removes.
  - The accepted keys, for U0-B and `CLOSURE_RESIDUE`:
    - `attribute test/unit_test/api/db/services/test_rc267_u8_settle_gate.py api/db/services/document_service.py TaskService=1`
    - `call test/unit_test/rag/utils/test_rc267_vision_collection_names.py rag/utils/vision_rag.py vision_index_name too many positional arguments (3 given)=1`
  - The script asserts these exact two keys at count 1.

## Review (sol r1, `review_sol_u0t_r1.md`: APPROVE WITH CHANGES)

- **#1, fixed.** A `--re-port` record must have string `reason`/`plan` and a list of non-empty register strings.
  - Before the fix, a JSON string register landed as a list of characters.
  - Pin: 4 record shapes in `test_a_re_port_is_refused_without_its_preconditions`. Mutant M26.
- **#2, fixed.** `--accept-closure` counts are parsed with `[0-9]+`, not `isdigit` (`²`). CLI pin; mutant M27.
- **#4, pin added.** An excess of 2 is accepted at 2 and refused at 1. Mutant M28.
- **#5, #6, audit scripts tightened.**
  - `u0t_dryrun.py` asserts the exact §2.4 keys.
  - `u0t_mutants.py` exits non-zero if any mutant survives.
- **#3, no change.** Each cell of the unmoved retire is already pinned per path, by its own entry and bytes
  assertions; only the `tests_required` assertion is shared.
- **#7, #8, no change.**
  - #7: no prompt name holds a newline.
  - #8: argparse prefix abbreviation of `--retire`; no caller uses it.
- **Round 2 not run.** The fixes are local and each is pinned with a mutant. The cap of two rounds leaves one in
  reserve.
