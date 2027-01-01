import { createHash } from "node:crypto";
import { JSDOM } from "jsdom";
import assert from "node:assert/strict";
import { readFileSync, existsSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join, resolve } from "node:path";
import { test } from "node:test";
import { runInNewContext, Script } from "node:vm";

const site = fileURLToPath(new URL("../dist/pages-demo/", import.meta.url));

test("Pages 首页和演示均可部署到仓库子路径，入口引用的本地文件完整", () => {
  for (const entry of ["index.html", "demo/index.html"]) {
    const html = readFileSync(join(site, entry), "utf8");
    const base = new URL(entry, "https://example.org/plugin/");
    for (const match of html.matchAll(/(?:src|href)="([^"]+)"/g)) {
      const reference = match[1];
      if (/^(?:https?:|#)/.test(reference)) continue;
      const url = new URL(reference, base);
      assert.ok(url.pathname.startsWith("/plugin/"), `资源不能逃出仓库子路径：${reference}`);
      const local = resolve(site, url.pathname.slice("/plugin/".length));
      assert.ok(existsSync(local), `缺失本地资源：${reference}`);
    }
  }
  const home = readFileSync(join(site, "index.html"), "utf8");
  for (const scenario of ["demo", "large", "partial", "offline"])
    assert.ok(home.includes("./demo/?groups=" + scenario));
  const demo = readFileSync(join(site, "demo/index.html"), "utf8");
  for (const html of [demo, readFileSync(join(site, "index.html"), "utf8")]) {
    assert.match(html, /src="\.\/assets\/[^"]+-[\w-]{8,}\.js"/);
    assert.match(html, /href="\.\/assets\/[^"]+-[\w-]{8,}\.css"/);
  }
  assert.match(demo, /<script defer/);
  assert.doesNotMatch(demo, /type="module"/);
});

test("介绍页使用打包素材，正式 Pages 脚本不含开发服务器地址", () => {
  const assets = join(site, "assets");
  const scripts = readdirSync(assets).filter((file) => file.endsWith(".js"));
  assert.ok(scripts.length > 0);
  for (const script of scripts) {
    const source = readFileSync(join(assets, script), "utf8");
    assert.doesNotMatch(source, /localhost:5175|127\.0\.0\.1:5175|\/@fs\//);
  }
  const images = JSON.parse(
    readFileSync(new URL("../landing/images.json", import.meta.url), "utf8"),
  );
  for (const path of Object.values(images)) {
    const hash = createHash("sha256")
      .update(readFileSync(new URL("../../" + path, import.meta.url)))
      .digest("hex")
      .slice(0, 12);
    assert.ok(
      existsSync(join(site, path.replace(/(\.[^.]+)$/, "-" + hash + "$1"))),
      `缺失本站图片：${path}`,
    );
  }
});

test("介绍页按 CDN、GitHub Raw、本站的顺序加载图片，切换后沿用可用来源", async (t) => {
  const html = readFileSync(join(site, "index.html"), "utf8");
  const dom = new JSDOM(html, { url: "https://example.org/plugin/", runScripts: "outside-only" });
  t.after(() => dom.window.close());
  const { window } = dom;
  window.matchMedia = () => ({ matches: true, addEventListener() {} });
  window.IntersectionObserver = class {
    observe() {}
  };
  window.HTMLImageElement.prototype.decode = async () => {};
  const sources = [];
  const src = Object.getOwnPropertyDescriptor(window.HTMLImageElement.prototype, "src");
  Object.defineProperty(window.HTMLImageElement.prototype, "src", {
    ...src,
    set(value) {
      src.set.call(this, value);
      const url = this.src;
      sources.push(url);
      queueMicrotask(() => {
        if (this.src !== url) return;
        const failed =
          (url.includes("cdn.jsdmirror.com") && !url.endsWith("HatsuneMiku-demo.webp")) ||
          (url.includes("raw.githubusercontent.com") && !url.endsWith("logo.png"));
        this.dispatchEvent(new window.Event(failed ? "error" : "load"));
      });
    },
  });
  const { document } = window;
  const script = document.querySelector("script[type=module]").getAttribute("src");
  new Script(readFileSync(join(site, script), "utf8")).runInContext(dom.getInternalVMContext());
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(
    sources.filter((url) => url.endsWith("/logo.png")),
    [
      "https://cdn.jsdmirror.com/gh/SXP-Simon/astrbot_plugin_qq_group_daily_analysis@main/logo.png",
      "https://raw.githubusercontent.com/SXP-Simon/astrbot_plugin_qq_group_daily_analysis/main/logo.png",
    ],
  );
  const local = "https://example.org/plugin/assets/";
  assert.ok(
    document.documentElement.style.getPropertyValue("--image-atri-character").includes(local),
  );
  for (const img of document.querySelectorAll(
    ".hero-sheet img, #report-preview, [data-comic-image]",
  )) {
    assert.ok(img.src.startsWith(local), img.src);
  }
  sources.length = 0;
  document.querySelector('[data-chapter="quality"]').click();
  assert.equal(sources.length, 1);
  assert.match(sources[0].slice(local.length), /^ATRI-demo-[a-f0-9]{12}\.webp$/);
  document.querySelector('.cover-picker [data-report="miku"]').click();
  await new Promise((resolve) => setImmediate(resolve));
  const cdn =
    "https://cdn.jsdmirror.com/gh/SXP-Simon/astrbot_plugin_qq_group_daily_analysis@main/assets/";
  for (const img of document.querySelectorAll(
    ".hero-sheet img, #report-preview, .excerpt-crop img",
  )) {
    assert.equal(img.src, cdn + "HatsuneMiku-demo.webp");
  }
  assert.ok(
    sources
      .filter((url) => url.endsWith("HatsuneMiku-demo.webp"))
      .every((url) => url.startsWith(cdn)),
  );
});

test("首屏以话题总结和群聊锐评为主，画廊和章节预览覆盖四项分析", () => {
  const html = readFileSync(join(site, "index.html"), "utf8");
  const [hero, gallery] = html.split('id="reports"');
  const covers = [...hero.matchAll(/data-report="([^"]+)"/g)];
  assert.ok(covers.length > 1);
  for (const [, key] of covers) assert.ok(gallery.includes(`data-report="${key}"`));
  assert.doesNotMatch(hero, /data-(left|right|side)=/);
  const sheets = [...hero.matchAll(/<button class="hero-sheet [^"]+"[^>]*>([\s\S]*?)<\/button>/g)];
  assert.equal(sheets.length, 2);
  assert.match(sheets[0][1], /话题总结/);
  assert.match(sheets[1][1], /群聊锐评/);
  const [options, chapters] = gallery.split('id="chapters"');
  for (const section of [options, chapters]) {
    assert.deepEqual(
      [...section.matchAll(/data-chapter="([^"]+)"/g)].map((match) => match[1]),
      ["topics", "people", "quotes", "quality"],
    );
  }
  assert.match(chapters, /data-chapter="topics" aria-pressed="true"/);
});

test("外观首帧尊重用户选择、系统模式和不可用的存储", () => {
  const html = readFileSync(join(site, "index.html"), "utf8");
  const startup = html.match(/<script>([\s\S]*?)<\/script>/)?.[1];
  assert.ok(startup, "需在首帧样式之前设置外观");
  for (const [stored, systemDark, denied, expected] of [
    [null, true, false, "dark"],
    [null, false, false, "light"],
    ["light", true, false, "light"],
    ["dark", false, false, "dark"],
    ["invalid", true, false, "dark"],
    [null, true, true, "dark"],
  ]) {
    const document = { documentElement: { dataset: {} } };
    runInNewContext(startup, {
      document,
      localStorage: {
        getItem() {
          if (denied) throw new Error("存储不可用");
          return stored;
        },
      },
      matchMedia: () => ({ matches: systemDark }),
    });
    assert.equal(document.documentElement.dataset.theme, expected);
  }
});

test("CDN 字体仅用于展示首页，新用户可直达 AstrBot 官网", () => {
  const landing = readFileSync(join(site, "index.html"), "utf8");
  const demo = readFileSync(join(site, "demo/index.html"), "utf8");
  assert.match(landing, /fonts\.googleapis\.com\/css2/);
  assert.match(landing, /family=Noto\+Serif\+SC/);
  assert.match(landing, /family=Noto\+Sans\+SC/);
  assert.match(landing, /href="https:\/\/astrbot\.app\/"/);
  assert.doesNotMatch(demo, /fonts\.googleapis\.com|Noto\+Serif/);
  assert.match(landing, /<button[^>]*id="appearance"/);
  assert.doesNotMatch(landing, /<select[^>]*id="appearance"/);
});
