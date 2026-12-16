import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import federation from '@originjs/vite-plugin-federation'

export default defineConfig({
  base: '/',
  plugins: [
    vue(),
    federation({
      name: 'ExploreServicesSelfUse',
      filename: 'remoteEntry.js',
      exposes: {
        './AppPage': './src/AppPage.vue',
        './Config': './src/Config.vue',
      },
      shared: {
        vue: { requiredVersion: false, generate: false, singleton: true },
      },
    }),
  ],
  build: {
    target: 'esnext',
    assetsDir: 'assets',
    outDir: '../../plugins.v3/exploreservicesselfuse/dist',
    emptyOutDir: true,
    minify: 'esbuild',
    cssCodeSplit: false,
  },
})
