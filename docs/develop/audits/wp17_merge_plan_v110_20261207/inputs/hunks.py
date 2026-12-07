import subprocess, sys, csv
wt = sys.argv[1]
out = sys.argv[2]
files = subprocess.run(["/usr/bin/git", "-C", wt, "diff", "--name-only", "--diff-filter=U"],
                       capture_output=True, text=True, check=True).stdout.split()
rows = []
for f in files:
    p = f"{wt}/{f}"
    hunks = ours = theirs = 0
    state = None
    try:
        with open(p, errors="replace") as fh:
            for line in fh:
                if line.startswith("<<<<<<< "):
                    hunks += 1; state = "o"
                elif line.startswith("||||||| ") and state:
                    state = "b"
                elif line.startswith("=======") and state:
                    state = "t"
                elif line.startswith(">>>>>>> ") and state:
                    state = None
                elif state == "o":
                    ours += 1
                elif state == "t":
                    theirs += 1
        kind = "content"
    except FileNotFoundError:
        kind = "missing"
    if hunks == 0 and kind == "content":
        kind = "no-markers"
    lab = subprocess.run(["/usr/bin/git", "-C", wt, "log", "--oneline", "db1cd5929..HEAD", "--", f],
                         capture_output=True, text=True).stdout.count("\n")
    rows.append((f, kind, hunks, ours, theirs, lab))
with open(out, "w", newline="") as fh:
    w = csv.writer(fh, delimiter="\t")
    w.writerow(["file", "kind", "hunks", "lab_lines", "tag_lines", "lab_commits"])
    w.writerows(rows)
print(len(rows), "files;", sum(r[2] for r in rows), "hunks;", sum(r[3] for r in rows), "lab lines;", sum(r[4] for r in rows), "tag lines")
