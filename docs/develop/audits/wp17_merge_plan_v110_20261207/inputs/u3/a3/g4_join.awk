# Joins the g4 input (id, file, merge_state, lab_count, merged_count, line, class, detail)
# with the rules TSV (file, regex-or-"-", verdict, evidence, note). First matching rule wins.
# Usage: awk -F'\t' -f g4_join.awk g4_rules.tsv g4_web_gone_tagfile.tsv > verdicts.tsv
# Rows with no rule go to stderr and are counted; the caller must see zero.
BEGIN { FS = "\t"; OFS = "\t"; nr = 0; miss = 0 }
FILENAME == ARGV[1] {
  if (NF >= 4) {
    nr++
    rf[nr] = $1; rre[nr] = $2; rv[nr] = $3; re[nr] = $4; rn[nr] = (NF >= 5 ? $5 : "")
  }
  next
}
FNR == 1 { print "id", "verdict", "evidence", "note"; next }
{
  id = $1; file = $2; line = $6
  found = 0
  for (i = 1; i <= nr; i++) {
    if (rf[i] != file) continue
    if (rre[i] == "-" || line ~ rre[i]) {
      print id, rv[i], re[i], rn[i]
      found = 1
      break
    }
  }
  if (!found) { miss++; print id, "UNSURE", "no rule matched", "join miss" > "/dev/stderr" }
}
END { print "rows-missing-rule", miss > "/dev/stderr" }
