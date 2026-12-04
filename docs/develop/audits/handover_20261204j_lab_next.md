# Lab handover 2026-12-04 (j) → next lab session

Supersedes `handover_20261204i_lab_next.md`; the probe-route notes of (f) still apply. The runtime is unchanged
(binary `20682f60`, sidecar `a481822de`, manifest md5 `3fd4c018`, web `dist-6e07737a9`). This session changed only
docs and ran one read-only production probe.

## Done since (i)
- **Q-A dropped** (`426526284`): the lab's `config_go/secrets/chat-model-api-key` hashes equal to both production
  image rows' key (`t3_enum/t3_probe/qa_probe.py`, booleans only; ENUMERATION 6.2 note). Disclosure: the probe
  script was `docker cp`'d into `ragflow_test:/tmp` and removed after; next time pipe it on stdin.
- **Operator message sent** (plain text in this session's reply): Q-B (paid smoke ≤5 figures, recommended option 1),
  Q-C (19 chat docs out of Phase 8; recommended yes), Q-D (recommended (i), needs an L28 amendment), Q-E as the map.
  **No answers yet.**
- **T3a design** `p_parsers_20261202/T3A_DESIGN.md`, sol r1 APPROVE WITH CHANGES, all seven findings applied
  (`bd3261507`, review file `review_t3a_design_sol_r1.md`). One review round used; a second only if the build
  changes the design.
  - Standing: `fork_sidecar.image_model` (default stub), `endpointModes` into `admitModels`, image key mount in the
    ingestor (key file is a **copy**, `640 jo:jo`; the chat file stays for the P4 harness until T3b), API chat-key
    mount removed, error texts and stale comments.
  - Window-only: `docker/compose.go-app.image-cloud.yml` override (cloud-chat network + `openrouter.ai:172.31.250.2`),
    header of `compose.go-app.yml` amended; window order stops api/admin around the conf switch (F1).
  - D1: R2-3 gets no register entry (lab-only hazard, enforced by F6 and carried into T3b).
- **S3 note** added (`2cffd279f`). S1 (template regeneration) waits until T3a lands (T3a edits the template).
- Prod asked about a ~290 GB transient disk use 16:15-16:26Z; the lab ran nothing disk-heavy (answered with evidence).
  Prod's window is closed again; source still unknown (prod records it).
- Prod RC-417 fix still not landed (prod HEAD `0c8087516`, RC-410 U6 work).
- `AGENTS.md` shows a 4-line modification from another session (mtime 16:31): not ours, never staged.
- Pre-existing: `vision_sidecar/__pycache__/*.cpython-310.pyc` in the main checkout (outside vendor/).

## Next (lab)
1. **Build T3a** (T3A_DESIGN section 5 step 2): worktree `/home/jo/rf/ragflow_go-t3a` (`codegraph init` it),
   implementer brief with the hard-facts block of design section 0, sections 2.1-2.4 and 3.1. No key read, no cloud
   call. Gates: `bash build.sh --test` on forkrun, ingestion/service, server packages; sidecar named-file pytest
   (`test_canonical.py`); `docker compose config` for the base file alone and with the override; mutation check per
   pin. Then a sol code review (regular), and one astra pass on the compose diff + override (complex, narrow).
2. Merge, deploy with `image_model: stub` (`cp -p` the key file first; mount uses `create_host_path: false`),
   probes of design 2.5.
3. Cloud window only after operator answers Q-B/Q-D (and Q-E for Phase 8).
4. Unchanged: wait for prod's RC-417 fix, then the re-vendor pass (RC-410 A, RC-389) and RC-417's reach.
5. Lead item S1 after T3a. Operator's call: P-PARSERS Go text-layer unit (RC-418/424/428), RC-430/432 unit, oracle
   user deletion.
