import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";
import { moduleAliases } from "./moduleAliases";

export default defineConfig({
  root: fileURLToPath(new URL("./landing", import.meta.url)),
  base: "./",
  resolve: {
    alias: moduleAliases,
  },
  build: {
    outDir: fileURLToPath(new URL("./dist/pages-demo", import.meta.url)),
    emptyOutDir: true,
    assetsInlineLimit: 0,
  },
  server: { fs: { allow: [fileURLToPath(new URL("..", import.meta.url))] } },
});
