import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  base: '/',
  css: { postcss: { plugins: [] } },
  server: { proxy: { '^/(operations|issues|incidents|reviews)': 'http://127.0.0.1:8000' } },
});
