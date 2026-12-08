import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig(({mode})=>({
  root: 'web', plugins: [react()], publicDir:'../public',
  base:process.env.VITE_BASE_PATH||(mode==='pages'?'/renewgis/':'/'),
  server: {port: 5173, strictPort: true, proxy: {'/api': 'http://127.0.0.1:8000'}},
  build: {outDir:'../dist',emptyOutDir:true},
}));
