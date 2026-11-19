/*
 *  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
 *
 *  Licensed under the Apache License, Version 2.0 (the "License");
 *  you may not use this file except in compliance with the License.
 *  You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 *  Unless required by applicable law or agreed to in writing, software
 *  distributed under the License is distributed on an "AS IS" BASIS,
 *  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 *  See the License for the specific language governing permissions and
 *  limitations under the License.
 */

// Structural mdast shapes; the plugin only reads these fields.
type MdNode = {
  type: string;
  value?: string;
  children?: MdNode[];
  position?: { start: { offset?: number } };
  meta?: string | null;
  data?: unknown;
};

type SourceFile = { value?: unknown };

const BOM = '\uFEFF';

const isEdgeFiller = (node: MdNode) =>
  node.type === 'break' || (node.type === 'text' && !(node.value ?? '').trim());

// Drops breaks and whitespace-only text at both ends of a run and trims the
// outer whitespace of its first and last text node.
const trimRun = (run: MdNode[]) => {
  let start = 0;
  let end = run.length;
  while (start < end && isEdgeFiller(run[start])) start++;
  while (end > start && isEdgeFiller(run[end - 1])) end--;
  const kept = run.slice(start, end);
  if (kept.length && kept[0].type === 'text') {
    kept[0] = { ...kept[0], value: kept[0].value!.replace(/^\s+/, '') };
  }
  const last = kept.length - 1;
  if (last >= 0 && kept[last].type === 'text') {
    kept[last] = {
      ...kept[last],
      value: kept[last].value!.replace(/\s+$/, ''),
    };
  }
  return kept;
};

// The flow node mdast-util-math builds for fenced $$ math: its hast is
// pre > code.language-math, which rehype-katex renders in display mode.
const displayMathNode = (value: string): MdNode => ({
  type: 'math',
  meta: null,
  value,
  data: {
    hName: 'pre',
    hChildren: [
      {
        type: 'element',
        tagName: 'code',
        properties: { className: ['language-math', 'math-display'] },
        children: [{ type: 'text', value }],
      },
    ],
  },
});

/**
 * remark-math parses `$$…$$` that does not open a line (as preprocessLaTeX
 * emits for `\[…\]`, and as models write) as inline math, so it renders at
 * text size. This lifts such a node, when it is a direct child of a
 * paragraph, into display math by splitting the paragraph around it. Math
 * nested in phrasing (emphasis, links), headings and table cells stays inline,
 * and so does math in a paragraph holding raw HTML, whose tag pairs a split
 * would separate. Runs after remark-math and before remark-breaks.
 */
export const remarkDisplayMath = () => (tree: MdNode, file: SourceFile) => {
  const source = String(file.value ?? '');
  // micromark skips a leading BOM, so its offsets are one short of the source.
  const shift = source.startsWith(BOM) ? 1 : 0;

  const isDisplayMath = (node: MdNode) => {
    const offset = node.position?.start.offset;
    return (
      node.type === 'inlineMath' &&
      typeof offset === 'number' &&
      source.startsWith('$$', offset + shift)
    );
  };

  const liftable = (node: MdNode) =>
    node.type === 'paragraph' &&
    node.children!.some(isDisplayMath) &&
    !node.children!.some((child) => child.type === 'html');

  const split = (paragraph: MdNode) => {
    const out: MdNode[] = [];
    let run: MdNode[] = [];
    const flush = () => {
      const kept = trimRun(run);
      if (kept.length) out.push({ type: 'paragraph', children: kept });
      run = [];
    };
    for (const child of paragraph.children!) {
      if (isDisplayMath(child)) {
        flush();
        out.push(displayMathNode(child.value ?? ''));
      } else {
        run.push(child);
      }
    }
    flush();
    return out;
  };

  const walk = (parent: MdNode) => {
    if (!parent.children) return;
    parent.children = parent.children.flatMap((child) => {
      if (liftable(child)) return split(child);
      walk(child);
      return [child];
    });
  };

  walk(tree);
};
