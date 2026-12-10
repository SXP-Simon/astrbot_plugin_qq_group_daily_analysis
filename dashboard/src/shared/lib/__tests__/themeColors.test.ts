import { describe, expect, it } from "vitest";
import {
  getDefaultThemeColors,
  getHostThemeStyles,
  HOST_THEME_PROPERTIES,
} from "@/shared/lib/themeColors";

describe("宿主主题变量", () => {
  it.each([
    undefined,
    null,
    [],
    "#123456",
    {},
    { primary: 12, secondary: {} },
    { primary: "var(--warning)", secondary: "transparent" },
    { primary: "#1234", secondary: "linear-gradient(red, blue)" },
  ])("无效或缺失配色不覆盖 CSS 默认值 %j", (value) => {
    expect(getHostThemeStyles(value, false)).toEqual({});
  });
  it("独立校验两种颜色，支持宿主十六进制、RGB、HSL 和命名颜色", () => {
    for (const primary of [" #fff ", "rgb(255, 255, 255)", "hsl(0, 0%, 100%)", "white"]) {
      expect(getHostThemeStyles({ primary, secondary: "bad-color" }, false)).toMatchObject({
        "--primary": "rgb(255, 255, 255)",
        "--primary-foreground": "#000000",
      });
    }
    expect(getHostThemeStyles({ primary: "invalid", secondary: "#123456" }, true)).toMatchObject({
      "--secondary": "color-mix(in srgb, rgb(18, 52, 86) 14%, var(--background))",
      "--secondary-color": "rgb(18, 52, 86)",
    });
    expect(getHostThemeStyles({ primary: "black" }, true)["--primary-foreground"]).toBe("#ffffff");
  });
  it("深浅模式调整焦点和图表颜色，不接管警告、错误和成功语义色", () => {
    const palette = { primary: "#123456", secondary: "#987654" };
    const light = getHostThemeStyles(palette, false);
    const dark = getHostThemeStyles(palette, true);
    expect(light["--ring"]).not.toBe(dark["--ring"]);
    expect(light["--chart-input"]).toBe("rgb(18, 52, 86)");
    expect(Object.keys(light).sort()).toEqual([...HOST_THEME_PROPERTIES].sort());
    for (const name of ["--warning", "--destructive", "--success", "--info", "--creative"])
      expect(light).not.toHaveProperty(name);
  });
});

/** 独立计算实际输出颜色的对比度，不依赖被测派生实现。 */
function contrast(foreground: string, background: string): number {
  const luminance = (value: string) => {
    const channels = value.startsWith("#")
      ? [1, 3, 5].map((offset) => Number.parseInt(value.slice(offset, offset + 2), 16))
      : (value.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number);
    return channels.reduce((sum, channel, index) => {
      const normalized = channel / 255;
      return (
        sum +
        (normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4) *
          [0.2126, 0.7152, 0.0722][index]
      );
    }, 0);
  };
  const a = luminance(foreground);
  const b = luminance(background);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

describe.each([false, true])("自定义宿主配色的可读性（深色 %s）", (isDark) => {
  it.each(["#3c96ca", "#7c3aed", "#15803d", "#fff3a3", "#888888", "#000000", "#ffffff", "#ff0000"])(
    "保留 %s 品牌色并校正文字、焦点和图表",
    (primary) => {
      const result = getHostThemeStyles({ primary, secondary: primary }, isDark);
      expect(contrast(result["--primary-foreground"], primary)).toBeGreaterThanOrEqual(4.5);
      const surfaces = isDark
        ? ["#161618", "#1e1e21", "#242427"]
        : ["#fafbf7", "#ffffff", "#f1f1ec"];
      const channels = [1, 3, 5].map((offset) =>
        Number.parseInt(primary.slice(offset, offset + 2), 16),
      );
      expect(result["--primary"]).toBe(`rgb(${channels.join(", ")})`);
      expect(result["--secondary-color"]).toBe(result["--primary"]);
      for (const surface of surfaces) {
        const tinted = [1, 3, 5].map((offset, index) =>
          Math.round(
            Number.parseInt(surface.slice(offset, offset + 2), 16) * 0.8 + channels[index] * 0.2,
          ),
        );
        for (const background of [surface, `rgb(${tinted.join(", ")})`]) {
          expect(contrast(result["--primary-ink"], background)).toBeGreaterThanOrEqual(4.5);
          expect(contrast(result["--secondary-ink"], background)).toBeGreaterThanOrEqual(4.5);
          expect(contrast(result["--ring"], background)).toBeGreaterThanOrEqual(3);
        }
        expect(contrast(result["--chart-input"], surface)).toBeGreaterThanOrEqual(3);
        expect(contrast(result["--chart-output"], surface)).toBeGreaterThanOrEqual(3);
      }
      expect(result["--chart-input"]).not.toBe(result["--chart-output"]);
      expect(result["--chart-input"]).not.toContain("rgba");
    },
  );

  it("足够不同且可见的宿主图表色保持原值", () => {
    const primary = isDark ? "#5eead4" : "#0f766e";
    const secondary = isDark ? "#c4b5fd" : "#7c3aed";
    const styles = getHostThemeStyles({ primary, secondary }, isDark);
    expect(styles["--chart-input"]).toBe(styles["--primary"]);
    expect(styles["--chart-output"]).toBe(styles["--secondary-color"]);
  });
});

it("读取当前主题的默认配置，不受正在生效的宿主覆盖干扰", () => {
  const root = document.documentElement.style;
  root.setProperty("--default-primary", "#123abc");
  root.setProperty("--default-secondary", "#abc123");
  root.setProperty("--primary", "#fedcba");
  try {
    expect(getDefaultThemeColors()).toEqual({ primary: "#123abc", secondary: "#abc123" });
    root.setProperty("--default-primary", "#abcdef");
    expect(getDefaultThemeColors().primary).toBe("#abcdef");
  } finally {
    root.removeProperty("--default-primary");
    root.removeProperty("--default-secondary");
    root.removeProperty("--primary");
  }
});
