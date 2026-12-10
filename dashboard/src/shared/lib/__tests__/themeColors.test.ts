import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import {
  DEFAULT_THEME_COLORS,
  getDefaultThemeColors,
  getHostThemeStyles,
  HOST_THEME_PROPERTIES,
} from "@/shared/lib/themeColors";

/** 从实际输出解析通道，测试不使用被测模块的转换或对比度函数。 */
function channels(value: string): number[] {
  return value.startsWith("#")
    ? [1, 3, 5].map((offset) => Number.parseInt(value.slice(offset, offset + 2), 16))
    : (value.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number);
}

function linear(channel: number): number {
  const value = channel / 255;
  return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
}

function contrast(foreground: string, background: string): number {
  const luminance = (value: string) =>
    channels(value).reduce(
      (sum, channel, index) => sum + linear(channel) * [0.2126, 0.7152, 0.0722][index],
      0,
    );
  const a = luminance(foreground);
  const b = luminance(background);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

function mix(a: string, b: string, weight: number): string {
  const end = channels(b);
  return `rgb(${channels(a)
    .map((value, index) => value * (1 - weight) + end[index] * weight)
    .join(", ")})`;
}

/** 用标准 OKLab 矩阵观察输出的明度、彩度和色相，验证色域映射没有变成逐通道截断。 */
function perceptual(value: string): { l: number; c: number; h: number } {
  const [r, g, b] = channels(value).map(linear);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const a = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s;
  const bb = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
  return {
    l: 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    c: Math.hypot(a, bb),
    h: ((Math.atan2(bb, a) * 180) / Math.PI + 360) % 360,
  };
}

const seedColors = [
  "#3c96ca",
  "#7c3aed",
  "#15803d",
  "#fff3a3",
  "#e11d48",
  "#888888",
  "#000000",
  "#ffffff",
  "#00ffff",
  "#ff00ff",
  "#ff0000",
  "#0000ff",
];
const surfaceNames = [
  "--background",
  "--card",
  "--muted",
  "--primary-soft",
  "--secondary-soft",
  "--surface-primary",
  "--surface-secondary",
  "--content-report-soft",
  "--content-media-soft",
] as const;
const textNames = [
  "--chart-input-ink",
  "--chart-output-ink",
  "--foreground",
  "--muted-foreground",
  "--primary-ink",
  "--secondary-ink",
  "--content-report",
  "--content-media",
] as const;
const graphicNames = [
  "--ring",
  "--input",
  "--primary-line",
  "--secondary-line",
  "--primary-control-border",
  "--chart-input",
  "--chart-output",
  "--chart-series-1",
  "--chart-series-2",
  "--chart-series-3",
  "--chart-series-4",
  "--chart-series-5",
  "--chart-series-6",
  "--chart-series-7",
] as const;

describe("完整主题与独立输入边界", () => {
  it.each([false, true])("分类标签与公共强调色在不同主题下保持文字对比度：深色 %s", (isDark) => {
    for (const primary of seedColors) {
      for (const secondary of seedColors) {
        const styles = getHostThemeStyles({ primary, secondary }, isDark);
        expect(
          contrast(styles["--layout-accent"], styles["--layout-accent-soft"]),
        ).toBeGreaterThanOrEqual(4.5);
        for (const surface of ["--background", "--card", "--muted"] as const) {
          expect(contrast(styles["--layout-accent"], styles[surface])).toBeGreaterThanOrEqual(4.5);
        }
        if (primary === "#888888" && secondary === "#888888") {
          expect(perceptual(styles["--layout-accent"]).c).toBeLessThan(0.004);
          expect(perceptual(styles["--layout-accent-soft"]).c).toBeLessThan(0.004);
        }
        for (const name of ["console", "manual", "automatic"] as const) {
          const ink = styles[`--trigger-${name}`];
          const soft = styles[`--trigger-${name}-soft`];
          expect(soft).toBe(styles["--muted"]);
          expect(contrast(ink, soft)).toBeGreaterThanOrEqual(4.5);
          if (primary === "#888888" && secondary === "#888888") {
            expect(perceptual(ink).c).toBeLessThan(0.004);
          }
        }
      }
    }
  });

  it.each([
    undefined,
    null,
    [],
    "#123456",
    {},
    { primary: 12, secondary: {} },
    { primary: "var(--warning)", secondary: "transparent" },
    { primary: "#1234", secondary: "linear-gradient(red, blue)" },
    { primary: "x".repeat(129), secondary: "rgb(NaN,0,0)" },
  ])("缺失或无效种子按同一中央默认派生 %j", (value) => {
    for (const isDark of [false, true]) {
      expect(getHostThemeStyles(value, isDark)).toEqual(
        getHostThemeStyles(DEFAULT_THEME_COLORS, isDark),
      );
    }
  });

  it("独立回退两种子，接受不透明十六进制、RGB、HSL和命名颜色", () => {
    for (const primary of [" #fff ", "rgb(255, 255, 255)", "hsl(0, 0%, 100%)", "white"]) {
      const styles = getHostThemeStyles({ primary, secondary: "bad-color" }, false);
      expect(styles["--primary"]).toBe("rgb(255, 255, 255)");
      expect(styles).toEqual(
        getHostThemeStyles(
          { primary: "#ffffff", secondary: DEFAULT_THEME_COLORS.secondary },
          false,
        ),
      );
    }
    expect(getHostThemeStyles({ primary: "invalid", secondary: "#123456" }, true)).toEqual(
      getHostThemeStyles({ primary: DEFAULT_THEME_COLORS.primary, secondary: "#123456" }, true),
    );
    expect(getHostThemeStyles({ primary: "rgba(100,20,30,.8)" }, false)).toEqual(
      getHostThemeStyles(undefined, false),
    );
  });

  it("默认seed不受CSS/DOM覆盖影响，返回值不可污染中央种子和缓存", () => {
    document.documentElement.style.setProperty("--default-primary", "#ff0000");
    try {
      const defaults = getDefaultThemeColors();
      expect(defaults).toEqual(DEFAULT_THEME_COLORS);
      defaults.primary = "#000000";
      expect(getDefaultThemeColors()).toEqual(DEFAULT_THEME_COLORS);
      const styles = getHostThemeStyles(undefined, false);
      styles["--card"] = "invalid";
      expect(getHostThemeStyles(undefined, false)["--card"]).not.toBe("invalid");
    } finally {
      document.documentElement.style.removeProperty("--default-primary");
    }
  });
});

it.each([false, true])("同色主题的触发分类不会额外旋转出异色：深色 %s", (isDark) => {
  for (const seed of ["#7c3aed", "#15803d", "#fff3a3", "#3c96ca"]) {
    const styles = getHostThemeStyles({ primary: seed, secondary: seed }, isDark);
    const seedHue = perceptual(seed).h;
    for (const name of ["console", "manual", "automatic"] as const) {
      const icon = styles[`--trigger-${name}`];
      const distance = Math.abs(((perceptual(icon).h - seedHue + 540) % 360) - 180);
      expect(distance).toBeLessThan(3);
      for (const surface of ["--card", "--primary-soft", "--background"] as const) {
        const background = mix(styles[surface], styles["--muted"], 0.6);
        expect(contrast(icon, background)).toBeGreaterThanOrEqual(4.5);
        expect(contrast(styles["--muted-foreground"], background)).toBeGreaterThanOrEqual(4.5);
      }
    }
  }
});

describe.each([false, true])("最终RGB可读性与色域矩阵（深色 %s）", (isDark) => {
  it.each(seedColors)("主色 %s 与十二种辅助色组成完整可读主题", (primary) => {
    for (const secondary of seedColors) {
      const styles = getHostThemeStyles({ primary, secondary }, isDark);
      expect(Object.keys(styles).sort()).toEqual([...HOST_THEME_PROPERTIES].sort());
      expect(styles["--primary"]).toBe(`rgb(${channels(primary).join(", ")})`);
      expect(styles["--secondary-color"]).toBe(`rgb(${channels(secondary).join(", ")})`);
      expect(contrast(styles["--primary-foreground"], primary)).toBeGreaterThanOrEqual(4.5);
      for (const [name, value] of Object.entries(styles)) {
        expect(value, name).toMatch(/^rgb\(\d+, \d+, \d+\)$/);
        expect(
          channels(value).every((channel) => channel >= 0 && channel <= 255),
          name,
        ).toBe(true);
      }
      for (const name of ["--warning", "--destructive", "--success", "--info", "--creative"])
        expect(styles).not.toHaveProperty(name);
      for (const surface of surfaceNames) {
        for (const text of textNames)
          expect(
            contrast(styles[text], styles[surface]),
            `${text} / ${surface}: ${primary}, ${secondary}`,
          ).toBeGreaterThanOrEqual(4.5);
        for (const graphic of graphicNames)
          expect(
            contrast(styles[graphic], styles[surface]),
            `${graphic} / ${surface}: ${primary}, ${secondary}`,
          ).toBeGreaterThanOrEqual(3);
      }
      for (let step = 0; step <= 20; step++) {
        for (const [start, end] of [
          ["--primary-control", "--primary-control-end"],
          ["--primary-control-hover", "--primary-control-hover-end"],
        ] as const) {
          expect(
            contrast(
              styles["--primary-control-foreground"],
              mix(styles[start], styles[end], step / 20),
            ),
          ).toBeGreaterThanOrEqual(4.5);
        }
      }
      expect(styles["--chart-input"]).not.toBe(styles["--chart-output"]);
      expect(styles["--chart-trend-input"]).toBe(styles["--chart-input"]);
      expect(styles["--chart-trend-output"]).toBe(styles["--chart-output"]);
    }
  });

  it("更换任一种子只影响局部用途色，保持中性画布并避免固定色族", () => {
    const baseline = getHostThemeStyles({ primary: "#3c96ca", secondary: "#2f86bd" }, isDark);
    for (const changed of [
      { primary: "#e11d48", secondary: "#2f86bd" },
      { primary: "#3c96ca", secondary: "#e11d48" },
    ]) {
      const styles = getHostThemeStyles(changed, isDark);
      for (const name of [
        "--primary-control",
        "--content-report",
        "--content-media",
        "--chart-output",
      ] as const)
        expect(styles[name]).not.toBe(baseline[name]);
      for (const name of [
        "--background",
        "--card",
        "--muted",
        "--foreground",
        "--muted-foreground",
        "--border",
      ] as const)
        expect(styles[name]).toBe(baseline[name]);
    }
    const reports = seedColors.map(
      (seed) => getHostThemeStyles({ primary: seed, secondary: seed }, isDark)["--content-report"],
    );
    expect(new Set(reports).size).toBeGreaterThanOrEqual(9);
    const red = getHostThemeStyles({ primary: "#ff0000", secondary: "#ff0000" }, isDark);
    const original = perceptual("#ff0000");
    const control = perceptual(red["--primary-control"]);
    expect(control.l).toBeGreaterThan(0.72);
    expect(control.c).toBeLessThan(original.c);
    expect(Math.abs(control.h - original.h)).toBeLessThan(2);
    const yellow = getHostThemeStyles({ primary: "#fde68a", secondary: "#fef3c7" }, isDark);
    expect(perceptual(yellow["--primary-control"]).l).toBeGreaterThanOrEqual(
      perceptual("#fde68a").l - 0.1,
    );
  });

  it("内容图标保持同源色相，仅图表对近似主题色扩展色相", () => {
    for (const [primary, secondary] of [
      ["#3c96ca", "#2f86bd"],
      ["#8b5cf6", "#a855f7"],
      ["#10b981", "#0d9488"],
      ["#e11d48", "#e11d48"],
    ]) {
      const styles = getHostThemeStyles({ primary, secondary }, isDark);
      const start = perceptual(primary).h;
      const delta = ((perceptual(secondary).h - start + 540) % 360) - 180;
      for (const name of ["--content-report", "--content-media"] as const) {
        const offset = ((perceptual(styles[name]).h - start + 540) % 360) - 180;
        // 最终整数 RGB 的量化允许两度误差，不能额外旋转到另一色族。
        expect(offset).toBeGreaterThanOrEqual(Math.min(0, delta) - 2);
        expect(offset).toBeLessThanOrEqual(Math.max(0, delta) + 2);
      }
    }
  });

  it("同色仍有派生层次，互补色不混成灰泥，灰色不凭空变成彩色", () => {
    const same = getHostThemeStyles({ primary: "#3c96ca", secondary: "#3c96ca" }, isDark);
    expect(
      Math.abs(perceptual(same["--chart-input"]).h - perceptual(same["--chart-output"]).h),
    ).toBeGreaterThan(25);
    const complementary = getHostThemeStyles({ primary: "#0066ff", secondary: "#ff9900" }, isDark);
    expect(perceptual(complementary["--primary-control"]).c).toBeGreaterThan(0.08);
    for (const [primary, secondary] of [
      ["#888888", "#888888"],
      ["#000000", "#ffffff"],
    ]) {
      const gray = getHostThemeStyles({ primary, secondary }, isDark);
      for (const value of Object.values(gray)) expect(perceptual(value).c).toBeLessThan(0.02);
      expect(
        new Set(
          graphicNames
            .filter((name) => name.startsWith("--chart-series-"))
            .map((name) => gray[name]),
        ).size,
      ).toBe(7);
    }
    const mixed = getHostThemeStyles({ primary: "#888888", secondary: "#15803d" }, isDark);
    expect(perceptual(mixed["--primary-control"]).c).toBeLessThan(0.04);
    expect(
      Math.abs(perceptual(mixed["--primary-control"]).h - perceptual("#15803d").h),
    ).toBeLessThan(3);
  });
});

it.each([false, true])("真实状态色在选中行和半透明标签底上仍可读：深色 %s", (isDark) => {
  const stylesheet = readFileSync("src/app/styles.css", "utf8");
  const block = stylesheet.match(isDark ? /:root\.dark\s*\{([^}]+)\}/ : /:root\s*\{([^}]+)\}/)?.[1];
  expect(block).toBeTruthy();
  for (const name of ["destructive", "info", "success", "warning"]) {
    const semantic = block?.match(new RegExp(`--${name}:\\s*(#[\\da-f]+)`))?.[1];
    if (!semantic) throw new Error(`未找到真实状态色：${name}`);
    for (const primary of seedColors) {
      for (const secondary of seedColors) {
        const styles = getHostThemeStyles({ primary, secondary }, isDark);
        for (const surface of surfaceNames) {
          // 日志行的 5% 底色叠加 15% 标签底色，共 19.25%；向上覆盖到 20%。
          for (const opacity of [0, 0.1, 0.15, 0.2]) {
            expect(
              contrast(semantic, mix(styles[surface], semantic, opacity)),
              `${name} / ${surface} / ${opacity}: ${primary}, ${secondary}`,
            ).toBeGreaterThanOrEqual(4.5);
          }
        }
      }
    }
  }
});

