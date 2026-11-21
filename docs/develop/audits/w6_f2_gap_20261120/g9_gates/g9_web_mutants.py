#!/usr/bin/env python3
"""G9 web mutation runner: mutate one file in the worktree, run Jest, restore. Each must FAIL."""
import pathlib
import subprocess
import sys

WEB = pathlib.Path("/home/jo/rf/ragflow_go-g9/web")
OUT = pathlib.Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
MARK = "src/pages/dataset/dataset/fork-profile/artifact-grouping.tsx"
CELL = "src/pages/dataset/dataset/parsing-status-cell.tsx"
EN = "src/locales/en.ts"
PIN = "src/pages/dataset/setting/fork-profile/__tests__/locale-keys.test.ts"
SUITES = [
    "src/pages/dataset/dataset/fork-profile/__tests__/artifact-grouping.test.tsx",
    "src/pages/dataset/dataset/parsing-status-cell.test.tsx",
    PIN,
]

MUTANTS = [
    ("W1 swap hidden/not_run", MARK, lambda s: s.replace("    return 'hidden';\n  }\n  if", "    return 'not_run';\n  }\n  if", 1)),
    ("W2 drop trim", MARK, lambda s: s.replace("version.trim()", "version", 1)),
    ("W3 mark outside showParse", CELL, lambda s: s.replace(
        "          <ArtifactGroupingMark record={record} />\n", "", 1).replace(
        '      {showParse && (\n', '      <ArtifactGroupingMark record={record} />\n      {showParse && (\n', 1)),
    ("W4 mark reads the raw string", MARK, lambda s: s.replace(
        "const stamp = artifactGroupingStamp(record.artifact_enrichment_version);",
        "const v = record.artifact_enrichment_version;\n  const stamp: ArtifactGroupingStamp = v === undefined ? 'hidden' : v ? 'done' : 'not_run';", 1)),
    ("W5 drop an en key", EN, lambda s: s.replace("      artifactGroupingNotRun: 'Not grouped',\n", "", 1)),
    ("W6 drop a ratchet entry", PIN, lambda s: s.replace("  'knowledgeDetails.artifactGroupingVersion',\n", "", 1)),
]

results = []
for i, (name, rel, fn) in enumerate(MUTANTS, 1):
    path = WEB / rel
    orig = path.read_text()
    mutated = fn(orig)
    if mutated == orig:
        results.append(f"{name}: NOT APPLIED")
        continue
    try:
        path.write_text(mutated)
        log = OUT / f"w{i}.out"
        with log.open("w") as fh:
            rc = subprocess.run(["timeout", "600", "npx", "jest", *SUITES], cwd=WEB, stdout=fh,
                                stderr=subprocess.STDOUT).returncode
    finally:
        path.write_text(orig)
    fails = [l.strip() for l in log.read_text().splitlines() if l.strip().startswith("●") and "Console" not in l]
    results.append(f"{name}: {'KILLED' if rc != 0 and fails else 'SURVIVED rc=%d' % rc} {' | '.join(fails)[:240]}")
    print(results[-1], flush=True)

(OUT / "summary.txt").write_text("\n".join(results) + "\n")
print("\n".join(results))
