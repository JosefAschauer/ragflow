# VG flag-on test: plan (2026-11-06, r1 fixes applied)

Review r1 (sol): OK WITH FIXES, `review_vg_flag_on_plan_r1.md`. F1-F9 are folded in below and marked.

Handover R70 item 3. The operator's order: a one-document throwaway dataset first, then TCM. §4 acceptance runs on
the TCM build. Nothing below is executed until this plan has had its sol review.

## Hard facts (read-only checks in this session, lab at `59bece715`, binary `600c84d0`)

- **Flag:** `ingestor.visual_graph_sweep` is absent from `/home/jo/rf/config_go/service_conf.go-lab.yaml`, so it is
  off (`ingestor_config.go:115`, read at `:140-145` when the config loads). The ingestor reads it at startup only,
  so a change needs the ingestor recreated.
- **Which datasets would build:** the sweep reads `fork_dataset_profile.parser_config`, not `knowledgebase`
  (`fork_visual_graph.go` `visualGraphGateSQL`). Of the 27 profiles, only TCM (`415b04a62bad11f1b4cf95d41b044d0b`,
  tenant `18ae692a25c011f0b40b0242ac140007`) has `visual_graph_enabled: true`. The others are `false` or NULL, so
  they end in the `off` or `gone` step.
- **TCM is due at once:** the `task` table has no VG row (33 rows, all `task_type = ''`). `dao.Due` returns true when
  there is no build row (`visual_graph_ledger.go:253-254`). With the flag on, the first pass at ingestor start
  arms TCM's build.
- **Ordering:** one goroutine runs one build at a time, in `kb_id` order. The throwaway's id is random, so it is
  not possible to say whether it sorts before or after TCM. "Set the flag after the throwaway build" is circular,
  because only the flag starts a build. TCM therefore has to be off for the throwaway step.
- **TCM's build keys:** vision on, `graphrag.use_graphrag: true`, `visual_graph_align_k` 8,
  `visual_graph_text_vision_budget` 2000, `knn_k` unset. Both of the first two settings need the vision retrieval
  model (`visual_graph.py`, `align_k > 0`, `text_vision_budget > 0`).
