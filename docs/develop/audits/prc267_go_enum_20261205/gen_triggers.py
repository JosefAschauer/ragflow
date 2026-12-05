"""Register trigger sweep for P-RC267 (run from the repo root: python3 -B <this> > triggers.tsv).

C list (lines between the 'C, each with its re-check trigger' marker and the next top-level bullet) and every
entry-body sentence containing 'trigger', joined across wrapped lines, filtered by the package pattern."""
import re, sys
R = "docs/develop/production_bug_register.md"
PAT = re.compile(r"P-RC267|RC-26[67]\b|RC-33[23]\b|RC-342\b|RC-357\b|RC-376\b|vision_generation|fork_vision_settings|"
                 r"forksettings|PlanVisionStoreSteps|PlanDocumentPatch|vision_lifecycle|visiongateway|registry\.go|"
                 r"entity/(dataset|task)\.go|canonical_plan|settings route|settings-save|settings save|quantization|"
                 r"collection name|dataset_api_service|vision_rag\.py|task_service\.py|qdrant_conn\.py|sweep_vision|"
                 r"updateDatasetPagerankChunks|knowledgebase row|task row", re.I)
lines = open(R, encoding="utf-8").read().split("\n")
start = next(i for i, l in enumerate(lines) if "C, each with its re-check trigger" in l)
end = next(i for i in range(start + 1, len(lines)) if re.match(r"^- \*\*", lines[i]))
# C list: join continuation lines into items
item, out = None, []
for i in range(start + 1, end):
    l = lines[i]
    if re.match(r"^  - ", l):
        if item: out.append(item)
        item = [i + 1, l.strip()[2:]]
    elif item and l.startswith("    "):
        item[1] += " " + l.strip()
if item: out.append(item)
for n, t in out:
    if PAT.search(t):
        print(f"clist\t{n}\t{t}")
# bodies: paragraphs after the C list, sentence windows containing 'trigger'
text_from = end
buf, buf_start = [], None
def flush():
    if not buf: return
    para = " ".join(s.strip() for s in buf)
    for m in re.finditer(r"[^.]*\btrigger[^.]*(\.[^ .][^.]*)*\.?", para, re.I):
        s = m.group(0).strip()
        if PAT.search(s):
            print(f"body\t{buf_start}\t{s[:600]}")
for i in range(text_from, len(lines)):
    l = lines[i]
    if re.match(r"^\s*- ", l) or not l.strip():
        flush(); buf, buf_start = [l], i + 1
    else:
        buf.append(l)
flush()
