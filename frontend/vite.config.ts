import { defineConfig } from "vite";

// Geliştirme modunda /api isteklerini FastAPI sunucusuna yönlendirir.
export default defineConfig({
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8765",
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
