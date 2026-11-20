# Lab handover 2026-11-20 (c) → next lab session

Supersedes `handover_20261120b_lab_next.md`. Read this file, then the top ledger entry of
`docs/develop/go_migration_execution.md`. This session is the only writer of the production bug register.

## State

- **Branch:** `spike/go-qdrant-rc1` (not pushed).
- **Lab web:** `dist-27ece5fab` (rollback `dist-8a3b1fb93`). No Go binary, sidecar or app-container change this
  session.
- **Done this session:**
  - W6 f2 **U3, the corpus gaps page**, deployed (`audits/w6_f2_gap_20261120/u3_record.md`).
  - Register: RC-209 live smoke PASS (prod). New entries:
    - RC-232: with references off, an answer ends in an ascending `[ID:n]` run. Prod, not investigated; the prod
      session owns the investigation.
    - RC-233: the Auto coverage view shows the newest run of any map. Prod and lab, Low.
  - RC-231's lab scope grew by the page's 25 keys.
- **Reviewers:**
  - Regular tier: gpt-6.2-sol through the Codex app binary, via the agent (`.claude/agents/codex-code-reviewer.md`).
  - Complex tier: gpt-6-astra, as used for U3's single wire pass.
- **Go tests from a worktree:** run `docker/go-lab-test.sh` with `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm`
  and `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision`. The worktree needs the empty mount points `.cache/`,
  `internal/binding/cpp/cmake-build-release/` and `deps/cl100k_base.tiktoken` (all gitignored). The source is mounted
  read-only; to write a golden, add a writable testdata mount through `BUILDER_EXTRA`.
- **Worktrees that can be removed:**
  - `/home/jo/rf/ragflow_go-u3gaps` (branch `lab/w6f2-u3`, merged; `web/node_modules` is a symlink);
  - `/home/jo/rf/ragflow_go-u2text`.

## Next units, in order

1. **U3 live probe (needs the operator's OK).** One coverage run on the `music` dataset (`fb3d6b9e…`) with map `music`.
   - Cost: retrieval embedding calls only, no LLM.
   - It writes one eval-store entry `eval_runs/<music id>/…`. The store is empty today; list it again right before the
     run, and remove the entry afterwards.
   - Check that the page goes running → done and that the counts sum to `total`.
   - Without the OK, use a throwaway instead (design §Deploy and smoke).
2. **G9 enrichment stamp.** The lab document list does not answer `artifact_enrichment_version`. The unit needs the Go
   list field (`DocumentListItem`, `mapDocumentListItem`, `projectForkDocumentList`) and the web stamp (fork
   `parsing-card.tsx:47`, `parsing-status-cell.tsx:113`). Design first.
3. **RC-209 lab port.** Vendor the `dialog_service.py` and `openai_api.py` hunks from fork `b3b6e1438`, plus both pin
   files. Follow the vendor procedure.
4. **RC-232a lab port** (fork `606afdaa5`, fixed in prod code, not live). Vendor the `dialog_service.py` and
   `answer_faithfulness.py` hunks, the three prompt files, `test_rc232a_quote_off_grounded.py` and the
   `test_dialog_service_final_answer.py` harness change. It can go into one vendor round with RC-209.
5. **Register items open in the lab:**
   - RC-229 (srcset, Low);
   - RC-230 (stream rewrite residual, with prod);
   - RC-231 (zh labels; ask whether prod translates first);
   - RC-233 (Auto view, Low).

Deferred, unchanged:
- G4/G5 (GraphRAG unit, D6);
- G7 (F20 pipelines);
- G6 tag table (until tag-set admission);
- the dataset evaluation page (the Go routes exist, there is no web page);
- WP17 at the next upstream GA tag;
- RC-215.

Mythos: nothing before 2026-11-21.
