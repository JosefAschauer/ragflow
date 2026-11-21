// RC-229: renders assistant markdown through the renderers' sanitize stage with the real packages
//   react-markdown (MarkdownRemarkPlugins, assistantUrlTransform) -> rehype [rehype-raw, sanitize, rehype-katex]
// with MarkdownSanitizeSchema loaded from <repo root>. This is highlight-markdown's plugin list; the other four
// renderers add rehypeWrapReference after sanitize, which cannot bring an attribute back. Prints one line per case:
// OK/BAD, the case, the output. Attack cases are OK when no `srcset` survives; legitimate cases are OK without a
// KaTeX error and, for the picture case, with its fallback <img src>. They are printed so the before and after runs
// can be diffed (`diff <(grep legit_ before.out) <(grep legit_ after.out)`).
// Usage: node srcset_replay.mjs <repo root> <web/node_modules dir>
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

const [repo, nodeModules] = process.argv.slice(2);
const require = createRequire(nodeModules.replace(/\/?$/, '/'));
const imp = async (m) => import(pathToFileURL(require.resolve(m)).href);
const { transformSync } = require('esbuild');
const loadTs = async (rel) => {
  const src = readFileSync(`${repo}/web/src/${rel}`, 'utf8');
  let { code } = transformSync(src, { loader: 'ts', format: 'esm' });
  code = code.replace(/from\s+['"]([^'"]+)['"]/g, (whole, spec) => {
    // A relative import of a sibling .ts module without imports of its own (remark-display-math.ts), as in
    // audits/rc226_display_math_20261119/pipeline_replay.mjs.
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
const rehypeSanitize = (await imp('rehype-sanitize')).default;
const { MarkdownSanitizeSchema, assistantUrlTransform } = await loadTs('constants/markdown-rehype-plugins.ts');
const { MarkdownRemarkPlugins } = await loadTs('constants/markdown-remark-plugins.ts');

const render = (input) =>
  renderToStaticMarkup(
    React.createElement(
      Markdown,
      {
        remarkPlugins: MarkdownRemarkPlugins,
        rehypePlugins: [rehypeRaw, [rehypeSanitize, MarkdownSanitizeSchema], rehypeKatex],
        urlTransform: assistantUrlTransform,
      },
      input,
    ),
  );

const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';
const legit = {
  code_fence: '```ts\nconst a: Array<number> = [];\n```',
  inline_math: 'Energy $E = mc^2$ holds.',
  display_math: 'Before\n\n$$\n\\frac{a}{b}\n$$\n\nAfter',
  think: '<details class="think"><summary>Thinking...</summary>reasoning</details>\n\nAnswer.',
  table: '| a | b |\n|---|---|\n| 1 | 2 |',
  md_image: '![chart](https://example.org/chart.png)',
  data_img: `<img src="${PNG}" alt="inline">`,
  picture_img_fallback: '<picture><source srcset="https://example.org/a.webp"><img src="https://example.org/a.png" alt="a"></picture>',
  video_source_src: '<video controls><source src="https://example.org/v.mp4"></video>',
};
const attacks = {
  source_data_srcset: `<picture><source srcset="${PNG}"><img src="https://example.org/a.png" alt="a"></picture>`,
  source_js_srcset: '<picture><source srcset="javascript:alert(1)"><img alt="b"></picture>',
  source_data_srcset_descriptor: `<picture><source srcset="${PNG} 2x, https://example.org/b.png 1x"><img alt="c"></picture>`,
  source_remote_srcset: '<picture><source srcset="https://tracker.example/p.gif"><img alt="d"></picture>',
  bare_source_srcset: '<source srcset="data:image/svg+xml;base64,PHN2Zy8+">',
};

let bad = 0;
for (const [name, input] of Object.entries(legit)) {
  const out = render(input);
  const ok = !/katex-error/.test(out) && (name !== 'picture_img_fallback' || /<img src="https:/.test(out));
  if (!ok) bad++;
  console.log(`${ok ? 'OK ' : 'BAD'}\tlegit_${name}\t${out.replace(/\n/g, '\\n')}`);
}
for (const [name, input] of Object.entries(attacks)) {
  const out = render(input);
  const gone = !/srcset/i.test(out);
  if (!gone) bad++;
  console.log(`${gone ? 'OK ' : 'BAD'}\tattack_${name}\t${out.replace(/\n/g, '\\n')}`);
}
console.log(`BAD=${bad}`);
process.exitCode = bad ? 1 : 0;
