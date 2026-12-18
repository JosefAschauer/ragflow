# Scripted-steps trial record (operator 2026-12-12; `project_scripted_steps_trial.md`)

The paper is arXiv 2610.32813, "HarnessMinusMinus". Its claim: tool steps that are already decided need no fresh LLM
turn. The trial tests two changes:

- (1) **One script for fixed command sequences.** `wt_setup.sh` does the clean check, the base check or
  fast-forward, `codegraph sync`, the Serena md5 check and the anchor checks.
- (2) **A fixed command list in the implementer brief.** `u3c_gate.sh` wraps go, web, bundle and mutants with
  stop-on-failure guards, and the brief (`rc649_u3c_implementer_brief.md`) lists 12 numbered steps with a stop rule.

## Baseline (U3a, one implementer agent, no scripts)

| Stage | Subagent tokens | Tool calls | Reviewer defects |
|---|---|---|---|
| U3a alone | ~278k | 146 | pending (U3 review r1, `rc649_u3_diff_review_r1.md`) |
| U3a+U3b cumulative | 353k | 190 | same review |

U3a is a larger stage than U3c: schema, scheduler, migration, 25 pins and 43 mutants, against about 2 code files, 2
test files and 9 mutants for U3c. Raw totals therefore favour U3c. The comparison is normalized as follows:

- tool calls per mutant and per pin;
- the share of calls spent on fixed sequences (setup, test runs, log reading) against reasoning and edit calls;
- STOP cycles per step.

## Lead-side setup, this session (the scripts replace these turns)

- `wt_setup.sh` on the worktree: **1 call, about 1 s**. It replaced the ff, sync, md5 and anchor re-read turns, 5-10
  lead turns in 11o.
- The first run caught a wrong anchor line written by the lead (`compilation_status.go:87` → `85`). The anchor guard
  works on real input.
- Gate baseline on the pre-U3c HEAD (`227dfcfb12`):
  - `web`: STOP at jest. The 8 existing tests pass, and all 6 T22 titles are missing, as expected. The
    `node_modules` link was removed on exit.
  - `go`: STOP at go-unit, a **gate bug**. The `ok` line is followed by a tab and the regex expected spaces. Fixed
    (`^ok[[:space:]]+`) and re-run; the result is below.
  - `go` re-run: go-unit passes (both packages ok). go-pins: 7 of 8 pins PASS and STOP on the missing T21, as
    expected.
  - `bundle`: vite build ok. The first load failed with a **gate bug**: the bundled Playwright shell is absent. The
    fix is `channel="chrome"`, as the U9 and RC-644 browser scripts use. The re-run passed: 0 page errors, `#root`
    has 3 children.
    - Guard check: a dist whose script throws gives `page_errors=1`, exit 1.
  - `mutants` dry run, using `CHECK_NAMES=0`, a lead-only switch:
    - a comment-only patch: SURVIVED;
    - a `useTraceRunData` mapping mutant: KILLED;
    - after both, STOP, a clean tree and no `node_modules` link.
    - The dry run also found that `completed` → Start and `running` → Start **both survive** the current suites:
      `useGenerateStatus` has no direct test, and the nav-tree suite mocks the hook module. U3c now pins every
      mapping row.
- Advisor pass before the spawn (scope, wiring pin, dry run of mutants): its points were folded in, with one
  exception. Its prediction that `nav-tree-left-panel.test.tsx:152` would break was wrong, because that suite mocks
  the hook.
- U3 review r1 (Sol): 1 High (F1, a UTF-8 byte cut), verified by the lead and folded into U3c as step 4b.
  Codex's other 3 findings were killed or downgraded with reasons (`rc649_u3_diff_review_r1.md`). Reviewer cost:
  104k subagent tokens, 30 tool calls.
- Lead cost to build the tooling: about 25 lead turns, including the 3 gate-bug fixes found by the baseline runs.
  That is a one-off cost; a later stage reuses `wt_setup.sh` as is and copies `u3c_gate.sh` with new name lists.

## U3c result

Commit `40c866d6ef` (6 files, +216/−36): F1, T21, T22 and the comment changes. Every gate passed and 13 of 13 mutants
were killed. The implementer also checked each mutant's log for the intended failing pin; all 13 match.

| Measure | U3a (baseline) | U3c (trial) | Normalized |
|---|---|---|---|
| Subagent tokens, harness figure | ~278k | **96.9k** | |
| Tool calls | 146 | **47** | per mutant: 3.4 vs 3.6; per new pin: about 7.7 (19 pins) vs 4.3 (11 pins) |
| Assistant messages | n/a | 92 | 6.5M cache-read tokens in total, about 70k context per turn on average |
| Duration | n/a | 9.5 min | |
| Pins / mutants | ~19 / 43 | 11 / 13 | |
| STOPs | n/a | 3, all in step 7 (2 × oxfmt, 1 × tsc); 0 elsewhere | |
| Reviewer defects | U3 r1: 1 High (F1, implementer code) for U3a+U3b | **1 Medium + 1 Low** (`rc649_u3c_diff_review_r1.md`; 77k reviewer tokens, 24 calls) | Medium is brief-origin (lead), Low is pin strength (implementer) |

Reading:

