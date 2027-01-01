import "./style.css";
import { createElement } from "react";
import { createRoot } from "react-dom/client";
import Files from "kubai-icons-react/icons/files";
import ImageIcon from "kubai-icons-react/icons/image";
import BookOpen from "kubai-icons-react/icons/book-open";
import Chart from "kubai-icons-react/line/icons/chart-column-increasing";
import { animate, inView, scroll, stagger } from "motion";
import { DEFAULT_THEME_COLORS, getHostThemeStyles } from "@/shared/lib/themeColors";
import images from "./images.json";

const { logo, scrapbook, miku, atri, maid, maria, hack, pixel, golden, phantom } = images;

const repository = "SXP-Simon/astrbot_plugin_qq_group_daily_analysis";
const imageRoots: string[] = import.meta.env.DEV
  ? [import.meta.env.LANDING_LOCAL_ROOT]
  : [
      "https://cdn.jsdmirror.com/gh/" + repository + "@main/",
      "https://raw.githubusercontent.com/" + repository + "/main/",
      "./",
    ];
// 远端按仓库路径查找，本站回退使用构建时带内容哈希的文件名。
const localImages: Record<string, string> = import.meta.env.LANDING_IMAGES ?? {};
const preferredRoots = new Map<string, number>();

function setImage(image: HTMLImageElement, path: string, onFailure?: () => void) {
  let index = preferredRoots.get(path) ?? 0;
  image.onerror = () => {
    if (++index < imageRoots.length) {
      preferredRoots.set(path, index);
      image.src =
        imageRoots[index] + (imageRoots[index] === "./" ? (localImages[path] ?? path) : path);
    } else {
      image.onerror = null;
      onFailure?.();
    }
  };
  image.src = imageRoots[index] + (imageRoots[index] === "./" ? (localImages[path] ?? path) : path);
}

function loadBackgrounds(...keys: (keyof typeof images)[]) {
  const style = document.documentElement.style;
  for (const key of keys) {
    const property = "--image-" + key;
    if (style.getPropertyValue(property)) continue;
    const image = new Image();
    image.onload = () => style.setProperty(property, 'url("' + image.src + '")');
    setImage(image, images[key]);
  }
}

// 展示页沿用控制台的 Kubai 图标，只在明确的内容类别和功能入口使用。
const icons = { files: Files, image: ImageIcon, book: BookOpen, chart: Chart };
for (const node of document.querySelectorAll<HTMLElement>("[data-icon]")) {
  const key = node.dataset.icon;
  if (key && key in icons) {
    createRoot(node).render(
      createElement(icons[key as keyof typeof icons], { size: 28, trigger: "parent" }),
    );
  }
}

// 章节起点按样张总高度计算，首屏节选高度以 1600 像素宽的原图为准。
const reports = [
  {
    key: "miku",
    sections: { topics: 0.151, people: 0.473, quotes: 0.667, quality: 0.817 },
    crops: { topics: 1850, quality: 1710 },
    src: miku,
    name: "初音未来",
    description: "青绿、音符与熟悉的身影。给今天的热闹，配上一点轻快的节奏。",
  },
  {
    key: "scrapbook",
    sections: { topics: 0.193, people: 0.419, quotes: 0.625, quality: 0.768 },
    src: scrapbook,
    name: "Scrapbook",
    description: "把话题、金句与群友的日常，一页页贴进手账。零碎的小事，也值得认真收藏。",
  },
  {
    key: "atri",
    sections: { topics: 0.223, people: 0.463, quotes: 0.636, quality: 0.757 },
    crops: { topics: 1880, quality: 1920 },
    src: atri,
    name: "ATRI",
    description: "海风一样轻盈的蓝，和柔软的粉。把普通的一天，留在明亮的夏日里。",
  },
  {
    key: "maid",
    sections: { topics: 0.282, people: 0.49, quotes: 0.642, quality: 0.803 },
    crops: { topics: 1360, quality: 1290 },
    src: maid,
    name: "DeepSeek Maid",
    description: "用女仆主题呈现群聊日报，搭配角色插画与清晰的信息分区。",
  },
  {
    key: "maria",
    sections: { topics: 0.245, people: 0.499, quotes: 0.676, quality: 0.822 },
    crops: { topics: 1780, quality: 1240 },
    src: maria,
    name: "圣母在上",
    description: "蔷薇、缎带与校园日常。将今天的群聊整理成一页温柔的记录。",
  },
  {
    key: "hack",
    sections: { topics: 0.467, people: 0.164, quotes: 0.596, quality: 0.217 },
    src: hack,
    name: "Hack",
    description: "终端风格的排版，让话题、金句与统计数据呈现出另一种秩序。",
  },
];
const comics = [
  { key: "pixel", src: pixel, name: "像素 RPG" },
  { key: "golden", src: golden, name: "黄金时代美漫" },
  { key: "phantom", src: phantom, name: "怪盗剧场" },
];
const demoUrl = import.meta.env.DEV ? "http://localhost:5175/?devMode=mock" : "./demo/";
// 保留原在线演示的显式 Mock 书签；普通首页访问展示产品介绍。
if (new URLSearchParams(location.search).get("devMode") === "mock") {
  const target = new URL(demoUrl, location.href);
  target.search = location.search;
  target.hash = location.hash;
  location.replace(target.href);
}

