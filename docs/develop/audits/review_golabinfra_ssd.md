# Review: golabinfra SSD data-dir follow-up (uncommitted, 2026-10-11)

Reviewer: codex gpt-6.1-sol (profile: default), plus in-model verification (Codex returned SHIP with no findings; F1 below was found during verification and is not in the Codex output)

Scope: `git diff -- tools/golabinfra docs/develop/go_lab_infrastructure_2026-10-02.md` (working tree on top of b18cd988f). Context: 94a67d658 moved the four lab data binds to `/home/jo/rf/ragflow-go-lab`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium | tools/golabinfra/topology.json:15,21,96,102,168,174,244,250,302,308; docker/compose.go-stack.yml:17,20; docs/develop/go_lab_infrastructure_2026-10-02.md:7 | The IO limits that are frozen as reviewed policy, and that the doc presents as the lab's disk bound, throttle `/dev/sda`. Since 94a67d658, `/dev/sda` is only the `/mnt/backup` HDD (`sda2` xfs). The lab data now sits on `nvme0n1` (LVM `/`), so MySQL/MinIO/NATS/Kvrocks data IO is not limited at all. The diff updates bind sources, `dataDir` and the budget "to follow the SSD layout" but leaves the device limit on the old disk. Preflight item "swap/resource/log/IO limits" therefore passes on a limit that no longer covers the data. | Operator decision: either retarget `blkio_config` to the SSD block device (`/dev/nvme0n1`) in compose and topology.json together, with re-chosen rates (20/10 MiB/s was an HDD-sized bound), or drop the limit deliberately. In both cases, correct doc line 7 so it states which device is bounded. (`docker/README.go-lab-build.md` builder `--device-*-bps /dev/sda` has the same staleness; it is outside this scope.) | VERIFIED (lsblk, findmnt, df, grep) |
| F2 | Low | tools/golabinfra/main.go:207 | The device-equality polarity (`==` -> `sharedFilesystem`) that selects the 130 GiB rule is not pinned by any test. `TestBudget` calls `checkBudget` directly, and `validateHost` has no unit coverage. Flipping it to `!=` keeps every test green. On this host (one filesystem, 547 GiB free) the flip would silently fall back to the 100 GiB rule. | Extract a small `sameFilesystem(a, b os.FileInfo) bool` (or pass the two Stat_t devs) and add a unit test with equal and unequal synthetic devs, or accept it as inspected. | VERIFIED (polarity correct today; no test pins it) |

The following were checked and are not defects:
- Removing the old "separate devices required" condition looks like a loosening, but it is the intended consequence of the operator's move. The shared rule replaces it with a stricter free-space reserve. Accepted.
- On this host the full preflight would currently fail `data directory not writable by current user` (`mysql/` is owned by the container UID `lxd` after `cp -a`). Doc line 70 already describes this pre-start-only behaviour, and line 123 says host preflight was not rerun. No change needed in this diff.

## Verified clean
- The frozen policy equals the compose render exactly. 94a67d658 changed only the four `source:` lines in `docker/compose.go-stack.yml`, and topology.json changes exactly those four sources. `TestActualOfflineCompose` (reflect.DeepEqual against `docker compose config`) passes on the host. The builder image has `docker` + Compose v5.2.0, so the doc's claim that it passed inside the builder is plausible, and Codex's builder run shows it PASS rather than skipped.
- No check was loosened in `validatePath`. The `/mnt/backup` 0777 exception, `isAcknowledgedBackupMount` and the `--acknowledge-shared-backup-mount` flag are removed. Every ancestor is again strictly non-world-writable (except `/tmp`, which was unchanged). Host ancestors pass: `/` 755, `/home` 755, `/home/jo` 750, `/home/jo/rf` 775 (group `jo` has only jo), lab root 750. The only remaining repo mention of the flag is the dated historical audit `docs/develop/audits/go_lab_2026-10-02_startup.md`, which is correct to keep.
- The budget rule is correct for both layouts. Separate: data >= 100, root >= 30. Shared: dataFree (== rootFree) >= 130 and root >= 30, so 130 effective. RAM >= 16 in both. Host: 547 GiB free, shared -> passes.
- `validateHost` polarity: `Dev == Dev` -> `sharedFilesystem=true`. Correct.
- The data-child same-device check now compares against `dataDir`'s own device. That is the same comparison as before; only the message text changed. The doc's "same filesystem as /home/jo/rf/ragflow-go-lab" is accurate.
- Doc: paths, ancestor list and 130 GiB wording match the code. Historical lines are reworded accurately ("then under /mnt/backup ..., since-removed acknowledgment").

## Tests touched
- `TestDataBindsUnderDataDir` (new). It pins topology bind sources == `dataDir/<service>`, so a mismatch between `dataDir` and topology fails it. The four exact targets are checked.
- `TestBudget` gains separate and shared accept/reject boundaries, including `{100,30,16,shared}` rejected, which kills a "shared ignored" mutation.
- `TestDataPathProtection` (renamed) adds a positive acceptance after the restore to 0700. `TestAcknowledgedBackupMount` was deleted together with the code it covered.
- Run here: `go test -count=1 ./tools/golabinfra` (GOPROXY=off) passed on the host. Codex also ran `bash build.sh --test ./tools/golabinfra/... -v` in the offline builder, and every test passed.

## Verdict
SHIP WITH FIXES. The code diff itself is correct. F1 is a stale IO bound that this "follow the SSD layout" change carries forward into the frozen policy and the doc. It needs an operator decision (retarget or drop the limit, plus a doc correction) before the doc's IO-limit claim is true. F2 is optional test hardening.
