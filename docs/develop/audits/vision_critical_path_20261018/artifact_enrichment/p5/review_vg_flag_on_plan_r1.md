# Review r1: VG flag-on plan (`p5/vg_flag_on_plan.md`)

Reviewer: codex gpt-6.1-sol (profile: default), plus in-model verification and additional findings (marked "in-model").
Tier: regular. Read-only. Tree at `59bece715`; Codex left the tree unchanged (`git status --short` identical).

## Impact checked

CodeGraph initialized (Codex used the `codegraph` CLI); the in-model pass read each cited span directly.

| Symbol | Callers / writers / readers checked |
|---|---|
| `startForkVisualGraphSweep` / `pass` / `dataset` / `deleteOffMarker` (`internal/ingestion/service/fork_visual_graph.go`) | started from `ingestion_service.go:294`; flag set at `:239` from `GetIngestorConfig().VisualGraphSweep` (startup only); first pass immediately at `:121`, then 30 s ticker |
| `visualGraphGateSQL` / `visualGraphOn` | reads `fork_dataset_profile.parser_config` only (`:188-194`, `:215-221`) |
| `dao.Due` / `ArmBuild` / `EndBuild` (`internal/dao/visual_graph_ledger.go`) | Due true with no build row (`:253-254`); retries count only on ended `""` or `failed` (`:330-335`) |
| `MarkVisualGraphDue` writers | `service/dataset/fork_routes.go:518` (dataset update, `VisualGraphKeysChanged`), `dao/ingestion_task.go:166` (delete of a COMPLETED ingestion task), `admin/user_delete.go:852`; `BumpPurgeToken` via `forkrun/purge.go:109` (only when a prior ledger exists, `runner.go:302-312`) and `service/dataset/crud.go:525` |
| `VisualGraphKeysChanged` / `visionParserConfigKeys` (`internal/forksettings`) | `visual_graph_enabled` is in `visualGraphParserConfigKeys` (`dataset.go:213`), not in `visionParserConfigKeys` (`parser_config.go:183-202`); update merges via `mergeParserConfig` (`dataset.go:276`) |
| `CollectionLock` / `IndexLockKey` | `fork_document.go:98-101` -> `forkindex_ragflow_<tenant>`, random uuid value per acquire, TTL 5 min |
| `VGLocks` (`forkrun/vg_lease.go:61`) | `forkvg_<kb>`, `RunLeaseTTL` 5 min |
| gateway `/vg-lease/*` (`forkindex/visualgraph.go:405-466`) | no acquire/release log; only failures recorded |
| `CallVisualGraph` -> `runProcess` | budget `VisualGraphBudget` 24 h + 1 min (`forkrun/sidecar.go:46`); child stderr sent to /dev/null (`vision_sidecar/canonical.py:490-492`) |
| `tools/golabegress/main.go` (jina-egress) | raw TCP pipe; logs only start, accept and dial errors |

Plan "Hard facts" verified correct: TCM-off via the API writes the marker and the sweep deletes it under `forkvg_<kb>` without
building; `visual_graph_enabled` is not a vision key; flag read at startup; lock key; no lease logging; log text "fork
visual-graph build ended" with `ended`; `VisualGraphMaxRetries` 3; `forkquery/route/datasets.go:85`. A first parse of a
fresh dataset writes no marker and no build row (no prior ledger -> no purge), and the throwaway is due by "no build row".
The ordering argument holds: with TCM off, TCM cannot build in unit 4.

## Findings

### F1 (Codex #1, severity adjusted to Medium)
- UNIT: 4, 5, 7 (hold-time evidence)
- VERDICT: FIX
- REASON: first-to-last positive sample is a lower bound, not an upper bound. For TCM, bracket with the last absent sample
  before and the first absent sample after (upper bound, +-30 s each side) and record the lock value (a random uuid per
  acquire, so a value change shows another holder). For the throwaway, "held a few seconds at most" cannot be shown at 30 s
  resolution: a short hold usually falls between samples. Also, unit 4 starts the monitor after the recreate while the
  first pass runs at once (`fork_visual_graph.go:121`); start the monitor before the recreate.
- EVIDENCE: plan:102, :115-116, :127; `fork_visual_graph.go:121`; `fork_document.go:98-101`.
- SCOPE: plan text of units 4, 5 and 7 (monitor start order, upper-bound rule, drop or reword the throwaway "few seconds" check).
- STATUS: VERIFIED.

### F2 (in-model)
- UNIT: 4 checks, 7 "0 image encodes"
- VERDICT: FIX
- REASON: the "Jina egress log" has no per-request data. `golabegress` is a raw TCP pipe that logs only start, accept and
  dial errors, so it cannot show "no image request" or count encodes by type. A1 used the `jina-hf-runtime` log
  ("Encoding texts" / "Encoding images" on `POST /embed` from the lab egress IP). That runtime is production's shared container:
  a read-only `docker logs` under `timeout` is allowed, and the lab egress source IP must be used to tell lab requests from
  production traffic. Its log driver has no rotation (json-file, no max-size), so the 16 h window is kept.
- EVIDENCE: `tools/golabegress/main.go:28,33,46,55,70` (the only log calls); `docker/compose.go-egress.yml:60-66`;
  `artifact_enrichment/acceptance/acceptance.md:77-78`.
- SCOPE: plan unit 4 checks and unit 7 "0 image encodes" source line.
- STATUS: VERIFIED.