const frame = document.querySelector<HTMLIFrameElement>("#console-demo");
const appearance = document.querySelector<HTMLButtonElement>("#appearance");
const astrBotDarkColors = { primary: "#5ba4d4", secondary: "#4a95c4" };
const colorPreference = matchMedia("(prefers-color-scheme: dark)");
let appearanceChoice = "system";
try {
  const stored = localStorage.getItem("astr-landing-appearance");
  if (stored === "light" || stored === "dark") appearanceChoice = stored;
} catch {
  // 隐私模式禁用存储时仍允许本次浏览切换外观。
}

function applyAppearance() {
  const theme =
    appearanceChoice === "system" ? (colorPreference.matches ? "dark" : "light") : appearanceChoice;
  document.documentElement.dataset.theme = theme;
  for (const [property, value] of Object.entries(
    getHostThemeStyles(
      theme === "dark" ? astrBotDarkColors : DEFAULT_THEME_COLORS,
      theme === "dark",
    ),
  )) {
    document.documentElement.style.setProperty(property, value);
  }
  const action = theme === "dark" ? "切换到浅色模式" : "切换到深色模式";
  appearance?.setAttribute("aria-label", action);
  appearance?.setAttribute("title", action);
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", theme === "dark" ? "#161618" : "#fafbf7");
  const target = new URL(demoUrl, location.href);
  target.searchParams.set("theme", theme);
  for (const link of document.querySelectorAll<HTMLAnchorElement>("[data-demo]"))
    link.href = target.href;
  for (const link of document.querySelectorAll<HTMLAnchorElement>("[data-scenario]")) {
    const url = new URL(target);
    url.searchParams.set("groups", link.dataset.scenario ?? "demo");
    link.href = url.href;
  }
  if (frame && frame.src !== target.href) frame.src = target.href;
}
appearance?.addEventListener("click", () => {
  appearanceChoice = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  try {
    localStorage.setItem("astr-landing-appearance", appearanceChoice);
  } catch {
    /* 存储不可用时保留当前会话选择。 */
  }
  applyAppearance();
});
colorPreference.addEventListener("change", () => {
  if (appearanceChoice === "system") applyAppearance();
});
applyAppearance();
const brand = document.querySelector<HTMLImageElement>("[data-logo]");
if (brand) setImage(brand, logo);
loadBackgrounds(
  "miku-portrait",
  "scrapbook-portrait",
  "atri-portrait",
  "maria-portrait",
  "hack",
  "maid-mouth",
  "maid-eye-1",
  "maid-eye-0",
  "maid-front",
);
for (const img of document.querySelectorAll<HTMLImageElement>("[data-comic-image]")) {
  const comic = comics.find((item) => item.key === img.dataset.comicImage);
  if (comic) setImage(img, comic.src);
}

const motionPreference = matchMedia("(prefers-reduced-motion: reduce)");
const ease = [0.22, 1, 0.36, 1] as const;
let selectedIndex = 0;
let selectionRequest = 0;
const preview = document.querySelector<HTMLImageElement>("#report-preview");
const paper = document.querySelector<HTMLButtonElement>("#report-paper");
const caption = document.querySelector("#report-caption");
const reportName = document.querySelector("#report-name");
const reportNumber = document.querySelector("#report-number");
const reportOptions = document.querySelectorAll<HTMLButtonElement>(".theme-options [data-report]");
let galleryMotion: ReturnType<typeof animate> | undefined;

const chapters = document.querySelectorAll<HTMLButtonElement>(".chapter-list button");
const excerpt = document.querySelector<HTMLButtonElement>(".excerpt-image")!;
const excerptImage = excerpt.querySelector("img")!;
const excerptTitle = excerpt.querySelector("#excerpt-title")!;
let chapter: keyof (typeof reports)[number]["sections"] = "topics";

