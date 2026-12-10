import { color } from "echarts/core";
import { z } from "zod";

/** 读取当前深浅主题的原始默认色，避免把宿主覆盖值当成默认值。 */
export function getDefaultThemeColors(): { primary: string; secondary: string } {
  const style = getComputedStyle(document.documentElement);
  const primary = style.getPropertyValue("--default-primary").trim();
  const secondary = style.getPropertyValue("--default-secondary").trim();
  return {
    primary: /^#[\da-f]{6}$/i.test(primary) ? primary : "#000000",
    secondary: /^#[\da-f]{6}$/i.test(secondary) ? secondary : "#000000",
  };
}

export const HOST_THEME_PROPERTIES = [
  "--primary",
  "--primary-foreground",
  "--primary-ink",
  "--accent",
  "--ring",
  "--secondary",
  "--secondary-color",
  "--secondary-ink",
  "--chart-input",
  "--chart-output",
  "--chart-trend-input",
  "--chart-trend-output",
] as const;

type RGB = readonly [number, number, number];

/** 按 WCAG 的 sRGB 线性化公式计算相对亮度。 */
function luminance(rgb: RGB): number {
  return rgb.reduce((sum, channel, index) => {
    const value = channel / 255;
    return (
      sum +
      (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4) *
        [0.2126, 0.7152, 0.0722][index]
    );
  }, 0);
}

/**
 * 保留原色，只有对比不足时才逐步调整明度。
 *
 * Args:
 *   rgb: 经过入口校验的不透明 sRGB 颜色。
 *   backgrounds: 颜色实际所在的表面与选区底色。
 *   minimum: 所需的最低 WCAG 对比度。
 *   isDark: 是否朝白色调整，以适应深色表面。
 *
 * Returns:
 *   浏览器与 ECharts 都支持的整数 RGB 通道。
 */
function readableColor(rgb: RGB, backgrounds: RGB[], minimum: number, isDark: boolean): RGB {
  const surfaces = backgrounds.map(luminance);
  for (let step = 0; step <= 100; step += 1) {
    const target = isDark ? 255 : 0;
    const mix = (channel: number) => Math.round(channel + ((target - channel) * step) / 100);
    const candidate: RGB = [mix(rgb[0]), mix(rgb[1]), mix(rgb[2])];
    const light = luminance(candidate);
    if (
      surfaces.every(
        (surface) =>
          (Math.max(light, surface) + 0.05) / (Math.min(light, surface) + 0.05) >= minimum,
      )
    )
      return candidate;
  }
  return isDark ? [255, 255, 255] : [0, 0, 0];
}

/** 用 OKLab 感知距离挑选图表备用色；此距离仅作辨色启发，不代替 WCAG 对比度或纹理标记。 */
function perceptualColor(rgb: RGB): RGB {
  const [r, g, b] = rgb.map((channel) => {
    const value = channel / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}

function cssColor(rgb: RGB): string {
  return `rgb(${rgb.join(", ")})`;
}

/**
 * 校验宿主配色并生成有限的主题覆盖，保留品牌色与独立状态语义。
 *
 * Args:
 *   value: Bridge 传入的未知主题对象；无效和透明颜色交给 CSS 默认值。
 *   isDark: 宿主当前的明暗模式。
 *
 * Returns:
 *   品牌原色、可读文字和可区分图表所需的 CSS 变量。
 */
export function getHostThemeStyles(value: unknown, isDark: boolean): Record<string, string> {
  const result = z
    .object({ primary: z.unknown().optional(), secondary: z.unknown().optional() })
    .safeParse(value);
  const styles: Record<string, string> = {};
  if (!result.success) return styles;
  const surfaces: RGB[] = isDark
    ? [
        [22, 22, 24],
        [30, 30, 33],
        [36, 36, 39],
      ]
    : [
        [250, 251, 247],
        [255, 255, 255],
        [241, 241, 236],
      ];
  const palette: Partial<Record<"primary" | "secondary", RGB>> = {};
  for (const key of ["primary", "secondary"] as const) {
    const raw = result.data[key];
    if (typeof raw !== "string" || raw.length > 128) continue;
    const rgb = color.parse(raw.trim());
    if (!rgb || rgb.length !== 4 || rgb.some((part) => !Number.isFinite(part)) || rgb[3] !== 1)
      continue;
    const [r, g, b] = rgb;
    const source: RGB = [r, g, b];
    palette[key] = source;
    const css = `rgb(${r}, ${g}, ${b})`;
    // 同时检查正文所在表面和最浓的浅色选区，避免黄色、灰色等宿主色降低文字可读性。
    const tinted = surfaces.map((surface): RGB => [
      Math.round(surface[0] * 0.8 + r * 0.2),
      Math.round(surface[1] * 0.8 + g * 0.2),
      Math.round(surface[2] * 0.8 + b * 0.2),
    ]);
    const ink = cssColor(readableColor(source, [...surfaces, ...tinted], 4.5, isDark));
    if (key === "primary") {
      const light = luminance(source);
      styles["--primary"] = css;
      // 黑白前景择取较高对比度，避免浅色按钮仍使用白字。
      styles["--primary-foreground"] =
        (light + 0.05) / 0.05 >= 1.05 / (light + 0.05) ? "#000000" : "#ffffff";
      styles["--primary-ink"] = ink;
      styles["--accent"] = `color-mix(in srgb, ${css} 14%, var(--background))`;
      styles["--ring"] = ink;
    } else {
      // 辅助色以低饱和底色参与按钮与选区，正文和状态语义不随之改写。
      styles["--secondary"] = `color-mix(in srgb, ${css} 14%, var(--background))`;
      styles["--secondary-color"] = css;
      styles["--secondary-ink"] = ink;
    }
  }
  if (palette.primary || palette.secondary) {
    const input = readableColor(
      palette.primary ?? (isDark ? [91, 164, 212] : [60, 150, 202]),
      surfaces,
      3,
      isDark,
    );
    let output = readableColor(
      palette.secondary ?? (isDark ? [196, 181, 253] : [124, 58, 237]),
      surfaces,
      3,
      isDark,
    );
    const inputLab = perceptualColor(input);
    const distance = (candidate: RGB) =>
      Math.hypot(...perceptualColor(candidate).map((channel, index) => channel - inputLab[index]));
    // 只在宿主两色接近时引入审定的紫、青或蓝，不旋转状态色，也不改写宿主 secondary。
    if (distance(output) < 0.16) {
      const alternatives: RGB[] = isDark
        ? [
            [196, 181, 253],
            [94, 234, 212],
            [138, 200, 240],
          ]
        : [
            [124, 58, 237],
            [15, 118, 110],
            [36, 110, 148],
          ];
      output = alternatives
        .map((candidate) => readableColor(candidate, surfaces, 3, isDark))
        .sort((a, b) => distance(b) - distance(a))[0];
    }
    styles["--chart-input"] = styles["--chart-trend-input"] = cssColor(input);
    styles["--chart-output"] = styles["--chart-trend-output"] = cssColor(output);
  }
  return styles;
}