- **Raw cost** was down about 3× in tokens and calls. The stage was also smaller, and U3a carried the MySQL tier and a
  harder design. **Calls per mutant** were flat. **Calls per pin** fell by about 45 %.
- What the script removed is visible: 0 STOPs and 0 log reads in setup, the Go tier, the bundle and the mutants. The
  bundle load and the 13-mutant run were one call each.
- **Friction found:** the gate removed the `node_modules` link on exit, so the brief's `npx oxfmt` fix did not work
  without a manual link. That cost 2 of the 3 STOPs. Fixed after the run by a `u3c_gate.sh fmt` subcommand, checked
  on the tip: formats 2 files, the tree stays clean, the link is removed.
- **Deviations:** the implementer read the gate script twice, once after the oxfmt STOPs and once before writing the
  mutants. A later brief should name the patch format and the fmt step.
- **Open item from the implementer, closed:** tsc counted 69 errors repo-wide, against a 61 figure from 11-19. The
  base `227dfcfb12` also has **69**, so U3c adds 0. The gate's printed baseline of 61 is out of date; a later gate
  should compare against a base run.
- **Lead-side cost** is not in the subagent figure. Building the tooling took about 25 lead turns once, and 3 gate
  bugs were found before the spawn. Each later stage needs about 1 setup call plus new name lists.

## U3c review r1 (Sol), verified by the lead

- **F1 (Medium), origin: the lead's brief.** `useRunEndEffect` (`use-run-end-effect.ts:20-25`) fires only on a change
  out of Running. A retry that re-arms and drains within one 30 s poll goes Failed → Start (or Completed). The view
  then never refreshes, and polling stops. The brief said consumers needed no change, which was wrong: they consume
  status *transitions*, and `failed` added a new source state. The script did not cause this; the brief's hard fact
  did. Lesson: a brief's consumer list must cover transition consumers, not only value readers.
- **F2 (Low), origin: the lead's brief (corrected 12-12c).** The F1 rune-cut tests assert valid UTF-8 and at most 4000
  runes, but not exactly 4000 runes plus a prefix of the input. Brief step 4b prescribed exactly that weak assertion,
  so the implementer carried out the brief literally. **Both U3c defects are brief statements carried through.** Open
  risk: a run-the-list brief may lower the implementer's tendency to challenge the brief. This is measured from now on
  (see "Proof design").
- **Not yet fixed.** This is a fix round (U3c-f1); it waits for the operator's reading of the trial.

## Verdict for the operator (lead's reading)

- The **mechanics work**: one-call setup, gates and a mutant run; 0 STOPs outside the web formatter; per-pin cost down
  about 45 %.
- **Defect yield did not change.** The trial changes how the implementer executes, not what the brief knows.
- **Recommendation:**
  - Keep both items.
  - For the next stage, measure a stage of comparable size to U3a.
  - Prod adoption waits for the operator.

## Re-measurement from the transcripts (12-12c, operator asked for proof of time and credits at no quality cost)

Method: `tx_stats` over the subagent transcripts. A turn is one unique API message id; tool calls are `tool_use`
blocks. Weighted cost is in input-token units: cache read ×0.1, cache write ×1.25, output ×5. The U3a transcript is cut
at the coordinator's U3b message (line 729), so U3b is not counted. These figures replace the "92 messages / 6.5M"
line above, which counted transcript lines, not API turns.

| Implementer run | Turns | Calls | Wall min | Cache read | Cache write | Output | Context per turn | Weighted |
|---|---|---|---|---|---|---|---|---|
| U3a (no scripts; 19 pins, 43 mutants) | 117 | 147 | 26.3 | 20.0M | 270k | 94.6k | 171k | 2.81M |
| U3c (scripted; 11 pins, 13 mutants) | 44 | 48 | 9.5 | 3.0M | 93k | 26.3k | 68k | 0.55M |
| per pin, U3a → U3c | 6.2 → 4.0 | 7.7 → 4.4 | 1.38 → 0.86 | | | | | 148k → 50k (−66 %) |
| per mutant, U3a → U3c | 2.7 → 3.4 | 3.4 → 3.7 | 0.61 → 0.73 | | | | | 65k → 42k (−35 %) |

Reading:

- **Context per turn fell from 171k to 68k.** This is the mechanism: a gate prints `ok` lines in place of test logs, so
  the context does not grow with every run. Cost scales with turns × context, so per-pin weighted cost fell by about
  two thirds, not by the 45 % of the call count.
- **Lead side.** The tooling was built once, in about 47 lead turns of session 274db281: from the U3 review spawn to
  the U3c spawn, including the brief and the U3 r1 triage. Its cost is roughly the cache read of two U3c implementer
  runs. On a U3a-sized stage the implementer saving alone is about 2M weighted, so the tooling pays for itself within
  the first such stage. This is an estimate until U4 measures it.
- **Quality.** Mutants: 13/13 killed; first-run survivors were 0 (mutant run passed on the first call). Reviewer
  defects: 2, both brief-origin (above). U3a+U3b had 1 High of implementer origin. n=1: this is evidence, not proof.

## Proof design (written before U4 runs; the lead's proposal)

Claim: scripted stages cost less time and credits than unscripted stages at no quality cost.

- **Proof stage:** U4 (§2.4), built scripted. Its size is close to U3a's. Baseline: U3a above. U3c-f1 is a fix round
  and too small; it measures only the lead-side cost of adapting a gate (expected: about 1 setup call, a copied gate
  with new names).
