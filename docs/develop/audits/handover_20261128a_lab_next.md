# Lab handover 2026-11-28 (a) → next lab session

Supersedes `handover_20261127a_lab_next.md`. Runtime: api, ingestor and admin run Go `06dbb076` (source `caa01359d`);
web `dist-5fac413c6` (rollback `dist-39eb53552`). Rollback binary
`ragflow-go-lab/backups/ragflow_server.pre-window1128-20261128T090211` (`c441ccdb`). This session is the only writer of
the production bug register. Record of the deploy: `audits/window_20261128_deploy/README.md`.

## Since (2026-11-27 a)

- Deployed in the lab: RC-193, RC-277, RC-276, RC-174/175, RC-131 (+ RC-126 pins). Register and rebase prompt L84-L88
  updated.
- Prod window (ragflow_p1 session): batch 1 and batch 2 deployed in prod (see the register: RC-126/127/131/152/171/172/
  193/252-269/275/278-280/284/285, R-10). New candidates RC-284..RC-328 registered from prod's messages; RC-329 (Go
  split-gap space loss) from the lab.
- RC-183: design v2 committed (`audits/rc183_field_map_20261127/design.md`), not yet re-reviewed.

## Next (lab)

1. Port fork fixes into the vendored sidecar (one vendor unit, `vendor_tool.py`, manifest digests; move the two golden
   digests if `vision_rag.py`/`dataset_api_service.py` change; recreate api/ingestor/admin):
   - RC-127 (`vision_pipeline.py` + `dialog_service.py` at fork `32e0cbfe3`, inv 271) together with RC-265
     (`think_log.py` + `dialog_service.py`, inv 274); RC-131 vendored `chunk_feedback_service.py` (`d2cc87e96`);
     RC-269 (VISION_DATASET_DEFAULTED_KEYS mirror in the sidecar overlay); R-10 (`fork_eval_copy`); RC-285 (reconcile
     with the RC-128 `_chars_text` rewrite first). Check RC-284 (vendored `redis_conn.py` `thread_local`).
2. RC-275 web port (fork `1b086eb2d`: audioSeq in run-stream, useSpeech in message-item hooks) and RC-281 (widget SSE
   audio buffer) — one web unit with Jest pins.
3. RC-329 (Go split-gap encoded space) — own unit, before any RC-129 measured-gap work.
4. RC-183: sol r2 of design v2, then implement (no reach in the qdrant lab; parity for upstream engines).
5. RC-282 (legacy closing frame `final:false`), RC-283 (link-race pin assertions), RC-277 residual (cross-process
   claim, only if api ever runs replicas).
6. Lab harness: RC-214..216, RC-270/271 (prod confirms RC-270 at HEAD), RC-296/302/327 test hygiene where vendored.

Waiting on others: RC-267 (prod, operator decisions D-A..D-D), RC-129 measured gap (blocked by data), RC-112, RC-124,
RC-148, RC-159, RC-160, RC-181, RC-186, RC-187; prod candidates RC-286..RC-328.

## Notes

- Worktrees from this window (branches merged unless noted): `ragflow_go-rc174`, `-rc276`, `-rc277`, `-rc193`,
  `-rc126`, `-rc127` (RC-131), `-rc129` (not merged, net zero). Remove when no longer needed.
- `go-lab-mysql-it.sh` needs `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm` too (without it the default build
  root has office_oxide 0.1.9 and the run aborts before tests).
- Parallel `go-lab-test.sh` runs from several worktrees share `build-u2adm`: serialise them with
  `flock /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock`.
- Operator 2026-11-27: at most ~4-5 live Fable agents per session (the 5-hour window binds); never skip a review.
- Carried notes of `handover_20261127a_lab_next.md` "Notes" still apply.
