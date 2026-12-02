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
   - **Sol plan review r1: REVISE** (`p_xlang_20261201/review_u3_amend_r1.md`). The findings are not applied yet;
     apply them, then run r2, which is the last round. The review confirms:
     - every reader takes `extra.base_url`, so the rewrite holds;
     - the copy is complete: the lab tenant has no `tenant_llm` rows, and no lab consumer refers to the copied ids;
     - the subnets and compose conventions are clean.
   - Findings:
     - **R1 (High):** the LiteLLM instances' `api_key` is a prod key outside Q1. Get the operator's explicit OK, or copy
       those three rows without a key. The operator was told of the lead's assumption and has not answered yet.
     - **R2 (Medium):** each allow-list host is resolved when an answer worker starts (`canonical_bootstrap.py:104-112`).
       A conf entry without its `extra_hosts` mapping stops every answer worker from starting. The conf entry and
       `extra_hosts` must land in the same api recreate, and the rollback must remove both together.
     - **R3 (Medium):** "block every other port" cannot be built (about 262k probe arguments). Name a finite port set;
       `golabegress` listens on one port.
     - **R4 (Medium):** add block lines for the forwarders' uplink-side IPs (from the api and the ingestor), for the
       providers' real IPs from the api, and for other LAN hosts.
     - **R5:** run the TLS and `/health/liveliness` checks inside `ragflow-go-app-api-1`, by name.
     - **R6:** the L14 amendment must state the `base_url` exception for the LiteLLM rows (`go_lab_rebase_prompt.md:668`).
     - **R7:** say whether a network rollback also removes the data rows.
     - **R8:** the "Writers reached" label actually lists readers; fix the label and the list.
     - **R9:** copy the timestamp columns, or set them to now.
     - **R10 (pre-existing):** Go sends the `___OpenAI-API` model-name suffix; Python strips it
       (`base_model.go:576-579` vs `chat_model.py:1673`). Register it as a new RC; it is not a U3 fix.
   - Then implement U3-N, then U3-D, then run the astra narrow pass on the compose and allow-list diff.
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
