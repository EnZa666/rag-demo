// Builds the embeddable widget into static/widget/ (git-ignored), which the
// FastAPI app serves at /widget/. One ES module and one stylesheet with fixed
// names, so the one-tag embed, the URLs and the CSP rules in docs/embedding.md
// stay the same: no hashes, no extra chunks, no inline styles.
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

export default defineConfig({
  publicDir: false,
  // Library mode leaves process.env alone; React reads NODE_ENV to pick its
  // build, and a host page has no `process`. Bundle the production build.
  define: {
    'process.env.NODE_ENV': JSON.stringify('production'),
  },
  build: {
    outDir: fileURLToPath(new URL('../static/widget', import.meta.url)),
    emptyOutDir: true,
    target: 'es2020',
    minify: true,
    cssCodeSplit: false,
    assetsInlineLimit: 0,
    lib: {
      entry: fileURLToPath(new URL('./src/main.tsx', import.meta.url)),
      formats: ['es'],
      fileName: () => 'rag-widget.js',
      cssFileName: 'rag-widget',
    },
    rolldownOptions: {
      output: {
        codeSplitting: false,
        // Lib mode keeps whitespace in ES output for downstream bundlers; this
        // bundle goes straight to browsers, so minify it fully (size budget).
        minify: true,
      },
    },
  },
});
