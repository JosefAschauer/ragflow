# Generator-side shape: expected result, written before the run (lead, 2026-12-07)

Shape: the reset stub records the write it applies as its own argument-less `DocumentService.update_parser_config`
call right after the reset record, and the reset record carries no `parser_config` / `remove_keys`. A refused reset
applies nothing and records no write. Everything else is `generator_scratch.patch` unchanged.

Run: `gen.sh` on a `git archive` copy of `vision_sidecar` at `a726b6dab` with the patch and this change, then
`diff_cases.py` against the committed golden.

Expected:
1. The 21 RC-120 route cases equal their committed `lab_output`.
2. No refused reset records a write.
3. What still differs in the document PATCH and `update_chunk_method` families is only the position of
   `get_parser_config` (prod: before the reset; committed / Go recorder: at the write), plus the 2 default-argument
   `stored_after` residues already known (carried write on the default path).
4. Probe (F3 item 4): `parser_config: {}`, empty stored config, method switch: the effectful call sequences are
   recorded and compared to Go's; any difference is enumerated, not handled by a recorder rule.
Any failure of 1-3 is an escalation, not a third shape.

## Result (2026-12-07, lab image, `git archive` of `a726b6dab` + `generator_scratch.patch` + `shape_b_delta.patch`)

- rc 0, empty stderr; a rerun (with the probe case) is byte-identical. sha256 of the run without the probe:
  `shape_b_new.sha256`.
- `shape_b_diff_cases_output.txt`: 809 committed cases, 777 equal, 15 differ, 17 missing (the store helper), 0 new.
- 1: **holds.** RC-120-marked cases: 21 equal, 0 differ.
- 2: **holds.** "method change, reset refuses" records no write.
- 3: **holds** (`shape_b_differing_cases.txt`, effectful calls compared with `get_parser_config` removed):
  - document PATCH, 6 cases: effectful calls, `return` and `stored_after` equal; only `get_parser_config` moved
    (before the reset, or before the writes in the no-reset case).
  - `update_chunk_method`, 8 cases: 5 the same move; "method change, reset refuses" gains a `get_parser_config`
    before the refused reset (prod computes the defaults first); the 2 known default-argument residues
    ("method change with parser_config: reset only", "same method, document on a pipeline": a carried write,
    `stored_after.chunk_token_num` 1024 → 256).
  - vision guard, 1 case: the RC-332 flip.
- 4: probe `shape_b_probe_f3_4.json` (stored `{}`, doc `naive`, `{"chunk_method": "book", "parser_config": {}}`):
  prod records `reparse_blocked, get_parser_config(book), reset(book), update_parser_config` (one write). Go, as sol r1
  F3 item 4 reads `PlanDocumentPatch` (not run, not re-read by the lead): a reset, a write of the empty merge (`ApplyConfigWrite`: nothing written), then
  the defaults write: two write records, the same effect. Enumerated for U7-G (design §3, §4 G8).