- **Recorded per stage:** the table above for the implementer, plus lead turns spent on gate adaptation, plus reviewer
  weighted cost; pins, mutants, first-run mutant survivors, STOP cycles per step; reviewer findings by severity and
  origin (brief / implementer / script); brief errors the implementer challenged versus carried through.
- **Pass thresholds (all must hold):**
  - credits: weighted implementer cost per pin and per mutant at least 30 % below U3a's (148k and 65k), and the total
    of lead plus implementer plus reviewer below an unscripted estimate built from U3a's rates;
  - time: implementer wall minutes per pin below U3a's 1.38;
  - quality: no High of implementer or script origin; first-run survivors no higher than 1 in 10 mutants; at least
    one brief error challenged if the review later finds a brief-origin defect the implementer could have seen.
- **Fail:** any quality threshold missed ends the trial for that stage type; a credits or time miss without a quality
  miss means we keep the trial running but re-scope it.
- **Limit:** two stages (U3c, U4) remain small-n evidence. The operator decides after U4 whether that suffices.

## U3c-f1 (fix round, scripted; 12-12c)

Commit `0ae737558e` (3 files, +93/−10). Every gate step passed on the first run: 0 STOPs, and 7/7 mutants killed on
the first run.
- Implementer (`tx_stats`): 16 turns, 21 calls, 4.5 min, 574k cache read, 47k cache write, 11k output, about 171k
  weighted. That is 6 pins (6 jest rows plus 2 strengthened Go pins counted once each as pins edited), 7 mutants:
  about 24k weighted per mutant.
- Lead gate adaptation: 2 lead calls (gate copy plus anchors plus setup, then the header fix plus the base dry run).
  This matches the "about 1 setup call plus new name lists" estimate.
- **Brief challenge recorded (quality measure): 1 caught.** The brief said a Failed → Failed row could use "a new
  object identity". That is impossible, because `status` is a string and React skips the effect. The implementer
  found it and pinned the row at mount instead. One unpinned gap was reported: a re-arm followed by a full run inside
  the 2 s debounce merges into one refresh, which is correct behaviour.
- Review round 2: Sol (Neon quota out until about 23:00Z), result pending.
- Review r2 (Sol, `rc649_u3c_diff_review_r2.md`; 73k reviewer tokens, 18 calls): **SHIP**. Two Low, both recorded
  gaps; none from the implementer or a script. R2-1: a kind switch away from a Failed view causes one redundant
  refetch, the same behaviour the Running path already has. R2-2: Running → Start has no row of its own (a
  pre-existing gap). The reviewer confirmed the implementer's brief challenge.

## U4 stage size, recorded before the spawn (lead, 12-12d)

The proof design above says U4 is "close to U3a's size". That is wrong. §2.4 has 7 pin cells (K1-K4, K4 on MySQL, K5a,
K5b) and 7 mutants, against U3a's 19 pins and 43 mutants. Most cells are concurrency fixtures (a held worker, a
takeover, a lock wait), so each pin costs more than an average U3a pin.

- Per-pin and per-mutant figures stay comparable in form. The fixed setup and gate cost weighs about three times more
  per pin, and the fixture difficulty confounds the comparison in both directions.
- U4 is therefore weak evidence for the credits threshold. A pass is a pass with that caveat; a miss alone does not
  fail the trial.
- The quality thresholds are unaffected.
- Lead-side gate adaptation this stage was more than a rename, because U4 is the first Go-only stage with a MySQL tier:
  - a `mysql` step and per-tier mutant routing;
  - a verdict scoped to the knowledge_compile block, because the runner's deepdoc native suites fail under the
    integration tag;
  - web, bundle and fmt removed, and gofmt added.

  This is counted as lead gate-adaptation cost.
- The operator decides after U4 whether a further, larger stage is needed for the credits claim. U4b (RC-672) is not
  designed yet, so the two could not be combined.

## U4 result (scripted; 12-12d, before review)

Commit `dc1762d38d` (3 files, +715/−2: the production change is the two fences, +14/−2). The lead verified the diff,
`mutants.tsv` and the `.kc` blocks.

| Implementer run | Turns | Calls | Wall min | Cache read | Cache write | Output | Context per turn | Weighted |
|---|---|---|---|---|---|---|---|---|
| U4 (scripted; 7 pins, 7 mutants) | 37 | 43 | 10.4 | 3.90M | 140k | 40k | 105k | 765k |
| per pin, U3a → U4 | 6.2 → 5.3 | 7.7 → 6.1 | 1.38 → 1.49 | | | | | 148k → 109k (−26 %) |
| per mutant, U3a → U4 | 2.7 → 5.3 | 3.4 → 6.1 | 0.61 → 1.49 | | | | | 65k → 109k (+68 %) |

- **Credits and time against the thresholds:**
  - Per pin: −26 %, which misses the −30 % line.
  - Per mutant: worse than U3a.
  - Wall time per pin: 1.49 against 1.38, a miss.
  - By the proof design, a credits or time miss without a quality miss keeps the trial running and re-scopes it.
  - The size note above applies: 7 concurrency fixtures do not compare with U3a's average pin. U3a had 43 mutants
    over 19 pins, which spreads the per-mutant cost thin.
