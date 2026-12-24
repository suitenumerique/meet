import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { defineConfig, loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { visualizer } from 'rollup-plugin-visualizer'
import svgr from 'vite-plugin-svgr'
import { viteStaticCopy } from 'vite-plugin-static-copy'

const readPackageJson = (path: string) =>
  JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf-8'))

const appVersion: string = readPackageJson('./package.json').version

const mediapipeVersion: string = readPackageJson(
  './node_modules/@mediapipe/tasks-vision/package.json'
).version

const livekitMediapipeVersion: string = readPackageJson(
  './node_modules/@livekit/track-processors/package.json'
).dependencies['@mediapipe/tasks-vision']

if (mediapipeVersion !== livekitMediapipeVersion) {
  throw new Error(
    `@mediapipe/tasks-vision@${mediapipeVersion} is installed, but ` +
      `@livekit/track-processors declares "${livekitMediapipeVersion}". ` +
      `The two must stay in sync: pin "@mediapipe/tasks-vision" to ` +
      `"${livekitMediapipeVersion}" in package.json.`
  )
}

const NOINDEX_TAG = '<meta name="robots" content="noindex, nofollow" />'

const homePage = (): Plugin => ({
  name: 'home-page',
  apply: 'build',
  writeBundle({ dir = 'dist' }) {
    const html = readFileSync(join(dir, 'index.html'), 'utf-8')
    if (!html.includes(NOINDEX_TAG)) {
      throw new Error(
        `${dir}/index.html does not contain ${NOINDEX_TAG}, so home.html ` +
          `cannot be generated from it. The two must stay in sync.`
      )
    }
    writeFileSync(join(dir, 'home.html'), html.replace(NOINDEX_TAG, ''))
  },
})

const API_BASE_URL_PLACEHOLDER = '"__API_BASE_URL__"'

/** Expose the API base URL to index.html for pre-bundle requests,
 * since inline scripts cannot access import.meta.env.
 */
const earlyApiRequests = (apiBaseUrl = ''): Plugin => ({
  name: 'early-api-requests',
  transformIndexHtml(html) {
    if (!html.includes(API_BASE_URL_PLACEHOLDER)) {
      throw new Error(
        `index.html does not contain ${API_BASE_URL_PLACEHOLDER}, so its ` +
          `early api requests cannot be given the api base url.`
      )
    }
    return html.replace(API_BASE_URL_PLACEHOLDER, JSON.stringify(apiBaseUrl))
  },
})

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd())
  return {
    define: {
      __APP_VERSION__: JSON.stringify(appVersion),
      __MEDIAPIPE_VERSION__: JSON.stringify(mediapipeVersion),
    },
    plugins: [
      react(),
      svgr({
        svgrOptions: {
          replaceAttrValues: {
            '#000': 'currentColor',
            '#000000': 'currentColor',
            '#1f1f1f': 'currentColor',
          },
        },
      }),
      viteStaticCopy({
        targets: [
          {
            src: 'node_modules/@mediapipe/tasks-vision/wasm/*',
            dest: `assets/mediapipe/wasm/${mediapipeVersion}`,
            rename: { stripBase: 4 },
          },
          {
            // Kept out of public/ so the instance title reaches the manifest,
            // the way index.html gets it through %VITE_APP_TITLE%.
            src: 'site.webmanifest',
            dest: '.',
            transform: (content) => {
              const title = env.VITE_APP_TITLE
              return JSON.stringify({
                ...JSON.parse(content),
                name: title,
                short_name: title,
              })
            },
          },
        ],
      }),
      earlyApiRequests(env.VITE_API_BASE_URL),
      homePage(),
      env.VITE_ANALYZE === 'true' &&
        visualizer({
          open: true,
          filename: 'rollup-plugin-visualizer/stats.html',
          gzipSize: true,
          brotliSize: true,
        }),
    ],
    resolve: {
      tsconfigPaths: true,
    },
    optimizeDeps: {
      // la-call locates its wasm and worklet files next to its own module via
      // `new URL('./file', import.meta.url)`; pre-bundling would move the
      // module away from those files and break loading in the dev server.
      exclude: ['@libreaudio/la-call'],
    },
    build: {
      sourcemap: env.VITE_BUILD_SOURCEMAP === 'true',
    },
    server: {
      port: parseInt(env.VITE_PORT) || 3000,
      host: env.VITE_HOST ?? 'localhost',
      allowedHosts: ['.nip.io'],
      // In a local dev setup, we proxy the media server ourselves to avoid CORS issues
      proxy: {
        '/media': {
          target: 'http://localhost:8083',
          changeOrigin: true,
          secure: false,
        },
      },
    },
  }
})
