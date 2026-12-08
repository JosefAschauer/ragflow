# U3 layer 5, round 3c: handler, agent and admin (fresh implementer, saved by the lead)

Brief: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/r3c/brief.md` (advisor pass before launch). Logs, mutants
(`mut/<id>/run.log`), notes: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/r3c/`. The implementer's reply is
saved here condensed (facts and citations kept).

**Outcome.** Seven of eight items staged, no commit. Tree `df1d2922e`; 7 paths, +193/−58 against `8f4b32441`.
Two production changes (C1 `dataset_artifact.go`, C23 `chat_session.go`); the rest are tests. RV-4 (a) stopped
by the implementer (nothing staged; ruled below). The five baseline FAILs are gone; buildguard shows the same 14 rows.

## Lead pre-launch decisions (brief facts, 2026-12-08)
- **Baseline re-run on `8f4b32441`** (`r3c/lead_baseline.log`, `lead_baseline_bg.log`): exactly the five 3c FAILs
  (Dify ×2, P-M1, `TestCreateUserNickname`, `TestRuntimeAdapterCarriesTheForkRefusal`); buildguard 14 rows = r3b.
- **C23 is a production change**, not only a pin: the tree passed `json.RawMessage(body)` at both calls whatever
  `channel_context`. Effect (`chat_fork.go:110-123`): a plain channel turn is unchanged (`rowProfiles == 0` first); a
  fork channel turn gets `dao.ErrForkChat` (C37 refuses it earlier in `PrepareChatChannelCompletion`).
- **The U0 P-M1 pin is not edited**; its fixture already has the owner facts.
- **RV-4 (b) brought into 3c**: r1's Q-RV4 puts the cell in round 3; handovers 08f-08i had shortened it to "(a)".
- **R3-6 mutant** chosen so only the tripwire can kill it (a discarded off-mode `Classify`).
- **R3-3 fixture-only**, stop on any production need.

## Items
| Item | Change | Pins | Mutants (all red, own message) |
|---|---|---|---|
| C1 | `DeleteDocumentGraph`: `datasetOwner` (read check, its tenant) replaces `GetUser` + own lookup; op-log lines kept | U0 `TestDeleteDocumentGraphRefusesACallerWithoutReadAccess` 3 cells PASS | `c1-owner` intruder/member `:71` "want 403 …" |
| C23 | `forkBody` nil when `req.ChannelContext != nil`, passed at both calls | new `chat_channel_fork_body_shape_test.go` `TestChatCompletionsWithholdsTheForkBodyOnAChannelTurn` (go/ast, 3 cells; calls told apart by their stream argument) | `c23-nil` `:65`; `c23-stream` `:75`; `c23-nonstream` `:75` |
| RV-4 (a) | **stopped**, nothing staged | existing `TestForkDocumentPatchTakesTheRawRequest` | `rv4-return` red `fork_settings_test.go:192`; extra `rv4-errreturn` red `:203` |
| RV-4 (b) | new `TestIntegrationForkPatchRefusesAChunkMethodOutsideTheForkSet` (integration, skips without the lab runtime) | Code 102, `Field: <chunk_method>`, `` `chunk_method` general doesn't exist `` | none; **never run** |
| R3-2 | each `forkDifyHandler` call in its own `t.Run`; tag helper untouched | both Dify tests PASS | `r32-page` `:190`; `r32-threshold` `:190`; `r32-err` `:253` |
| R3-6 | mutant only | hoisted off-mode Dify test | `r36-tripwire`: only `forkmodetest.go:86` "fork mode off ran 1 fork-table statement(s)" |
| R3-3 | `Sys["tenant_id"] = "tenant-1"` only | `TestRuntimeAdapterCarriesTheForkRefusal` both halves | `r33-forkall` `:48` "a refused retrieval resolved a model" |
| Q-TN | `user_create_test.go:87` literal U+2018 | 6 cells PASS | `qtn-ascii` 5 cells red `:89` |

Staged trees: C1 `37fb3a152`, C23 `ed5b43e00`, RV-4 (b) `9b1a159e2`, R3-2 `295eee2cb`, R3-3 `ed0fd4069`, Q-TN
`df1d2922e`.

