// RC-201: renders LaTeX shapes through HighLightMarkdown's real pipeline and KaTeX:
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

// [name, input as the model sent it, a substring the correct MathML must contain, rows expected (mtr count or null)]
const cases = [
  ['P1 doubled inline command', String.raw`Then \\(\\Delta = b^2\\) holds.`, '<mi mathvariant="normal">Δ</mi>', null],
  ['P2 doubled block frac', String.raw`\\[\\frac{a}{b}\\]`, '<mfrac>', null],
  ['P3 doubled aligned row break', String.raw`\\[\\begin{aligned} a &= 1 \\\\ b &= 2 \\end{aligned}\\]`, '<mtable', 2],
  ['P5 row break with spacing, doubled', String.raw`\\[\\begin{matrix} a \\[2pt] b \\end{matrix}\\]`, '<mtable', 2],
  ['P9 row break with spacing, single', String.raw`\[ \begin{matrix} a \\[2pt] b \end{matrix} \]`, '<mtable', 2],
  ['P12 single row break', String.raw`\[ \begin{aligned} a \\ b \end{aligned} \]`, '<mtable', 2],
  ['P13 row break before one letter', String.raw`\\[\begin{aligned} a\\b \end{aligned}\\]`, '<mtable', 2],
  ['P14 inline control space', String.raw`\\(\\alpha\\ x\\)`, '<mi>α</mi>', null],
];

let bad = 0;
for (const [name, input, must, rows] of cases) {
  const html = render(input);
  const errors = (html.match(/katex-error/g) || []).length;
  const mathml = (html.match(/<math[\s\S]*?<\/math>/g) || []).join('');
  const mtr = (mathml.match(/<mtr>/g) || []).length;
  const ok = errors === 0 && mathml.includes(must) && (rows === null || mtr === rows);
  if (!ok) bad++;
  const text = mathml.replace(/<annotation[\s\S]*?<\/annotation>/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
  console.log(`${ok ? 'OK ' : 'BAD'}\t${name}\terrors=${errors}\tmtr=${mtr}\t${text}`);
}
console.log(`BAD=${bad}/${cases.length}`);
process.exitCode = bad ? 1 : 0;
