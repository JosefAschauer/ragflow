# Lab handover 2026-11-21 (b) → next lab session

Supersedes `handover_20261121a_lab_next.md`. Read this file, then the top ledger entry of
`docs/develop/go_migration_execution.md`. This session is the only writer of the production bug register.

## State

- **Branch:** `spike/go-qdrant-rc1` (not pushed).
- **Lab:**
  - api, ingestor and admin run Go `81d4eca3` (unchanged) with the vendor tree of merge `b20c44085` (manifest sha
    `260360a7b25e…`), recreated 2026-11-21 11:44Z. Go rollback `backups/ragflow_server.pre-kcpub-20261121T101908`;
    vendor rollback = revert `b20c44085` and recreate the three services.
  - Web runs `dist-4c098ae45` (rollback `dist-27ece5fab`).
- **Done this session:**
  - **RC-209 + RC-232a** vendored from fork `606afdaa5` and deployed (`audits/rc209_232a_vendor_20261121/`, rebase
    prompt L79). RC-232a is observed live on the stub chat (`quote:false` → `citations_off` in Stage-2). RC-209's
    `answer_tail` is not observable in the lab: the stub chat answers on the suppressed-stream path, and Go's OpenAI
    route refuses fork chats. Review F1 (Low: `answer_tail` can push a final near the 16 MiB `MAX_EVENT` cap over it)
    is recorded in L79, not fixed.
  - **Register:** RC-236 filed (prod, Low; invariant 162 bookmark anchoring misses paraphrased bookmarks) and corrected
    from the prod report (F2 basis confirmed; the operator decides between an RFC and F3). RC-209 and RC-232a lab
    status: deployed.
- **Evidence tools for the next vendor round:**
  - stub e2e: `rc209_232a_vendor_20261121/e2e_rc232a.py <outdir>` and `rc144_lab_port_20261118/e2e/e2e_rc144.py
    <outdir> after` (it reads `e3_chat_id` from the parent of `<outdir>`; copy it from the last deploy dir);
  - retrieval smoke: `w6_f2_gap_20261120/g9_smoke/smoke_retrieval.sh <out>`;
  - the sidecar suite takes about 70 minutes (`rc144_lab_port_20261118/run_sidecar_wt.sh <worktree> <outdir>`).
- **Go tests from a worktree:** run `docker/go-lab-test.sh` with `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm`
  and `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision`.
- **Lab dataset creation:** a plain `POST /api/v1/datasets` makes a fork-profile dataset. An upstream one needs
  `?dataset_kind=upstream`.
- **Worktrees that can be removed:** `/home/jo/rf/ragflow_go-rc209` (merged), `/home/jo/rf/ragflow_go-g9` (merged),
  `/home/jo/rf/ragflow_go-u3gaps` and `/home/jo/rf/ragflow_go-u2text`.

## Next units, in order

1. **RC-232b:** wait for the prod design (index-coverage signal), then port it.
2. **RC-236:** wait for the operator's choice (RFC or F3) and the prod fix, then port it.
3. **Register items open in the lab:**
   - RC-229 (srcset, Low);
   - RC-230 (stream rewrite residual, RC-209's R1, with prod);
   - RC-231 (zh labels, 87 keys; ask whether prod translates first);
   - RC-233 (Auto view, Low).

Deferred, unchanged:
- G4/G5 (GraphRAG unit, D6);
- G7 (F20 pipelines);
- G6 tag table (until tag-set admission);
- the dataset evaluation page;
- WP17 at the next upstream GA tag;
- RC-215.

Mythos: available again from 2026-11-21.
