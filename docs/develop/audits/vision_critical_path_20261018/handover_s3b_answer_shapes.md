# Handover S3b: W2d deployed, S33 FAIL; next, enumerate the answer path's chunk reads (written 2026-10-24)

Read first: the repository `CLAUDE.md`/`AGENTS.md` and the MEMORY index (especially "Go-lab W2d deployed", "Fable
is expensive", "rc2 build.sh wipes native cache"). Then this file. Then `w2d/s33_evidence.md`, `w2c_audit.md`
§0-§4 (the method used for doc-meta) and `internal/forkquery/shapes.go` (the grammar, `leafSpec`s at :216-240).

## State at handover (main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, all local, unpushed)

- **W2d merged and deployed:** merge `ce330587b`, docs `472b33a71`, deploy evidence and ledger `379432bc1`. The lab
  api runs the W2d binary with one answer worker (`fork_sidecar.answer`, `log.level: info`). Backups are in
  `/home/jo/rf/ragflow-go-lab/backups/*20261024_pre_w2d`. Deploy checks pass: smoke 4/4, egress 3/337/0, logs clean.
- **S33 FAIL:** music turn on throwaway chat `4fd968f6552d4a44b20d842b8af51aa1` (stub, free) → HTTP 200 code 102
  `lab failure gateway_refusal` after about 26 s. The S27 pair is admitted. The gateway then refuses (`filter`) the
  section step's page-window scroll from `section_evidence.PageChunks.prefetch`: `doc_id` `match.value` plus
  `page_num_int` `match.any`. The captured body is in `w2d/s33_text_scrolls.json`. A second unadmitted shape is the
  continuation pull-in at `vision_pipeline.py:4281`. More may follow, because the first refusal ends the turn.
- **Consequence:** every fork chat turn that reaches the section step fails. Fork chats are not usable in the lab
  until the gateway admits these reads.
- **Lab data:** stub instance `3cd033fe…` and model `1cf6ecad…` were copied under tenant `18ae692a…` with dummy key
  `lab-chat-stub`. Keep them.

## Next steps, in order

1. **Enumeration audit (its own deliverable, no code).** List every Qdrant reader on the answer path that is not
   already a recorded query-mode shape. For each one record: the fork caller (vendored file:line), the request
   body, which `leafSpec`/checker would apply, and admit or refuse. Also record whether the reader's `except`
   would swallow a refusal (it can't: `GatewayRefused` is a `BaseException`), and the document scope (`Delegation.Documents` is nil
   for answer mode). Sources:
   - Static: `grep` the vendored `data_store.search`/`dataStore.search`/`get`/scroll callers reachable from
     `canonical_answer.py`'s route (section_evidence, vision_pipeline, search.py, dialog_service, generator).
   - Recorded bodies: run stub turns while capturing with the loopback sniffer. The method is in the evidence file
     and the memory; the script is the `sniff.py` pattern, using an `AF_PACKET` socket on `lo` in a
     `--network container:ragflow-go-app-api-1 --cap-drop ALL --cap-add NET_RAW` container. Because the first
     refusal stops the turn, use the W2c recording method instead (`w2c/record_doc_meta.py`: the real fork
     client in the lab image, `--network none`) to serialize every shape without a gateway. Alternatively, record
     through a scratch build whose gateway logs and admits; never deploy that build.
   - Cover TCM (vision, section step, visual graph) and music/Psychology (S33 path), streaming and not.
2. **Review the audit** (`codex-code-reviewer`, TIER complex), then a design for the grammar changes. These are new
   `leafSpec`s or checkers; the doc scope stays nil. Pins come from recorded bodies, one per shape-table cell,
   mutation-tested. A guard change lists every writer and reader it reaches.
3. **Implement, review (cap 2), merge, deploy** with the same procedure (`w2d/s33_evidence.md` §Deploy: none
   RUNNING, backups, `build.sh --go` on `build-rc2`, binary by rename, recreate api then admin, smoke, egress
   probes). Re-run S33 on chat `4fd968f6…`, then a `stream: true` turn. A paid TCM turn needs the operator's OK.
4. Small items, which can go with step 3: the turn log's `retire` on gateway refusal (`chat_fork_stream.go:100`
   returns before :117); log failed or refused turns at Warn so they show at the upstream default level.
5. Then end S3 with `handover_s4_citations.md`.

## Rules that bit in this phase

- Upstream's log default is `warn`: Info evidence is invisible unless `log.level: info` is set.
- The answer worker retires after a refusal; wait for the next `fork worker ready` (about 24 s) before re-running.
- The gateway port changes on every api start; read it from the `fork answer workers started` log line.
- No passwordless sudo on the host; capture from a container in the api's network namespace.
- Fable only as an advisor (operator 2026-10-24); reviews stay on the codex tiers.
- `docker logs` goes through `rtk proxy`; bound every wait; no ingestion RUNNING before any api, sidecar or binary
  change.
