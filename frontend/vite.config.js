import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Фронтенд знает только шлюз: все запросы /api уходят на :8080.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8080', changeOrigin: true },
    },
  },
})