- **Quality, before review:**
  - 0 fix cycles.
  - 7/7 mutants killed on the first run, so 0 first-run survivors.
  - Every RED pin was red on the base, with the expected failure lines.
- **Brief challenges: 3 caught.**
  1. `wikiContributionTestProduct` hardcodes `doc-1`, which the lead's probe did not expose. A literal `d1` would
     exit early without a commit.
  2. K5b's prescribed lease-expiry timing would have deadlocked under the row lock on fixed code.
  3. No pin covers row-lock exclusion at `:1287`. This is a coverage gap, sent to the review.

  The first two are brief-origin defects the implementer caught and fixed inside its scope.
- **Lead side:** about 30 lead turns from the deploy's end to the spawn. Most were fact checks: the K2/K5 design
  error, the probe, and the gate's deepdoc scoping. Gate adaptation itself took about 6 of them.
- **Review** (Astra r1, `rc649_u4_diff_review_r1.md`): SHIP, no code defect.
  - Cost: Codex 109k tokens; the wrapper agent used 80k tokens, 21 tool calls and 3.7 min.
  - Findings by origin:
    - F1 (Low) is brief-origin. The pin table had no exclusion cell at the completion commit (`:1294`); the
      implementer had flagged it as challenge 3.
    - F2 (Low) is pre-existing, from the wrapper's own reading: the heartbeat waits on the row lock. Registered as
      RC-698, lab C.
  - Fold, by the lead, with no implementer run: K5c (`82a40fd791`, test-only; K5b and K5c share
    `claimWaitsForCommit`), plus mutants `my-unfenced-1294` and `my-check-then-commit-1294`. The production diff is
    unchanged. About 15 lead turns.

## U4b result (scripted; 12-12i, before review)

Commit `497351a772` on `rc672/u4b` (5 files, +889/−105; production `consumer.go` +/−173 lines, `writer.go` +78). The lead
verified the diff stat, `mutants.tsv` (19/19 KILLED), and the `.kc` blocks (Qdrant 25 PASS, 0 FAIL, 0 SKIP; unit and
pin blocks `ok`). Transcript: `tx_stats.py` on the subagent jsonl.

| Implementer run | Turns | Calls | Wall min | Cache read | Cache write | Output | Context per turn | Weighted |
|---|---|---|---|---|---|---|---|---|
| U4b (scripted; 14 pins, 19 mutants, Qdrant tier) | 74 | 78 | 28.6 | 10.92M | 438k | 71.9k | 148k | 2.00M |
| per pin, U3a → U4b | 6.2 → 5.3 | 7.7 → 5.6 | 1.38 → 2.04 | | | | | 148k → 143k (−3 %) |
| per mutant, U3a → U4b | 2.7 → 3.9 | 3.4 → 4.1 | 0.61 → 1.51 | | | | | 65k → 105k (+62 %) |

- **Credits: no saving this stage.** Per pin −3 % (line: −30 %), per mutant worse. Wall time is worse; it includes
  13 Qdrant gate runs for the `qd-` mutants (each a full integration-tag build plus a 45 s package run).
- **Why: context per turn stayed at 148k** (U3c 68k, U4 105k, U3a 171k). The mechanism the trial relies on, small
  `ok` output instead of logs, held, but the implementer read a 287-line design, a 400-line brief and the harness
  source, and wrote 727 lines of tests. The fixed context dominates once the stage is large. Pin counts also differ in
  weight: U1 alone holds 12 subtests, and B pins carry a two-store oracle.
- **Quality, before review:** 0 fix cycles (one gofmt STOP), 19/19 mutants killed on the first run, every RED pin red on
  the base with the expected line, every GUARD and `TestRC644*` green on the base.
- **Brief challenges: 8.** One real strengthening (U1 #4 let a union spanning the `doc_deleted` pass; the implementer
  tightened it and added `go-union-spans-deleted`), two wrong facts corrected (`errDatasetStructureUnsupported` is a
  method, not a sentinel; `fakeEngine`'s type defaults to `""`, which is supported), one fixture need (oracle E for
  B4/B5 needs a wiki-capable reader), and four process notes (`exitWriter` inherits, step 6 exception list,
  `wt_setup.sh` fast-forwarded the checked-out branch `rc699/fold-log`, the gate cannot name pins from a log that
  contains NUL bytes).
- **Lead side before the spawn:** about 20 turns, plus one advisor pass that found 6 brief or gate defects (a
  surviving B10 mutant, two missing r1 mutants, wiki fixtures, the subshell sweep, a vacuous grep, oracle E scope).
- **Reading so far (lead):** the scripts reliably buy quality (first-run kills, brief challenges, no log reading), and
  they bought credits on the small stage (U3c). On U4 and U4b, the large stages, the credit saving per pin is −26 % and
  −3 %, below the −30 % line. The proof design's rule applies: a credits miss without a quality miss keeps the trial
  and re-scopes it. Candidate re-scope for the operator: shorter briefs (link the design, do not restate it), and
  mutant batches that share one Qdrant build.

## U4b after review (12-12j/k)

- **Quality, after review: 2 fix cycles over 3 review rounds, both found by review, none by the gates.**
  - Sol r1 F1: the U4b regression `[D(d), C[wiki](d), C[wiki](e)]`, fixed in `86c15cf5c5`.
  - Terra r2 R2-F1: the F1 exemption kept the nav of a disabled document, fixed in round 3 (operator-approved),
    `79d64bd454`.
  - Terra r3: APPROVE.
