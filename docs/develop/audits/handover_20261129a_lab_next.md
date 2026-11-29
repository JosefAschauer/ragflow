# Lab handover 2026-11-29 (a) → next lab session

Supersedes `handover_20261128d_lab_next.md`. Runtime: api, ingestor and admin run Go `0d929eb4` (source `8f4a5ef6d`,
unchanged); web `dist-da41bb363` (rollback `dist-9bb7ae214`). This session is the only writer of the production bug
register.

## Since (2026-11-28 d)

- RC-183: design v2 sol r2 REVISE (`audits/rc183_field_map_20261127/review_sol_r2.md`; High R2-1 holder rule keys on
  a `document.run` the Go tree lacks and on `parser_id = table`, R2-2 connector rebuild vs in-flight merge).
  **Operator: PARKED** (no lab reach); R2-1..R2-8 bind any v3.
- RC-292 lab side **DEPLOYED** 2026-11-29 10:11Z (merge `da41bb363`; record `audits/rc292_player_readiness_20261129/`,
  rebase prompt L94, L93 updated). Branch `lab/rc292-player` kept, worktree removed. Prod mirrors design v3 on the fork
  side after RC-346.
- Registered: RC-346 (fork `parser_config` lost update, prod's RC-267 D-D prerequisite; lab Go analogue
  `UpdateMetadataConfig` unlocked RMW), RC-347 (no-`MediaSource` fallback unreachable, fork + lab web).
- RC-267: prod step 3 name golden received and checked (fork `9d6823345`, sha256 `07557b45…`); not vendored, no lab
  consumer until prod step 4 gives `vision_index_name` a generation; open items (non-hex id, empty `kb_id`) are prod's.

## Next (lab)

1. RC-282 (legacy closing frame `final:false`), RC-283 (link-race pin assertions), RC-277 residual (only with api
   replicas).
2. RC-344 (SA geometric spacing; the invariant-286 class table as the guard) and RC-343 (Go in-box hyphen rejoin needs
   line-break evidence) — small, own unit each.
3. Lab harness: RC-214..216, RC-270/271, RC-296/302/327 test hygiene where vendored; two older audit runners
   (`rc247_lab_port_20261126/run_sidecar_g.sh`, `rc144_lab_port_20261118/run_sidecar_wt.sh`) lack the
   `internal/deepdoc/parser/pdf/layout` mount.
4. RC-347 in the lab (guard `typeof MediaSource`), small; coordinate with prod's slice.
5. Later whole-tree vendor update (fork files ahead of the manifest, RC-259's remaining sites; RC-346's fork change
   when it lands).

Waiting on others: RC-346 restart in prod (fork `c65a0ec7a`; lab takes it with the vendor update, RC-348/349 new candidates); RC-267 step 4 (then vendor the
name golden and pin the Go name code against it); RC-129 measured gap; RC-112, RC-124, RC-148, RC-159, RC-160, RC-181,
RC-186, RC-187; prod candidates RC-286..RC-328, RC-331..RC-342.

## Notes

- Web Jest from a worktree: link `/home/jo/rf/ragflow-go-lab/web/deps-dd5208c0/node_modules` (lockfile md5 check
  first); the minified bundle drops identifiers, so a served check compares chunk hashes and call sites instead.
- `useSpeech`'s fed-flush record is module-level: every pin in `use-speech-flush.test.ts` uses its own flush ids.
- Carried notes of `handover_20261128d_lab_next.md` "Notes" still apply.
