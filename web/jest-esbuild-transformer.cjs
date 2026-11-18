// Jest transformer: esbuild compiles every file to cjs and defines
// `import.meta.env` and `import.meta.glob`, which source files read at module
// scope and which do not exist under jest's cjs runtime.
// Files containing `jest.mock(` first go through babel (jest-hoist, with
// preset-typescript stripping types) so mock calls run above the imports.
const path = require('node:path');
const esbuild = require('esbuild');
const babel = require('@babel/core');
const jestHoist = require('babel-plugin-jest-hoist');

const supportedLoaders = ['js', 'jsx', 'ts', 'tsx', 'json'];

module.exports = {
  createTransformer() {
    return {
      process(content, filename, config, opts) {
        const ext = path.extname(filename).slice(1);
        const loader =
          ext === 'ts' ? 'tsx' : supportedLoaders.includes(ext) ? ext : 'text';
        let source = content;
        if (content.includes('jest.mock(')) {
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
                  isTSX: ext === 'tsx' || ext === 'jsx',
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