### F3 (Codex #3 and in-model)
- UNIT: 7 (failure state), also 4
- VERDICT: FIX
- REASON: "ended: shutdown ... the next arm counts it" is wrong. `ArmBuild` counts only ended `""` (crash, lost lease)
  and `failed`; `shutdown`, `contended` and `superseded` do not count. A `failed` build writes `ended: failed` (progress -1);
  it is not "still armed". After a shutdown TCM stays due (the marker from step 7 is deleted only by a published success), so
  setting the flag again starts a full build from zero with no retry spent.
- EVIDENCE: `dao/visual_graph_ledger.go:330-335`; `fork_visual_graph.go:433-449`.
- SCOPE: plan unit 7 failure-state text.
- STATUS: VERIFIED.

### F4 (Codex #2, severity adjusted to Medium)
- UNIT: 7 ("no timed-out write lands after verify 0")
- VERDICT: FIX
- REASON: the cited pins bound the Go side only. P17 (`visualgraph_test.go:730`) checks wipe-after-failure with a completed
  upsert. B-F2 (`:1066`) checks that the fence wait and the forward deadline stay below the child's 60 s client timeout. Neither
  shows that Qdrant does not apply a request the client already gave up on after the wipe's verify. A single recount at
  +60 s is an observation at that instant, not a bound. Record the item as "client-side bound pinned; server-side late apply
  not evidenced (gap)", not as accepted.
- EVIDENCE: plan:135-137; `internal/ingestion/forkrun/visualgraph_test.go:730-741`, `:1066-1090`.
- SCOPE: plan unit 7 acceptance wording; unit 4 recount wording.
- STATUS: VERIFIED.

### F5 (Codex #4)
- UNIT: 3 (throwaway coverage)
- VERDICT: FIX
- REASON: the throwaway runs with GraphRAG off, so it has no KG entity rows. With `align_k` 8 the alignment step finds no
  entities and returns before any entity encode ("no text entities in the KG yet"). The throwaway therefore exercises the
  text-vision rail (`text_vision_budget`) but not TCM's entity-alignment encode path. Narrow the plan's claim ("so the
  `vision_model` paths run before the TCM build") to the text-vision rail. Running GraphRAG to fill entities would need the D6 OK.
- EVIDENCE: plan:79-80; `vision_sidecar/vendor/rag/visual_graph.py:965-968`, `:1142-1154`.
- SCOPE: plan unit 3 text; optionally an expected-progress check ("alignment: no text entities") in unit 4.
- STATUS: VERIFIED.

### F6 (in-model)
- UNIT: 4 expected
- VERDICT: FIX (Low)
- REASON: `marker_deleted` is never logged; `pass` logs only errors, `open_purge`, `exhausted` and `built`. The evidence for
  TCM's step is the `task` table: no `visual_graph_due` row and no `visual_graph` build row for TCM after the first pass.
- EVIDENCE: `fork_visual_graph.go:153-165`.
- SCOPE: plan unit 4 checks.
- STATUS: VERIFIED.

### F7 (in-model)
- UNIT: 3
- VERDICT: FIX (Low)
- REASON: `artifact_enrichment_enabled` is not set in unit 3. "As A1's vision phase" copies A1 phase B, which had
  `artifact_enrichment_enabled: true` (`a1_accept.sh:178`). That runs VLM enrichment rows, which the gate then waits for
  (`enriching`). State the value explicitly. If enrichment is on, name the VLM and its cost.
- EVIDENCE: plan:77-82; `acceptance/a1_accept.sh:30-31,178`; gate `fork_visual_graph.go:191-193`.
- SCOPE: plan unit 3.
- STATUS: VERIFIED (plan text); the intent is the operator's call.

### F8 (in-model)
- UNIT: 4, 7 (stop path)
- VERDICT: FIX (Low)
- REASON: the ingestor container uses Docker's default 10 s stop grace (no `stop_grace_period`). During the write window a
  stop runs `gateway.Stop` (up to `StopTimeout` 150 s, with in-flight forwards bounded near 55 s) and then the 10 s end write.
  A SIGKILL at 10 s leaves ended `""`, which is counted as a crash. The `forkvg_<kb>` and `forkindex_ragflow_<tenant>` keys then
  stay until their 5 min TTL. Stop with an explicit timeout (for example `--timeout 180`), or record both outcomes as possible.
- EVIDENCE: `docker inspect` StopTimeout `<nil>`; `fork_document.go:111` (StopTimeout 150 s); `fork_visual_graph.go:48`;
  `forkrun/visualgraph.go:206-213`.
- SCOPE: plan units 4 and 7 failure states.
- STATUS: SUSPECTED. The SIGTERM-to-shutdown timing of the ingestor's own handler was not traced.

### F9 (in-model)
- UNIT: 4, 7 (log scan)
- VERDICT: FIX (Low)
- REASON: the ingestor log rotates at 3 x 10 MB. Over a 16 h build, early lines (and any traceback) can rotate out before the
  final `byte drift|traceback|panic` scan. Capture `docker logs --since` periodically, or with the monitor.
- EVIDENCE: `docker inspect` ingestor LogConfig `max-file 3, max-size 10m`.
- SCOPE: plan unit 5 or 7.
- STATUS: VERIFIED (config); the actual log volume was not measured.

## Killed in verification
- Child stderr over the 64 KiB cap killing a long build (in-model hypothesis). Killed: `canonical.py:490-492` points fd 2 at /dev/null.

## Verdict
OK WITH FIXES. The ordering and the hard facts hold. The fixes are in the evidence sources and failure-state wording (F1-F4), the throwaway coverage claim (F5), and Low clarifications (F6-F9). None needs a code change.
