"""List every res_G*.md table row that depends on a D-ruling, a must-keep, or is marked inferred.
Output: TSV (res_file, line, file_or_section, row_text). Deterministic; the lead reads each row against PLAN §1/§3/§8."""
import re, sys, glob, os
here = os.path.dirname(os.path.abspath(__file__))
pat = re.compile(r'\bD\d+[a-z]?\b|\bDX\b|\bDX-u\b|\bD[A-Z]\b|inferred|must-keep|G1-[abcd]', re.I)
out = []
for f in sorted(glob.glob(os.path.join(here, '..', 'res_G*.md'))):
    section = ''
    for n, line in enumerate(open(f, errors='replace'), 1):
        if line.startswith('#'):
            section = line.strip('# \n')
        if line.startswith('|') and not re.match(r'^\|\s*-', line) and pat.search(line):
            out.append((os.path.basename(f), n, section, line.strip()))
for r in out:
    print('\t'.join(map(str, r)))
print(len(out), 'rows', file=sys.stderr)
