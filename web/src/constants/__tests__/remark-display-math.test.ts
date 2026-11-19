import { remarkDisplayMath } from '../remark-display-math';

// RC-226 pins (design: docs/develop/audits/rc226_display_math_20261119/design.md).
// Trees are built by hand as remark-math leaves them; `at` is the node's
// offset in the source string react-markdown parsed.

type N = Record<string, any>;

const BOM = String.fromCharCode(0xfeff);
const text = (value: string): N => ({ type: 'text', value });
const br = (): N => ({ type: 'break' });
const math = (value: string, at?: number): N => ({
  type: 'inlineMath',
  value,
  ...(at === undefined ? {} : { position: { start: { offset: at } } }),
});
const p = (...children: N[]): N => ({ type: 'paragraph', children });
const root = (...children: N[]): N => ({ type: 'root', children });

const run = (tree: N, source: string) => {
  remarkDisplayMath()(tree as any, { value: source });
  return tree;
};

const display = (value: string): N => ({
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

describe('remarkDisplayMath', () => {
  it('D1/D11 replaces a paragraph holding only $$x$$ by one flow math node', () => {
    const tree = run(root(p(math('x', 0))), '$$x$$');
    expect(tree.children).toEqual([display('x')]);
  });

  it('D2 splits a sentence around the formula and trims the edges', () => {
    const src = 'See $$x$$ here.';
    const tree = run(root(p(text('See '), math('x', 4), text(' here.'))), src);
    expect(tree.children).toEqual([
      p(text('See')),
      display('x'),
      p(text('here.')),
    ]);
  });

  it('D3 lifts several formulas in one paragraph', () => {
    const src = 'A $$x$$ and $$y$$ end';
    const tree = run(
      root(
        p(text('A '), math('x', 2), text(' and '), math('y', 12), text(' end')),
      ),
      src,
    );
    expect(tree.children).toEqual([
      p(text('A')),
      display('x'),
      p(text('and')),
      display('y'),
      p(text('end')),
    ]);
  });

  it('D4 leaves single-dollar math inline', () => {
    const para = p(text('a '), math('x', 2), text(' b'));
    const tree = run(root(para), 'a $x$ b');
    expect(tree.children).toEqual([p(text('a '), math('x', 2), text(' b'))]);
  });

  it('D5 leaves math without a position inline', () => {
    const tree = run(root(p(math('x'))), '$$x$$');
    expect(tree.children).toEqual([p(math('x'))]);
  });

  it('D6 leaves math nested in emphasis inline', () => {
    const em = { type: 'emphasis', children: [math('x', 1)] };
    const tree = run(root(p(em)), '*$$x$$*');
    expect(tree.children).toEqual([
      p({ type: 'emphasis', children: [math('x', 1)] }),
    ]);
  });

  it('D7 leaves math in a table cell and in a heading inline', () => {
    const cell = { type: 'tableCell', children: [math('x', 2)] };
    const table = {
      type: 'table',
      children: [{ type: 'tableRow', children: [cell] }],
    };
    const heading = { type: 'heading', depth: 2, children: [math('y', 13)] };
    const tree = run(root(table, heading), '| $$x$$ |\n## $$y$$');
    expect(tree.children[0].children[0].children[0].children).toEqual([
      math('x', 2),
    ]);
    expect(tree.children[1].children).toEqual([math('y', 13)]);
  });

  it('D8 lifts inside a list item', () => {
    const item = {
      type: 'listItem',
      spread: false,
      children: [p(text('item '), math('x', 7))],
    };
    const tree = run(root({ type: 'list', children: [item] }), '- item $$x$$');
    expect(tree.children[0].children[0].children).toEqual([
      p(text('item')),
      display('x'),
    ]);
  });

  it('D9 lifts inside a blockquote', () => {
    const quote = {
      type: 'blockquote',
      children: [p(text('q '), math('x', 4), text(' r'))],
    };
    const tree = run(root(quote), '> q $$x$$ r');
    expect(tree.children[0].children).toEqual([
      p(text('q')),
      display('x'),
      p(text('r')),
    ]);
  });

  it('D10 drops breaks and whitespace text at run edges', () => {
    const src = 'a  \n$$x$$  \nb';
    const tree = run(
      root(
        p(text('a'), br(), text(' '), math('x', 4), text(' '), br(), text('b')),
      ),
      src,
    );
    expect(tree.children).toEqual([p(text('a')), display('x'), p(text('b'))]);
  });

  it('D12 lifts three-dollar math', () => {
    const tree = run(root(p(math('x', 0))), '$$$x$$$');
    expect(tree.children).toEqual([display('x')]);
  });

  it('D13 keeps interior breaks and newlines of a run', () => {
    const src = 'a  \nb\nc $$x$$';
    const tree = run(
      root(p(text('a'), br(), text('b\nc '), math('x', 8))),
      src,
    );
    expect(tree.children).toEqual([
      p(text('a'), br(), text('b\nc')),
      display('x'),
    ]);
  });

  it('D14 lifts inside a footnote definition', () => {
    const def = {
      type: 'footnoteDefinition',
      identifier: '1',
      children: [p(text('n '), math('x', 8))],
    };
    const tree = run(root(def), '[^1]: n $$x$$');
    expect(tree.children[0].children).toEqual([p(text('n')), display('x')]);
  });

  it('D15 keeps interior whitespace-only text', () => {
    const em = { type: 'emphasis', children: [text('a')] };
    const strong = { type: 'strong', children: [text('b')] };
    const tree = run(
      root(p(em, text(' '), strong, text(' '), math('x', 10))),
      '*a* **b** $$x$$',
    );
    expect(tree.children).toEqual([p(em, text(' '), strong), display('x')]);
  });

  it('D16 lifts behind a leading BOM (offsets skip it)', () => {
    const tree = run(root(p(math('x', 0))), `${BOM}$$x$$`);
    expect(tree.children).toEqual([display('x')]);
  });

  it('D17 keeps single-dollar math inline behind a leading BOM', () => {
    // Source after the BOM: \$$x$ y -- an escaped dollar, then $x$ at offset 2.
    const para = p(text('$'), math('x', 2), text(' y'));
    const tree = run(root(para), `${BOM}\\$$x$ y`);
    expect(tree.children).toEqual([p(text('$'), math('x', 2), text(' y'))]);
  });

  it('D18 does not split a paragraph holding raw HTML', () => {
    const src = 'a <sup>$$x$$</sup> c';
    const para = p(
      text('a '),
      { type: 'html', value: '<sup>' },
      math('x', 7),
      { type: 'html', value: '</sup>' },
      text(' c'),
    );
    const tree = run(root(para), src);
    expect(tree.children).toHaveLength(1);
    expect(tree.children[0].children[2]).toEqual(math('x', 7));
  });

  it('D19 keeps a trailing run as its own paragraph', () => {
    const tree = run(
      root(p(text('where '), math('x', 6), text('.'))),
      'where $$x$$.',
    );
    expect(tree.children).toEqual([
      p(text('where')),
      display('x'),
      p(text('.')),
    ]);
  });
});
