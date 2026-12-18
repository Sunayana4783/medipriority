import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

// In development: proxy /api -> localhost:8000
// In production: VITE_API_BASE env variable is used in api.ts directly
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const apiBase = env.VITE_API_BASE || 'http://localhost:8000';

  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: apiBase,
          changeOrigin: true,
        },
      },
    },
    define: {
      // Makes VITE_API_BASE available to src/api.ts at build time
      __API_BASE__: JSON.stringify(
        mode === 'production' ? (env.VITE_API_BASE || 'https://medipriority-backend1-76zo.onrender.com') : ''
      ),
    },
  };
});
