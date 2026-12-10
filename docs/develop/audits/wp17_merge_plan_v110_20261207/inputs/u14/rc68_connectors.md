# RC-68 connector swallow enumeration: ragflow_go-wp17 at 0e2a67c02

Tree read: /home/jo/rf/ragflow_go-wp17 (branch wp17/merge-v110, HEAD 0e2a67c02). Pre-merge base: 72032afa8. No file was edited in either tree.

## Method (so a missed site can be judged)

- Registry: builtin.go:30-71 (`RegisterBuiltIns`), 41 source names, each via `registerBuiltIn` (builtin.go:85-97) which registers a config factory and a task-context factory. Enterprise registrar is a no-op: stub.go:6-9. Interface: interface.go (`Connector`, `SyncSession.NextBatch`, `Fetcher`). Runner: sync_runner.go.
- Sweeps over all non-test files in internal/syncer/connector (plain awk and grep, not CodeGraph; CodeGraph was not queried):
  1. `continue`/`break` directly after an `err` check (25 sites, all read in context).
  2. `err` blocks with no return/continue/break/panic (14 sites, all read; 11 are retry-loop `lastErr` or non-remote fallbacks).
  3. `return ..., nil` / `return <empty>` inside or right after an `err` check (about 200 raw hits; the sync-relevant ones read, most are propagating `return err`).
  4. `io.EOF` returns (about 90; the error-adjacent ones read; the rest are end-of-stream returns, not read individually).
  5. Discarded errors `_ =` / `, _ :=` on connector calls (3 hits: imap.go:926, jira.go:147, sitemap.go:509; all read).
- Not read line-by-line: most connectors' NextBatch bodies beyond the sweep hits. Those rows say so. A swallow written as a stored-then-ignored error variable, or a `return nil` with a non-`err` condition, would not appear in these sweeps.
- Runner facts (read): sync_runner.go:144-165 (NextBatch non-EOF error ends the run before CompleteSync), :363-389 (`processDocuments` records first per-file error, continues, returns it), :269-271 (`collectResults` returns it), :177-184 (CompleteSync only after no error), sync_task_service.go:91-93 (CompleteSync passes stats.ErrorCount).
- ErrorCount: grep for `ErrorCount` in internal/syncer and internal/service shows no increment on the sync path (only the `+=` merge at sync_task_service.go:44). INFERRED: connector-internal skips never reach stats.ErrorCount, so CompleteSync always records 0 from them.

## Shape key

- (a) per-item swallow: one file, row, message or page-item skipped, run succeeds.
- (b) whole-list / whole-page swallow: a listing or child-list error ends or shrinks a listing, run succeeds.
- (c) propagated, or no residual found by the sweep.

## Table