function selectChapter(key: string | undefined) {
  if (key !== "topics" && key !== "people" && key !== "quotes" && key !== "quality") return;
  chapter = key;
  const report = reports[selectedIndex];
  for (const button of chapters) {
    const active = button.dataset.chapter === chapter;
    button.setAttribute("aria-pressed", String(active));
    if (active)
      excerptTitle.textContent = `${report.name} · ${button.querySelector("strong")!.textContent}`;
  }
  setImage(excerptImage, report.src);
  excerptImage.style.setProperty("--crop", `${report.sections[chapter] * 100}%`);
  // Hack 样张采用双栏排版，画像和金句在右栏。
  if (report.key === "hack") {
    excerptImage.dataset.column = chapter === "people" || chapter === "quotes" ? "right" : "left";
  } else {
    delete excerptImage.dataset.column;
  }
}
for (const item of document.querySelectorAll<HTMLElement>("[data-chapter]")) {
  item.addEventListener("click", () => selectChapter(item.dataset.chapter));
}
excerpt.addEventListener("click", () => {
  const report = reports[selectedIndex];
  openPreview(report.src, `群聊日报 · ${report.name}`, report.sections[chapter]);
});

async function selectReport(index: number) {
  const nextIndex = (index + reports.length) % reports.length;
  const report = reports[nextIndex];
  const request = ++selectionRequest;
  if (!preview || (preview.hasAttribute("src") && selectedIndex === nextIndex)) return;
  // 解码完成后原位切换，连续快速选择时只呈现最后一次请求，避免闪白和旧图回写。
  const image = new Image();
  const loaded = await new Promise<boolean>((resolve) => {
    image.onload = () => resolve(true);
    setImage(image, report.src, () => resolve(false));
  });
  if (!loaded) return;
  try {
    await image.decode();
  } catch {
    return;
  }
  if (request !== selectionRequest) return;
  selectedIndex = nextIndex;
  selectChapter(chapter);
  galleryMotion?.complete();
  preview.src = image.src;
  preview.alt = `${report.name}主题的群聊日报示例`;
  if (caption) caption.textContent = report.description;
  if (reportName) reportName.textContent = report.name;
  if (reportNumber) reportNumber.textContent = String(nextIndex + 1).padStart(2, "0");
  paper?.setAttribute("aria-label", `查看完整${report.name}报告`);
  for (const option of reportOptions)
    option.setAttribute("aria-pressed", String(option.dataset.report === report.key));
  if (!motionPreference.matches) {
    galleryMotion = animate(
      preview,
      { opacity: [0.35, 1], y: [24, 0], scale: [1.025, 1] },
      { duration: 0.55, ease },
    );
  }
}
const coverButtons = [...document.querySelectorAll<HTMLButtonElement>(".cover-picker button")];
const hero = document.querySelector<HTMLElement>(".hero-art")!;
const topicSheet = hero.querySelector<HTMLButtonElement>(".sheet-left")!;
const qualitySheet = hero.querySelector<HTMLButtonElement>(".sheet-right")!;
let initialCover = 0;
try {
  const previous = localStorage.getItem("astr-landing-last-cover");
  initialCover =
    (coverButtons.findIndex((button) => button.dataset.report === previous) + 1) %
    coverButtons.length;
} catch {
  // 禁用本地存储时沿用首组封面。
}

function selectCover(button: HTMLButtonElement) {
  const index = reports.findIndex((item) => item.key === button.dataset.report);
  const sample = reports[index];
  if (!sample?.crops) return;
  void selectReport(index);
  for (const item of coverButtons) item.setAttribute("aria-pressed", String(item === button));
  if (sample.key === "atri") loadBackgrounds("atri-sky", "atri-character");
  if (sample.key === "miku") loadBackgrounds("miku-character");
  if (sample.key === "maid") loadBackgrounds("maid-star", "maid-outline");
  if (sample.key === "maria") loadBackgrounds("maria-red", "maria-white", "maria-character");
  hero.dataset.heroReport = sample.key;
  hero.querySelector(".cover-scene")!.setAttribute("aria-label", `查看 ${sample.name} 主题日报`);
  hero.querySelector(".cover-link [aria-live]")!.textContent = sample.name;
  for (const [sheet, key, label] of [
    [topicSheet, "topics", "话题总结"],
    [qualitySheet, "quality", "群聊锐评"],
  ] as const) {
    const position = sample.sections[key];
    sheet.style.setProperty("--sheet-height", String(sample.crops[key]));
    sheet.style.setProperty("--crop", `${position * 100}%`);
    setImage(sheet.querySelector("img")!, sample.src);
    sheet.setAttribute("aria-label", `查看 ${sample.name} ${label}`);
    sheet.onclick = () => openPreview(sample.src, `群聊日报 · ${sample.name}`, position);
  }
  try {
    localStorage.setItem("astr-landing-last-cover", sample.key);
  } catch {
    // 本次访问仍可手动选择封面。
  }
}
if (coverButtons.length) selectCover(coverButtons[initialCover]);
for (const button of coverButtons) {
  button.addEventListener("click", () => {
    if (button.getAttribute("aria-pressed") === "true") return;
    selectCover(button);
    if (!motionPreference.matches)
      animate(
        ".cover-scene, .hero-sheet",
        { opacity: [0.4, 1], y: [10, 0] },
        { duration: 0.35, ease },
      );
  });
}
for (const link of document.querySelectorAll('.hero a[href="#reports"]')) {
  link.addEventListener("click", () => {
    void selectReport(reports.findIndex((item) => item.key === hero.dataset.heroReport));
  });
}
for (const option of reportOptions) {
  option.addEventListener("click", () => {
    void selectReport(reports.findIndex((item) => item.key === option.dataset.report));
  });
}
document.getElementById("report-prev")?.addEventListener("click", () => {
  void selectReport(selectedIndex - 1);
});
document.getElementById("report-next")?.addEventListener("click", () => {
  void selectReport(selectedIndex + 1);
});

