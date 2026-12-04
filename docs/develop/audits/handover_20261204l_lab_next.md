# Lab handover 2026-12-04 (l) → next lab session

Supersedes `handover_20261204k_lab_next.md` (the probe-route notes of (f) still apply).

## Runtime (verified 2026-12-04 17:13-17:20Z)
- Binary `b393a362` (from `20292719d`, which equals merge `b7e6827b4` plus the handover doc) in api, ingestor and admin,
  with 0 restarts. The previous binary `20682f60` is at
  `/home/jo/rf/ragflow-go-lab/backups/ragflow_server.pre-p-parsers-t3a-20261204T171300Z`.
- Live conf md5 `e94f2487` (host = all three containers). It now carries `image_model: stub` below `chat_model: stub`
  (backup `service_conf.go-lab.yaml.pre-t3a-20261204T171300Z`). S1's template regeneration must keep this block; the
  template has the same text.
- Sidecar `canonical.py` `a8a4d214`, `canonical_bootstrap.py` `aa59fb2e`, `manifest.json` `3fd4c018`: repo = all three
  containers. Web `current` → `dist-6e07737a9` (unchanged).
- New host file `/home/jo/rf/config_go/secrets/image-model-api-key` (`640 jo:jo`, a `cp -p` of the chat key). It is read
  only under `image_model: cloud`, and the ingestor cannot be created without it.

## Done since (k)
- **T3a deployed with `image_model: stub`**: probes 1-4 of `T3A_DESIGN.md` 2.5 pass.
  - Record: `p_parsers_20261202/deploy_t3a/README.md` (commits `0fae382f6`, `eab065693`); ledger checkpoint at the top.
  - Throwaway figure parse: COMPLETED, 3 chunks, both figures `DESC-DEFAULT`; cleaned up.
  - Retrieval smoke 3 × 30 chunks; logs 0 hits through cleanup (positive control included).
  - Order slip recorded: the first recreate ran before the conf edit (same behaviour, the default is stub), then a
    second recreate.
- Worktree `/home/jo/rf/ragflow_go-t3a` and branch `t3a/image-egress` removed.
- Memory: `feedback_container_user_probe_uid_gid.md` (probe as the process's `uid:gid`; the lab app runs `0:1000`,
  `CapEff` 0).

## Open (carried)
- M7: no unit pin on `newForkRunner` wiring `ImageMode: sidecar.ImageModel`. Check it in the cloud window: the first
  figure document's image slot must show mode cloud.
- Operator: Q-B/Q-C/Q-D/Q-E unanswered. The migrator-defect question from (k) is open: register the es-to-oceanbase
  verification-failure checkpoint overwrite (migrator.py:175/181/208-211/248/265)?
- Oracle user `t1-oracle@lab.invalid` (tenant `108f079994f84930bcc669dcbeb3fd7d`) still exists: 0 datasets, no
  instances, defaults empty. Its password file is
  `/tmp/claude-1000/-home-jo-rf-ragflow-go/b53be991-fd56-429b-9c47-573cf0cd3725/scratchpad/t1sec/t1-password` (a copy
  is in `/tmp/claude-1000/s/306784981385/scratchpad/t1sec/`). Deleting the user is the operator's call.

## Next (lab)
1. Cloud window only after the operator answers Q-B/Q-D (and Q-E for Phase 8); procedure `T3A_DESIGN.md` 3.2,
   including M7.
2. Unchanged: wait for prod's RC-417 fix, then the re-vendor pass (RC-410 A, RC-389) and RC-417's reach.
3. Lead item S1 (template regeneration): unblocked; keep the live conf's `image_model` block.
4. Operator's call: P-PARSERS Go text-layer unit (RC-418/424/428), RC-430/432 unit, oracle user deletion.

Foreign: the 4-line `AGENTS.md` modification from another session, never staged. Pre-existing
`vision_sidecar/__pycache__/*.cpython-310.pyc` in the main checkout.
