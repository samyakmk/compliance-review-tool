import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  envDir: false,
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      // Keep the browser-facing origin available for the local demo restore guard.
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false },
    },
  },
})