const dialog = document.querySelector<HTMLDialogElement>("#report-dialog");
const dialogImage = document.querySelector<HTMLImageElement>("#dialog-image");
const dialogTitle = document.querySelector("#dialog-title");
let previewRequest = 0;
function openPreview(src: string, title: string, position = 0) {
  if (!dialog || !dialogImage || !dialogTitle) return;
  const request = ++previewRequest;
  dialogImage.alt = `${title}完整示例`;
  dialogTitle.textContent = title;
  dialog.showModal();
  document.body.classList.add("preview-open");
  dialog.querySelector(".dialog-scroll")?.scrollTo(0, 0);
  if (!motionPreference.matches)
    animate(dialog, { opacity: [0, 1], y: [18, 0], scale: [0.98, 1] }, { duration: 0.25, ease });
  dialogImage.onload = () => {
    // 等图片获得真实高度再定位片段；关闭或切换预览后不回写旧滚动位置。
    if (request === previewRequest && dialog.open)
      dialog.querySelector(".dialog-scroll")?.scrollTo(0, dialogImage.clientHeight * position);
  };
  setImage(dialogImage, src);
}
for (const id of ["report-open", "report-paper"]) {
  document.getElementById(id)?.addEventListener("click", () => {
    const selected = reports[selectedIndex];
    openPreview(selected.src, `群聊日报 · ${selected.name}`);
  });
}
for (const button of document.querySelectorAll<HTMLButtonElement>("[data-comic]")) {
  button.addEventListener("click", () => {
    const comic = comics.find((item) => item.key === button.dataset.comic);
    if (comic) openPreview(comic.src, `群漫画 · ${comic.name}`);
  });
}
document.getElementById("dialog-close")?.addEventListener("click", () => dialog?.close());
dialog?.addEventListener("close", () => {
  previewRequest++;
  document.body.classList.remove("preview-open");
});

// 动效只组织内容的进入与切换，不循环播放，也不接管浏览器滚动。
if (!motionPreference.matches) {
  animate(
    "[data-entrance]",
    { opacity: [0, 1], y: [24, 0] },
    { duration: 0.7, delay: stagger(0.09), ease },
  );
  animate(
    ".hero-sheet, .cover-picker",
    { opacity: [0, 1], y: [36, 0], rotateY: [-8, 0] },
    { duration: 0.68, delay: stagger(0.07), ease },
  );
}
const stopReveals = inView(
  "[data-reveal]",
  (element) => {
    if (!motionPreference.matches)
      animate(element, { opacity: [0.25, 1], y: [30, 0] }, { duration: 0.7, ease });
  },
  { margin: "0px 0px -40px 0px" },
);
const art = document.querySelector<HTMLElement>(".cover-planet");
let stopParallax: (() => void) | undefined;
if (art && !motionPreference.matches) {
  stopParallax = scroll(animate(art, { y: [0, -45], x: [0, 75] }, { ease: "linear" }), {
    target: document.querySelector<HTMLElement>(".hero") ?? art,
    offset: ["start start", "end start"],
  });
}
motionPreference.addEventListener("change", () => {
  if (!motionPreference.matches) return;
  stopParallax?.();
  stopReveals();
  galleryMotion?.complete();
  // 用户在浏览期间启用减少动态效果时，也立即完成当前入场动画。
  for (const animation of document.getAnimations()) {
    if (animation.effect?.getTiming().iterations !== Infinity) animation.finish();
  }
  if (art) art.style.transform = "none";
});
