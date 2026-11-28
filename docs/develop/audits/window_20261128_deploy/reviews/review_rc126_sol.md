Reviewer: codex gpt-6.2-sol (profile: default; binary 0.172.0)
Scope: git -C /home/jo/rf/ragflow_go-rc126 diff 1762db17b..20fdcf86b
Findings (verified):
F1 Medium  surviving mutant: rename block moved after `if pending != nil { return pending }` (fork_routes.go:600 vs ~720) passes R1-R11; folder-name refusal would then answer only after the vision store steps ran. Missing cell: R5 shape with a vision change, journal empty.
F2 Low     terminal refusal after a written folder rename (embedding guard refusal / owner-only permission / held-pass refusal) not pinned; by construction rolled back (same tx, R8), so coverage gap only.
F3 Low     R9-R11 comment miscounts passes (R9 rolls back twice, R11 three times; fork_vision_settings.go:283,296).
F4 Low     I2 does not assert knowledgebase.name; R2 (unit) does.
F5 Low     race cell: branch taken not recorded; either-victim acceptance is strict, evidence of which arm ran is missing. Suggest t.Logf.
F6 Low pre-existing  linkRows counts only (link_race...:193-199); not introduced by this diff.
Verdict: SHIP WITH FIXES (F1 cell recommended; rest non-blocking)
