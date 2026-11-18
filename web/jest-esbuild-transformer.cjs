// Jest transformer: esbuild compiles every file to cjs and defines
// `import.meta.env` and `import.meta.glob`, which source files read at module
// scope and which do not exist under jest's cjs runtime.
// Files that call a method jest-hoist hoists first go through babel (jest-hoist,
// with preset-typescript stripping types) so those calls run above the imports.
// The babel options keep the result equal to the esbuild-only path: JSX parses
// in .ts (esbuild loads .ts as tsx), bare class fields stay, and .js/.jsx keep
// value imports. Pins: jest-esbuild-transformer.test.ts.
const path = require('node:path');
const esbuild = require('esbuild');
const babel = require('@babel/core');
const jestHoist = require('babel-plugin-jest-hoist');

const supportedLoaders = ['js', 'jsx', 'ts', 'tsx', 'json'];
// Over-matching (a comment, a string) only costs a babel pass.
const hoistedCall =
  /\bjest\s*\.\s*(mock|unmock|deepUnmock|enableAutomock|disableAutomock)\b/;

module.exports = {
  createTransformer() {
    return {
      process(content, filename) {
        const ext = path.extname(filename).slice(1);
        const loader =
          ext === 'ts' ? 'tsx' : supportedLoaders.includes(ext) ? ext : 'text';
        let source = content;
        if (hoistedCall.test(content)) {
          source = babel.transformSync(content, {
            filename,
            plugins: [
              jestHoist,
              require('@babel/plugin-transform-modules-commonjs'),
            ],
            presets: [
              [
                require('@babel/preset-typescript'),
                {
                  allExtensions: true,
                  isTSX: true,
                  allowDeclareFields: true,
                  onlyRemoveTypeImports: ext === 'js' || ext === 'jsx',
                },
              ],
            ],
            sourceType: 'module',
          }).code;
        }
        const result = esbuild.transformSync(source, {
          loader,
          format: 'cjs',
          target: 'es2018',
          sourcemap: true,
          sourcesContent: false,
          sourcefile: filename,
          define: {
            'import.meta.env': '{}',
            // Vite's glob import; jestImportMetaGlob is set in jest-setup.ts
            'import.meta.glob': 'jestImportMetaGlob',
          },
        });
        return { code: result.code, map: JSON.parse(result.map) };
      },
    };
  },
};
