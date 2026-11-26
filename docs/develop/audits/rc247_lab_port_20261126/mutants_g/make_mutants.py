"""RC-247 U-G: write each gateway mutant as a full copy of its file (<name>.go.mut) plus its diff (<name>.diff).
run_mutants.sh overlays each copy read-only onto the builder's /src and runs the forkquery pins. Each edit must
match exactly once in the committed file. Usage: python3 -B make_mutants.py <repo>"""
import difflib
import sys
from pathlib import Path

REPO = Path(sys.argv[1])
HERE = Path(__file__).resolve().parent
SHAPES, GATEWAY = "internal/forkquery/shapes.go", "internal/forkquery/gateway.go"

MUTANTS = {
    # the plan's two gateway mutants
    "accepts_cascade_without_has_vector": (SHAPES,
        "if err != nil || !ok || len(must) != 2 || !hasGlobalVector(must[1]) {",
        "if err != nil || !ok || len(must) < 1 {"),
    "accepts_plain_without_has_vector": (SHAPES,
        "if err != nil || !mustOK || !mustNotOK || len(plainMust) != 1 || len(mustNot) != 1 || !hasGlobalVector(mustNot[0]) {",
        "if err != nil || !mustOK || len(plainMust) != 1 || mustNotOK && len(mustNot) > 1 {"),
    "accepts_unequal_bases": (SHAPES,
        "if !reflect.DeepEqual(must[0], plainMust[0]) {",
        "if false {"),
    # one per remaining check of the split parser
    "accepts_other_vector_name": (SHAPES,
        'condition["has_vector"] == visionGlobalVector',
        'condition["has_vector"] != nil'),
    "accepts_unequal_queries": (SHAPES,
        'if !reflect.DeepEqual(cascade["query"], plain["query"]) {',
        "if false {"),
    "accepts_unequal_limits": (SHAPES,
        "if plainLimit != limit {",
        "if plainLimit != limit && false {"),
    "skips_base_leaf_check": (SHAPES,
        "return e.checkFilter(must[0], visionSearchLeaf)\n}",
        "return nil\n}"),
    "ignores_extra_prefetches": (SHAPES,
        "\tcase 2:\n\t\treturn shapeVisionSplit, e.checkSplitStage1(prefetch[0], prefetch[1])\n\t}\n\treturn \"\", refuse(RefusalBody)",
        "\t}\n\treturn shapeVisionSplit, e.checkSplitStage1(prefetch[0], prefetch[1])"),
    "admits_single_cascade_s23": (SHAPES,
        "\tcase 1:\n\t\tstage1, _, err := plainStage1(prefetch[0])\n",
        "\tcase 1:\n"
        "\t\tif cascade, ok := prefetch[0].(map[string]any); ok && cascade[\"prefetch\"] != nil {\n"
        "\t\t\tglobal, err := requireKeys(cascade[\"prefetch\"], []string{\"query\", \"using\", \"filter\", \"limit\"})\n"
        "\t\t\tif err != nil {\n\t\t\t\treturn \"\", err\n\t\t\t}\n"
        "\t\t\treturn shapeVisionSplit, e.checkFilter(global[\"filter\"], visionSearchLeaf)\n\t\t}\n"
        "\t\tstage1, _, err := plainStage1(prefetch[0])\n"),
    # the wrappers' and stages' exact key sets
    "cascade_wrapper_admits_should": (SHAPES,
        'withGlobal, err := forkindex.StrictObject(global["filter"], "must")',
        'withGlobal, err := forkindex.StrictObject(global["filter"], "must", "should")'),
    "plain_wrapper_admits_more_must_not": (SHAPES,
        "len(mustNot) != 1 || !hasGlobalVector(mustNot[0])",
        "len(mustNot) < 1 || !hasGlobalVector(mustNot[0])"),
    "cascade_outer_admits_filter": (SHAPES,
        'cascade, err := requireKeys(first, []string{"query", "using", "limit", "prefetch"})',
        'cascade, err := requireKeys(first, []string{"query", "using", "limit", "prefetch"}, "filter")'),
    "plain_stage_admits_nested_prefetch": (SHAPES,
        'stage, err := requireKeys(value, []string{"query", "using", "filter", "limit"})',
        'stage, err := requireKeys(value, []string{"query", "using", "filter", "limit"}, "prefetch")'),
    # the counter
    "vision_query_unsplit_counter": (GATEWAY,
        'e.admit("vision_query_" + shape)',
        'e.admit("vision_query" + shape[:0])'),
}

for name, (path, old, new) in MUTANTS.items():
    source = (REPO / path).read_text(encoding="utf-8")
    if source.count(old) != 1:
        raise SystemExit("%s: %d matches" % (name, source.count(old)))
    mutated = source.replace(old, new)
    (HERE / (name + ".go.mut")).write_text(mutated, encoding="utf-8")
    (HERE / (name + ".diff")).write_text("".join(difflib.unified_diff(
        source.splitlines(True), mutated.splitlines(True), "a/" + path, "b/" + path)), encoding="utf-8")
    (HERE / (name + ".target")).write_text(path + "\n", encoding="utf-8")
print(" ".join(MUTANTS))
