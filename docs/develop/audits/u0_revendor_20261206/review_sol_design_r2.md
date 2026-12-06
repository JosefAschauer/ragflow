# Review r2 of DESIGN.md (U0 re-vendor at de13f98db), final round (cap 2)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.174.0, exit 0, read-only). Every finding re-verified
in-model against the code; one finding (N5) added in-model. `git status --short` after the run: only this file new.
Scope: `git diff 41c462800 668fae582 -- docs/develop/audits/u0_revendor_20261206/DESIGN.md` only.

## Impact checked

- `plan_update` (`vendor_tool.py:942`): `codegraph callers` -> `update` (:1060) only; literal callers
  `revendor_enum_20261205/dryrun.py:15`, `u0_revendor_20261206/dryrun_all.py:13` (dry runs).
- `update`: `main` (:1123-1125), `test_vendor.py:751-752` (`run_update`; `refuses` through it), prc267
  `u4_trial_vendor/recipe.py:76`. Other `vendor_tool` importers (`harness/q1e_prodbug.py`, `test_q1e3_prodbug.py`,
  old audit scripts) call `verify`/`dependencies`/`render_manifest`/`record_lab_changes`, not `update`.
- Matches the DESIGN §2.1 writer list.

## In-model citation checks

All new citations match: vendor_tool.py :905-907, :910-927, :971-972, :988-991, :1030-1036, :1042-1044,
:1123-1124; test_vendor.py :544-566, :751-754, :905-908; enrich_failure.go :313, :364-369; command.go :188-207
(failErr before `WriteArtifactRecords` :207); canonical_abstain.py :321-324; test_canonical_abstain.py :330-336;
think_tag.go :390 (call inside `StreamThinkTagDelta` :366); fork de13 document_service.py :281/:309/:363;
register :178-180, :8468-8472, :8504, :8673; prc267 test_canonical_enrich.py :1285. Exception: N3.
`test_rc410_chunk_order.py` fork blob at de13 = recorded `fork_sha256` (5ca63d48...): unmoved, so the new
`--retire-unmoved-lab-change` is the right route.

## r1 findings

| # | Status | Evidence |
|---|---|---|
| 1 | CLOSED | §2.1 item 3: refusal prints `key_text` + count; KEY=COUNT exact; §2.4 two keys x1 |
| 2 | CLOSED | §2.1 item 3: `module` keys never acceptable, pinned |
| 3 | CLOSED | §2.1 item 2: separate flag; pin 6b (`test_vendor.py:905-908`) unchanged |
| 4 | CLOSED | §2.1 item 1: reviewed `{reason, register, plan}` required per re-port |
| 5 | NOT CLOSED (partial) | RC-489/RC-488 G/RC-493 correct; RC-498 has no disposition yet (N4). Codex marked CLOSED and raised RC-498 separately |
| 6 | NOT CLOSED (partial) | double re-pin added, but no strict-probe failure cell; reach_trace.md "Not traced" 4 not edited (N6) |
| 7 | NOT CLOSED (partial) | discovery + counts added; the new class rule drops per-id outcome (N1); missing-fixture ids not named |
| 8 | NOT CLOSED (partial) | order is right, but the executable check is not named and the citation is wrong (N3) |
| 9 | CLOSED | fork document_service.py :281/:309/:363; fork vision_rag.py has no reads |
| 10 | NOT CLOSED (partial) | DESIGN §5.2 correct; reach_trace.md row 1 (:31) unchanged (N6) |
| 11 | CLOSED | pins for each re-port refusal, `changed`/`tests_required`, wrong count |
| 12 | CLOSED | U0-G parallel, lands on u0/revendor, producers of `StreamThinkTagDelta` enumerated |

## New findings

