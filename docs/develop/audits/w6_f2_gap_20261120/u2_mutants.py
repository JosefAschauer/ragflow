"""W6 f2 U2 mutant run: each mutant edits one file in the worktree, runs the named Jest paths and must FAIL them;
the file is then restored with `git checkout`. Usage: python3 -I u2_mutants.py <worktree> <out file>."""

import pathlib
import subprocess
import sys

wt, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
web = wt / "web"

S = "web/src/"
MUTANTS = [
    # (name, file, old, new, jest paths)
    ("highlight: sanitizer removed", S + "components/highlight-markdown/index.tsx",
     "          RehypeSanitizeAssistantMarkdown,\n", "", ["src/components/highlight-markdown"]),
    ("markdown-content: sanitizer removed", S + "components/markdown-content/index.tsx",
     "  RehypeSanitizeAssistantMarkdown,\n  rehypeWrapReference,\n", "  rehypeWrapReference,\n",
     ["src/components/markdown-content"]),
    ("markdown-content: sanitizer swapped after the wrapper", S + "components/markdown-content/index.tsx",
     "  RehypeSanitizeAssistantMarkdown,\n  rehypeWrapReference,\n",
     "  rehypeWrapReference,\n  RehypeSanitizeAssistantMarkdown,\n", ["src/components/markdown-content"]),
    ("next-markdown: sanitizer removed (math off)", S + "components/next-markdown-content/index.tsx",
     "? [rehypeRaw, RehypeSanitizeAssistantMarkdown, rehypeWrapReference]", "? [rehypeRaw, rehypeWrapReference]",
     ["src/components/next-markdown-content"]),
    ("next-markdown: extra plugin after the sanitizer (math off)", S + "components/next-markdown-content/index.tsx",
     "? [rehypeRaw, RehypeSanitizeAssistantMarkdown, rehypeWrapReference]",
     "? [rehypeRaw, RehypeSanitizeAssistantMarkdown, rehypeWrapReference, rehypeWrapReference]",
     ["src/components/next-markdown-content"]),
    ("floating: sanitizer removed", S + "components/floating-chat-widget-markdown.tsx",
     "          rehypeRaw,\n          RehypeSanitizeAssistantMarkdown,\n", "          rehypeRaw,\n",
     ["src/components/__tests__/floating-chat-widget-markdown.test.tsx"]),
    ("floating: urlTransform dropped", S + "components/floating-chat-widget-markdown.tsx",
     "        urlTransform={assistantUrlTransform}\n", "", ["src/components/__tests__/floating-chat-widget-markdown.test.tsx"]),
    ("next-search: sanitizer removed", S + "pages/next-search/markdown-content/index.tsx",
     "          rehypeRaw,\n          RehypeSanitizeAssistantMarkdown,\n", "          rehypeRaw,\n",
     ["src/pages/next-search/markdown-content"]),
    ("next-search test: mock omits assistantUrlTransform", S + "pages/next-search/markdown-content/__tests__/index.test.tsx",
     "  assistantUrlTransform: jest.fn(),\n", "", ["src/pages/next-search/markdown-content"]),
    ("census: markdown-viewer imports rehype-raw", S + "pages/skills/components/markdown-viewer.tsx",
     "import ReactMarkdown from 'react-markdown';\n",
     "import ReactMarkdown from 'react-markdown';\nimport rehypeRaw from 'rehype-raw';\nvoid rehypeRaw;\n",
     ["src/constants/__tests__/assistant-markdown-renderers.test.ts"]),
    ("locale: zh OCR key removed (ratchet)", S + "locales/zh.ts",
     "      ocrScanAuto: '自动',\n", "", ["src/pages/dataset/setting/fork-profile/__tests__/locale-keys.test.ts"]),
    ("locale: en knowledgeDetails.chunkMethod removed", S + "locales/en.ts",
     "      chunkMethod: 'Chunking method',\n", "", ["src/pages/dataset/setting/fork-profile/__tests__/locale-keys.test.ts"]),
    ("locale: string-default skip restored", S + "pages/dataset/setting/fork-profile/__tests__/locale-keys.test.ts",
     "    for (const m of body.matchAll(new RegExp(`\\\\bt\\\\(\\\\s*${KEY}`, 'g'))) {\n",
     "    for (const m of body.matchAll(new RegExp(`\\\\bt\\\\(\\\\s*${KEY}(\\\\s*,\\\\s*['\"\\`])?`, 'g'))) {\n"
     "      if (m[2]) continue;\n",
     ["src/pages/dataset/setting/fork-profile/__tests__/locale-keys.test.ts"]),
    ("G8: old EnableAutoGenerateItem end marker", S + "pages/dataset/setting/fork-profile/__tests__/artifact-enrichment-toggle.test.ts",
     "    'export function HeadingPrefixToggle',\n", "    'export function EnableAutoGenerateItem',\n",
     ["src/pages/dataset/setting/fork-profile/__tests__/artifact-enrichment-toggle.test.ts"]),
]

# Remove checked={!!field.value} from ArtifactEnrichmentToggle only: the first occurrence after its declaration.
TOGGLE_FILE = S + "pages/dataset/setting/fork-profile/configuration/common-item.tsx"

lines = []
fails = 0


def run(paths):
    r = subprocess.run(["npx", "jest", *paths], cwd=web, capture_output=True, text=True, timeout=600)
    summary = [l for l in (r.stdout + r.stderr).splitlines() if l.startswith("Tests:")]
    return r.returncode, summary[-1] if summary else "no summary"


def restore(rel):
    subprocess.run(["git", "checkout", "--", rel], cwd=wt, check=True)


def one(name, rel, old, new, paths, text=None):
    global fails
    f = wt / rel
    src = f.read_text()
    if text is None:
        if src.count(old) != 1:
            lines.append(f"ERROR {name}: anchor found {src.count(old)} times")
            fails += 1
            return
        text = src.replace(old, new)
    f.write_text(text)
    try:
        rc, summary = run(paths)
    finally:
        restore(rel)
    killed = rc != 0
    fails += 0 if killed else 1
    lines.append(f"{'KILLED' if killed else 'SURVIVED'} {name}: {summary}")


for m in MUTANTS:
    one(*m)

src = (wt / TOGGLE_FILE).read_text()
start = src.index("export function ArtifactEnrichmentToggle")
at = src.index("checked={!!field.value}", start)
one("G8: toggle loses checked={!!field.value}", TOGGLE_FILE, None, None,
    ["src/pages/dataset/setting/fork-profile/__tests__/artifact-enrichment-toggle.test.ts"],
    text=src[:at] + "checked={field.value}" + src[at + len("checked={!!field.value}"):])

clean = subprocess.run(["git", "status", "--porcelain", "--", "web/src"], cwd=wt, capture_output=True, text=True).stdout
lines.append(f"worktree clean after run: {clean.strip() == ''}")
lines.append(f"SURVIVED_OR_ERROR={fails}")
out.write_text("\n".join(lines) + "\n")
print("\n".join(lines))
sys.exit(1 if fails else 0)
