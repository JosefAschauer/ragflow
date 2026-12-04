"""Recount of the production bug register's lab classes, one state per record.

Run from the repository root: python3 -B docs/develop/audits/register_recount_20261204/recount.py
Prints the per-state tally over every record and the cross-check against the register's
triage-section lists. Writes classes.tsv next to this script.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REG = 'docs/develop/production_bug_register.md'
TABLE = 'docs/develop/audits/register_triage_20261201/table.md'

# State of the 392 pass records (RC-1..377 with 232a/b, PB-1..5, CAND-1..8): table.md, 2026-12-01.
state = {}
for line in open(TABLE):
    cells = [c.strip() for c in line.split('|')]
    if len(cells) < 4 or not re.match(r'^(RC|PB|CAND)-', cells[1]):
        continue
    rid, st, cls = cells[1], cells[2], cells[3]
    state[rid] = 'DONE' if st == 'DONE' else ('parent' if cls == '-' else cls)
assert len(state) == 392, len(state)

# Moves of pass records recorded in the triage section of the register.
MOVES = {
    'RC-103': ('A', 'D'),      # 2026-12-01, sidecar output guard
    'RC-157': ('A', 'DONE'),   # 2026-12-01, binary 23c090b5
    'RC-139': ('B', 'DONE'),   # 2026-12-01, binary 23c090b5
    'RC-344': ('C', 'DONE'),   # C -> B 2026-12-03, B -> DONE 2026-12-04 (merge dc630a3e3)
}
for rid, (old, new) in MOVES.items():
    assert state[rid] == old, (rid, state[rid], old)
    state[rid] = new

# Records registered after the pass, with the class their own entry states (provisional ones under their class).
POST = {
    378: 'C', 379: 'C', 380: 'C', 381: 'C', 382: 'C', 383: 'B', 384: 'C', 385: 'C', 386: 'C', 387: 'C',
    388: 'C', 389: 'C', 390: 'C', 391: 'C', 392: 'C', 393: 'C', 394: 'C', 395: 'C', 396: 'C', 397: 'C',
    398: 'C', 399: 'C', 400: 'C', 401: 'C', 402: 'C', 403: 'C', 404: 'C', 405: 'C', 406: 'C', 407: 'D',
    408: 'DONE', 409: 'C', 410: 'A', 411: 'B', 412: 'C', 413: 'C', 414: 'C', 415: 'D', 416: 'C', 417: 'A',
    418: 'C', 419: 'C', 420: 'C', 421: 'C', 422: 'D', 423: 'C', 424: 'C', 425: 'D', 426: 'C', 427: 'D',
    428: 'C', 429: 'D', 430: 'C', 431: 'C', 432: 'C',
}
for n, cls in POST.items():
    state['RC-%d' % n] = cls

# The RC ids defined in the register's entries section equal the table's, each defined once. PB and CAND
# records are not checked here (the candidates carry no id).
L = open(REG).read().split('\n')
start = next(i for i, l in enumerate(L) if l.startswith('## Entries'))
seen = []
for l in L[start:]:
    # Defining forms only: "RC-N:", "RC-N (" or "RC-N**". Group heads ("RC-N to RC-M") and notes ("RC-N is …")
    # are not definitions.
    m = re.match(r'^\s*- \*\*(RC-\d+[a-z]?)(?::| \(|\*\*)', l)
    if m:
        seen.append(m.group(1))
rc_reg = set(seen)
rc_tab = {i for i in state if i.startswith('RC-')}
errors = []
dups = sorted({i for i in seen if seen.count(i) > 1})
if dups:
    errors.append('RC ids defined more than once: %s' % dups)
if rc_reg != rc_tab:
    errors.append('register vs table RC ids: only register %s, only table %s'
                  % (sorted(rc_reg - rc_tab), sorted(rc_tab - rc_reg)))

# Cross-check against the triage section's C and D lists (bullet-leading ids only).
tri_end = next(i for i, l in enumerate(L) if l.startswith('## Entries'))
tri = L[next(i for i, l in enumerate(L) if l.startswith('## Lab triage')):tri_end]
sec = None
listed = {'C': set(), 'D': set()}
for l in tri:
    if l.startswith('- **C, each'):
        sec = 'C'
        continue
    if l.startswith('- **D, closed'):
        sec = 'D'
        continue
    if l.startswith('- **'):
        sec = None
        continue
    if sec == 'C':
        m = re.match(r'^  - ((?:RC|CAND|PB)-\d+[a-z]?):', l)
        if m:
            listed['C'].add(m.group(1))
    elif sec == 'D':
        listed['D'].update(re.findall(r'\b((?:RC|CAND|PB)-\d+[a-z]?)\b', l))
for cls in ('C', 'D'):
    have = {i for i, s in state.items() if s == cls}
    print('%s list: listed-not-%s %s; %s-not-listed %s' % (
        cls, cls, sorted(listed[cls] - have), cls, sorted(have - listed[cls])))

order = ['DONE', 'A', 'B', 'C', 'D', 'UNSETTLED', 'parent']
tally = {k: 0 for k in order}
for s in state.values():
    tally[s] += 1
print('records', len(state), '=', ' + '.join('%s %d' % (k, tally[k]) for k in order))

def sortkey(rid):
    p, n = rid.split('-', 1)
    m = re.match(r'(\d+)([a-z]?)', n)
    return (['PB', 'CAND', 'RC'].index(p), int(m.group(1)), m.group(2))

with open(os.path.join(HERE, 'classes.tsv'), 'w') as f:
    f.write('id\tstate\n')
    for rid in sorted(state, key=sortkey):
        f.write('%s\t%s\n' % (rid, state[rid]))
for e in errors:
    print('ERROR', e)
sys.exit(1 if errors else 0)
