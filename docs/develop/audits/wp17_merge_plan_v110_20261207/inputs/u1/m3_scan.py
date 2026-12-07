"""Heuristic M3 fixture scan: per test file, list Knowledgebase literals whose
owner (UserID, else CreatedBy) has no valid UserTenant literal in the dataset's
tenant. Literal string fields only; variables are reported as '?'."""
import os
import re
import sys

src = sys.argv[1]


def blocks(text, head):
    out = []
    for m in re.finditer(head, text):
        i = m.end()
        depth = 1
        j = i
        while j < len(text) and depth:
            if text[j] == '{':
                depth += 1
            elif text[j] == '}':
                depth -= 1
            j += 1
        out.append((text.count('\n', 0, m.start()) + 1, text[i:j - 1]))
    return out


def field(body, name):
    m = re.search(r'\b' + name + r':\s*("([^"]*)"|[A-Za-z_][\w\.\[\]]*)', body)
    if not m:
        return None
    return m.group(2) if m.group(2) is not None else '?' + m.group(1)


for fn in sorted(os.listdir(src)):
    text = open(os.path.join(src, fn)).read()
    kbs = blocks(text, r'entity\.Knowledgebase\{')
    kbs += blocks(text, r'(?m)^\s*\{(?=\s*ID:\s*"[^"]*",[^\n]*TenantID:)')  # slice elements
    uts = blocks(text, r'entity\.UserTenant\{')
    members = set()
    for _, b in uts:
        members.add((field(b, 'UserID'), field(b, 'TenantID')))
    sql_ut = re.findall(r"user_tenant[^\n]*", text)
    flagged = []
    for line, b in kbs:
        if 'TenantID' not in b:
            continue
        owner = field(b, 'UserID') or field(b, 'CreatedBy')
        tenant = field(b, 'TenantID')
        if owner is None or tenant is None:
            continue
        if owner == tenant:
            continue
        if (owner, tenant) in members:
            continue
        flagged.append((line, owner, tenant, field(b, 'Permission')))
    if flagged:
        print(fn, 'UT literals:', len(uts), 'sql user_tenant lines:', len(sql_ut))
        for f in flagged:
            print('   L%d owner=%s tenant=%s perm=%s' % f)
