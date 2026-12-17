# Review r1: RC-787 merge plan (merge_plan.md), 2026-12-17

Reviewer: codex gpt-6.1-terra (profile: default), each finding verified in-model against the gate script, the runner and git.
Scope: docs/develop/audits/rc787_kc_delete_fence_20261217/merge_plan.md (as committed in cab87aad93), read with
docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh and .../wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh.
Codex left the tree alone (`git status --short`: only the operator's AGENTS.md, .codegraph/, .serena/).

## Impact checked

- `git diff --name-only 6bcf7caf16 rc787/u1`: 26 files, all under internal/ingestion/{knowledge_compile,task} plus
  internal/service/document/rc649_notify_test.go. No internal/entity.
- `git diff --name-only 12b7d425a4 rc787/u2`: production internal/service/dataset/crud.go only; tests in
  service/dataset and three service/document MySQL tests. Plan claim holds.
- `git diff --name-only 12b7d425a4 rc787/u3`: production internal/service/user_delete.go and internal/admin/handler.go;
  tests in internal/service, internal/admin and service/document/rc649_u7e2_... Plan claim holds. U2/U3 test files
  are disjoint (same package service/document, different files).
- `git diff --name-only 6bcf7caf16 spike/go-qdrant-rc1 -- . ':!docs'`: empty. Plan claim holds. Spike has since moved
  to cab87aad93 (docs only).
- Trial tree f9688e0eb9: crud.go = u2 blob 2120af55d1, user_delete.go = u3 blob 6c2f8b0865, restore_lease.go = u1 blob
  79c02cd13a, handler.go = u3 blob f96fc373d0. So every mutant patch sees the same bytes it was cut against.
- Mutant dirs: rc787u2-evidence/mutants has 17 patches = the 17 `*-u2-*` ids of ALL_MUT; rc787u3-evidence/mutants has
  13 = the 13 `*-u3-*` ids. No extra patch (gate line 230 would refuse one). `git apply --check` of all 17 u2 patches
  on the u2 worktree and all 13 u3 patches on the u3 worktree: clean.
- Cell selection (gate lines 67-77, 205, 215): U=u2 `unit` (all) + `it` (all) checks U1 cells ku/tu/ki, U2 dsu/dsi,
  and CITED ku/dsi/si; U=u3 `unit su`, `unit au`, `it si` checks U3 su/si and CITED si. Every RC787 cell of U1/U2/U3
  is named in some invocation; au has no named cells (admin 409 pin checked by whole-package pass). BASE=12b7d425a4
  is an ancestor of the merged HEAD, so line 42 passes; line 41 passes for WT=ragflow_go-rc787m.

Answer to Q1: no cell or mutant is missed and no invocation refuses, provided each `mutants` run pairs U with its
own MUT dir (U=u2 MUT=.../rc787u2-evidence/mutants; U=u3 MUT=.../rc787u3-evidence/mutants). The plan does not spell
the pairing out; a mismatch stops at line 228/230 (fails safe).

## Findings

### F1
UNIT: M3 (build) vs M2 (mutants)
VERDICT: FAIL (High)
REASON: M3 "can run in parallel with M2" in the same worktree. The `mutants` step applies each patch to $WT
(gate:245) before the runner takes `flock $B/.unit.lock` (wp17run.sh:19/21); M3's build takes the same lock but mounts
the same $WT (wp17run.sh:23-26). A build that holds or wins the lock while a patch is applied compiles the mutant
into bin/ragflow_server, and `--help` smoke cannot tell.
EVIDENCE: rc787u23_gate.sh:245-250; wp17run.sh:19-26; merge_plan.md:61.
SCOPE: merge_plan.md M3 only: run M3 after M2's mutants (or after M2 entirely), with `git -C $WT status --porcelain`
empty immediately before the build; record the binary's sha256 and the WT HEAD.

### F2
UNIT: M2 (evidence)
VERDICT: FAIL (Medium)
REASON: One EV for both U runs. U=u3 overwrites U=u2's unit_su.log, unit_au.log, it_si.log (+.blk), and the second
`mutants` run truncates $EV/mutants.tsv (gate:231) and rewrites control logs, so the U2 mutant table on the merged tree
is lost.
EVIDENCE: rc787u23_gate.sh:36, 208, 219, 231, 236; merge_plan.md:46-55.
SCOPE: merge_plan.md M2: EV=.../rc787m-u2-evidence for U=u2 and .../rc787m-u3-evidence for U=u3; state the U/MUT pairs.

### F3
UNIT: M2 (combined coverage)
VERDICT: GAP (Medium)
REASON: The plan itself says the two routes never ran together (merge_plan.md:28-29), yet M2 only re-runs each unit's
own cells on the merged tree. That is regression coverage, not a cross-route test: no cell races a dataset delete
against a user delete of the owner of that dataset (both take the U1 delete lease and touch the kc tables). The
per-unit gates could not cover it, and M2 does not either.
EVIDENCE: merge_plan.md:28-29, 45-56; CELLS in rc787u23_gate.sh:72-76 (dsu/dsi only dataset route, su/si only user
route).
SCOPE: either one integration cell (dataset delete vs owner user delete on the same dataset; assert one success or a
clean conflict, no leftover lease or kc rows) on a unit branch before M1, or record it explicitly in §3 as a carried
risk. Lead decision; not a merge regression.

### F4
UNIT: M3 / §4 (binary provenance)
VERDICT: FAIL (Low)
REASON: wp17run.sh `build` writes to the shared $B/bin (build-wp17/bin), used by every worktree that runs this runner.
The binary M3 smoke-checks can be replaced by any later build-wp17 build before the §4 deploy.
EVIDENCE: wp17run.sh:10, 31 (`--mount type=bind,src="$B/bin",dst=/src/bin`).
SCOPE: M3 records sha256 + HEAD; §4 re-verifies the hash (or rebuilds from spike) before `.new` + rename.

### Checked and not a finding
- Merge order (u2 then u3) and `--no-ff` match precedent; both orders are ancestry-valid; trial trees clean.
- M4 ff-only: the incoming path set (u1/u2/u3 + spike docs) does not include AGENTS.md, the only dirty tracked file in
  the main checkout now; the plan/review files were committed in cab87aad93, so spike has already moved and M4's
  "merge spike into rc787/merge first" branch will apply (that commit is docs-only). Run `git status --short` right
  before the ff anyway.
- `go` step skip with gofmt instead: correct, the ALLOW list is per unit (gate:48-58) and would stop on the other unit.
- U1 mutants (rc787u1-evidence/mutants, ki/ku) are not re-run; U1's production files are byte-identical in the merged
  tree and U1's cells are re-checked under U=u2. Acceptable.
- "Any SKIP" in M2's failure state is stricter than the gate (gate fails only RC787 and cited skips, gate:128-130);
  harmless, but say "any gate STOP" to match what is enforced.

## Verdict

SHIP WITH FIXES (F1 and F2 are plan edits; F3 needs a lead decision: add a cross-route cell or carry it in §3;
F4 a one-line provenance step).
