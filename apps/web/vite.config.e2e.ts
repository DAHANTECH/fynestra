// E2E-/Test-Stack: isolierte Frontend-Instanz gegen das demo-Backend (Default-Port 8011).
// Getrennte Ports gegenüber Main/Live (5200 -> 8001), keine vollständige
// Isolation externer Datei-/Drive-/Netzwerkquellen. Schreibtests benötigen OS-Abschirmung.
// Start ueber apps/start-e2e.sh oder `npm run dev:e2e` in apps/web.
//
// Ports sind ueber Umgebungsvariablen ueberschreibbar (Default: 5180 Frontend, 8011 API),
// damit parallele E2E-Staende verschiedener Projekte nicht um dieselben Ports kollidieren:
//   E2E_WEB_PORT  - Port dieser Frontend-Instanz
//   E2E_API_PORT  - Port des demo-Backends, auf das /api geproxyt wird
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from 'tailwindcss'
import autoprefixer from 'autoprefixer'
import { resolve } from 'path'

const webPort = Number(process.env.E2E_WEB_PORT) || 5180
const apiPort = Number(process.env.E2E_API_PORT) || 8011

export default defineConfig({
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
    port: webPort,
    strictPort: true,   // nicht auf andere Ports ausweichen - Test-URL bleibt stabil
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${apiPort}`,
        changeOrigin: true,
      },
    },
  },
})
