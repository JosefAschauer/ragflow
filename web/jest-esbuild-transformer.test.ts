/**
 * @jest-environment node
 */
// esbuild refuses to load under jsdom (its TextEncoder is not node's).
// Pins for jest-esbuild-transformer.cjs (register RC-206, rebase prompt L70):
// one case per input shape. Each case compiles a snippet through the
// transformer and runs the result with a recording `require` and `jest`.
// eslint-disable-next-line @typescript-eslint/no-require-imports
const transformer =
  require('./jest-esbuild-transformer.cjs').createTransformer();

function run(source: string, filename: string) {
  const { code } = transformer.process(source, `/virtual/${filename}`);
  const log: string[] = [];
  const fakeJest = {
    mock: (name: string) => log.push(`mock:${name}`),
    unmock: (name: string) => log.push(`unmock:${name}`),
  };
  const fakeRequire = (name: string) => {
    // jest-hoist reads the jest object through @jest/globals
    if (name === '@jest/globals') return { jest: fakeJest };
    log.push(`require:${name}`);
    return { value: 1, Thing: function Thing() {} };
  };
  const module = { exports: {} as Record<string, unknown> };
  // eslint-disable-next-line @typescript-eslint/no-implied-eval
  new Function('require', 'module', 'exports', 'jest', 'React', code)(
    fakeRequire,
    module,
    module.exports,
    fakeJest,
    { createElement: () => null },
  );
  return { log, exports: module.exports };
}

describe('jest-esbuild-transformer', () => {
  it('tsx with jest.mock: imported type in an annotation and JSX compile; mock runs first', () => {
    const { log } = run(
      [
        "import { Thing } from 'dep';",
        "import type { Other } from 'types-only';",
        "jest.mock('dep');",
        'const t: Thing = new Thing();',
        'const o: Other | undefined = undefined;',
        'export const el = <div>{String(t)}{String(o)}</div>;',
      ].join('\n'),
      'a.test.tsx',
    );
    expect(log).toEqual(['mock:dep', 'require:dep']);
  });

  it('ts with jest.mock and JSX compiles, like the esbuild tsx loader for .ts', () => {
    const { log } = run(
      [
        "import { value } from 'dep';",
        "jest.mock('dep');",
        'export const el = <span>{value}</span>;',
      ].join('\n'),
      'b.test.ts',
    );
    expect(log).toEqual(['mock:dep', 'require:dep']);
  });

  it('jest.unmock alone is hoisted above the imports', () => {
    const { log } = run(
      [
        "import { value } from 'dep';",
        "jest.unmock('dep');",
        'export const v = value;',
      ].join('\n'),
      'c.test.ts',
    );
    expect(log).toEqual(['unmock:dep', 'require:dep']);
  });

  it('a bare class field exists with and without jest.mock', () => {
    const body = [
      'class Holder { field: number | undefined; }',
      "export const has = 'field' in new Holder();",
    ];
    const plain = run(body.join('\n'), 'd.test.ts');
    const mocked = run(
      ["import 'dep';", "jest.mock('dep');", ...body].join('\n'),
      'e.test.ts',
    );
    expect(plain.exports.has).toBe(true);
    expect(mocked.exports.has).toBe(true);
  });

  it('js with jest.mock keeps an import that is not referenced (side effects)', () => {
    const { log } = run(
      ["import { value } from 'side-effect';", "jest.mock('dep');"].join('\n'),
      'f.test.js',
    );
    expect(log).toEqual(['mock:dep', 'require:side-effect']);
  });

  it('ts with jest.mock drops an import used only as a type', () => {
    const { log } = run(
      [
        "import { Shape } from 'types-only';",
        "jest.mock('dep');",
        'export const s: Shape | null = null;',
      ].join('\n'),
      'i.test.ts',
    );
    expect(log).toEqual(['mock:dep']);
  });

  it('a generic jest.mock<T>( split across lines is still hoisted', () => {
    const { log } = run(
      [
        "import { value } from 'dep';",
        'jest',
        "  .mock<typeof import('dep')>('dep');",
        'export const v = value;',
      ].join('\n'),
      'j.test.ts',
    );
    expect(log).toEqual(['mock:dep', 'require:dep']);
  });

  it('jest.mock( only inside a comment compiles and defines import.meta.env', () => {
    const { exports } = run(
      [
        '// jest.mock( appears only here',
        'export const env = import.meta.env;',
      ].join('\n'),
      'g.test.ts',
    );
    expect(exports.env).toEqual({});
  });

  it('a file without jest calls compiles and keeps its value import', () => {
    const { log, exports } = run(
      ["import { value } from 'dep';", 'export const v: number = value;'].join(
        '\n',
      ),
      'h.ts',
    );
    expect(log).toEqual(['require:dep']);
    expect(exports.v).toBe(1);
  });
});
