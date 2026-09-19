import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { visualizer } from 'rollup-plugin-visualizer'

export default defineConfig(({ mode }) => ({
  plugins: [
    react(),
    tailwindcss(),
    // Bundle analysis: emits dist/stats.html with a treemap of what's
    // in the bundle. `command === 'build'` is the rollup-plugin-native
    // way to gate it (mode is 'production' for the actual build command
    // but we want the analysis to run every time the build runs).
    visualizer({
      filename: 'dist/stats.html',
      gzipSize: true,
      brotliSize: true,
      template: 'treemap',
    }),
  ],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://localhost:8000', changeOrigin: true },
    },
  },
  preview: {
    port: 4173,
    proxy: {
      '/api': { target: 'http://localhost:8000', changeOrigin: true },
    },
  },
  build: {
    // Split the React Query cache + lucide-react icons out of the main
    // chunk. They're loaded eagerly today; with a code split they
    // become a parallel fetch the first time a tab opens.
    rollupOptions: {
      output: {
        manualChunks(id) {
          const normalizedId = id.split(String.fromCharCode(92)).join('/')
          if (
            normalizedId.includes('/node_modules/react/') ||
            normalizedId.includes('/node_modules/react-dom/')
          ) {
            return 'react-vendor'
          }
          if (normalizedId.includes('/node_modules/@tanstack/react-query/')) {
            return 'react-query'
          }
          if (normalizedId.includes('/node_modules/lucide-react/')) {
            return 'icons'
          }
          return undefined
        },
      },
    },
  },
}))
