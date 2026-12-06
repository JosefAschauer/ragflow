"""U0-T mutation check: each mutant must make UpdateTests/ClosureTests fail. Restores vendor_tool.py afterwards."""
import subprocess
import sys
from pathlib import Path

SIDECAR = Path("/home/jo/rf/ragflow_go-u0/vision_sidecar")
TOOL = SIDECAR / "vendor_tool.py"
ORIGINAL = TOOL.read_bytes()

MUTANTS = [
    ("M1 re-port closure over the fork blob", "            blobs[name] = data\n            re_ported.append(name)",
     "            blobs[name] = blob\n            re_ported.append(name)"),
    ("M2 refusals naming a re-ported file skipped", "        text = key_text(key)\n",
     "        text = key_text(key)\n        if key[1] in re_port or key[2] in re_port:\n            continue\n"),
    ("M3 fork_sha256 keeps the original", '"lab_change": {"fork_sha256": digest,',
     '"lab_change": {"fork_sha256": (entry or {}).get("lab_change", {}).get("fork_sha256", digest),'),
    ("M4 record merged with the old one", '"register": list(record["register"])}}',
     '"register": list(record["register"]) + (entry or {}).get("lab_change", {}).get("register", [])}}'),
    ("M5 re-port not in changed", "set(retired) | set(re_ported))", "set(retired))"),
    ("M6 re-port equal to the fork blob allowed", "            if data == blob:\n", "            if False:\n"),
    ("M7 not-vendored re-port allowed", "        if name not in manifest[\"files\"]:\n            raise ValueError(\"--re-port names a path that is not vendored",
     "        if False:\n            raise ValueError(\"--re-port names a path that is not vendored"),
    ("M8 record unchecked", "        check_lab_change_record(name, record)\n        if not (", "        if not ("),
    ("M9 no metadata review of re-ported bytes", "        review_metadata(name, data)\n", ""),
    ("M10 overlapping decisions allowed", "    if twice:\n", "    if False:\n"),
    ("M11 unmoved retire writes no blob", "                if name in unmoved:\n                    files[name] = plain\n                    blobs[name] = blob\n",
     "                if name in unmoved:\n                    files[name] = plain\n"),
    ("M12 unmoved retire reported as updated", "                    blobs[name] = blob\n                    retired.append(name)\n                elif entry[\"commit\"] == head:",
     "                    blobs[name] = blob\n                    updated.append(name)\n                elif entry[\"commit\"] == head:"),
    ("M13 retire-lab-change accepts an unmoved lab change", "                if name in retire:\n                    raise ValueError(\"nothing to retire: the fork blob",
     "                if False:\n                    raise ValueError(\"nothing to retire: the fork blob"),
    ("M14 unmoved flag on a moved lab change falls to the decision refusal", "            elif name in unmoved:\n                raise",
     "            elif False:\n                raise"),
    ("M15 unmoved flag on a plain entry accepted", "    for name in unmoved:\n        if name not in retired:", "    for name in unmoved:\n        if False:"),
    ("M16 accepted count is the total", "            if accept[text] == excess:", "            if accept[text] == after.violations[key]:"),
    ("M17 accepted count at least", "            if accept[text] == excess:", "            if accept[text] >= excess:"),
    ("M18 unseen acceptance ignored", "    for text in sorted(set(accept) - seen):", "    for text in []:"),
    ("M19 module key accepted", '        if text.split(" ", 1)[0] == "module":', "        if False:"),
    ("M20 count unchecked", "        if type(count) is not int or count < 1:", "        if False:"),
    ("M21 refusal without the key", 'refusals.append("%s [key: %s=%d]" % (closure_message(', 'refusals.append("%s%.0s%.0s" % (closure_message('),
    ("M22 accepted still refused", "                accepted.append(key_text(key, excess))\n                continue\n",
     "                accepted.append(key_text(key, excess))\n"),
    ("M23 CLI drops the unmoved retire", "args.retire_lab_change, args.retire_unmoved_lab_change, re_port, accept)",
     "args.retire_lab_change, [], re_port, accept)"),
    ("M24 CLI path check only for retire", '("--retire-unmoved-lab-change", args.retire_unmoved_lab_change), ("--re-port", re_port)):',
     "):"),
    ("M25 not-taken check only for retire", "    for flag, names in decisions:\n        if set(names)", "    for flag, names in decisions[:1]:\n        if set(names)"),
    ("M26 re-port record types unchecked (sol r1 #1)", '        if not (isinstance(record["reason"], str)',
     '        if False and (isinstance(record["reason"], str)'),
    ("M27 CLI count by isdigit (sol r1 #2)", 'not re.fullmatch(r"[0-9]+", count)', "not count.isdigit()"),
    ("M28 accept only at excess 1 (sol r1 #4)", "            if accept[text] == excess:", "            if accept[text] == excess == 1:"),
]

results = []
try:
    for name, old, new in MUTANTS:
        source = ORIGINAL.decode()
        if source.count(old) != 1:
            results.append((name, "BAD MUTANT (anchor count %d)" % source.count(old)))
            continue
        TOOL.write_text(source.replace(old, new))
        run = subprocess.run([sys.executable, "-B", "-m", "unittest", "test_vendor.UpdateTests", "test_vendor.ClosureTests"],
                             cwd=SIDECAR, capture_output=True, text=True, timeout=300)
        tail = run.stderr.strip().splitlines()[-1] if run.stderr.strip() else ""
        failing = sorted({l.split(" ")[1] for l in run.stderr.splitlines() if l.startswith(("FAIL:", "ERROR:"))})
        results.append((name, ("KILLED " if run.returncode else "SURVIVED ") + tail + " " + ",".join(failing)))
finally:
    TOOL.write_bytes(ORIGINAL)
for name, verdict in results:
    print("%-70s %s" % (name, verdict))
assert TOOL.read_bytes() == ORIGINAL
sys.exit(0 if all(v.startswith("KILLED") for _, v in results) else 1)
