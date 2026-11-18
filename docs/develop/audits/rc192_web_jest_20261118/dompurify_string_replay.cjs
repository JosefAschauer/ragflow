// RC-205 evidence: what ragflow_p1's HighLightMarkdown string pass (DOMPurify.sanitize on the markdown string after
// preprocessLaTeX) does to code text. String level only (jsdom + DOMPurify); not a browser render.
// Usage: node dompurify_string_replay.cjs <web/node_modules dir>
const nm = process.argv[2].replace(/\/?$/, '/');
const { JSDOM } = require(nm + 'jsdom');
const DOMPurify = require(nm + 'dompurify')(new JSDOM('').window);
const cases = {
  // The embed dialog's snippet (web/src/pages/next-search/embed-app-modal.tsx:75-81), shortened.
  embed_fence: '```html\n<iframe src="https://x/y" style="width:100%"></iframe>\n```',
  inline_code: 'Code: `a < b && <T>(y)`',
  xss_control: 'hi <img src=x onerror=alert(1)>',
};
for (const [name, input] of Object.entries(cases)) {
  console.log(`${name}\t${JSON.stringify(input)}\t=>\t${JSON.stringify(DOMPurify.sanitize(input))}`);
}
