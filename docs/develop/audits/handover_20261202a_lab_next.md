# Lab handover 2026-12-02 (a) → next lab session

Supersedes `handover_20261201d_lab_next.md`. That handover's operator decision still holds: merge only on releases,
with WP17 at the next GA tag.

**Runtime:**
- api, ingestor and admin run Go `23c090b5`; the binary was not changed today.
- The api and admin were recreated at 2026-12-02 08:15Z for the U3 topology. The ingestor has been up since
  2026-12-01.
- Web is `dist-da41bb363`.
- This session is the only writer of the production bug register.

## Since (2026-12-01 d)

- **P-XLANG U3 is deployed and the P-XLANG package is complete.** The record is
  `audits/p_xlang_20261201/deploy/u3/README.md`, and the ledger entry is dated 2026-12-02.
  - **Plan:** sol r1 REVISE, then r2 APPROVE WITH CHANGES. Both rounds were applied and the review cap is reached.
  - **Operator R1 answer (2026-12-02):** "Copy the LiteLLM key".
  - **U3-N:**
    - four forwarders (x.ai, HF router, DashScope, LAN LiteLLM at `.26`, `.34`, `.42` and `.50`);
    - the api's networks, `extra_hosts` and `answer.endpoints` entries;
    - extended `l14_probes.sh` with a `--before` mode;
    - the L14 amendment in `go_lab_rebase_prompt.md`.
    - Review: astra APPROVE. Sol on the probe script: F1 to F4 applied.
    - Probes before and after the change: PASS.
  - **U3-D:**
    - 6 instances and 31 models copied from prod, with ids and keys kept;
    - the LiteLLM rows use `http://litellm-gateway:4000/v1`;
    - backup `ragflow-go-lab/backups/u3d-tenant_model-tables-20261202T082438Z.sql`.
  - **Conf backup:** `config_go/service_conf.go-lab.yaml.bak-20261202T081456Z-pre-u3`.
- **Register:**
  - RC-381 (Go sends the `___OpenAI-API` suffix) and RC-382 (Go `map[string]string` decode of `extra`), both class C.
  - RC-357 prod deploy recorded (prod merge `59397b03e`). The lab port stays class B in P-RC267: RC-267 step 4 together
    with the RC-357 settings code (D2, D3, D2a, D5).
- **Prod session:**
  - acknowledged RC-139 and queued the one-line prod fix;
  - was told about RC-357's register entry and about RC-381.

## Next (lab)

1. In go-live order:
   - the P-PARSERS fork-lane slices;
   - the RC-68 fix (P-SYNC, class B);
   - P-RFCHAT;
   - P-SYNC;
   - P-DEPLOY.

   Touched upstream-rewritten files are recorded as WP17 rebase debt.
2. P-RC267, class B: RC-266, RC-267, RC-332, RC-333, RC-342, RC-357, RC-376. Prod's RC-357 is now deployed and can be
   ported.
3. Open from the triage: RC-97 (UNSETTLED), RC-328, and the 15 stale register texts.
4. **P-DEPLOY gaps:**
   - production `vllm:8000` (History, astro) is not reachable from the lab;
   - a go-live deployment sets its own LiteLLM `base_url`.
5. Pointing the music, Tarot or History lab dialogs at the copied models is operator data work. Any completion on a paid
   host needs the operator's OK.

## Known limits

- `l14_probes.sh` expects all four U3 forwarders, so a single-destination rollback has to take that destination out of
  the script.
- The real-address probes cover the addresses `getent` returns at run time.

Waiting on others: the prod session's RC-139 prod fix (queued).
