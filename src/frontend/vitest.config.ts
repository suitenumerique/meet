import { readFileSync } from 'node:fs'
import { defineConfig } from 'vitest/config'

const mediapipeVersion: string = JSON.parse(
  readFileSync(
    new URL(
      './node_modules/@mediapipe/tasks-vision/package.json',
      import.meta.url
    ),
    'utf-8'
  )
).version

// Kept apart from vite.config.ts so the tests load none of the build plugins,
// but given the same build-time constants so the code under test imports.
export default defineConfig({
  define: {
    __MEDIAPIPE_VERSION__: JSON.stringify(mediapipeVersion),
  },
  resolve: {
    tsconfigPaths: true,
  },
})
