import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Preserve the browser Host and Origin together. The backend's same-origin
// authentication check must reject foreign origins, never have them rewritten.
export const localProxy = {
  target: 'http://127.0.0.1:8000', changeOrigin: false, ws: false,
  configure(proxy) {
    proxy.on('error', (_error, _request, response) => {
      if (!response?.writeHead || response.headersSent || response.writableEnded) return;
      response.writeHead(503, { 'Cache-Control': 'no-store' }).end();
    });
  },
};
export default defineConfig({
  plugins: [react()],
  server: { host: '127.0.0.1', port: 5173, strictPort: true,
    allowedHosts: ['127.0.0.1'], cors: false,
    proxy: { '/api/stream/ws': { ...localProxy, ws: true }, '/api': localProxy } },
  preview: { host: '127.0.0.1', port: 4173, strictPort: true },
});
