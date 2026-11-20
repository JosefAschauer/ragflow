"""W6 f2 U3 mutant run: each mutant edits one file in the worktree, runs the named Jest paths (web) or the named Go
test through docker/go-lab-test.sh (Go) and must FAIL them; the file is then restored with `git checkout`.
Usage: python3 -I u3_mutants.py <worktree> <out file>. Go runs need GO_LAB_BUILD and LAB_RUNTIME_VISION set."""

import pathlib
import subprocess
import sys

wt, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
web = wt / "web"

S = "web/src/"
PAGE = S + "pages/dataset/corpus-gaps/index.tsx"
HOOK = S + "pages/dataset/corpus-gaps/use-corpus-coverage.ts"
PAGE_TEST = ["src/pages/dataset/corpus-gaps"]
LOCALE_TEST = ["src/pages/dataset/setting/fork-profile/__tests__/locale-keys.test.ts"]

UNPROBED_BUCKET = """          <Bucket
            title={t('knowledgeDetails.corpusGapsPage.unprobedTitle')}
            hint={t('knowledgeDetails.corpusGapsPage.unprobedHint')}
            rows={buckets.unprobed ?? []}
            tone="unprobed"
            showRank
            showFailed
          />
"""

WEB = [
    # (name, file, old, new, jest paths)
    ("page: Unprobed bucket dropped", PAGE, UNPROBED_BUCKET, "", PAGE_TEST),
    ("page: Covered loses the Failed column", PAGE,
     '            tone="covered"\n            showRank\n            showFailed\n',
     '            tone="covered"\n            showRank\n', PAGE_TEST),
    ("page: summary without unprobed", PAGE, "unprobed: summary.unprobed ?? 0,", "unprobed: 0,", PAGE_TEST),
    ("page: summary always names failed queries", PAGE, "{failedQueries > 0\n", "{failedQueries >= 0\n", PAGE_TEST),
    ("page: Run enabled while loading", PAGE, "disabled={running || isLoading}", "disabled={running}", PAGE_TEST),
    ("page: branch read before branches", PAGE,
     "  const list = row.branches?.length\n    ? row.branches\n    : row.branch\n      ? [row.branch]\n      : [];\n",
     "  const list = row.branch ? [row.branch] : (row.branches ?? []);\n", PAGE_TEST),
    ("page: template-literal bucket title", PAGE,
     "title={t('knowledgeDetails.corpusGapsPage.absentTitle')}",
     "title={t(`knowledgeDetails.corpusGapsPage.${'absent'}Title`)}", LOCALE_TEST),
    ("hook: no polling while running", HOOK, "        ? CoveragePollMs\n", "        ? false\n", PAGE_TEST),
    ("hook: polling never stops", HOOK, "        : false,\n", "        : CoveragePollMs,\n", PAGE_TEST),
    ("service: Auto sends an empty symbol_map", S + "services/knowledge-service.ts",
     "    data: symbolMap ? { symbol_map: symbolMap } : {},\n", "    data: { symbol_map: symbolMap },\n",
     ["src/services/__tests__/corpus-coverage-service.test.ts"]),
    ("service: read sends the map for Auto", S + "services/knowledge-service.ts",
     "    params: symbolMap ? { symbol_map: symbolMap } : {},\n", "    params: { symbol_map: symbolMap },\n",
     ["src/services/__tests__/corpus-coverage-service.test.ts"]),
    ("sidebar: corpus gaps item removed", S + "pages/dataset/sidebar/index.tsx",
     "      {\n        icon: <LucideRadar className=\"size-[1em]\" />,\n"
     "        label: t(`knowledgeDetails.corpusGaps`),\n        key: Routes.CorpusGaps,\n      },\n", "",
     ["src/pages/dataset/sidebar"]),
    ("locale: en unprobedHint removed", S + "locales/en.ts",
     "        unprobedHint:\n          'A probe query failed, so this concept was not fully probed; it is neither absent nor weak. Re-run.',\n",
     "", LOCALE_TEST),
]

GO = [
    # (name, file, old, new, go test args)
    ("go: covered arm after the failed arm", "internal/forkeval/jobs/results.go",
     "\t\tcase r.bestRank > 0 && r.bestRank <= coveredRank:\n\t\t\tname = \"covered\"\n"
     "\t\tcase r.failed > 0:\n\t\t\tname = \"unprobed\"\n",
     "\t\tcase r.failed > 0:\n\t\t\tname = \"unprobed\"\n"
     "\t\tcase r.bestRank > 0 && r.bestRank <= coveredRank:\n\t\t\tname = \"covered\"\n",
     ["-run", "TestCoverageResultGolden", "./internal/forkeval/jobs/"]),
    ("go: finishRunAnswer skips the result total", "internal/handler/fork_eval.go",
     "\t\t\t\t\tv, _ := result.Get(key)\n\t\t\t\t\tout.Set(key, v)\n",
     "\t\t\t\t\tv, _ := result.Get(key)\n\t\t\t\t\tif key != \"total\" {\n\t\t\t\t\t\tout.Set(key, v)\n\t\t\t\t\t}\n",
     ["-run", "TestGetCoverageDoneGolden", "./internal/handler/"]),
    # Map order makes this one random: 20 runs, killed if any fails (review F7).
    ("go: branches not sorted (x20)", "internal/forkeval/jobs/results.go",
     "\tsort.Strings(branches)\n\tlist := make([]any, len(branches))\n",
     "\tlist := make([]any, len(branches))\n",
     ["-run", "TestCoverageResultGolden", "-count=20", "./internal/forkeval/jobs/"]),
]

lines = []
fails = 0


def run_jest(paths):
    r = subprocess.run(["npx", "jest", *paths], cwd=web, capture_output=True, text=True, timeout=600)
    summary = [l for l in (r.stdout + r.stderr).splitlines() if l.startswith("Tests:")]
    return r.returncode, summary[-1] if summary else "no summary"


def run_go(args):
    r = subprocess.run(["timeout", "900", "docker/go-lab-test.sh", *args], cwd=wt, capture_output=True, text=True)
    summary = [l for l in (r.stdout + r.stderr).splitlines() if l.startswith(("ok", "FAIL", "--- FAIL"))]
    return r.returncode, " | ".join(summary[:3]) if summary else "no summary"


def one(name, rel, old, new, runner, args):
    global fails
    f = wt / rel
    src = f.read_text()
    if src.count(old) != 1:
        lines.append(f"ERROR {name}: anchor found {src.count(old)} times")
        fails += 1
        return
    f.write_text(src.replace(old, new))
    try:
        rc, summary = runner(args)
    finally:
        subprocess.run(["git", "checkout", "--", rel], cwd=wt, check=True)
    killed = rc != 0
    fails += 0 if killed else 1
    lines.append(f"{'KILLED' if killed else 'SURVIVED'} {name}: {summary}")


for m in WEB:
    one(*m[:4], run_jest, m[4])
for m in GO:
    one(*m[:4], run_go, m[4])

clean = subprocess.run(["git", "status", "--porcelain", "--", "web/src", "internal"], cwd=wt, capture_output=True,
                       text=True).stdout
lines.append(f"worktree clean after run: {clean.strip() == ''}")
lines.append(f"SURVIVED_OR_ERROR={fails}")
out.write_text("\n".join(lines) + "\n")
print("\n".join(lines))
sys.exit(1 if fails else 0)
