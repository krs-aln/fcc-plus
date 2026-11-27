import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// L'interface est servie par fccplus sur http://127.0.0.1:8090/app
export default defineConfig({
  plugins: [svelte()],
  base: "/app/",
  build: {
    outDir: "../src/free_claude_code/plus/ui_dist",
    emptyOutDir: true,
    assetsDir: "assets",
  },
  server: {
    proxy: {
      "/api": { target: "http://127.0.0.1:8090", ws: true },
    },
  },
});
