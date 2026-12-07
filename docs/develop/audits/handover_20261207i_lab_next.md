# Lab handover 2026-12-07i → next lab session

Supersedes `handover_20261207h_lab_next.md`. Its items 1 and 2 carry forward unchanged. The binding facts of 07h,
07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m stay binding in full.

## Done this session: U8 enumeration

- `prc267_go_plan_20261205/u8_enum.md`, commit `fef598f8d` on `prc267/go` (worktree
  `/home/jo/rf/ragflow_go-prc267u0`, not pushed). A read-only explorer wrote it at `5b079e042`. It has not been
  reviewed.
- The lead re-read these claims in the code at `5b079e042`:
  - **One commit point.** The row transaction is `fork_routes.go:524-730`. After the commit, in order:
    - the syncer publish (`:744`);
    - the PageRank store write (`:745-749`). On an error it returns `CodeServerError` and does not write
      `kb.Pagerank` back;
    - `forkDatasetResponse` (`:750`).
  - **No production caller of `SetVisionQuantization`** (`qdrant/vision.go:190`). Only tests and the qdrant
    `COVERAGE.md` name it. The route's `forkVisionStore` interface has only `CountVisionPoints`.
  - **`visionRunKeys`** (`fork_vision_settings.go:97`) still lists `vision_quantization`, with the null refusal
    (Binding 5).
- Explorer claims the lead did not check, which the design must confirm before relying on them:
  - Go has no strict reader: no "unknown-collection-level" and no "mismatch" state, and `SetVisionQuantization` makes
    an Inspect pre-check and returns early.
  - Prod answers `(False, text)` as code 102. Go's PageRank failure answers 500.
  - The tenant lock is held through PageRank only on the vision path.
  - Its "INFERRED" items: the retry skip outcome, and prod's stale 2-key assertion at `test_canonical_plan.py:973`.

## Facts settled from the prod port source (vendored, read by the lead)

Sources:

- `vision_sidecar/vendor/api/db/services/vision_quantization_converge.py` (the whole file);
- `vision_sidecar/vendor/api/apps/services/dataset_api_service.py`: `_save_then_submit_converge` `:808`,
  `_converge_failure_text` `:830`, `_converge_response_text` `:837`, `_post_commit_result`, and the PageRank
  write-back `:1090-1105`;
- `vision_sidecar/vendor/rag/utils/qdrant_conn.py`: `set_vision_quantization` `:1206`, `vision_quantization_state`
  `:1246`;
- the prod design records, readable but never changed: `/home/jo/rf/ragflow_p1/docs/develop/audits/
  prodbug_round4_20261025/rc357_{design_20261130,enumeration_20261130,impl_plan_20261201,impl_ledger_20261201}.md`.

What the source says:

- **Target.** The converge re-reads the row on every pass. It uses an autocommit read outside any transaction, and a
  read inside a transaction is refused. It does not use the request's value.
  - Row gone → CONVERGED.
  - `enable_vision_rag` falsy → CONVERGED. The vision filter sits inside the converge, and the submit runs after
    every committed save (rows ≥ 1, no refusal).
- **Collection.** Only the row's current generation (`vision_index_name(tenant, kb, generation=row gen)`), using the
  owner tenant. It never names the legacy collection or an old generation.
  - Absent (404) → CONVERGED. Equal → CONVERGED.
  - `unknown-collection-level` → UNKNOWN, with no write.
  - A read error → UNKNOWN.
- **Stall rule.** A pass is new when its `(generation, mode)` differs from the previous pass's.
  - A non-new pass that still finds a difference gets one more write.
  - A second non-new pass in a row ends UNCONVERGED.
  - There is no iteration cap.
  - A write error is logged, and the next pass reads again.
- **Concurrency.** The converge runs in a long-lived pool of 4, after the commit and outside any lock.
  - The route waits up to 10 s from the submit and never cancels it. A converge that misses the deadline keeps
    running and logs its end state.
  - Any end state other than CONVERGED is logged at ERROR.
  - The converge never raises: an unexpected error ends UNKNOWN.
- **Texts (D3)** go in the error message, `(False, text)`. A failure that already has a message keeps it first and
  appends the converge text. The three texts:
  - missed deadline: "…was not confirmed within 10 s and continues in the background."
  - failure: "The settings were saved, but … could not be confirmed as '<mode>' (<reason>)." followed by
    " Save again to apply it." unless the read was collection-level;
  - a submit error uses the same failure text.
- **Strict reader.**
  - One `get_collection` call; only a 404 counts as absent.
  - Per vector (`vision_dense`, `vision_late`), the vector's own config is used. If it has none and a collection-level
    config exists → `unknown-collection-level`.
  - `on_disk` (null read as false) must equal `mode != none`.
  - A missing vector, an unknown config, or two vectors that disagree → `mismatch`.
- **Writer.** One `update_collection` with a `vectors_config` diff for both vectors, `on_disk = mode != none`, and
  Disabled for `none`. No pre-check and no retry; a 404 propagates.
- **PageRank (F-E).** The store write runs after the save.
  - On a store error, or a `False` result, prod writes `kb.pagerank` back to the old value and answers "PageRank N
    was not applied to the dataset's chunks (<error>); the other settings were saved. Retry.", passed through
    `_post_commit_result`.
  - The upstream `UpdateDataset` and the shared helper stay unchanged (PLAN D6, neon r3 F4).

## Next (lab)

1. **U8 design (`u8_design.md`).** Lead plus a Fable planner (hard design: a state machine and a background worker).
   - Scope comes from PLAN D6, the §3 and §4 U8 rows, and §7 C4: the RC-377 suffix is already in U7, so U8 keeps
     only the committed-save texts and the PageRank port.
   - Brief it with the hard facts above and `u8_enum.md`.
   - The design must decide:
     - the Go goroutine and context lifetime (prod's pool never cancels; U6 already uses `WithoutCancel` at
       `crud.go:775`);
     - where the converge runs relative to the tenant lock;
     - the response code for D3 texts (Go `forkRefusal` against prod's 102). Treat it as a wire contract: a golden,
       not retyped strings;
     - Binding 5 (`visionRunKeys` versus prod `VISION_DATASET_DEFAULTED_KEYS`, `vision_rag.py:393`), and whether
       any golden or digest moves;
     - `SetVisionQuantization`'s pre-check and early return (prod has neither);
     - the inversion of B13 and B20 (`fork_vision_settings_test.go:760`,
       `fork_vision_settings_integration_test.go:202-226`).
   - After the design: one sol pass on it, then the implementer, the sol diff review, and the astra pass (PLAN §6:
     U8 is on the astra list).
   - Integration cells use `qdrant-go` by its container IP; `localhost:6333` is prod.
2. 07h items 1 and 2 are unchanged: the operator's relay decision, and the RC-541/542/544 register wording on the
   next touch of the register.
3. Then U9 (its design takes up RC-544 and R4's lock survey), U10, U12 → U11b → U11.

## Facts learned this session

- The enumeration explorer reported that `TestUpdateForkDatasetVisionStoreSteps` no longer exists at `5b079e042`. The
  U7 R9 table describes rows that were renamed or moved; locate them by content, not by name.
