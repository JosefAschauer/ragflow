# RC-68 R1 enumeration: census-used connectors (lab, 2026-12-14)

This is the enumeration only. It contains no code. The next step is a cell table (design) after review.
Tree: `/home/jo/rf/ragflow_go`, HEAD `0c069a697c`. Production was read only (source, plus one SELECT through
`vision_sidecar/harness/q1e_prod_ro.sh`).

## Why this unit (ranking of the open B list)

| Item | Route census-used? | Route deployed in the lab? | Next deliverable | Verdict |
|---|---|---|---|---|
| RC-68 | Yes. Prod census Q7 (`audits/readiness_20261107/prod_usage_census.md:122-131`): 5 WebDAV poll connectors and 1 Google Drive connector, 9 dataset links, 6 with auto_parse | No. `docker/compose.go-app.yml` has api, ingestor and admin, but no syncer. P-SYNC deploys it | This enumeration | **Picked**, narrowed to WebDAV and Google Drive |
| RC-383 | Yes. 869 naive Docling PDFs in tenant `18ae692a` | Yes, refused by name `docling_fallback` | The T-OCR enumeration | **Blocked.** The lab has no MinerU endpoint: no container, and only commented-out `MINERU_*` lines in `docker/.env:463-468`. Prod's `mineru-from-env` server is a production service. Reach is unchanged since 12-02 (SELECT 2026-12-14: 766 never parsed, 106 done, 1 failed, 0 rejection traces). Operator question below |
| RC-411 | No. Go DeepDOC has no census use, by the same reasoning that settled RC-418/424/428 as C (`audits/p_parsers_20261202/rc411_enum/ENUMERATION.md`, "Classes") | — | A larger real-producer census (measurement only) | Last |

## Facts (read on HEAD)

### Runner semantics, which every fix option depends on
- A `NextBatch` error that is not EOF ends the run before `CompleteSync`. The checkpoint of the batches already
  committed is kept (`internal/syncer/sync_runner.go:144-165`).
- A per-document error inside `processDocument` (`sync_runner.go:431-476`) covers resolve, fetch through `Fetcher`
  (`:453-464`) and the sink upsert. `processDocuments` records the first such error and goes on (`:378-384`).
  - The batch's other documents are still upserted.
  - The run then fails, `CompleteSync` is skipped and the window holds.
  - The task goes through `HandleTransientFailure` (`internal/dao/sync_task.go:363-411`), which retries and then
    sets FAIL.
  - The next window starts from the last DONE row.
- `CompleteSyncTask` (`dao/sync_task.go:414-440`) writes `poll_range_end` and schedules the next task from it.
  Nothing on the sync path writes `stats.ErrorCount`.
- The fingerprint skip comes before the fetch (`sync_runner.go:449-451`). It compares
  `SourceDocument.Fingerprint` with the stored one.

### WebDAV (`internal/syncer/connector/webdav.go`)
- **W1, the defect:** `OpenSync` downloads every in-window file up front, at `:212-215`. A download error (transport,
  non-200, oversize at `:440-466`) is followed by `continue`, so the file is dropped and the window then advances past
  it. It comes back only when its modified time moves past the new window start, or on a full reindex. This is RC-68's
  own example. Prod has the same swallow (`ragflow_p1 common/data_source/webdav_connector.py:356-357`
  logs it and goes on; `increase_docs` advances the window, `api/db/services/connector_service.py:515-521`).
  Prod moves the window to the newest `doc_updated_at` among the delivered batches
  (`rag/svr/sync_data_source.py:283-291`). So a failed file is lost there only when a newer file was delivered (Terra
  r1 F4). Go moves it to the window end.
- **W1-resume (Terra r1 F8):** `applyResume` searches only the files that downloaded, so an anchor whose download
  fails raises `ErrSyncResumeInvalid` and the restart loop.
- **W2:** an empty body is dropped by the same `continue`. The listing gives `hasSize` and `size`
  (`:568-573`), and `:209` requires `hasSize`.
  - An empty body with `size > 0` is a truncated download, so it is an error.
  - An empty body with `size == 0` is an empty file. The skip is legitimate and matches prod
    (`webdav_connector.py:305-307`).
- **W3, not a defect:** a file with no modified time takes the window end (`:203-205`), so it is in every window.
  The fingerprint is content-based (`contentFingerprint(blob)`, `:252`), so the upsert is skipped. The only cost is a
  re-download on every run. Prod does the same (`modified = now`).
- Listing errors propagate (`:187-189`, `:383-386`, `:401-403`). `parseWebDAVMultistatus` drops an href it cannot
  resolve (`:560-563`). That is a malformed-server case, not a transient failure. It is recorded and not in scope.
- The prune path (`OpenPrune`, `:228-242`) does not download. It is not affected.

### Google Drive (`internal/syncer/connector/google_drive.go`)
- **G1, fetch: no defect.** Blobs are fetched lazily through `Fetcher.Fetch` (`:189`, `:706`), so a fetch error is a
  per-document error in `processDocument`. The window holds and the other documents are delivered. The WP17 U14 table
  (`audits/wp17_merge_plan_v110_20261207/inputs/u14/rc68_connectors.md`) marked google_drive "c" without reading
  NextBatch. That is correct for the fetch path only.
