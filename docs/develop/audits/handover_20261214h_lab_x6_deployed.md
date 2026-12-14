# Handover 2026-12-14h (lab session): X6 merged and deployed; next RC-736

Replaces 14g. Next free register number: **RC-738**. The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1, Neon for round 2.

Ledger 14h has the facts.

## State

| Unit | State | Next |
|---|---|---|
| X6 (RC-650 X6 + RC-735) | **Done.** The spike was fast-forwarded to `fd846cdf49`. Binary `40e04a03…` is live on api, ingestor and admin. The smoke passed. RC-735 is FIXED, and the RC-650 X6 line is in the register | none |
| RC-736 (B) | A user reaches it with a plain click: every fork document's chunk page returns a 500 on load (register entry, "Reach") | Design first: a bounded-engine list shape (doc scope, scroll order, `?id=` match) or a fork-owned list route. Also enumerate the other `List`-shaped reads (`chunk.go:1933`) that reach the bounded engine. Enumeration before code (first-shot rule) |
| RC-737 (A provisional, X5) | Registered from Astra F1. The "pages stay missing" outcome is SUSPECTED | Check the suspicion first: are X5's page ids for new slugs outside the old snapshot? Then design an X5-only fix |
| RC-732/734, X10, X8 follow-up | Unchanged from 14d | — |

## Notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- X6 evidence: `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x6-evidence/`. The lead's runs are in `lead/`: gate rerun,
  build, window and smoke. The smoke dataset `887ed732603b479d827e9e64c7d89eec` is kept. It is a reusable fixture
  for a bound fork wiki compile on the stub, using `stub_script_v2.json` with the default removed.
- Lesson: `forkmode.Enabled()` answers on while the mode is unset, so the brief's "tests run with fork mode off" was
  wrong. Any future brief that touches a fork choice point must state this.
- Merged worktrees that can be removed: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x3`, `-rc650x4`,
  `-rc650x5`, `-rc650x6`, `-rc650x7`, `-rc650x8`, `-rc650x9`, `-rc731xsw`.
