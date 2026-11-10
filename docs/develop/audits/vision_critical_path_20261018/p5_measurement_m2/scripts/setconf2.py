# setconf2.py ORIG LIVE K C BUDGET — write ORIG into LIVE in place (same inode, mode kept), adding canonical_parallel K,
# canonical_lookahead_slots C and canonical_lookahead_children BUDGET after fork_sidecar.vision_slots;
# "restore" in place of K writes ORIG byte for byte.
import sys
orig, live = sys.argv[1], sys.argv[2]
text = open(orig).read()
if sys.argv[3] != "restore":
    k, c, b = int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
    anchor = "  vision_slots: 3\n"
    assert text.count(anchor) == 1
    text = text.replace(anchor, anchor + "  # Measurement M2 (P5, temporary): look-ahead K, C and child budget B.\n"
                        f"  canonical_parallel: {k}\n  canonical_lookahead_slots: {c}\n  canonical_lookahead_children: {b}\n")
with open(live, "r+") as f:
    f.seek(0); f.write(text); f.truncate()
