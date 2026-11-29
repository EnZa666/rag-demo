// Builds the embeddable widget into static/widget/ (git-ignored), which the
// FastAPI app serves at /widget/. One ES module and one stylesheet with fixed
// names, so the one-tag embed, the URLs and the CSP rules in docs/embedding.md
// stay the same: no hashes, no extra chunks, no inline styles.
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

export default defineConfig({
  publicDir: false,
  build: {
    outDir: fileURLToPath(new URL('../static/widget', import.meta.url)),
    emptyOutDir: true,
    target: 'es2020',
    minify: true,
    cssCodeSplit: false,
    assetsInlineLimit: 0,
    lib: {
      entry: fileURLToPath(new URL('./src/main.js', import.meta.url)),
      formats: ['es'],
      fileName: () => 'rag-widget.js',
      cssFileName: 'rag-widget',
    },
    rolldownOptions: {
      output: {
        codeSplitting: false,
      },
    },
  },
});