| CONNECTOR | FILE:LINE | SHAPE | WINDOW-BASED | CHANGED IN MERGE | NOTE |
|---|---|---|---|---|---|
| registry | builtin.go:30-71, 85-97 | n/a | n/a | yes (builtin.go, 13 lines) | 41 sources; google-drive and google_drive share one ctor (:43-44). dingtalk and feishu are absent at tip (files deleted in merge). stub.go:6-9 registers no enterprise source. |
| webdav | webdav.go:212-215 (in OpenSync) | a | yes (filter webdav.go:191-208) | yes (8 lines; this swallow pre-exists in base) | Download error OR empty blob → `continue`. Window still advances, so the file is not re-delivered. This is the RC-68 example. Parse skip webdav.go:560-563 (href resolve) is also (a). Listing errors propagate: webdav.go:187-189, :401-403 (c). |
| sitemap | sitemap.go:489-493 via buildDocument :315-324 | a | yes (lastmod filter sitemap.go:151-160) | no | Page fetch error → Warn and `return nil, nil` (sitemap.go:322-323), page silently dropped. PDF pass discards the error: sitemap.go:509 `doc, _ :=`. |
| sitemap (nested) | sitemap.go:264-273 | b | yes | no | Nested child sitemap fetch error at depth>0 → Warn, `return nil` (sitemap.go:272-275). The whole child list is skipped. Depth-0 fetch error propagates (sitemap.go:270-271 region, read from the fetch block). |
| slack | slack.go:485-489 (listChannels) | b | unknown (grep 2) | no | Private-channel list error → retry with public_channel only, then `return channels, err` with nil error (slack.go:489). Private channels are silently omitted. Called from OpenSync via resolvedChannels (slack.go:141, :467-470). Message-level errors propagate (slack.go:929, :1011). |
| discord | discord.go:389-392 (guild channels) | a | unknown (grep 2) | yes (13 lines; the 403 skips pre-exist in base) | HTTP 403 on guild channel list → `continue` (per guild). Non-403 returns err (discord.go:393). |
| discord | discord.go:412-416 (archived threads) | a | unknown | yes (base-existing) | 403 on archived-thread list → skip that channel and kind. Other errors propagate (:417-418 region). |
| discord | discord.go:425-429 (active threads) | b-ish | unknown | yes (base-existing) | 403 on the guild's active-thread list → skip the whole guild's active threads. Per-guild. |
| gmail | gmail.go:381-386 (nextDocumentPage) | a | unknown (grep 5) | no | Thread load error that is disabled, Forbidden or NotFound → `continue`; other errors return (gmail.go:386). Mixed with a "deleted between list and get" case, so it is per-thread. |
| imap | imap.go:206-209 (NextBatch) | a | unknown (grep 6) | yes (5 lines; skip pre-exists) | parseIMAPMessage error → Warn (imap.go:208) and `continue`. Fetch error propagates (imap.go:202-205). seq parse skip imap.go:198-200 is not remote (note). Prune path has the same seq skip imap.go:463-466. |
| zotero | zotero.go:662-690 (NextBatch; handleDownloadFailure :625-652) | a | yes (filter zotero.go:277-279) | yes (3 lines; skip pre-exists) | Attachment download error or empty blob → retried; after zoteroMaxDownloadAttemptsPerAttachment (=3, zotero.go:49) the attachment is permanently skipped (zotero.go:644-649, advanceIndex). Oversized attachments are skipped the same way. Run ends with a Warn only (zotero.go:708-711), nil error. |
| zotero | zotero.go:266-276 | a (parse) | yes | yes (base-existing) | Invalid dateModified → updatedAt = Unix 0, then the window filter (:277-279) drops it in incremental runs. Silent. |
| zotero | zotero.go:402-403, :472, :482, :492 | c | - | yes | Download helpers return errors (propagate). |
| mysql | mysql.go:613-617 (NextBatch) | a | yes (buildTimeFilteredQuery(start,end), signature mysql.go:331) | yes (72 lines; openQueries refactor; row skip pre-exists) | scanRow error → `continue`, no log ("mirrors Python"). Rows.Err path returns err (mysql.go:607-611 read as the closeRows/return err block). Prune twin mysql.go:791-793 (scan skip). |
| postgresql | postgresql.go:624-627 (NextBatch) | a | yes (same pattern, time-filtered query) | yes (72 lines; row skip pre-exists) | Same as mysql: silent per-row skip. Prune twin postgresql.go:803-805. openNextQuery error propagates (postgresql.go:612-614). |
| rest_api | rest_api.go:1992-1996 (NextBatch) | a | yes (restAPIDocInTimeWindow, rest_api.go:1997-2000) | yes (145 lines; skip pre-exists) | itemToDocument error → `continue`. The comment says "skipped with a warning" but no log call is present. Page fetch error propagates (rest_api.go:1984-1985). Index parse skip rest_api.go:1369-1371 is path extraction, not remote. |
| xquik | xquik.go:151-157 | a (inherited) | yes (delegate) | yes (no xquik diff; inherits rest_api) | OpenSync delegates to RestAPIConnector.OpenSync. Inherits rest_api.go:1992-1996. |
| github | github.go:250-272 (listOwnerRepos, tip) | c | yes (listIssuePage takes windowStart, github.go:321 signature) | yes (21 lines; NARROWED) | Base swallowed ANY org-listing error (base github.go:246-247, `if err == nil`) and fell back to the user endpoint. Tip falls back only on page-1 404 (github.go:262-265); other errors return (github.go:270-271). Residual reduced by the merge. |
| github | github.go:320-322, :366-368 | not error | - | - | Pull-request filter. Not an error swallow. |
| gitlab | gitlab.go:339-341, :590-593 | c | unknown (grep 9) | yes (6 lines) | Errors from getRaw and filterResumedDocuments propagate. Sweep found no swallow. |
| google_drive | google_drive.go:317-319, :534-537 | c | yes (grep 12; not read) | yes (20 lines; no swallow lines in the merge hunks) | Errors propagate. google_drive.go:1225 is URL parsing (not sync). |
| jira | jira.go:456-459, :668-670 | c | unknown (grep 5) | no | Attachment download error and attachmentDocument error propagate. jira.go:146-147 `_ = c.syncTimezoneFromServer` is discarded in Validate (best-effort, INFERRED not fatal). |
| mayday (NEW in merge) | mayday.go:1223-1234, :1249-1274 (lister err returned at :1257-1262) | c | yes (lister bounds per mayday.go:1258-1260 comment, newLister :1291) | yes (new file, 1420 lines) | Lister and NextBatch errors propagate. Articles whose text is empty are dropped by design (contentDocument, mayday.go:1083-1087), not by error. Locale discovery returns (nil, nil) when nothing is found (mayday.go:683-688), no error. |
| azure_blob | azure_blob.go:464-468 (sweep only) | c | unknown (grep 1) | yes (5 lines) | Sweep found no swallow. Not read line-by-line. |
| box | box.go:498-506 (sweep only), :348 (token refresh) | c | unknown (grep 1) | yes (6 lines) | load error propagates (box.go:500-501). Not read line-by-line. |
| azure_devops | azure_devops.go:385-387 (OpenPrune), :1040-1043 (checkpoint) | c | unknown (grep 2) | no | Errors propagate. Checkpoint marshal failure returns a nil checkpoint (azure_devops.go:1040-1041, non-remote). |
| asana | asana.go:334-345 (retry loop), :557-560 (listAttachments) | c | unknown (grep 2) | no | Retry loop returns lastErr (asana.go:371-374). listAttachments propagates. |
| bitbucket | bitbucket.go:699-702 (prune) | c | unknown (grep 9) | no | Sweep found no swallow in sync path. Not read line-by-line. |
| bigquery | bigquery.go:216-220 (iterator Done → EOF only) | c | unknown (grep 2) | no | EOF only on iterator.Done. Other errors return. |
| confluence | confluence.go:600-603, :616-618, :411 (decode) | c | unknown (grep 6) | no | Page cursor and page-document errors propagate. |
| dropbox | dropbox.go:207-209 (listAllFiles) | c | unknown (grep 2) | yes (10 lines) | List error propagates. |
| google_cloud_storage | google_cloud_storage.go:356-358 (applyResume listing) | c | unknown (grep 1) | yes (6 lines) | Listing error propagates. |
| oci_storage | oci_storage.go:194-196 (listObjectPage) | c | unknown (grep 1) | yes (6 lines) | Errors propagate. |
| s3 | s3.go:302-305 (NextBatch) | c | unknown (grep 1) | yes (6 lines) | listObjectPage error propagates. Fingerprint-based (4 refs). |
| s3_compatible | s3_compatible.go:133-146 (OpenSync) | c | - | no | Uses s3SyncSession (s3.go:296). Inherits s3 behaviour. |
| r2 | r2.go:255-258 (sweep only) | c | unknown (grep 1) | yes (6 lines) | Not read line-by-line. |
| salesforce | salesforce.go:476-480 (getJSON) | c | unknown (grep 9) | yes (6 lines) | Errors propagate. |
| seafile | seafile.go:203-205 (Validate), :445-447 | c | unknown (grep 1) | no | Errors propagate. |
| sharepoint | sharepoint.go:370-375 (retry loop), :420 | c | unknown (grep 1) | no | lastErr returned. |
| teams | teams.go:553-556, :157-158, :241-242 | c | unknown (grep 4) | no | Errors propagate. tokenErr → err (teams.go:242). |
| zendesk | zendesk.go:398-400, :554-557, :738-739 | c | unknown (grep 3) | no | Errors propagate. |
| notion | notion.go:690-692, :256-258 | c | unknown (grep 5) | no | Root and attachment errors propagate. io.EOF at notion.go:688 is end-of-stream after rootFetched, not an error. |
| onedrive | onedrive.go:375-394 (retry), :416, :439-441 | c | unknown (grep 1) | no | lastErr returned. Checkpoint marshal failure returns nil (onedrive.go:716-719, non-remote). |
| outlook | outlook.go:127-130, :217-218 (retry, :254), :270-272 (tokenErr → err) | c | unknown (grep 3) | no | Errors propagate. |
| moodle | moodle.go:601-604, :511-514 | c | unknown (grep 1) | yes (15 lines) | Conversion errors propagate. |
| rss | rss.go:113-116 (window filter), :417-419 (xml) | c | yes (rss.go:113-115) | no | Errors propagate. Window filter is not an error. |
| airtable | airtable.go:213-255 (retry loop) | c | unknown (grep 2) | no | lastErr returned. Fingerprint-based (12 refs). |
| azure_devops (sync) | azure_devops.go:989-1017 (sweep only) | c | unknown | no | Not read line-by-line. |
| fingerprint.go, models.go, html_markdown.go, rdbms_query.go, ssrf.go, registry.go, interface.go | helpers | n/a | n/a | fingerprint, models, rdbms_query (new), ssrf changed | Not connectors. Fingerprint fallback at fingerprint.go:35 is not a remote error. |
| dingtalk_ai_table, feishu_wiki | deleted in merge | n/a | n/a | deleted (dingtalk 517 lines, feishu 880 lines) | Not in the registry at tip. |
| rest_api_oauth2.go | new in merge (217 lines) | not read | - | yes | Helper for rest_api. Not read. |

