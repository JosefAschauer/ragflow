#!/usr/bin/env python3
"""G9 Go mutation runner: each mutant overlays one file read-only and must FAIL its pins."""
import os
import pathlib
import subprocess
import sys

WT = pathlib.Path("/home/jo/rf/ragflow_go-g9")
OUT = pathlib.Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)

ACTIVE_BLOCK = (
    "\thasActiveTasks, err := h.documentService.HasActiveIngestionTasks(ctx, datasetID)\n"
    "\tif err != nil {\n"
    "\t\tcommon.Warn(\"failed to check active ingestion tasks\", zap.Error(err))\n"
    "\t\t// Keep polling when the authoritative dataset-wide check is unavailable;\n"
    "\t\t// otherwise an active task on another page could be missed.\n"
    "\t\thasActiveTasks = true\n"
    "\t}\n"
)


def move_active(src: str) -> str:
    assert src.count(ACTIVE_BLOCK) == 1
    src = src.replace(ACTIVE_BLOCK, "", 1)
    anchor = '\tcommon.RespondSuccess(c, gin.H{"total": total, "docs": docs, "has_active_tasks": hasActiveTasks}'
    assert src.count(anchor) == 1
    return src.replace(anchor, ACTIVE_BLOCK + anchor, 1)


H = "internal/handler/document.go"
E = "internal/entity/document.go"
D = "internal/dao/task.go"
S = "internal/service/document/document_active.go"
HP = ("./internal/handler/", "TestListDocumentsAnswersTheEnrichmentStamp|TestMapDocumentListItemLeavesTheEnrichmentStampOut|TestListDocumentsChecksActiveTasks")
DP = ("./internal/dao/", "TestListByKBIDWithOptionsScansTheEnrichmentStamp|TestCountActiveEnrichmentByDatasetID")
SP = ("./internal/service/document/", "TestHasActiveIngestionTasksCountsInFlightEnrichment")

MUTANTS = [
    ("M1 key unconditional in mapDocumentListItem", H, HP,
     lambda s: s.replace('\t\t"meta_fields":            metaFields,\n',
                         '\t\t"meta_fields":            metaFields,\n\t\t"artifact_enrichment_version": doc.ArtifactEnrichmentVersion,\n', 1)),
    ("M2 drop fork-branch set", H, HP,
     lambda s: s.replace('\t\tdoc["artifact_enrichment_version"] = enrichmentVersions[ids[i]]\n', "", 1)),
    ("M3 wrong gorm column", E, DP,
     lambda s: s.replace('gorm:"column:artifact_enrichment_version" json:"-"', 'gorm:"column:artifact_enrichment_ver" json:"-"', 1)),
    ("M4 lower bound > 0", D, DP, lambda s: s.replace("AND progress >= 0 AND progress < 1 AND doc_id", "AND progress > 0 AND progress < 1 AND doc_id", 1)),
    ("M5 upper bound <= 1", D, DP, lambda s: s.replace("AND progress >= 0 AND progress < 1 AND doc_id", "AND progress >= 0 AND progress <= 1 AND doc_id", 1)),
    ("M6 drop task_type filter", D, DP, lambda s: s.replace('Where("task_type = ? AND progress >= 0', 'Where("(task_type = ? OR 1=1) AND progress >= 0', 1)),
    ("M7 drop kb restriction", D, DP, lambda s: s.replace("WHERE kb_id = ?)", "WHERE kb_id = ? OR 1=1)", 1)),
    ("M8 published rows only", D, DP, lambda s: s.replace("AND progress < 1 AND doc_id", "AND progress < 1 AND chunk_ids LIKE '%\"published\":true%' AND doc_id", 1)),
    ("M9 drop enrichment OR", S, SP, lambda s: s.replace("\tcount, err = s.taskDAO.CountActiveEnrichmentByDatasetID(ctx, dao.DB, datasetID)\n", "\t_ = s.taskDAO\n", 1)),
    ("M10 swallow enrichment error", S, SP, lambda s: s.replace("\tif err != nil {\n\t\treturn false, err\n\t}\n\treturn count > 0, nil", "\tif err != nil {\n\t\treturn false, nil\n\t}\n\treturn count > 0, nil", 1)),
    ("M11 active check after list read", H, HP, move_active),
]

env = dict(os.environ, GO_LAB_BUILD="/home/jo/rf/ragflow-go-lab/build-u2adm",
           LAB_RUNTIME_VISION="/home/jo/rf/ragflow_go/.runtime/vision")
results = []
for i, (name, rel, (pkg, run), fn) in enumerate(MUTANTS, 1):
    src = (WT / rel).read_text()
    mutated = fn(src)
    if mutated == src:
        results.append(f"{name}: NOT APPLIED")
        continue
    mfile = OUT / f"m{i}_{pathlib.Path(rel).name}"
    mfile.write_text(mutated)
    env["BUILDER_EXTRA"] = f"-v {mfile}:/src/{rel}:ro"
    log = OUT / f"m{i}.out"
    with log.open("w") as fh:
        rc = subprocess.run(["timeout", "900", "bash", "docker/go-lab-test.sh", pkg, "-run", run],
                            cwd=WT, env=env, stdout=fh, stderr=subprocess.STDOUT).returncode
    text = log.read_text()
    fails = [l for l in text.splitlines() if l.startswith("--- FAIL") or l.startswith("    --- FAIL")]
    build_err = "[build failed]" in text or "cannot use" in text or "undefined:" in text
    verdict = "KILLED" if rc != 0 and fails else ("BUILD-FAIL" if build_err else ("SURVIVED" if rc == 0 else f"rc={rc}"))
    results.append(f"{name}: {verdict} {' | '.join(fails)[:200]}")
    print(results[-1], flush=True)

(OUT / "summary.txt").write_text("\n".join(results) + "\n")
print("\n".join(results))
