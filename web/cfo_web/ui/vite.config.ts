import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: path.resolve(__dirname, "../static/dist"),
    emptyOutDir: true,
    sourcemap: false,
    // M7 bootstrap.ts uses top-level await to fetch /api/brand before
    // dynamically importing main — supported natively from ES2022.
    target: "es2022",
  },
  server: {
    proxy: {
      "/api": "http://localhost:8000",
      "/auth": "http://localhost:8000",
    },
  },
});