- **G2, scope listing:** a 403 or 404 from `listFilePageWithRetry` skips the whole scope
  (`nextDocumentPage`, `:637-642`). A 403 or 404 on a folder's child list drops the subfolders (`finishScope`,
  `:676-681`). The run completes and the window advances.
  - Prod's listings return empty on a 403 or 404 when `continue_on_404_or_403` is True
    (`ragflow_p1 common/data_source/google_util/util.py:140-144`).
  - The flag is True for the folder and shared-drive listings (`file_retrieval.py:65`, `:101`, `:211`, `:230`).
    Go's skip matches prod there.
  - The flag is False for my-drive and OAuth (`:295`, `:337`). There prod raises and Go skips the scope: a
    divergence, recorded, not fixed in R1.
  - (Terra r1 F2 corrected the earlier citation `doc_conversion.py:551-563`, which is the per-file retrieval
    fallback.)
  - A permanent permission change is intended behaviour. It becomes a defect only when a **transient** error is
    classified as a permission error. See G3.
- **G2-prune:** prune `nextSlimPage` (`:935`) and prune `finishScope` (`:967`) use the same classifier. A skipped scope
  drops out of the retain set, and `DeleteStale` deletes its documents (`prune_runner.go:71-97`,
  `sync_prune_service.go:55-69`). Prune runs only with `sync_deleted_files` (`scheduler.go:269-273`).
  - Census (read-only SELECT, 2026-12-14): the Drive connector has `false`; the five WebDAV connectors have NULL ×4
    and `false` ×1. Not reached in census use today.
- **Intended filters (not swallows; Terra r1 F12):** extension, missing size, size threshold, folders, images without
  `allow_images`, and documents already seen or resumed.
- **G3, new defect (RC-745):** `isGoogleRateLimited` (`internal/syncer/connector/gmail.go:843-863`) parses the error
  reasons, but its `switch` has an empty case body (`:857-861`), so the loop never returns true.
  - The substring test (`:854`) covers only `rateLimitExceeded`, `userRateLimitExceeded` and `quotaExceeded`.
  - A 403 whose body carries only `dailyLimitExceeded` or status `RESOURCE_EXHAUSTED` is therefore not rate-limited.
  - `isGooglePermissionDeniedOrNotFound` (`:833-841`) then reads it as permission denied.
  - Effects:
    - Drive: no retry (`listFilePageWithRetry` retries only on rate limits, `:379`), and the whole scope is skipped
      (G2's branch), so the window advances past every file in it.
    - Drive folder children: `listFolderIDs` has no retry at all, so the subfolders are dropped.
    - Drive prune: the scope's documents are deleted (G2-prune). This is data loss, not a held window. It is not
      reached by the census connectors.
    - Gmail: the thread is skipped (`gmail.go:381-386`; Gmail is not census-used).
  - Google documents a 403 `dailyLimitExceeded` body that contains none of the three substrings (Terra r1 F10).
    A real 403 that carries `RESOURCE_EXHAUSTED` is suspected only.
  - Upstream-authored (`dd52dee600`, #18049). Identical on `origin/main`.

### Not census-used (recorded, not in R1)
The other RC-68 sites (sitemap, zotero, gmail, imap, mysql, postgresql, rest_api/xquik, slack, discord) stay in the
register entry as they are. They come in when a census shows use, or when P-SYNC widens scope.

## Fix options (Terra r1 folded; the design step turns them into the cell table)

**W1/W2: option (c), lazy fetch through `FetchRef` and `Fetcher` (the Drive shape).** Terra r1 F5, F6 and F8 settle it.
- (a), returning the download error from `OpenSync`, is rejected: one persistently failing file stops every delivery.
- (b), downloading per batch in `NextBatch` (the Dropbox precedent, `dropbox.go:311-316`), is rejected. The runner
  discards the whole failed batch, so good files in it and every file sorting after the bad one are never delivered
  (F6).
- (c) keeps the content skip. With an empty `Fingerprint`, the sink hashes the fetched blob itself
  (`contentHashHex`, `internal/service/document/sync_document.go:87-102`, the same xxh3-128 as
  `contentFingerprint`), so unchanged files are still skipped before any write (F5, lead-verified).
- (c) gives per-file isolation, and its resume anchor is stable: the session holds every listed in-window file, and
  checkpoints stop at the first failed batch (`sync_runner.go:256-266`), so a failed file is retried on resume (F8).
- No metadata fingerprint: it would re-upsert W3 files on every run and store a non-content hash in `content_hash`
  (F5).
- W2 under (c) (F7):
  - zero-size files are dropped at listing time (intended, prod parity);
  - `Fetch` returns an error for an empty body with `size > 0`.
- **Deterministic failures (F9), the rule:**
  - Oversize is decided at listing time: a file is accepted only up to `min(sizeThreshold, maxWebDAVResponseSize)`,
    so a file that can never download is filtered (an intended filter) and never stalls the window.
  - A download 404 is a file that vanished after the listing: the document is skipped, and prune handles the
    deletion.
  - Every other error (403, 5xx, transport) is a per-document error. The window holds and the connector shows FAIL
    with the message: a stall that is visible instead of a silent drop. The design names this trade-off; the operator
    clears it by fixing the permission or removing the file.

**G3:** the parsed-reason case returns true (one line). One fix covers every caller: Drive list (scope skip), Drive
folder children (no retry, so the run fails instead of dropping subfolders), Drive prune (no deletion), and Gmail.

## Open questions
- **OQ-R383 (operator):** T-OCR needs a MinerU server for the lab (a new lab service, own image), or a scripted
  MinerU stub accepted as the oracle, or a measurement first. The measurement would run Docling's input validation
  over the 766 unparsed prod PDFs (read-only copies), and RC-383 becomes C if none is rejected. Which one?
- Q1 (design): settled by Terra r1, option (c).