- **No chat LLM in the build:** `run_visual_graph_for_kb` calls the embedding model (Jina text encodes for entities
  and the text-vision edges) and reads `visual_graph_harvest`, which TCM leaves unset. It calls no chat model, so
  the D6 rule (no paid public-LLM graph building without the operator's OK) does not block the build. Jina encodes
  in the lab are allowed (memory "lab ingest encodes OK").
- **Write window:** the sidecar computes for hours outside any lock, then takes the build lock for the
  delete-then-insert (`visual_graph.py` "Built OUTSIDE the lease"). In Go that lock is `CollectionLock`, the
  tenant's index lock `forkindex_ragflow_<tenant>` (`sidecar.go:106,112`, `visualgraph.go:171`). While it is held,
  every index call in the tenant waits. TCM's current graph stays readable until the delete.
- **Lease and logs:** the build lease is `forkvg_<kb>` (`vg_lease.go:61`). The gateway does not log vg-lease
  acquire or release (`forkindex/visualgraph.go:405-466`). The sweep logs one line per build end: "fork
  visual-graph build ended", with `ended`. `VisualGraphMaxRetries` is 3 (`visual_graph_ledger.go:37`).
- **Throwaway inputs:** A1's tenant `ingest-check` (`b6d5c4fe0e4445399d07b8102c27d857`) and its `create_ds` / upload
  / `wait_task` helpers (`artifact_enrichment/acceptance/a1_accept.sh`). The 24-page TCM PDF excerpt is not in that
  session's scratchpad (`stux_p138-161.pdf` is missing). `cut.py` re-cuts it from the TCM source.
- **No ingestion is running:** `ingestion_task` holds COMPLETED 134, FAILED 11, STOPPED 2.

## Open question for the operator (blocks step 7 only)

"Then one TCM document" can be read two ways:

- **(a) Recommended:** no TCM parse. Turning VG back on for TCM marks it due, and the dataset-wide build (about
  16 h) is the TCM step. The acceptance counts (314,126 / 317,399) only make sense for a whole-dataset build.
- **(b)** Parse or re-parse one TCM document first. TCM has `graphrag.use_graphrag: true`. If the lab's parse path
  runs GraphRAG with a paid model, that breaks D6 without an explicit OK. A COMPLETED parse also makes the dataset
  due, so the build is still dataset-wide.

Steps 1-6 do not depend on the answer.

## Units

Each unit has one job and a failure state. A unit that fails stops the sequence. The state left behind is
described in the unit.

### 1. Backup and preflight
- **Job:**
  - Copy the config to `ragflow-go-lab/backups/service_conf.go-lab.yaml.20261106_pre_vgflag`.
  - Record the TCM `vg1` count by family (the method of the golden check).
  - Record TCM's `fork_dataset_profile` and `knowledgebase` `parser_config`.
  - Confirm that no ingestion task is active and that `forkvg_*` / `forkindex_ragflow_*` keys are absent in Kvrocks.
- **Failure state:** an active task or a held lock means wait. Nothing has changed yet.

### 2. TCM VG off
- **Job:** set `visual_graph_enabled: false` on TCM through the dataset update API. The API writes both tables and
  runs admission; SQL would bypass the marker writer. The token is a temporary API token in TCM's tenant, removed in
  step 8. Read the profile row back.
- **Expected:** the profile reads `false`. Marker writer (c) writes a VG due marker for TCM, because
  `visual_graph_enabled` is a build key. No vision re-run: `visual_graph_enabled` is not in
  `visionParserConfigKeys`. Retrieval on TCM stops adding VG neighbours (`forkquery/route/datasets.go:85`) until
  step 7, which is lab only.
- **Failure state:** the API refuses, or the row does not read `false`. Stop; nothing else has changed.

### 3. Throwaway dataset, parsed with the flag still off
- **Job:**
  - `create_ds` in `ingest-check` with A1's NOLLM block (GraphRAG, RAPTOR, TOC and keywords off).
  - Vision on with jina-v4, as A1's vision phase; `artifact_enrichment_enabled: false` set explicitly, so no VLM
    enrichment row holds the gate (r1 F7).
  - `visual_graph_enabled: true`, `align_k` 8, `text_vision_budget` 2000. With GraphRAG off the dataset has no KG
    entities, so alignment returns before any entity encode: the throwaway exercises the text-vision path with the
    vision model, not entity alignment (`visual_graph.py:965-968,1142-1154`, r1 F5). Entity alignment would need
    GraphRAG, which needs the D6 OK; TCM is its first live run.
  - Upload the PDF excerpt, parse it, and wait until the `ingestion_task` is terminal and no enrichment row or S6
    marker of the dataset is open. These are the gate's `parsing`, `enriching` and `backfilling` steps.
- **Expected:** COMPLETED, vision points in the dataset's per-KB collection, and no VG task row yet.
- **Failure state:** a failed parse is a parse defect. Root-cause it per the ingestion-failure rule; the flag stays
  off.

### 4. Flag on, throwaway build
- **Job:**
  - Start the monitor (unit 5) first: the first pass runs as soon as the ingestor starts (`fork_visual_graph.go:121`,
    r1 F1).
  - Add `visual_graph_sweep: true` under `ingestor:`.
  - Recreate the ingestor and check the config inside the container.
  - Wait for "fork visual-graph build ended" for the throwaway's `kb_id`.
- **Expected:**
  - TCM: the first pass deletes TCM's marker under its lease, and no build runs. `marker_deleted` is not logged, so
    the check is the `task` table: no `visual_graph_due` and no `visual_graph` row for TCM (r1 F6).
  - Throwaway: `ended: success`, a build row with `built_through_ms` set, and `vg1` rows in its collection.
  - The other datasets: `off` or `gone`.
- **Checks:**
  - `vg1` counts by family for the throwaway;
  - one retrieval on the throwaway (HTTP 200);
  - the `jina-hf-runtime` log over the build window (`docker logs --since/--until` under `timeout`, `POST /embed`
    lines from the lab egress source IP) holds 0 "Encoding images". The egress container is a TCP pipe and logs no
    requests (r1 F2);
  - the log scan (`byte drift|traceback|panic`);
  - the monitor's samples of the tenant lock and its value, recorded. A hold shorter than the 30 s sampling cannot be
    shown; no bound is claimed for the throwaway (r1 F1).
- **Failure state:** `failed`, `superseded`, `contended` or `exhausted`. Remove the flag, recreate the ingestor,
  leave TCM off, and hand back with the build row, the log lines and the monitor file. A `failed` build with
  mutations must show `vg1` = 0 after the wipe. Recount after 60 s to cover a late write (the fork client's 60 s
  timeout).

### 5. Monitor (runs from unit 4 to the end of unit 7)
- **Job:** a background, read-only shell loop every 30 s, bounded at 20 h. It appends to
  `p5/vg_flag_on/monitor.tsv`:
  - time;
  - `forkvg_<kb>` and `forkindex_ragflow_<tenant>` (exists, TTL, value) for the dataset being built;
  - the build row (`retry_count`, `progress`, `chunk_ids`);
  - the `vg1` count of the collection.
  - Every 30 min, `docker logs --since` of the ingestor appended to `p5/vg_flag_on/ingestor_*.log`, because its log
    rotates at 3 × 10 MB and early lines would be gone by the end of a 16 h build (r1 F9).
- **Purpose:** this is the evidence source for the §4 hold time. Nothing in the code logs it. The resolution is
  30 s.
- **Failure state:** the loop dies. The build is unaffected, but the hold time has no evidence; record that as a gap.

### 6. Checkpoint (operator)
Report the throwaway's results and ask for the answer to the open question. Step 7 starts a build of about 16 h, so
it does not start without that answer.

### 7. TCM build
- **Job:** set TCM `visual_graph_enabled: true` through the API. Under (b), parse the one document first. The marker
  makes TCM due, and the next pass (within 30 s) arms the build.
- **§4 acceptance, the claim behind each number:**
  - **Hold ≤ 1 h:** the monitor's `forkindex_ragflow_18ae…` key. The upper bound is the span between the last
    absent sample before the hold and the first absent sample after it, with one lock value (a uuid per acquire)
    throughout and no parse in the tenant during the window (r1 F1). Claim: the dataset-wide write window blocks the
    tenant's indexing for at most an hour.
  - **0 image encodes:** the `jina-hf-runtime` log over the whole build ("Encoding texts" / "Encoding images" on
    `POST /embed` from the lab egress source IP). That container has no log rotation. Claim: the build reuses
    the stored vectors and encodes text only. The text encode count is recorded; there is no target for it.
  - **Counts by family:** `vg1` by family after success, against the step 1 count (314,126) and production's
    317,399. Claim: the lab build reproduces the imported graph. Any delta is explained from the lab-only data
    difference before it is accepted.
  - **No timed-out write lands after `verify 0`: recorded as a gap, not accepted (r1 F4).** A success run never
    reaches the wipe. The P17 and B-F2 pins (`visualgraph_test.go:730,1066`) cover only the Go side: the forward
    deadline (55 s) stays under the fork client's 60 s. Nothing shows that Qdrant does not apply a write after the
    client gave up. If a run fails with mutations, the +60 s recount is recorded as an observation, not as proof.
  - **Retrieval:** a TCM smoke returns HTTP 200 with 30 chunks and VG neighbours, plus the log scan over the
    periodic log captures (unit 5).
- **Failure state:**
  - `failed` writes `ended: failed`; a crash or lost lease leaves `ended` empty. Only those two count at the next arm
    (`visual_graph_ledger.go:330-335`); at 3 counted attempts the row is `exhausted` until new evidence (r1 F3).
  - To stop a running build: remove the flag and recreate the ingestor with `docker compose up -d --force-recreate
    --timeout 180` or a stop with `-t 180`; Docker's default 10 s grace can kill the ingestor before its shutdown
    write, which leaves `ended` empty (counted, locks held to their 5 min TTL) (r1 F8). A clean stop writes
    `ended: shutdown`, which does not count; TCM stays due and the next flag-on restarts the build from zero.
    The same `--timeout 180` applies to every ingestor recreate in units 4 and 8.
  - If the build has not ended when the monitor's 20 h bound runs out, it is reported as overrun, not as done.

### 8. Cleanup and record
- **Job:**
  - Delete the throwaway dataset; P5's path then removes its `vg1` rows. Verify 0.
  - Delete the temporary tokens.
  - Leave the flag on or off as the operator decides.
  - Add a ledger checkpoint and a handover with the monitor file and the evidence under `p5/vg_flag_on/`.
- **Failure state:** a dataset delete whose post-commit wipe fails (recorded gap R2-3). Count it, and delete the
  orphaned rows by hand with the documented filter.
