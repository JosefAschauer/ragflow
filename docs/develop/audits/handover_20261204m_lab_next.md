# Lab handover 2026-12-04 (m) → next lab session

Supersedes `handover_20261204l_lab_next.md`. Its "Runtime" and "Open (carried)" sections still apply unchanged. No
runtime was touched in this session: binary `b393a362`, live conf md5 `e94f2487`.

## Done since (l)
- **S1 (template regeneration), commit `0687cdb91`:**
  - `docker/config_go/service_conf.go-lab.yaml.tmpl` now has the live conf's structure and values.
  - Masked-YAML equality with the live file: the five infra secrets swapped back to their placeholders.
  - Only comments differ:
    - line 2 and the `chat_model` block keep the template's T3a text (the live comments are stale);
    - the `answer` and `log` comments were corrected after review.
  - `go-lab-test.sh ./tools/golabinfra/` passes.
  - Review: `t3_enum/review_s1_template_sol.md` (sol, regular): no rendering or YAML defect; two comment findings fixed.
  - Ledger checkpoint at the top, and the S1 status in `t3_enum/ENUMERATION.md` section 5.
- **Fresh-deployment provisioning gaps recorded in the ledger, not fixed** (mostly pre-existing):
  - the `golab_answer` MySQL login and `secrets/answer-db-password`;
  - a writable eval-store root, or `CheckStore` stops the API from starting;
  - endpoint lists must match the compose `extra_hosts` and networks.
  - They matter only if the lab is ever deployed fresh from `golabinfra`.

## Optional cleanup (lead's call, no runtime need)
- The live conf still carries the stale comments: line 2 ("Staged only…"), the old `chat_model` comment, and the
  `answer`/`log` comments the template now corrects.
- Aligning them changes the live md5, and because the conf is a single-file bind mount, the containers must be
  recreated (memory `feedback_single_file_bind_mount_inode.md`). Do it only alongside the next real conf edit,
  e.g. the cloud window.

## Next (lab), unchanged from (l)
1. Cloud window only after the operator answers Q-B/Q-D (and Q-E for Phase 8). Procedure: `T3A_DESIGN.md` 3.2,
   including M7.
2. Wait for prod's RC-417 fix, then the re-vendor pass (RC-410 A, RC-389) and RC-417's reach.
3. The operator's call:
   - P-PARSERS Go text-layer unit (RC-418/424/428);
   - RC-430/432 unit;
   - deleting the oracle user;
   - the migrator-defect question from (k).

Foreign: the 4-line `AGENTS.md` modification from another session, never staged. Pre-existing
`vision_sidecar/__pycache__/*.cpython-310.pyc` in the main checkout.
