/**
 * Corre SOLO la interfaz (renderer) en el navegador, sin Electron, para
 * pruebas locales contra el backend en localhost.
 *
 *   npx vite --config vite.web.config.ts
 *
 * Usa el modo "web" → lee .env.web (VITE_BACKEND_URL). El build del .exe
 * (electron-vite) no usa este modo, así que nunca apunta a localhost.
 */
import { resolve } from 'path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  mode: 'web',
  root: resolve(__dirname, 'src/renderer'),
  envDir: __dirname,
  css: { postcss: __dirname },
  resolve: { alias: { '@': resolve(__dirname, 'src/renderer') } },
  plugins: [react()],
  server: { port: 5173, strictPort: true },
})
