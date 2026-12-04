# Lab handover 2026-12-04 (p) → next lab session

Supersedes `handover_20261204o_lab_next.md`. That handover's "Next (lab)" section still applies, and so do the
sections it carries forward from (n), (m) and (l). No runtime was touched.

## Done since (o): two prod relays, register only
- `580b1e408`: RC-434 is fixed in prod (ragflow_p1 `c2e3baaf6`, invariant 304), with a script-level `unset` of
  `PYTEST_ADDOPTS PYTEST_PLUGINS PYTEST_DISABLE_PLUGIN_AUTOLOAD PYTHONOPTIMIZE`. Lab twin check on the wider scope:
  `forktest.sh` passes only named `-e` variables (`:51`, `:110-111`, `:121-122`), and the `ragflow-go-lab-app:local`
  image sets none of the four (Config.Env read). The class stays D.
- `31186aa3c`: new **RC-439** (D, prod tooling, Low, candidate). Prod's `scripts/rebase_verify_conflicted.sh` runs
  pytest in the caller's environment (`:22`, `:26-27`, `:70` at `1bf27f5e4`). Prod fixes it in a later unit and
  will relay the commit. The lab has no reach: the script is not vendored (`test_vendor.py:578-584`).
- Prod acknowledged RC-435..438. RC-438 stays one entry until prod reports that its rows were fixed separately.
- Neither change was reviewed. Both are register entries relaying prod's facts, with citations checked read-only.

## Next (lab)
Unchanged: the cloud window waits on the operator's Q-B and Q-D (Q-E for Phase 8), the re-vendor waits on RC-417,
and the operator still has to decide the P-PARSERS text-layer unit, the RC-430/432 unit, the oracle user and the
migrator question. When prod relays the RC-439 fix commit, update that entry.

Foreign: the 4-line `AGENTS.md` change from another session, never staged.
