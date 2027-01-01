import { createHash } from "node:crypto";
import { cp, readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { build } from "vite";

const dashboardRoot = fileURLToPath(new URL("../", import.meta.url));

// 首页先清理发布目录，随后将现有控制台完整构建到 demo/，不写入插件正式产物。
const images = JSON.parse(
  await readFile(new URL("../landing/images.json", import.meta.url), "utf8"),
);
const localImages = {};
for (const path of Object.values(images)) {
  const bytes = await readFile(new URL("../../" + path, import.meta.url));
  const hash = createHash("sha256").update(bytes).digest("hex").slice(0, 12);
  localImages[path] = path.replace(/(\.[^.]+)$/, "-" + hash + "$1");
}
await build({
  configFile: fileURLToPath(new URL("../vite.landing.config.ts", import.meta.url)),
  define: { "import.meta.env.LANDING_IMAGES": JSON.stringify(localImages) },
});
for (const [path, hashed] of Object.entries(localImages)) {
  await cp(
    new URL("../../" + path, import.meta.url),
    new URL("../dist/pages-demo/" + hashed, import.meta.url),
  );
}
await build({
  root: dashboardRoot,
  configFile: fileURLToPath(new URL("../vite.config.ts", import.meta.url)),
  mode: "pages",
  build: { outDir: fileURLToPath(new URL("../dist/pages-demo/demo", import.meta.url)) },
});