it("连续换色计算有界、可重复，缓存淘汰不会留下上次主题状态", () => {
  const first = getHostThemeStyles({ primary: "#123456", secondary: "#654321" }, false);
  const started = performance.now();
  let previous: ReturnType<typeof getHostThemeStyles> | undefined;
  for (let step = 0; step < 180; step++) {
    const secondary = `hsl(${step * 2}, 70%, 55%)`;
    const styles = getHostThemeStyles({ primary: "#3c96ca", secondary }, false);
    expect(styles).toEqual(getHostThemeStyles({ primary: "#3c96ca", secondary }, false));
    if (previous) {
      for (const name of ["--surface-primary", "--primary-control"] as const) {
        const old = perceptual(previous[name]);
        const next = perceptual(styles[name]);
        const distance = Math.hypot(
          next.l - old.l,
          next.c * Math.cos((next.h * Math.PI) / 180) - old.c * Math.cos((old.h * Math.PI) / 180),
          next.c * Math.sin((next.h * Math.PI) / 180) - old.c * Math.sin((old.h * Math.PI) / 180),
        );
        expect(distance, `${name}: 辅色从 ${(step - 1) * 2}° 到 ${step * 2}°`).toBeLessThan(0.02);
      }
    }
    previous = styles;
  }
  // 宽松上界只防止无界搜索或意外退化，不把测试变成机器性能基准。
  expect(performance.now() - started).toBeLessThan(5000);
  expect(getHostThemeStyles({ primary: "#123456", secondary: "#654321" }, false)).toEqual(first);
});