**RV-4 (a) stop (implementer, UNIT/VERDICT form).** The briefed "upstream not called" counter cannot be killed by
any mutant of the fork branch: the refusal case leaves through the error `return` (`document.go:1826-1829`); on a
success fall-through `readForkSettingsBody` has consumed the body, so upstream refuses at `json.Unmarshal`
(`:1852`) before `UpdateDatasetDocument` (`:1899`). Both fork-branch returns are already killed by the existing test
(double envelope). Options offered: (i) covered, mutants only; (ii) a `general` cell tied to an `if fork`-false
mutant (already killed by `TestDocumentPatchDispatchesPerDataset`'s fork cell).

**Impact checked (implementer).** `DeleteDocumentGraph` ← `router.go:461`, pin `:35`; `datasetOwner` 17 callers,
body unchanged. Handler `ChatCompletions` ← method value `router.go:357`, `chat_channel_completion_test.go:69`;
calls `chat_session_test.go:89,110,134`, `chat_fork_test.go:85`; service signature unchanged. Uncut greps beside
codegraph.

## Gate (implementer)
- No tag compile-only (`g1_notag.log`): 161 ok; only `cmd` (`fork_abstain_test.go:41:87`), identical to r3b.
- `integration`/`manual`/`e2e` compile-only of `handler`, `admin`, `agent/retrievalbridge`, `service/document`: ok
  (`deepdoc/native` known fixture FAILs under integration/manual).
- Unit `-v` (`g3_unit.log`): `handler`, `admin`, `agent/retrievalbridge` ok; buildguard 14 rows, `bg_after.txt`
  identical to r3b. gofmt clean.

## Open risks (implementer)
- `TestCreateUserNickname` (tag test) prints the `*string` tenant name with `%v` (a pointer in its failure text).
- The C23 shape pin does not check that `forkBody` starts as the raw body; `TestChatCompletionsForkRouteBodies`
  covers that behaviour.
- Not run: binary `--help`/`ld.lld`, `go vet`.

## Lead check (2026-12-08)
- `git write-tree` = `df1d2922e`; `git diff --quiet` rc 0; only `?? .codegraph/`; `git diff --cached --stat
  8f4b32441`: 7 files, +193/−58. Production diff read: only the C1 and C23 hunks, as briefed.
- Unit re-run of `handler`, `admin`, `agent/retrievalbridge` (`r3c/lead_unit.log`): rc 0, all `ok`, 0 FAIL lines.
- Lead mutant `lead-c23-nonstream` (`r3c/lead/mut/`): only the non-stream cell red; the other two PASS.
- **Snapshot:** `refs/wp17/u3-l5r3c` = `ea5dcfec0` (tree `df1d2922e`, parents `72032afa8`, `43ee1ef65` = `v1.1.0`).

## Lead rulings (2026-12-08)
- **C1, C23, RV-4 (b), R3-2, R3-6, R3-3, Q-TN: accepted** as staged.
- **RV-4 (a): option (i), closed as covered.** The handler half of PLAN RV-4 is "a fork dataset's PATCH goes to the
  fork route and nowhere else". `TestDocumentPatchDispatchesPerDataset` (fork cell) kills a skipped fork branch, and
  `TestForkDocumentPatchTakesTheRawRequest` kills both early returns (`rv4-return`, `rv4-errreturn`). The handler
  never reads `chunk_method` on the fork branch, so a `general` cell adds no executable claim; the rejection itself
  is the worker's and lives in RV-4 (b). No test change.
- **RV-4 (b): carried** to the rest-of-U3 sidecar-backed run (with layer 4's two fork-validator tests). Until then
  PLAN RV-4's "still rejects a value outside the fork set" has no executed pin; recorded, not a 3c gap.
- **C23 consequence (record):** a channel turn over a fork dialog that passes C37 would now be refused by name
  (`ErrForkChat`) instead of running the fork branch on a channel body. Plain channel turns are unchanged.
- **Implementer open risks:** the `%v` pointer is a tag-test cosmetic (finding, not fixed); the C23 start value is
  covered behaviourally; `--help`/`ld.lld` stay U3-end items.
- **Record for U14:** `TestCreateUserNickname` (tag test) carries the lab's U+2018 suffix; `dify_retrieval_fork_test.go`
  restructured into subtests (lab file).
