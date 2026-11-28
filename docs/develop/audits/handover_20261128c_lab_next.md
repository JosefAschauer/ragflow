# Lab handover 2026-11-28 (c) → next lab session

Supersedes `handover_20261128b_lab_next.md`. Runtime: api, ingestor and admin run Go `7ffbd6af` (source `ee4d944a8`),
sidecar manifest `d59c4327`; web `dist-9bb7ae214` (rollback `dist-5fac413c6`). Rollback binary
`ragflow-go-lab/backups/ragflow_server.pre-vendor1128-20261128T153426` (`06dbb076`). This session is the only writer of
the production bug register.

## Since (2026-11-28 b)

- Deployed: RC-275 port + RC-281 (web, merge `9bb7ae214`, record `audits/rc275_rc281_web_20261128/`, rebase prompt
  L93). Register: RC-275 lab fixed; RC-281 fork applicability (prod session may want it), lab fixed, residual
  (overlapping sends); RC-292 lab trigger (the main chat's first audio flush is lost on the id-swap remount).
- Worktree `-rc275` removed (branch `lab/rc275-web` kept).

## Next (lab)

1. RC-329 (Go split-gap encoded space) together with RC-285 (vendored `pdf_parser.py`: reconcile invariant 286 with
   the RC-128 `_chars_text` rewrite) — one design, before any RC-129 measured-gap work.
2. RC-183: sol r2 of design v2 (`audits/rc183_field_map_20261127/design.md`), then implement.
3. RC-292 player readiness (lab: first-flush loss on remount, scroll-away remount; fork: agent driver, legacy driver,
   `sourceopen`) — one web design; coordinate with prod, which owns the fork side.
4. RC-282 (legacy closing frame `final:false`), RC-283 (link-race pin assertions), RC-277 residual (only with api
   replicas).
5. Lab harness: RC-214..216, RC-270/271, RC-296/302/327 test hygiene where vendored.
6. Later whole-tree vendor update: the 40+ other fork files ahead of the manifest (prod batches 1-2), RC-259's
   remaining sites (`agent_api`, `canvas`, `chat_model`, `chunk_post_processor`, pin `test_rc259_store_ops_settle.py`).

Waiting on others: RC-267 (prod; do not build on the provisional `ragflow_{tenant}_{kb}_g{N}_vision` name until prod's
golden arrives), RC-129 measured gap (blocked by data), RC-112, RC-124, RC-148, RC-159, RC-160, RC-181, RC-186, RC-187;
prod candidates RC-286..RC-328.

## Notes

- Web Jest pins that drive `useSendMessageWithSse.send`: the helper must not return the bare send promise from an
  async function (the caller then waits for the stream to close); see `use-send-message-with-sse-audio.test.tsx`.
- Carried notes of `handover_20261128b_lab_next.md` "Notes" still apply.
