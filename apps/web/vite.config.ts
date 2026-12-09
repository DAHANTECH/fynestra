import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from 'tailwindcss'
import autoprefixer from 'autoprefixer'
import { resolve } from 'path'

const apiValue = process.env.BACKEND_PORT ?? '8001'
const webValue = process.env.FRONTEND_PORT ?? '5200'
const apiPort = Number(apiValue)
const webPort = Number(webValue)
if (![apiValue, webValue].every(value => /^[1-9][0-9]{3,4}$/.test(value)) || ![apiPort, webPort].every(port => port >= 1024 && port <= 65535) || apiPort === webPort) {
  throw new Error('BACKEND_PORT und FRONTEND_PORT müssen unterschiedliche Ports zwischen 1024 und 65535 sein.')
}

export default defineConfig({
  base: process.env.VITE_BASE ?? '/',
  // Worktrees können node_modules teilen, ihren Prüf-Cache aber nicht.
  cacheDir: '.vite-cache',
  plugins: [react()],
  css: {
    postcss: {
      plugins: [tailwindcss, autoprefixer],
    },
  },
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src'),
    },
  },
  server: {
    host: '127.0.0.1',
    port: webPort,
    strictPort: true,
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${apiPort}`,
        changeOrigin: true,
      },
    },
  },
})
