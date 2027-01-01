import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { moduleAliases } from "./moduleAliases";

const devOnlyModule =
  /[/\\]src[/\\](?:mocks[/\\]|shared[/\\]api[/\\]dev(?:Bridge|ThemeContext)\.ts$|widgets[/\\]dev-bar[/\\])/;

const classicScriptPlugin = (allowDevModules: boolean): Plugin => ({
  name: "classic-script-plugin",
  apply: "build",
  generateBundle(_options, bundle) {
    if (allowDevModules) return;
    for (const chunk of Object.values(bundle)) {
      if (
        chunk.type === "chunk" &&
        Object.keys(chunk.modules).some((id) => devOnlyModule.test(id))
      ) {
        this.error("生产构建包含开发模式或 mock 模块");
      }
    }
  },
  transformIndexHtml(html: string) {
    return html
      .replace(/<script\s+type=["']module["']\s+crossorigin\b/gi, "<script defer")
      .replace(/<script\s+type=["']module["']\b/gi, "<script defer")
      .replace(/\s+crossorigin(?:=["'][^"']*["'])?/gi, "");
  },
});

export default defineConfig(({ mode }) => {
  // pages 模式构建 GitHub Pages 在线演示：保留 Mock 通信，产物不进入插件 pages/ 目录。
  const isPagesDemo = mode === "pages";
  return {
    base: "./",
    plugins: [react(), tailwindcss(), classicScriptPlugin(isPagesDemo)],
    define: isPagesDemo ? { "import.meta.env.DEV": "true" } : {},
    resolve: {
      alias: moduleAliases.filter(({ find }) => find !== "@plugin-tests"),
    },
    build: {
      outDir: isPagesDemo ? "dist/pages-demo" : "../pages/daily-analysis",
      emptyOutDir: true,
      cssCodeSplit: false,
      // 字体按字符分片加载，不能把全部字形内嵌到首屏 CSS 中。
      assetsInlineLimit: (path, content) => !/\.woff2?$/i.test(path) && content.length < 150000,
      chunkSizeWarningLimit: 5000,
      rollupOptions: {
        treeshake: {
          moduleSideEffects: (id) => isPagesDemo || !devOnlyModule.test(id),
        },
        output: {
          format: "iife",
          name: "DailyAnalysisApp",
          inlineDynamicImports: true,
          entryFileNames: isPagesDemo ? "assets/[name]-[hash].js" : "assets/index.js",
          chunkFileNames: isPagesDemo ? "assets/[name]-[hash].js" : "assets/[name].js",
          assetFileNames: isPagesDemo ? "assets/[name]-[hash].[ext]" : "assets/[name].[ext]",
        },
      },
    },
    server: {
      port: 5175,
      proxy: {
        "/api/plugins/astrbot_plugin_qq_group_daily_analysis": {
          target: "http://localhost:6185",
          changeOrigin: true,
        },
      },
    },
  };
});
