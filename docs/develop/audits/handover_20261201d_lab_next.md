# Lab handover 2026-12-01 (d) → next lab session

Supersedes `handover_20261201c_lab_next.md`. Its operator decision ("we merge only on releases": no cut point on
`origin/main`, WP17 at the next GA tag, two decisions moved into the WP17 plan) still holds and is not repeated here.

Runtime: api, ingestor and admin run Go `23c090b5`. The previous binary, `27e0bc2b`, is backed up as
`backups/ragflow_server.pre-xlang-20261201T233641Z`. Web is `dist-da41bb363`. This session is the only writer of the
production bug register.

## Since (2026-12-01 c)

- **P-XLANG U1, U1b and U2 are deployed.** Enumeration: `audits/p_xlang_20261201/ENUMERATION.md` (sol r1 and r2, cap
  reached).
  - Code: merge `4646465c4`, built from these commits:
    - `d7a8af0ad` (U1): the fork-chat refusal of `cross_languages` is deleted.
    - `284d8826f` (U1b): `"vision"` is added to `HTTPS_MODEL_TYPES`.
    - `a58b2f9e9` (U2): RC-139 fix in the vendored `dialog_service.py`; manifest lab change; rebase prompt L103.
  - Review: sol diff review r1 APPROVE, no findings.
  - Pins re-run by the lead on the merged checkout:
    - Go `TestForkRefusals`: ok.
    - Host `EndpointCheckTests` and `test_vendor`: 64 OK.
    - forktest on the RC-139 pin file: 98 passed.
  - Implementer mutations M1 to M4 each failed the intended pin. The lead did not re-run them.
  - Deploy record: `audits/p_xlang_20261201/deploy/README.md`.
    - Retrieval smoke 3/3; logs clean.
    - P4 and P5 stub e2e pass in stream and non-stream (`e2e/e2e_xlang.py`, `e2e/run1`).
    - The throwaway chat `p-xlang-e2e-stub-throwaway` is kept for re-runs.
- **RC-157 is deployed** in the same binary. Its runtime path was checked on MySQL: `/changes` on the token's root
  returns 91 unique entries in 0.01 s, and the root is not listed. RC-157 (A) and RC-139 (B) moved to DONE in
  the register tally (A 0, B 8, DONE 169).
- **RC-139:** the register lab line is added (`baa82d39e`, `0fbbc03fa`). The prod session was sent the one-line prod fix
  by SendMessage; it had not read it when this handover was written.
- The worktrees `ragflow_go-rc157` and `ragflow_go-xlang` are removed; their branches are merged.

## Next (lab)

1. **P-XLANG U3: the operator answered on 2026-12-02. Q1 "yes" (copy the keys). Q2 "make my LiteLLM gateway
   reachable".**
   - The plan is the enumeration section "U3 amendment: operator answers 2026-12-02", commit `642d986cc`:
     - **U3-N:** four forwarders on `.26`, `.34`, `.42` and `.50`. The LiteLLM forwarder targets
       `192.168.178.70:4000`. The lab LAN rows take `base_url` `http://litellm-gateway:4000/v1`.
     - **U3-D:** the six prod instances of tenant `18ae692a` and their models are copied, ids kept, with a backup and
       one transaction; keys are never printed.
   - Sol plan review r1 was started at the end of this session. Its findings file is
     `/tmp/claude-1000/-home-jo-rf-ragflow-go/4e951930-5913-479d-a536-792534ad1a83/scratchpad/u3_amend_review_r1.md`
     (scratchpad: it may be gone). If it is missing or incomplete, re-run the review: TIER regular, scoped to that
     section, with the four questions:
     - does the `base_url` rewrite hold on every reader path?
     - is the copy complete (legacy `tenant_llm` rows, tenant default-model columns)?
     - do the probes show each forwarder is single-destination and that the ingestor is blocked?
     - is it consistent with the L14 conventions?
     Apply its findings, then implement U3-N, then U3-D, then run the astra narrow pass on the compose and allow-list
     diff.
   - The lead assumed the LiteLLM key is copied too: without it the instances are unusable. The operator was told and
     has not objected.
   - Production `vllm:8000` (History and astro) was not covered by the answer. It stays an open P-DEPLOY gap.
   - The original U3 places 1-4 and 6 still apply:
     - a forwarder per host on a new /29 (candidates `172.31.250.24/29`, `.32/29`, `.40/29`; check with
       `docker network inspect`);
     - the api `extra_hosts` and the conf `answer.endpoints`;
     - the L14 amendment;
     - extended `l14_probes.sh` probes, with a gating TLS handshake per host and ingestor probes;
     - astra review, one narrow pass on the compose and allow-list diff.
2. Then, in go-live order: the P-PARSERS fork-lane slices, the RC-68 fix (P-SYNC, class B), P-RFCHAT, P-SYNC and
   P-DEPLOY. Touched upstream-rewritten files are recorded as WP17 rebase debt.
3. Open from the triage: RC-97 (UNSETTLED), RC-328, and the 15 stale register texts.

Waiting on others: the prod session's RC-357 merge commit, and its acknowledgement of RC-139.
