/// <reference types="vitest/config" />
import { defineConfig } from 'vite'

// The API (FastAPI) runs on 8000 and serves web/dist at / in the demo.
const API = 'http://localhost:8000'

export default defineConfig(({ mode }) => ({
  // React 19 automatic JSX runtime through esbuild; no extra plugin needed.
  esbuild: { jsx: 'automatic' },
  // Mock mode (`pnpm dev:mock`) serves generated test media from web/mock-public (git-ignored).
  publicDir: mode === 'mock' ? 'mock-public' : 'public',
  server: {
    port: 5173,
    host: true,
    proxy: {
      '/api': API,
      '/media': API,
      '/licence': API,
    },
  },
  build: { outDir: 'dist', emptyOutDir: true },
  test: { environment: 'node', include: ['src/**/*.test.ts'] },
}))
