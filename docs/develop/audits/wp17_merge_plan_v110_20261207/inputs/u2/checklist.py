"""U2 work list: each conflicted path from hunks.tsv with its U2 layer (plan §7) and its res file (group_G*.txt).
Deterministic; run from inputs/. Output: u2/checklist.tsv sorted by layer, then path."""
import csv, os, glob
here = os.path.dirname(os.path.abspath(__file__)); base = os.path.join(here, '..')
group = {}
for g in ('G1', 'G2a', 'G2b', 'G3', 'G4'):
    for line in open(os.path.join(base, f'group_{g}.txt')):
        if line.strip():
            group[line.split('\t')[0]] = g
L = [(1, ('internal/entity/', 'internal/common/', 'internal/utility/', 'internal/storage/', 'internal/config/', 'internal/server/bootstrap/', 'internal/server/config')),
     (2, ('internal/dao/', 'internal/engine/', 'internal/migration/')),
     (4, ('internal/service/dataset/', 'internal/service/document/', 'internal/service/file/', 'internal/service/chunk/', 'internal/service/nlp/', 'internal/service/datasetartifact/')),
     (3, ('internal/service/',)),
     (5, ('internal/ingestion/', 'internal/syncer/', 'internal/agent/', 'internal/agentic_rag/', 'internal/handler/', 'internal/router/', 'internal/admin/')),
     (6, ('internal/server/', 'cmd/')),
     (7, ('web/',))]
def layer(p):
    for n, prefixes in L:
        if p.startswith(prefixes):
            return n
    return 0  # repo-level (docs, build, docker): resolved with layer 6
rows = list(csv.DictReader(open(os.path.join(base, 'hunks.tsv')), delimiter='\t'))
out = sorted(((layer(r['file']), r['file'], r['kind'], r['hunks'], group.get(r['file'], '?'), f"res_{group.get(r['file'],'?')}.md") for r in rows))
with open(os.path.join(here, 'checklist.tsv'), 'w') as fh:
    fh.write('layer\tfile\tkind\thunks\tgroup\tres\tstatus\tnote\n')
    for o in out:
        fh.write('\t'.join(map(str, o)) + '\t\t\n')
from collections import Counter
print(Counter(o[0] for o in out), Counter(o[2] for o in out), 'unmapped:', [o[1] for o in out if o[4] == '?'])
