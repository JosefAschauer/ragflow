# Assign each remerge-diff file block to one review unit by path; C1 doc paths are excluded.
function unit(p) {
  if (p == "docs/develop/go_lab_rebase_prompt.md" || p == "internal/migration/README.md") return "excluded_c1";
  if (p ~ /^web\//) return "s4_web";
  if (p ~ /^internal\/service\//) return "s1_service";
  if (p ~ /^internal\/(ingestion|agent|agentic_rag|engine|parser|utility|forkquery|forksettings|deepdoc|harness)\//) return "s3_ingest_agent_engine";
  return "s2_platform";
}
/^diff --git / { p=$3; sub(/^a\//,"",p); out=unit(p) ".diff"; print p > (unit(p) ".paths") }
out != "" { print > out }
