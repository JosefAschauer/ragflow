# setconf.py ORIG LIVE K C — write ORIG into LIVE in place (same inode), adding canonical_parallel K and
# canonical_lookahead_slots C after fork_sidecar.vision_slots unless K=1 and C=0 (then LIVE = ORIG byte for byte).
import sys
orig, live, k, c = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
text = open(orig).read()
if not (k == 1 and c == 0):
    anchor = "  vision_slots: 3\n"
    assert text.count(anchor) == 1
    text = text.replace(anchor, anchor + "  # Measurement M (P5, temporary): look-ahead K and C.\n"
                        f"  canonical_parallel: {k}\n  canonical_lookahead_slots: {c}\n")
with open(live, "r+") as f:
    f.seek(0); f.write(text); f.truncate()
