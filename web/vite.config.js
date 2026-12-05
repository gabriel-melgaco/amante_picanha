import { defineConfig, searchForWorkspaceRoot } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'

const repoRoot = fileURLToPath(new URL('..', import.meta.url))

export default defineConfig({
  plugins: [react()],
  server: {
    fs: { allow: [repoRoot, searchForWorkspaceRoot(process.cwd())] },
    proxy: { '/api': 'http://localhost:8000' },
  },
})
