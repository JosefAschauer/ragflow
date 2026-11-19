// RC-226 (copied from RC-201's render_replay.mjs, relative-import loader): renders LaTeX shapes through HighLightMarkdown's real pipeline and KaTeX:
//   preprocessLaTeX (from the given chat.ts) -> react-markdown with MarkdownRemarkPlugins
//   -> rehype [rehype-raw, RehypeSanitizeAssistantMarkdown, rehype-katex] -> static HTML.
// Loader as in audits/rc192_web_jest_20261118/pipeline_replay.mjs. Pass the old or new chat.ts to compare.
// Per case it prints the KaTeX error count, the rendered MathML <mi>/<mo> text and whether it matches the expectation.
// Usage: node render_replay.mjs <repo root> <web/node_modules dir> <chat.ts path>
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

const [repo, nodeModules, chatPath] = process.argv.slice(2);
const require = createRequire(nodeModules.replace(/\/?$/, '/'));
const imp = async (m) => import(pathToFileURL(require.resolve(m)).href);
const { transformSync } = require('esbuild');

const loadTs = async (rel) => {
  const src = readFileSync(`${repo}/web/src/${rel}`, 'utf8');
  let { code } = transformSync(src, { loader: 'ts', format: 'esm' });
  code = code.replace(/from\s+['"]([^'"]+)['"]/g, (whole, spec) => {
    // RC-226: a relative import of a sibling .ts module is loaded the same way.
    // The sibling must have no imports of its own (remark-display-math.ts has none).
    if (spec.startsWith('./')) {
      const sib = readFileSync(`${repo}/web/src/${rel.replace(/[^/]*$/, '')}${spec.slice(2)}.ts`, 'utf8');
      const js = transformSync(sib, { loader: 'ts', format: 'esm' }).code;
      if (/\bfrom\s+['"]/.test(js)) throw new Error(`sibling ${spec} has imports`);
      return `from 'data:text/javascript;base64,${Buffer.from(js).toString('base64')}'`;
    }
    if (spec.startsWith('.') || spec.startsWith('@/')) throw new Error(`unmapped import ${spec} in ${rel}`);
    return `from '${pathToFileURL(require.resolve(spec)).href}'`;
  });
  return import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`);
};

const React = (await imp('react')).default;
const { renderToStaticMarkup } = await imp('react-dom/server');
const Markdown = (await imp('react-markdown')).default;
const rehypeRaw = (await imp('rehype-raw')).default;
const rehypeKatex = (await imp('rehype-katex')).default;
const { RehypeSanitizeAssistantMarkdown } = await loadTs('constants/markdown-rehype-plugins.ts');
const { MarkdownRemarkPlugins } = await loadTs('constants/markdown-remark-plugins.ts');

// preprocessLaTeX and every top-level const before it, from the start of the LaTeX section.
const chat = readFileSync(chatPath, 'utf8');
const start = chat.indexOf('const BLOCK_MATH_RE');
const end = chat.indexOf('\n};', chat.indexOf('export const preprocessLaTeX')) + 3;
const latexJs = transformSync(chat.slice(start, end), { loader: 'ts', format: 'esm' }).code;
const { preprocessLaTeX } = await import(`data:text/javascript;base64,${Buffer.from(latexJs).toString('base64')}`);

const render = (input) =>
  renderToStaticMarkup(
    React.createElement(
      Markdown,
      { remarkPlugins: MarkdownRemarkPlugins, rehypePlugins: [rehypeRaw, RehypeSanitizeAssistantMarkdown, rehypeKatex] },
      preprocessLaTeX(input),
    ),
  );

const BOM = String.fromCharCode(0xfeff);
// [name, input as the model sent it, display count, katex count, katex errors, extra check or null]
const cases = [
  ['bracket alone', String.raw`\[\frac{a}{b}\]`, 1, 1, 0, null],
  ['model one-line $$', String.raw`$$\frac{a}{b}$$`, 1, 1, 0, null],
  ['mid sentence', String.raw`See \[x^2\] here.`, 1, 1, 0, /^<p>See<\/p>\n<span class="katex-display">[\s\S]*<p>here\.<\/p>$/],
  ['mid sentence, newlines', 'See\n' + String.raw`\[x^2\]` + '\nhere.', 1, 1, 0, /^<p>See<\/p>\n<span class="katex-display">[\s\S]*<p>here\.<\/p>$/],
  ['two in a paragraph', 'A $$x$$ and $$y$$ end', 2, 2, 0, null],
  ['tight list item', '- item ' + String.raw`\[x^2\]` + '\n- next', 1, 1, 0, /<li>item\n<span class="katex-display">/],
  ['loose list item', '- item\n\n  ' + String.raw`\[x^2\]` + '\n\n- next', 1, 1, 0, /<li>\n<p>item<\/p>\n<span class="katex-display">/],
  ['blockquote', '> q ' + String.raw`\[x^2\]` + ' r', 1, 1, 0, /<blockquote>\n<p>q<\/p>\n<span class="katex-display">/],
  ['table cell (stays inline)', '| a | b |\n|---|---|\n| ' + String.raw`\[x^2\]` + ' | y |', 0, 1, 0, null],
  ['heading (stays inline)', '## H ' + String.raw`\[x^2\]`, 0, 1, 0, null],
  ['emphasis (stays inline)', '*see ' + String.raw`\[x^2\]` + '*', 0, 1, 0, null],
  ['link (stays inline)', '[' + String.raw`\[x^2\]` + '](http://a.b)', 0, 1, 0, null],
  ['single dollar', 'a $x$ b', 0, 1, 0, null],
  ['inline paren', String.raw`a \(x\) b`, 0, 1, 0, null],
  ['already fenced', '$$\nx\n$$', 1, 1, 0, null],
  ['hard breaks', 'a  \n' + String.raw`\[x\]` + '  \nb', 1, 1, 0, /^<p>a<\/p>\n<span class="katex-display">[\s\S]*<p>b<\/p>$/],
  ['three dollars', '$$$x$$$', 1, 1, 0, null],
  ['trailing period (F2)', String.raw`where \[E=mc^2\].`, 1, 1, 0, /<p>\.<\/p>$/],
  ['trailing citation (F2)', String.raw`energy \[E=mc^2\] [ID:1]`, 1, 1, 0, /<p>\[ID:1\]<\/p>$/],
  ['raw html sup (F3, stays inline)', String.raw`a <sup>\[x\]</sup> c`, 0, 1, 0, /<sup><span class="katex">/],
  ['leading BOM (F1)', BOM + String.raw`\[x\]`, 1, 1, 0, null],
  ['leading BOM, single dollar (F1)', BOM + String.raw`\$$x$ y`, 0, 1, 0, null],
  ['old markers (accepted: error before and after)', 'fact ##1$$ more ##2$$ end', 0, 0, 1, null],
];

let bad = 0;
for (const [name, input, wantDisplay, wantKatex, wantErr, extra] of cases) {
  const html = render(input);
  const display = (html.match(/class="katex-display"/g) || []).length;
  const katex = (html.match(/class="katex"/g) || []).length;
  const errors = (html.match(/katex-error/g) || []).length;
  const emptyP = html.includes('<p></p>');
  const ok = display === wantDisplay && katex === wantKatex && errors === wantErr && !emptyP && (!extra || extra.test(html));
  if (!ok) bad++;
  console.log(`${ok ? 'OK ' : 'BAD'}\t${name}\tdisplay=${display}/${wantDisplay}\tkatex=${katex}/${wantKatex}\terrors=${errors}/${wantErr}\temptyP=${emptyP}${extra ? `\textra=${extra.test(html)}` : ''}`);
}
console.log(`BAD=${bad}/${cases.length}`);
process.exitCode = bad ? 1 : 0;
