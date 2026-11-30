import path from 'node:path';
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig(({ mode }) => {
  const repoRoot = path.resolve(process.cwd(), '..');
  const env = loadEnv(mode, repoRoot, '');
  const internalToken = env.SENTINEL_INTERNAL_TOKEN || 'sentinel-internal-local';
  const backendUrl = env.SENTINEL_BACKEND_URL || 'http://127.0.0.1:38000';

  return {
    plugins: [react(), tailwindcss()],
    server: {
      host: '127.0.0.1',
      port: 35173,
      proxy: {
        '/api': {
          target: backendUrl,
          changeOrigin: true,
          headers: {
            'X-Internal-Token': internalToken,
          },
          rewrite: (p) => p.replace(/^\/api/, ''),
        },
      },
    },
  };
});