| # | UNIT | Sev | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|---|
| N1 | U0-X | Medium | FIX (VERIFIED) | r2 §5 replaced "every new failure id" with "every new or vanished id" over collected/executed ids. A test collected and run on both sides that turns pass -> fail/error changes no id set, and module counts miss one-fails-one-passes swaps. §1's U0-X row still says "failure ids", so §5 now contradicts it and weakens the gate. | DESIGN r2 §5 first bullet and class list vs §1 U0-X row | §5: per-id outcome diff (pass/fail/error/skip) plus added/vanished ids; classify every new failure or error |
| N2 | U0-T | Medium | FIX (VERIFIED) | (a) r2 dropped r1's "reported under `retired`" and states no landing for the new flag: that the fork blob lands, the entry becomes plain, and the path is in `retired`/`changed` (so closure and `tests_required` cover it). Today an unmoved lab change writes no blob and lands in `unchanged`/`updated` (`vendor_tool.py:987-995`), so an "allowed" pin can pass while `test_rc410_chunk_order.py`'s bytes never change or reach `tests_required`. (b) The new `--retire-unmoved-lab-change` has no stated guards for a path the update does not take (the `:971-972` analogue) or for overlap with `--re-port`/`--retire-lab-change`; re-port's refusals do not exclude an unmoved lab change. Two flags on one path prescribe different bytes and records. | DESIGN r2 §2.1 items 1-2; vendor_tool.py:970-972 | §2.1 item 2: landing spec (fork blob, plain entry, `retired`, `changed`), refusals + pins: path must be taken; one decision flag per path |
| N3 | U0-P | Low | FIX (VERIFIED) | The re-pin rule cites `test_canonical_plan.py:230-232` (def + docstring) and says it "compares only sources"; the body also checks case fields and shape. The executable check r1 #8 named, `test_enrichment_verdict_equals_the_forks_functions` (:986, "plan() emits exactly the golden"), is not named. | test_canonical_plan.py:230-245, :986-988 | §3 golden row |
| N4 | U0-X | Low | FIX (VERIFIED) | RC-498 is listed under "Triggers that fire" with "a recorded decision", no disposition. r1 #5 asked for one: prod's `probe_group_gc_indexes` narrows only the probe half; the search/delete half stays open. | DESIGN r2 §5; register :8673-8705 | §5 RC-498 bullet |
| N5 | U0-P/U0-X | Low | FIX (VERIFIED, in-model) | Contradiction: §3 "Not U0's" (unchanged) says U7/U8 failures "pass after the rebase"; new §5 (c) says the U1-U4 rebase does not clear them. Also the abstain row's "same recorded calls" is ambiguous against `test_canonical_abstain.py:513` (asserts `["index_exist", ...]`): recording the strict call under the old name would hide which probe ran. | DESIGN r2 §3 last bullet vs §5 (c); test_canonical_abstain.py:513 | §3 bullet; abstain row: record `index_exist_strict`, re-pin :513 |
| N6 | U0-R | Low | FIX (VERIFIED) | r1 #6/#10 scoped reach_trace.md (row 1 at :31, "Not traced" 4); r2 records the fixes only in DESIGN, reach_trace.md unchanged, so the two audit files disagree. | `git diff --stat 41c462800 668fae582` (DESIGN + r1 review only); reach_trace.md:31 | reach_trace.md row 1 and "Not traced" 4 |

| N7 | record | Low | FIX (VERIFIED) | The r2 title and §7 say "all 12 findings applied"; #5-#8 and #10 are partial. | DESIGN r2 :1, §7 | title, §7 |

No wrong commit citation found. The tool rules weaken no existing guard (pin 6b, module demand, exact count kept); N2 is a missing spec of the new flag, not a relaxation.

## Remaining risk (end of round 2)

- N1, N2: gaps in the U0 design (gate rule, flag validation). Introduced by U0 (r2); doc-only fixes, binding on
  U0-T's tool review and U0-X. No runtime regression yet: no code exists.
- #6 strict-probe failure cell (abstain export): U0 regression exposure (inv 318 makes the probe raise); the Go
  abort path is already covered by `TestExportAbortsOnACallFailure` (`command_test.go:400`, generic failure).
- N3, N5, N6, N7: U0 document consistency; no behaviour.
- N4 / RC-498 search-delete half: pre-existing (fork), stays in the register.

## Verdict

SHIP WITH FIXES (doc-only; no route change; fixes binding on U0-T/U0-X). Review cap reached: the operator decides
between merging with these recorded gaps and continuing. Codex verdict: REVISE; Codex rated N1 High, reviewer rates
it Medium because §1's U0-X row already states the failure-id rule and r2 records per-module failed/errored counts.
