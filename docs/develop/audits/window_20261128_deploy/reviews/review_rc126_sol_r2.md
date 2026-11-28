Reviewer: codex gpt-6.2-sol (profile: default; binary 0.172.0), findings verified by Claude
Scope: git -C /home/jo/rf/ragflow_go-rc126 diff 20fdcf86b..cec7400a8 (3 test files, +55/-5); tree untouched after codex (git status: only .codegraph/.serena untracked)
Codex raw: /tmp/claude-1000/-home-jo-rf-ragflow-go/dcd32562-06e8-43da-aba9-81e87cb3fcaa/scratchpad/codex-rc126-sol-r2.out

## Impact checked (codegraph CLI)
renameDatasetFolder <- updateForkDatasetPass (fork_routes.go:600), UpdateDataset (update.go:257)
updateForkDatasetPass <- UpdateForkDataset (fork_routes.go:479), updateForkDatasetVision (fork_vision_settings.go:283,296)
forkEmbeddingGuard <- UpdateForkDataset only (fork_routes.go:493)
Test helpers checkWorld/visionFixture/putEmbedding/routeError/kbRow/folderName: test-only, unchanged.

## Findings
N1 Low VERIFIED regression  fork_rename_folder_mysql_integration_test.go:132-133: t.Errorf dereferences kb.Name when GetByID returns (nil, err) (dao/kb.go:148-153) -> nil-pointer panic instead of a clean failure; never a false pass. Fix: split err check (t.Fatalf on err) from name compare.
N2 Low VERIFIED  R13 (fork_rename_folder_test.go:269-283) is redundant: kb.Name assert is vacuous (guard returns at fork_routes.go:681 before Updates at ~700); tx-escape (dao.DB) mutant is R8's (pool check); commit-before-pending mutant is killed by R10 (re-run hits NameExists collision, update.go:578-583) and by TestForkGuardRefusesWithTheForksText (description not written). No realistic unique kill. Optional: assert the refusal text (guardText with 5 and "Embedding failure. boom") so R13 at least pins which refusal answered; or drop it.
N3 Low VERIFIED residual  race t.Logf: race1-3 logs show 6/6 "link victim"; the rename-victim arm (link_race_mysql_integration_test.go:386-) never observed.

## Round-1 closure
F1 closed (R12; m5 killed only by R12, m5.unit.log). F2 partially: embedding-refusal cell added; owner-permission and held-pass refusals unpinned (same tx by construction). F3 closed (comment matches fork_vision_settings.go:283/296 and loop at fork_routes.go:478-497). F4 closed (I1/I2 pass in it1.log) modulo N1. F5 closed for observability; N3 residual.

## Verdict
SHIP WITH FIXES (N1 one-line; N2 optional). Remaining risk: rename-victim race arm unobserved (introduced round 1 with the race cell, test-only); remaining F2 refusal paths unpinned (coverage gap, no defect).
