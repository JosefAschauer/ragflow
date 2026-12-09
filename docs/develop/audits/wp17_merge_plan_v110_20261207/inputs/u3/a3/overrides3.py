"""Lead overrides for the A3 rows new on T4 (freeze 3): each line was intact at T3 and rewritten by the U3 fix batch
(newrows_check.tsv: file in git diff 3e38ece76 4578af07d, count T3 >= lab, count T4 < lab). Appends to lead_overrides.tsv."""
import csv
UNIT = {
 "internal/dao/file_object.go": "F5 (S2-F1, RC-592): merge guard refuses a non-folder; comment reworded",
 "internal/service/file/file_folder.go": "F5 (RC-594, R1 r2): initSkillsFolder picks folder-typed rows",
 "internal/ingestion/service/ingestion_service.go": "F2/F3 (S3-C1/S3-C2): gate returns the persisted status; terminalRunStatus",
 "internal/service/ingestion_task_service.go": "F3 (S3-C2): MarkCompletedIfGeneration returns (string, error)",
 "internal/service/ingestion_task_gate_test.go": "F3: unit gate tests take the new result",
 "internal/service/ingestion_task_gate_mysql_integration_test.go": "F3 (R4): runGate/awaitGate carry both results",
 "internal/service/document/sync_document.go": "F6 (S1-F3, RC-593): skip re-check under the parse lock; comment extended",
 "internal/service/document/sync_document_test.go": "F6 (R2): case 1 of TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow reworded",
 "internal/ingestion/service/fork_done_gate_test.go": "RC-602 (lead check, outside the reviewed plan): lifecycleSpy.waitFailed; F3 runTask result",
}
rows = [r for r in csv.DictReader(open("newrows_check.tsv"), delimiter="\t") if r["class"] == "RESIDUAL"]
assert all(r["ok"] == "True" for r in rows)
with open("u3/a3/lead_overrides.tsv", "a", newline="") as fh:
    w = csv.writer(fh, delimiter="\t")
    for r in rows:
        w.writerow([r["id"], "RULED",
            f"git diff 3e38ece76 4578af07d -- {r['file']} (count lab {r['lab']}, T3 {r['T3']}, T4 {r['T4']}); u3_fix_plan.md §3 {UNIT[r['file']].split(' ')[0]}",
            f"U3-end freeze 3: rewritten by the U3 fix batch, {UNIT[r['file']]}"])
print("appended", len(rows))
