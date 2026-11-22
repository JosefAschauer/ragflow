"""Apply each RC-237 (a)/(b) mutant alone in the worktree, run its pins, restore."""
import os
import shutil
import subprocess
import sys

WT = "/home/jo/rf/ragflow_go-rc237ab"
SP = os.path.dirname(os.path.abspath(__file__))
SYM = "internal/forkeval/symbols/symbols.go"
H = "internal/handler/fork_eval.go"
API = "internal/server/api/fork_eval.go"
RUN = "internal/forkeval/jobs/runner.go"
PINS = "TestDetect|DetectReadError|ConfigUnreadable|TestEvaluationDetectReadError"
PKGS = ["./internal/forkeval/symbols/", "./internal/forkeval/jobs/", "./internal/handler/", "./internal/server/api/"]

MUTANTS = [
    ("M1 drop KB error", SYM, "\t\t\tfailures = append(failures, err)\n", ""),
    ("M2 drop meta error", SYM, "return nil, errors.Join(append(failures, err)...)", "return nil, errors.Join(failures...)"),
    ("M3 last error wins", SYM, "return nil, errors.Join(append(failures, err)...)", "return nil, err"),
    ("M4 always error", SYM, "\treturn nil, errors.Join(failures...)\n}", "\treturn nil, errors.New(\"x\")\n}"),
    ("M5 handler ignores error", H, "\tcase err != nil:\n\t\treturn \"\", symbols.ReadFailure, true\n", ""),
    ("M6 auto_ready omitted", H, "\t\tif transient {\n\t\t\tanswer.Set(\"auto_ready\", false)\n\t\t}\n", "\t\t_ = transient\n"),
    ("M7 refresh on error", H, "\t\tif transient {\n\t\t\tanswer.Set(\"auto_ready\", false)\n",
     "\t\tif transient {\n\t\t\th.Maps.RefreshAsync()\n\t\t\tanswer.Set(\"auto_ready\", false)\n"),
    ("M8 config refusal transient", H, "\tcase errors.Is(err, symbols.ErrConfigUnreadable):\n\t\treturn \"\", symbols.ConfigUnreadable, false\n", ""),
    ("M9 adapter unwrapped", API, "fmt.Errorf(\"%w: %w\", symbols.ErrConfigUnreadable, err)", "fmt.Errorf(\"%w\", err)"),
    ("M10 runner drops domains", RUN, "domains, _ := r.deps.Domains(r.ctx, []string{k.dataset}, maps.KnownDomains)",
     "domains, derr := r.deps.Domains(r.ctx, []string{k.dataset}, maps.KnownDomains)\n\tif derr != nil {\n\t\tdomains = nil\n\t}"),
    ("M11 domains before error", H, "\tdomains, err := h.Detect(ctx, []string{id}, maps.KnownDomains)\n",
     "\tdomains, err := h.Detect(ctx, []string{id}, maps.KnownDomains)\n\tif n, _ := symbols.Select(domains, maps.Available); n != \"\" {\n\t\treturn n, \"\", false\n\t}\n"),
]

env = dict(os.environ, GO_LAB_BUILD="/home/jo/rf/ragflow-go-lab/build-u2adm",
           LAB_RUNTIME_VISION="/home/jo/rf/ragflow_go/.runtime/vision")
results = []
only = set(sys.argv[1:])
for name, path, old, new in MUTANTS:
    if only and name.split()[0] not in only:
        continue
    full = os.path.join(WT, path)
    backup = os.path.join(SP, "mutant_backup")
    shutil.copyfile(full, backup)
    try:
        src = open(full).read()
        if src.count(old) != 1:
            results.append((name, "NOT APPLIED (pattern count %d)" % src.count(old), ""))
            continue
        open(full, "w").write(src.replace(old, new))
        log = os.path.join(SP, "mutant_%s.log" % name.split()[0])
        with open(log, "w") as f:
            rc = subprocess.run(["timeout", "1700", "bash", "docker/go-lab-test.sh", *PKGS, "-v", "-run", PINS],
                                cwd=WT, env=env, stdout=f, stderr=subprocess.STDOUT).returncode
        failed = [l.split()[2] for l in open(log) if l.startswith("--- FAIL")]
        build = any("build failed" in l or "[build failed]" in l for l in open(log))
        verdict = "KILLED" if failed else ("BUILD FAILED" if build or rc else "SURVIVED")
        results.append((name, verdict, ", ".join(failed)))
    finally:
        shutil.copyfile(backup, full)
for r in results:
    print(" | ".join(r))