- Each fix added a pin cell and killed mutants (22/22 at `79d64bd454`). The gates were green before each finding,
  so the scripted gate does not replace the diff review. The missing cells were classification edges that the
  design's row table did not list.
- Merged to spike as `ec2f045219` and deployed together with RC-699 (binary `5751b44e…`).

## RC-710 implementer (scripted; 13j, before review)

- **Stage:** one Sonnet implementer, brief 173 lines linking the 274-line design (it did not restate it), gate
  `rc710_gate.sh` (go / mutants / qdrant / mysql). Spawned 11:25Z.
- **Cost (`tx_stats.py`):** 54 messages, 59 tool calls, 17.8 min; cache read 7.43M, cache write 205k, output 70k.
- **Output:** 13 pins (P1-P13, 695-line pin file), 12 mutants, production diff +220/-40 over 4 files.
- **Quality, before review:** 0 gate STOPs from the brief; 2 self-inflicted STOPs (pin bugs on the first `go` run, one
  invalid mutant patch), both fixed; 12/12 mutants killed; qdrant 12 PASS, mysql P0 3/3, F1c 1/1. The lead re-ran
  `go` and `mutants` on `45e92594f9`: 13/13, 12/12.
- **Brief challenges: 3** (step 6 omits `.serena/`; commit trailer; the gate's M4 failing-test names are blank because
  of NUL bytes, a known defect from U4). **Self-reported gaps: 2** (rule-3 drop direction unpinned; the S7 status-0
  subtest is kept beside P11).
- **Reviewer findings (Terra r1, 74k tokens, 2 min):** 0 production defects. 2 Low test findings, both from the
  implementer's own gap list, i.e. the self-report predicted the review:
  - the rule-3 drop cell;
  - the S7 duplicate.
  One fix round (Sonnet, resumed: 5 calls, 2.2 min) brought 13/13 pins and 13/13 mutants, re-verified by the lead.
  No second round.
- **Reading:** the first stage with a brief that links the design instead of restating it. 0 production fix cycles,
  and 0 gate defects found by the implementer (the advisor pass and the base dry-run found them before the spawn).

## RC-650 X8 implementer (scripted; 14b, lead-verified 14c)

- **Stage:** one Sonnet implementer, brief `rc650_x8_implementer_brief.md` (199 lines, Terra r1 folded), gate
  `x8_gate.sh` (go / unit dd·sv·en / it di·vi / mutants). Worktree `rc650/x8`, commit `0ccb79cd7f`.
