# review_penalty_impl_r2 — 012a71b5f (test-only fix on 95bac923c), branch lab/answer-penalties
Reviewer: codex gpt-6.1-sol (profile: default). Codex could not run pytest in its sandbox, so the reviewer
re-ran the pins and both mutants in the lab image (vpytest.sh) and checked every claim against the code.
T = vision_sidecar/vendor/test/unit_test/api/db/services/test_dialog_service_final_answer.py
DS = vision_sidecar/vendor/api/db/services/dialog_service.py (paths relative to /home/jo/rf/ragflow_go-answer-penalties)

## Impact checked
Tools: literal and AST enumeration inside T, because the changed symbol is a test helper. Codex used rg plus AST; the reviewer used grep.
CodeGraph was not needed here: no production symbol changed.
- _drive_grounding: direct callers at T:1460, 1477, 1497, 1516, 1528, 1545, 1560, 1571, 1584, 1805, 1875, 2410 and 2424, plus the wrapper _rc25_drive at T:1604.
- _rc25_drive: callers at T:1652 through 2218 (RC-25), 2332, 2349, 2446 and 2460, plus the wrapper _source_routed_turn at T:1778, which is called from T:1788 and T:1820.
- allow_unflagged_final=True is passed only at T:2351 (the multi-window test) and T:2462 (the claim-anchor test), both through _rc25_drive. These are the two suppressed-stream pins.
- No other caller depends on the removed fallback. All 70 grounding pins and RC-24/25/26 pins pass at 012a71b5f in the lab image. A caller whose turn yields no final=True event would raise IndexError at T:1445.

## Findings
None. Every claim in 012a71b5f was confirmed by running it:
- F2 is fixed. The pin at T:2420-2432 sets citations off (knowledges=() by default), stalls the single grounding call so it is cancelled, and asserts the condensed fallback route. It also asserts that the prompt has no citation prompt, that the answer gen_conf keeps both penalties at exactly 0.5, that the grounding request is stripped, and that the turn logs exactly one line.
  Mutant M29 (`final_answer_cites = True` after DS:2250) fails exactly this pin: 1 failed, 69 passed. At HEAD: 70 passed.
- F3 is fixed. `_drive_grounding` now requires final=True by default (T:1441-1445).
  Mutant M30 (DS:3863 `final["final"] = True` removed) gives 47 failed, 23 passed.
  The surviving RC-24/25 pins are test_grounding_timeout_single_call_in_extraction_mode_answers_the_fixed_text and test_rc25_extraction_mode_keeps_the_whole_locator. Both take the direct-answer exit at DS:3800, which sets final=True on its own path, so M30 does not reach them. This matches the implementer's "40 of 42".
  The surviving RC-26 pins are the helper pins, the text-path pins (_rc26_drive_text never reads the event) and the two opt-in pins. None of them asserts the final event, which is not their contract.
- Manifest is correct. manifest.json:4856-4870 keeps the plan (3 designs), the reason (RC-24/25/26) and register [RC-24, RC-25, RC-26]. bytes 117952 and sha256 63671b24ea15303f3bfaa959c31dc217976191b88234cf561e21e77f20a8cceb match the file on disk.
- Codex left the tree untouched. `git status` shows only the untracked .codegraph/ and .serena/.

## Remaining risk
- R1 (pre-existing, not a regression): a suppressed stream yields its answer event without final=True (DS:3887-3889; production has the same code). The two opt-in pins at T:2351 and T:2462 therefore cannot check the terminal flag.
  Round 1 asked for this to go into the register as a pre-existing defect. docs/develop/production_bug_register.md has no RC-26 entry and no entry for this defect yet. That gap belongs to F1, which the main agent owns.
- R2 (open from round 1, not a regression of this commit): the F1 register entry for RC-26 is still missing on the branch.

## Verdict: SHIP (012a71b5f). The branch as a whole still needs F1 before it becomes the production patch.