## Cross-cutting

- Per-file sink or Fetch error: fails the run, no window advance. processDocuments (sync_runner.go:363-389) keeps the first error, and collectResults returns it (:269-271) before CompleteSync (:177-184). Confirms the brief.
- Non-EOF NextBatch error: run fails (sync_runner.go:144-165). Connector-level propagation is safe.
- The residual is entirely inside connectors: (a)/(b) rows above. Pre-existing in base unless noted: all swallow sites checked (webdav, zotero, sitemap, slack, discord, imap, mysql, postgresql, rest_api, gmail) exist unchanged in base (grep counts equal at 72032afa8 and 0e2a67c02).
- Merge effect on this question: GitHub owner-listing fallback narrowed (github.go). Other swallow sites unchanged. New connector mayday has no swallow found by sweep (propagates).
- Poll-window connectors (read): webdav, sitemap, rss, zotero, mysql/postgresql (signature), github (signature), mayday (comment). Others: not confirmed (grep only).
- Fingerprint-based (grep-inferred, INFERRED): airtable, s3 family (s3, r2, oci, gcs, azure_blob, box), with high Fingerprint counts and at most one window reference.
- Not read: most NextBatch bodies beyond the sweep hits; rest_api_oauth2.go; dingtalk/feishu (deleted).