- **Cost (implementer's own report):** ~62 tool calls, ~14 min wall, 164.7k subagent tokens, 49 harness tool uses.
- **Output:** 15 cells, 14 mutants, production diff +75/-26 over 3 files (`crud.go`, `user_delete.go`,
  `compile_sites.tsv`); tests +1128 over 5 files.
- **Quality, before review:** 7 STOPs (4 intended RED, 3 fixes, none past cycle 1); 14/14 mutants killed. The lead
  re-ran `go`, `unit` and `it` on `0ccb79cd7f` (14c): all `ok`, every X8 cell PASS, SKIPs only pre-existing
  unrelated tests (OpenGauss, live provider, env-gated: di 9, vi 11).
- **Brief challenges: 5** (trailer; unit pins with fork mode off; X8P87 has no order assertion; a stale backstop
  comment left per brief; Serena not run). The lead's reference sweep found no stale name.
- **Reviewer findings:** Terra r1 `rc650_x8_review_terra_r1.md` (75k tokens, 2.3 min): **SHIP, 0 findings**. The
  brief review's F5 race (pre-existing class) is registered as RC-732. No fix round.
- **Reading:** second stage with a linked design; the gate had Terra r1 folded and a lead dry run on base. 0 production fix cycles, 0 review
  findings.

## RC-731 X-SW implementer (scripted; 14e/14f, lead-verified)

- **Stage:** one Sonnet implementer, brief `rc731_xsw_implementer_brief.md` (197 lines, Terra brief r1 and Neon
  design r2 folded), gate `xsw_gate.sh` (unit qd·en·fr·ch·is / go / mutants). Worktree `rc731/xsw`, commit
  `3d88a3bb8f`.
- **Cost (`tx_stats.py` on the subagent transcript):** 56 calls, 52 messages, 25.3 min transcript span (the harness
  reports 14.6 min to the hand-back), 5.92M cache-read, 354k cache-creation and 60.8k output tokens; the harness
  counted 179.9k subagent tokens.
- **Output:** 22 cells in 21 test functions, 35 mutants, production diff +134/-19 over 4 files; tests and golden
  +855 over 9 files.
- **Quality, before review:** 3 STOPs, all intended RED at step 2; 0 fix cycles; 35/35 mutants killed. The lead
  reran `unit`, `go` and `mutants` on `3d88a3bb8f`: all `ok`, 35/35.
- **Brief challenges: 5**, none blocking: the trailer names Sonnet; no third `SwitchChunks` test caller; the
  `compile_kwd` truthiness divergence; the `moved` set under `!ee`; the `GetChunk` error behaviour change.
- **Reviewer findings:** Terra r1 `rc731_xsw_diff_review_terra_r1.md` (90.7k tokens, about 3 min): **SHIP**, with 2
  Low findings. Both are prod-parity edges, unreachable today, and their origin is the design and brief: F2 is the
  implementer's challenge 3. No fix round.
- **Lead-side miss (process):** the first deploy smoke judged `/retrieval` by hit id and could not separate the text
  path from the vision path. The advisor caught it and the smoke was redone by `source_chunk_ids_kwd` presence,
  with path isolation. The smoke also found RC-736 (the chunk list of a fork document answers 500).
- **Reading:** third stage with a linked design and a lead dry run on base: 0 production fix cycles, 0 review
  findings above Low.

## RC-68 R1 + RC-745 implementer (scripted; 14x, lead-verified; Neon r2 14y)

- **Cost:** Sonnet implementer, 191,940 subagent tokens (tx_stats: 7.87M cache read, 190.5k cache write, 52.5k
  output, 126 input), 66 tool calls (tx_stats; ledger 14x said 65 from the hand-back), 13.6 min (818 s).
- **Output:** 29 cells, 22 mutants, 0 first-run survivors. Gate all `ok`.
- **STOPs: 2.** The cited WebDAV tests still asserted GETs at open. The first IT draft had a wrong column and a SQLite
  fixture.
- **Brief challenge: 1.** `.serena/project.yml` is absent in the worktree, so the md5 step did not apply.
- **Reviewer findings:** Neon r2 on the diff (`rc68_sync_20261214/review_diff_neon_r2.md`, 379 s, 0 denials, 0
  `search_web`): SHIP WITH CHANGES, 1 Medium + 3 Low, all valid. The Medium (no server-log evidence of the gone-skip
  in `!ee`) came from a named question in the brief. It was folded in `224607d218` with 3 new mutants; 25/25 killed on
  the re-run. F4 is equivalent in `!ee`.
- **Reading:** a named question on a known observability gap (the brief-time amendment) produced the only Medium;
  the implementer had no production fix cycle.

## RC-649 U7a implementer (scripted; 15d; Astra r1 and lead re-gate on the amended commit, 15e)

- **Cost:** Sonnet implementer. tx_stats: 63 messages, 65 tool calls, 22.4 min; 7.16M cache read, 166.7k cache write,
  68.6k output, 128 input.
- **Output:** 17 cells, 21 mutants (21/21 killed), production diff +333/-45 over 5 Go files plus the database change log, 12 files in all. One
  commit `6964d5ac25`, amended by the lead to `f7fd9ea5a7` (the O4 fixture).
- **STOPs: 1**, the O4 fixture. With the counter, the seeded backlog was out of order. The implementer re-mapped it.
  The re-map weakened the fixture check from `>= 0` to `> 0`, and reported that. 1 mutant patch was regenerated (it
  did not compile). One overlapping gate run was discarded.
- **Brief challenges: 4.**
  - A2, P10 and P9e were not RED on stubs.
  - The `appendLocked` tenant.
  - Empty `entries`.
  - `exitScheduler` also embeds `FakeScheduler`.
- **Reviewer findings:** Astra r1 `rc649_u7a_diff_review_astra_r1.md` (82.7k subagent tokens, 18 tool uses, about
  3 min): **ACCEPT**, 2 Low.
  - F1: the gap lock on a missing row. A constraint for the U7b-U7d briefs.
  - F2: the O4 fold no longer ends below zero, so the test's name overstated its check. It came from the
    implementer's re-map, which the implementer itself had reported. The lead folded it: the seed went to {1,2} and
    the check back to `>= 0`; `it ki` is ok. No implementer fix round.
- **Reading:** a fourth stage with a linked design. There were 0 production fix cycles and 0 findings above Low. The
  one test-strength gap was flagged by the implementer and closed by a named review question.

## RC-649 U7e1 implementer (scripted; 15f; Terra r1 diff review, one test-only fix round, lead re-gate)

- **Cost:** Sonnet implementer. tx_stats: 22 messages, 26 tool calls, 8.3 min; 1.42M cache read, 87.8k cache write,
  22.4k output, 44 input. (The implementer self-reported "about 25 min"; the transcript says 8.3.) Fix round: 5 tool
  calls, about 3.6 min.
- **Output:** 6 cells, 13 mutants (13/13 killed), production diff +29/-9 in `user_delete.go` plus the rank entry; 7
  files. One commit `a319e65117`, amended in the fix round to `9fbe41cb2f` (E5, 2 new mutants, 15/15 killed).
- **STOPs: 0.** Fix cycles: 0 in the build, 1 in the review fold (one mutant pair regenerated against the amended HEAD).
- **Brief challenges: 2** (E5 had no `user_tenant` row; L1u cannot see the placement, E1 carries it). No hard-fact
  mismatch. The implementer had no Serena tool: the lead ran `find_referencing_symbols` at the re-check (same lists).
- **Reviewer findings:** Terra r1 `rc649_u7e1_diff_review_terra_r1.md` (115k subagent tokens, 28 tool uses, about
  5 min): **REWORK (test-only)**, F1 Medium PLAUSIBLE. E5 pinned neither the member path's exact tail nor its sort; the
  gap was the brief's cell, not the implementation. N1 corrected a lead hard fact (the RC-763 pins poll in their own
  loop, not through `AwaitLockWait`). Q1 (RC-763 strength) and Q2 (lock cycles) clean.
