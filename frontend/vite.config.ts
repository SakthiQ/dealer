import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => ({
  define: {
    'import.meta.env.VITE_NEON_AUTH_URL': JSON.stringify(
      process.env.VITE_NEON_AUTH_URL || loadEnv(mode, '..', 'NEON_AUTH_BASE_URL').NEON_AUTH_BASE_URL || ''
    ),
  },
  plugins: [react()],
  base: '/',
  css: { postcss: { plugins: [] } },
  // Only standalone Vite needs a proxy. Vercel routes browser requests itself.
  server: process.env.VERCEL ? {} : {
    proxy: { '/api/': process.env.DEAL_DEV_API_ORIGIN || 'http://127.0.0.1:8000' },
  },
}));
