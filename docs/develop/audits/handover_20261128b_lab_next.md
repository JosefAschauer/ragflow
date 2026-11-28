# Lab handover 2026-11-28 (b) → next lab session

Supersedes `handover_20261128a_lab_next.md`. Runtime: api, ingestor and admin run Go `7ffbd6af` (source `ee4d944a8`),
sidecar manifest `d59c4327`; web `dist-5fac413c6` (rollback `dist-39eb53552`). Rollback binary
`ragflow-go-lab/backups/ragflow_server.pre-vendor1128-20261128T153426` (`06dbb076`). This session is the only writer of
the production bug register. Record of the deploy: `audits/vendor_1128_20261128/deploy/README.md`.

## Since (2026-11-28 a)

- Deployed: vendor 1128 (fork `317a1ee02`): RC-127 + RC-265, RC-131 vendored half, RC-284 (no reach), RC-263/264
  (GraphRAG lease chain, no reach), RC-259 graphrag sites (partial), RC-269 overlay mirror, R-10 per-request map
  listing (operator decision: re-list per request). Register lines, rebase prompt L89-L92, ledger updated.
- Register: RC-306 fixed in the fork (lab not affected); new RC-330 (fork speech route writes JSON into the audio body;
  lab not affected).
- Worktrees removed (branches kept): `-vendor1128`, `-vendor1128c`, `-rc174`, `-rc276`, `-rc277`, `-rc193`, `-rc126`,
  `-rc127`.

## Next (lab)

1. RC-275 web port (fork `1b086eb2d`: audioSeq in run-stream, useSpeech in message-item hooks) and RC-281 (widget SSE
   audio buffer) — one web unit with Jest pins.
2. RC-329 (Go split-gap encoded space) together with RC-285 (vendored `pdf_parser.py`: reconcile invariant 286 with
   the RC-128 `_chars_text` rewrite; the fork patch targets the old `__ocr` loop and would drop the encoded space after
   Han) — one design, before any RC-129 measured-gap work.
3. RC-183: sol r2 of design v2 (`audits/rc183_field_map_20261127/design.md`), then implement.
4. RC-282 (legacy closing frame `final:false`), RC-283 (link-race pin assertions), RC-277 residual (only with api
   replicas).
5. Lab harness: RC-214..216, RC-270/271, RC-296/302/327 test hygiene where vendored.
6. Later whole-tree vendor update: the 40+ other fork files ahead of the manifest (prod batches 1-2), RC-259's
   remaining sites (`agent_api`, `canvas`, `chat_model`, `chunk_post_processor`, pin `test_rc259_store_ops_settle.py`).

Waiting on others: RC-267 (prod; do not build on the provisional `ragflow_{tenant}_{kb}_g{N}_vision` name until prod's
golden arrives), RC-129 measured gap (blocked by data), RC-112, RC-124, RC-148, RC-159, RC-160, RC-181, RC-186, RC-187;
prod candidates RC-286..RC-328.

## Notes

- A new worktree needs three ignored placeholders before `go-lab-test.sh` mounts succeed: `.cache/`,
  `deps/cl100k_base.tiktoken`, `internal/binding/cpp/cmake-build-release/`.
- A directory named `build/` is gitignored: keep audit evidence under another name (`binary/`).
- forktest: files that raise `KeyError: 'hosts'` / `NameError: manager` at collection abort the whole plain run; run
  them one by one with `--lab-services` (`audits/vendor_1128_20261128/run_forktest*.sh` does this automatically).
- Sidecar suite baseline: all modules OK except `test_q1e_window` (19 failures, environmental).
- Carried notes of `handover_20261128a_lab_next.md` "Notes" still apply.
