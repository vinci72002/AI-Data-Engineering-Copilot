import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => ({
  server: {
    proxy: { '/api': loadEnv(mode, '.', 'API_').API_PROXY_TARGET || 'http://127.0.0.1:8000' },
  },
}))
