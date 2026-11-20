# Review brief: W6 f2 U2 diff (TIER: regular, Grok, read-only)

## Hard facts (verified by the main agent this session)
- Worktree /home/jo/rf/ragflow_go-u2text, branch lab/w6f2-u2 (lab web only, web/src). Diff vs the base: cat /tmp/claude-1000/-home-jo-rf-ragflow-go/564da4df-1ebb-4b54-93ed-36183831d712/scratchpad/u2_diff.txt
- Reviewed design: /home/jo/rf/ragflow_go/docs/develop/audits/w6_f2_gap_20261120/u2_design.md (its Grok design review
  r1 SHIP WITH FIXES was applied; the design lists every change and the mutants).
- Jest cannot run react-markdown / rehype (ESM-only); every suite mocks them. Real sanitizer behaviour is pinned outside
  Jest by docs/develop/audits/rc192_web_jest_20261118/pipeline_replay.mjs.
- Evidence already run in the worktree: touched suites green; 15/15 mutants killed with the tree restored clean
  (cat /tmp/claude-1000/-home-jo-rf-ragflow-go/564da4df-1ebb-4b54-93ed-36183831d712/scratchpad/u2_mutants.out; runner docs/develop/audits/w6_f2_gap_20261120/u2_mutants.py in /home/jo/rf/ragflow_go);
  oxfmt clean; oxlint clean on touched files; tsc 61 errors = baseline, none in touched files. Full Jest suite: 226/226 suites, 1752 tests passed.
- The 24 ported zh values were compared byte-for-byte with prod (/home/jo/rf/ragflow_p1/web/src/locales/zh.ts): 0 diffs.
  en OCR keys and knowledgeDetails.chunkMethod are prod's en values.
- RC-231 (named in locale-keys.test.ts) is the register entry the main agent will add for the 58 untranslated zh keys plus
  the template-literal parserLabel.* keys; it does not exist yet.

## Question
Does the diff implement the reviewed design correctly, with pins that bite and no vacuous pass? Check in particular:
the helper (expectAssistantMarkdownWiring, LOCAL_PLUGIN) and each renderer test's mock and render; the census regex and
file walk; the locale test (recursive roots, en per file, zh ratchet, fixtures); the exportBlock helper; the deletion
and tooltip edit; any production-code change beyond the design (there should be only common-item.tsx and the locales).

## Rules
- Read-only. ONE command per call. No pipes, &&, ;, redirects, "&& true". Keep regexes simple (fixed strings, -F).
  find with -o/-not/-exec is denied and ends the run (use rg --files or ls -R); node and npx are not allowed.
- Each finding: UNIT, VERDICT (BLOCK / FIX / NOTE), REASON, EVIDENCE (file:line), SCOPE. Report all in one pass.
- End with SHIP / SHIP WITH FIXES / BLOCK and an "Impact checked" line.
