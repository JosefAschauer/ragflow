# Lab handover 2026-11-21 (a) → next lab session

Supersedes `handover_20261120c_lab_next.md`. Read this file, then the top ledger entry of
`docs/develop/go_migration_execution.md`. This session is the only writer of the production bug register.

## State

- **Branch:** `spike/go-qdrant-rc1` (not pushed).
- **Lab:**
  - api, ingestor and admin run `81d4eca3` (G9 plus the knowledge_compile publisher fix). Rollback
    `backups/ragflow_server.pre-kcpub-20261121T101908`.
  - Web runs `dist-4c098ae45` (rollback `dist-27ece5fab`).
- **Done this session:**
  - **G9**, the enrichment stamp, was deployed (`audits/w6_f2_gap_20261120/g9_record.md`).
  - **knowledge_compile publisher** (operator OK): it is now installed once in `main` instead of by
    `NewDocumentService()`, and deployed (`audits/w6_f2_gap_20261120/kc_publisher/record.md`).
  - **Register:**
    - RC-232b: first corrected (prod report, fork `8250066a3`), then reproduced with quote on (fork `a56ebe43e`,
      Medium; prod is designing an index-coverage signal);
    - RC-235 is new (the fork web's stamp-based forever-poll; prod, Low).
- **Go tests from a worktree:** as before.
  - Run `docker/go-lab-test.sh` with `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm` and
    `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision`.
  - `NewDocumentService()` no longer touches the knowledge_compile publisher, so tests may call it freely.
- **Lab dataset creation:** a plain `POST /api/v1/datasets` makes a fork-profile dataset. An upstream one needs
  `?dataset_kind=upstream`.
- **Worktrees that can be removed:**
  - `/home/jo/rf/ragflow_go-g9` (merged);
  - `/home/jo/rf/ragflow_go-u3gaps` and `/home/jo/rf/ragflow_go-u2text` (from before).

## Next units, in order

1. **RC-209 lab port.** Vendor the `dialog_service.py` and `openai_api.py` hunks from fork `b3b6e1438`, plus both pin
   files. Follow the vendor procedure.
2. **RC-232a lab port** (fork `606afdaa5`, deployed in prod). Vendor the `dialog_service.py` and
   `answer_faithfulness.py` hunks, the three prompt files, `test_rc232a_quote_off_grounded.py` and the
   `test_dialog_service_final_answer.py` harness change. It can go into one vendor round with RC-209.
3. **RC-232b:** wait for the prod design (index-coverage signal), then port it.
4. **Register items open in the lab:**
   - RC-229 (srcset, Low);
   - RC-230 (stream rewrite residual, with prod);
   - RC-231 (zh labels, now 87 keys; ask whether prod translates first);
   - RC-233 (Auto view, Low).

Deferred, unchanged:
- G4/G5 (GraphRAG unit, D6);
- G7 (F20 pipelines);
- G6 tag table (until tag-set admission);
- the dataset evaluation page;
- WP17 at the next upstream GA tag;
- RC-215.

Mythos: available again from 2026-11-21.
