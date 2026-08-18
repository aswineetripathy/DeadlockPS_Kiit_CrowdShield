import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Proxies the API + WS during dev so the dashboard can use plain relative
// paths (/v1/..., /v1/stream) in both dev and a same-origin production
// deploy — see src/lib/api.ts and src/hooks/useLiveStream.ts.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/v1': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        ws: true,
      },
      '/healthz': 'http://127.0.0.1:8000',
    },
  },
})
