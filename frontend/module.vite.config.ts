import tailwindcss from '@tailwindcss/vite'
import path from 'path'
import { fileURLToPath } from 'url'
import { defineConfig, type Plugin } from 'vite'

import { MODULE_API, MODULE_API_GLOBAL } from './src/slots/module-api.ts'

// Builds the frontend of an external module, see module-sdk/README.md:
//   MODULE_DIR=../module-sdk/example MODULE_OUT=<directory> vite build --config module.vite.config.ts

const frontend = path.dirname(fileURLToPath(import.meta.url))
const moduleDir = path.resolve(process.env.MODULE_DIR ?? '')
const outDir = path.resolve(process.env.MODULE_OUT ?? '')
if (!process.env.MODULE_DIR || !process.env.MODULE_OUT) throw new Error('Set MODULE_DIR and MODULE_OUT.')

const api: Record<string, readonly string[]> = MODULE_API
const PREFIX = '\0openinvento:'

/** Takes what core provides from the running app instead of bundling it, and finds everything else in frontend/. */
function moduleApi(): Plugin {
  return {
    name: 'openinvento-module-api',
    enforce: 'pre',
    async resolveId(source, importer) {
      if (source in api) return PREFIX + source
      if (/^(react|react-dom|react-router|react-i18next|i18next)(\/|$)/.test(source) || source.startsWith('@/')) {
        this.error(`${source} is not part of the module API (frontend/src/slots/module-api.ts), imported by ${importer}.`)
      }
      if (/^[./\0]/.test(source) || path.isAbsolute(source)) return null
      // Packages of the module itself first, then the ones core is built with.
      return await this.resolve(source, importer, { skipSelf: true })
        ?? await this.resolve(source, path.join(frontend, 'package.json'), { skipSelf: true })
    },
    load(id) {
      if (!id.startsWith(PREFIX)) return null
      const source = id.slice(PREFIX.length)
      const names = api[source].filter((name) => name !== 'default')
      return [
        `const provided = globalThis.${MODULE_API_GLOBAL}[${JSON.stringify(source)}]`,
        ...names.map((name) => `export const ${name} = provided.${name}`),
        `export default ${api[source].includes('default') ? 'provided.default' : 'provided'}`,
      ].join('\n')
    },
  }
}

export default defineConfig({
  root: moduleDir,
  // Not in the folder of the module.
  cacheDir: path.join(path.dirname(outDir), '.vite'),
  plugins: [moduleApi(), tailwindcss()],
  publicDir: false,
  // The style sheet of a module imports parts of Tailwind, which looks for them on its own.
  resolve: { alias: { tailwindcss: path.join(frontend, 'node_modules/tailwindcss') } },
  oxc: { jsx: { runtime: 'automatic', development: false } },
  // Otherwise Vite looks for a configuration of PostCSS in the module and in every folder above it.
  css: { postcss: {} },
  define: { 'process.env.NODE_ENV': '"production"' },
  build: {
    outDir,
    emptyOutDir: true,
    lib: { entry: path.join(moduleDir, 'frontend/index.ts'), formats: ['es'], fileName: () => 'index.js', cssFileName: 'style' },
    // Reviewers compare a build with the source, so it stays readable.
    minify: false,
    rolldownOptions: {
      output: { codeSplitting: false },
      // No comments with paths, which would make the result depend on where the checkout is.
      experimental: { attachDebugInfo: 'none' },
      onLog(level, log, handler) {
        // lucide-react marks its files for React Server Components, which means nothing here.
        if (log.code !== 'MODULE_LEVEL_DIRECTIVE') handler(level, log)
      },
    },
  },
})
