/**
 * The wiring contract of every assistant-markdown renderer (the renderers
 * that pass `rehype-raw` to react-markdown). Jest cannot run the real
 * react-markdown or rehype pipeline (ESM-only), so the suites mock them and
 * check the wiring here; the real allow-list's behaviour is checked by
 * docs/develop/audits/rc192_web_jest_20261118/pipeline_replay.mjs.
 *
 * The contract: the exact rehype plugin list, with the sanitizer directly
 * after `rehype-raw` and every later plugin known (KaTeX emits markup the
 * allow-list does not cover, so nothing unknown may run after it), and
 * `urlTransform` is the shared `assistantUrlTransform`.
 */

/** A slot for the renderer's own `rehypeWrapReference` (not exported). */
export const LOCAL_PLUGIN = Symbol('renderer-local rehype plugin');

type MarkdownProps = { rehypePlugins?: unknown[]; urlTransform?: unknown };

export function expectAssistantMarkdownWiring(
  props: MarkdownProps | undefined,
  expected: {
    plugins: unknown[];
    urlTransform: unknown;
  },
) {
  const known = expected.plugins.filter((p) => p !== LOCAL_PLUGIN);
  // A mock that forgot an export would compare undefined with undefined.
  for (const value of [...known, expected.urlTransform]) {
    expect(value).toBeDefined();
  }
  expect(new Set(known).size).toBe(known.length);

  expect(props).toBeDefined();
  const plugins = props!.rehypePlugins ?? [];
  expect(plugins).toHaveLength(expected.plugins.length);
  expected.plugins.forEach((want, i) => {
    if (want === LOCAL_PLUGIN) {
      expect(typeof plugins[i]).toBe('function');
      expect(known).not.toContain(plugins[i]);
    } else {
      expect(plugins[i]).toBe(want);
    }
  });
  expect(props!.urlTransform).toBe(expected.urlTransform);
}