- **Lead re-gate** (`build-wp17/u7e1-lead/`): `go`, `unit` (6 keys), `it si` ok on `a319e65117`; X8 `P84`, `P84r`,
  `P85` PASS on the qdrant runner (the runner's exit 1 came from `internal/deepdoc/native` model tests the integration
  tag pulls in); `unit su` ok again on `9fbe41cb2f`.
- **Reading:** the cheapest stage so far. The one finding was a brief-side cell gap that a mutant shape
  (`queue-owner-only`) already hinted at: cells that pin an order on one path should pin it on every path.

## RC-649 U7b implementer (scripted; 15g build; 15h Astra r1 diff review, lead fold, lead re-gate)

- **Cost:** Sonnet implementer, tx_stats: 86 messages, 89 tool calls, 33.4 min. 13.8M cache read, 238k cache write,
  88.2k output, 176 input. This is the largest stage so far: 16 files, +1298 −114.
- **Output:** 18 cells, 24 mutants (24/24 killed), one commit `3231e9398e`. 0 STOPs.
- **Brief challenges:** 6. All accepted at the lead re-check:
  - L1g uses first touches;
  - N2 seeds the kc row (the brief's row already said so);
  - P11(a) observed through the end-of-run log line plus one ack;
  - the trailer;
  - `settleToTerminal` keeps its signature;
  - Warn level.

  No hard-fact mismatch. Serena was absent for the implementer. The lead ran `find_referencing_symbols` on the four
  changed symbols: every caller is in the diff, and the other matches are comments.
- **Reviewer findings:** Astra r1 `rc649_u7b_diff_review_astra_r1.md` (136.6k subagent tokens, 44 tool uses, about
  9 min): **ACCEPT**.
  - F1 Medium PLAUSIBLE, registered as RC-767 (lab C). It is a third-party lock wait behind the consumer's kc hold,
    not a deadlock. No production change.
  - F2 Low CONFIRMED: L1g's first-touch order cannot see a gate hook placed before the CAS. The lead folded it in
    `39d1fa0c27` (P1 reads the task on tx) with the new mutant `su-u7b-gate-hook-before-cas`.
  - F2 also corrected a lead claim: the challenge-1 note had cited `hook-without-cas`, which mutates only the
    `MarkCompleted` form.
- **Lead re-gate** (`build-wp17/u7b-lead/`):
  - on `3231e9398e`: `go`, `unit` su/isu/kcu and `it si` ok;
  - on `39d1fa0c27`: `go` and `unit su` ok, mutants **25/25 killed** with controls ok.
- **Reading:** this is the first stage whose review found a cost rather than a defect. The design's lock-order rank
  (kc last) prevents cycles but says nothing about how long a cause holds its earlier rows while it waits. A future
  design's lock section should name the third-party waiters of every hold, not only the cycles. The one test gap
  came from an order assertion (first touches) that is too coarse for a placement question. The brief's mutant list
  had a per-form gap: the placement mutant existed for one form only.

## RC-649 U7c implementer (scripted; 15i build, Sol r1 diff review, implementer fold, lead re-gate)

- **Cost:** a Sonnet implementer over two rounds, the build and the fold. tx_stats: 102 messages, 106 tool calls,
  49.8 min end to end (about 33.5 min build plus 9.6 min fold, with the review in between). 16.9M cache read, 452k
  cache write, 96.0k output, 210 input. 11 files, +1084 −268, then a test-only fold of +46 −31.
- **Output:** 14 cells, 17 mutants at the build (17/17 killed), commit `a4b71ec221`. 0 gate STOPs at steps 1-3;
  one invalid mutant at step 5 (a build error inside the mutant), regenerated.
- **Brief challenges:** 6, all accepted at the lead re-check:
  - S10f passed at step 2 (T4d covers it);
  - the T3m fixture lacked its tenant owner;
  - T4m's 1213 check was vacuous (a field, not a method), now `errors.As`;
  - the batch-one-tx mutant hung on a lock; T2(b) got `noDBRead` so it fails on the assertion;
  - the trailer;
  - RC-767: no bounded kc wait.
  No hard-fact mismatch. Lead Serena on the seven step-1 symbols: every caller is in the diff, no method values.
- **Reviewer findings:** Sol r1 `rc649_u7c_diff_review_sol_r1.md` (121.9k subagent tokens, 33 tool uses, 5.6 min):
  **ACCEPT WITH FIXES**, production code clean. Three Low pin-strength gaps:
  - F1: T4m could not tell store restores on an expired ctx;
  - F2: T7 pinned the notify order at 2 of 8 `after()` sites;
  - F3: T5 could not see a retraction.

  The implementer folded them (`d918ad8d5a`, test-only). There are 4 new mutants, each shown SURVIVED on the old
  pins and KILLED on the new ones. The batch nil-engine notify order remains unpinnable, because no store writes
  happen there.
- **Lead re-gate:**
  - on `a4b71ec221` (`build-wp17/u7c-lead/`): `go`, `unit` du/kcu and `it di` ok;
  - on `d918ad8d5a` (`build-wp17/u7c-lead2/`): the same steps plus controls ok, mutants **21/21 killed**.
- **Reading:** U7b's lesson repeated: cells that pin an order or a ctx on one path missed the sibling paths. The
  brief's T7 cell named two sites, the code had eight. For U7d's brief, each order or placement cell enumerates every
  site of its form (count them in the code), with one mutant per form. U7c's fold cost about 10 min of
  implementer time against a review of about 6 min.

## RC-787 U1 (2026-12-17, lab session 17j)

- **Unit:** delete lease primitive, keeper, wiki-dirty revoke and check, dirty-write fence lease check, two-phase
  kc-row creation guard. Brief `rc787_kc_delete_fence_20261217/brief_u1.md` (`dea7715a21`), gate `rc787u1_gate.sh`.
- **Implementer:** Sonnet, one run, no STOP. 301.7k subagent tokens, 95 tool uses, 38.3 min wall (launched
  16:14Z). Commit `22f86d6575` on `rc787/u1`: 26 files, +1962/-51.
- **Pins:** 26 cells (ku 16, tu 3, ki 7), all PASS by name. **Mutants 27/27 KILLED** (G6's forced deadlock fires).
- **Brief challenges / deviations (6, for the review):** `LiveOperationLease` exported beyond frozen §B (the `task`
  fence needs it); 3 production seams (`leaseNow`, `publishPhase2Hook`, `wikiDirtyClaimHook`); G6 deadlock forced
  by a third transaction; `Release` also cancels `leaseCtx`; 2 extra task fixtures needed the kc table; 2 mutants keep
  the read and ignore it rather than remove it.
- **Lead artifact check:** commit present, tree clean (only `.codegraph/`), `mutants.tsv` 27 rows all KILLED; the 17
  changed existing test files add `seedKnowledgebases`/kc-table migrations only, no assertion changed.
- **UNVERIFIED by the implementer:** `build.sh --go` + mode help + `ld.lld`; Serena (unavailable to the agent);
  K3/K4/D10b timing margins (~200 ms).
- **Parallel lead work during the run:** U2/U3 briefs + shared gate `rc787u23_gate.sh` (`3e926269b0`), Terra review
  r1 SHIP WITH FIXES (12 findings; Codex covered the gate only, the fallback reviewer the rest), folded `6927cf75ee`.

## RC-805 U2, U3 and RC-787 U5 (2026-12-17, lab sessions 17s-17u)

- **RC-805 u2** (dataset route, `7359ea5398..db1987420a`): Sonnet, 84k subagent tokens, 45 tool calls, 45 min. One
  brief-origin STOP: the design's lock and query shape changed existing pins. The lead authorized two assertion
  updates. Mutants 17/17 KILLED.
- **RC-805 u3** (user route, `c2d47af52d..fce80dcfdf`): Sonnet, 88k subagent tokens, 54 tool calls, 44 min. One
  brief-origin STOP: the harness pause point moved, and the fix arms the pause after the takes. Mutants 13/13 KILLED.
- **RC-787 u5** (M0 X1-X5, A1, tests only, `ae78b11c49..ed93a068ba`): Sonnet, 189k subagent tokens, 64 tool calls,
  20 min, 0 STOPs. Mutants 5/5 KILLED. The pre-launch advisor check ("does the named precedent really wire X")
  named the fixture and the publisher wiring, and it avoided two likely STOPs.
- **Review** (Terra r1 over RC-805 u1, u2, u3 and u5, `review_rc805_u5_diff_r1.md`): SHIP. 0 defects, 1 risk (Low,
  pre-existing, registered as RC-809), 2 nits (test-only, not fixed).
  - The two unmutated items were checked by reading: the u2 assertion updates and the u3 arming both bite.
  - The lead verified finding 1 and nit 3 against source.
  - About 106k reviewer tokens, 3 min.
- **Lesson:** when a design adds a lock or a query to a shared path, the brief should list the existing lock-order,
  query-count and pause-predicate pins as expected fallout.

## RC-798 (with RC-813) (2026-12-18, lab sessions 18f-18h)

- **Implementer** (`a249e8734f..408c8029f5`, gate `rc798_gate.sh`): ran as Opus despite the Sonnet default. 177k
  subagent tokens, 79 tool calls, 17.6 min, 0 STOPs (figures from the 18g handover). 10 pins + 6 controls; mutants
  9/9 KILLED, each by its own pin.
  - The pre-launch advisor pass added the `P4m`/`C4m` MySQL twins, the `apu` key and the `wide` and `compile` steps.
    The base dry run was green on every key before launch.
- **Review** (Sol r1, `rc798_deactivation_revocation_20261218/review_code_r1.md`): ACCEPT-WITH-FIXES, 0 blocking.
  - 76k reviewer tokens, 21 tool calls, 2.7 min.
  - Finding 3 (rebase-prompt wording) was fixed in `010b427055`, with two stale comments refreshed. Unit keys `fu`
    and `hu` were re-run green.
  - Findings 1 and 2 were registered as RC-815 and RC-814. Finding 2's proposed `RowsAffected == 0` guard was not
    taken: it misfires on MySQL without `clientFoundRows`, and the SQLite admin pins could not show that.
- **Lesson:** a reviewer's affected-rows guard needs the DSN's found-rows semantics checked before it is accepted;
  SQLite pins cannot test it.
