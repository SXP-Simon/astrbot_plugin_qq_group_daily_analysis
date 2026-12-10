import { color } from "echarts/core";
import { z } from "zod";

/** 默认与宿主种子走同一派生流程，不从已生效的 CSS 反读颜色。 */
export const DEFAULT_THEME_COLORS = Object.freeze({ primary: "#3c96ca", secondary: "#2f86bd" });

export function getDefaultThemeColors(): { primary: string; secondary: string } {
  return { ...DEFAULT_THEME_COLORS };
}

export const HOST_THEME_PROPERTIES = [
  "--primary",
  "--primary-foreground",
  "--secondary-color",
  "--background",
  "--card",
  "--muted",
  "--foreground",
  "--muted-foreground",
  "--border",
  "--input",
  "--primary-ink",
  "--primary-soft",
  "--primary-line",
  "--secondary-ink",
  "--secondary-soft",
  "--secondary-line",
  "--accent",
  "--secondary",
  "--ring",
  "--surface-primary",
  "--surface-secondary",
  "--primary-control",
  "--primary-control-end",
  "--primary-control-hover",
  "--primary-control-hover-end",
  "--primary-control-foreground",
  "--primary-control-border",
  "--content-report",
  "--content-report-soft",
  "--content-media",
  "--content-media-soft",
  "--layout-accent",
  "--layout-accent-soft",
  "--trigger-console",
  "--trigger-console-soft",
  "--trigger-manual",
  "--trigger-manual-soft",
  "--trigger-automatic",
  "--trigger-automatic-soft",
  "--chart-input",
  "--chart-output",
  "--chart-input-ink",
  "--chart-output-ink",
  "--chart-trend-input",
  "--chart-trend-output",
  "--chart-series-1",
  "--chart-series-2",
  "--chart-series-3",
  "--chart-series-4",
  "--chart-series-5",
  "--chart-series-6",
  "--chart-series-7",
] as const;

type ThemeProperty = (typeof HOST_THEME_PROPERTIES)[number];
type ThemeStyles = Record<ThemeProperty, string>;
type RGB = readonly [number, number, number];
interface Oklch {
  l: number;
  c: number;
  h: number;
}
const themeSchema = z.object({
  primary: z.unknown().optional(),
  secondary: z.unknown().optional(),
});
const cache = new Map<string, ThemeStyles>();

function linear(channel: number): number {
  const value = channel / 255;
  return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
}

function luminance(rgb: RGB): number {
  return linear(rgb[0]) * 0.2126 + linear(rgb[1]) * 0.7152 + linear(rgb[2]) * 0.0722;
}

function contrast(a: RGB, b: RGB): number {
  const x = luminance(a);
  const y = luminance(b);
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

/** 将 sRGB 转为 OKLCH，近中性色不携带数值误差产生的任意色相。 */
function toOklch(rgb: RGB): Oklch {
  const [r, g, b] = rgb.map(linear);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const a = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s;
  const bb = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
  const c = Math.hypot(a, bb);
  return {
    l: 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    c: c < 0.004 ? 0 : c,
    h: c < 0.004 ? 0 : ((Math.atan2(bb, a) * 180) / Math.PI + 360) % 360,
  };
}

function toLinearRgb({ l, c, h }: Oklch): RGB {
  const a = c * Math.cos((h * Math.PI) / 180);
  const b = c * Math.sin((h * Math.PI) / 180);
  const ll = (l + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (l - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (l - 0.0894841775 * a - 1.291485548 * b) ** 3;
  return [
    4.0767416621 * ll - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * ll + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * ll - 0.7034186147 * m + 1.707614701 * s,
  ];
}

/**
 * 固定 OKLCH 明度与色相，二分降低彩度直至进入 sRGB 色域。
 *
 * Args:
 *   source: 内部生成的有限 OKLCH 颜色。
 *
 * Returns:
 *   用于 CSS、图表和对比度校验的整数 sRGB，不逐通道裁剪彩色越界值。
 */
function toRgb(source: Oklch): RGB {
  const l = Math.max(0, Math.min(1, source.l));
  if (l === 0) return [0, 0, 0];
  if (l === 1) return [255, 255, 255];
  let low = 0;
  let high = Math.max(0, Math.min(0.4, source.c));
  let rgb = toLinearRgb({ ...source, l, c: high });
  if (rgb.some((channel) => channel < 0 || channel > 1)) {
    // 固定迭代次数保证运行上界；最终采用已确认处于色域内的下界。
    for (let step = 0; step < 18; step++) {
      const c = (low + high) / 2;
      const candidate = toLinearRgb({ ...source, l, c });
      if (candidate.every((channel) => channel >= 0 && channel <= 1)) low = c;
      else high = c;
    }
    rgb = toLinearRgb({ ...source, l, c: low });
  }
  const encoded = rgb.map((channel) =>
    Math.round(
      255 * (channel <= 0.0031308 ? 12.92 * channel : 1.055 * channel ** (1 / 2.4) - 0.055),
    ),
  );
  return [encoded[0], encoded[1], encoded[2]];
}

/**
 * 按彩度权重混合种子；互补色保留锚点色相，不穿过灰色中心。
 *
 * Args:
 *   anchor: 当前用途的主导种子。
 *   other: 提供次要色调的另一种子。
 *   weight: 次要种子的权重，本模块用途均不超过 0.4。
 *
 * Returns:
 *   保留双方明度和彩度信息的颜色；互补区逐渐收窄色相偏移，避免跨越 180 度时跳色。
 */
function blend(anchor: Oklch, other: Oklch, weight: number): Oklch {
  const c = anchor.c * (1 - weight) + other.c * weight;
  const difference = ((other.h - anchor.h + 540) % 360) - 180;
  const influence = c > 0 ? (other.c * weight) / c : 0;
  const angularScale = Math.min(1, (180 - Math.abs(difference)) / 60);
  return {
    l: anchor.l * (1 - weight) + other.l * weight,
    c,
    h: !anchor.c ? other.h : !other.c ? anchor.h : anchor.h + difference * influence * angularScale,
  };
}

/**
 * 沿感知明度寻找满足全部实际表面的颜色，按量化后的 sRGB 验收。
 *
 * Args:
 *   seed: 保留色相和彩度的起始颜色。
 *   backgrounds: 颜色实际出现的不透明表面。
 *   minimum: WCAG 最低对比度。
 *   lighter: 是否向亮端搜索。
 *
 * Returns:
 *   满足对比度的整数 RGB；主题表面集中于同一明暗区间，端点必可满足。
 */
function readable(
  seed: Oklch,
  backgrounds: readonly RGB[],
  minimum: number,
  lighter: boolean,
): RGB {
  const backgroundLights = backgrounds.map(luminance);
  const meets = (rgb: RGB) => {
    const light = luminance(rgb);
    return backgroundLights.every(
      (background) =>
        (Math.max(light, background) + 0.05) / (Math.min(light, background) + 0.05) >= minimum,
    );
  };
  const original = toRgb(seed);
  if (meets(original)) return original;
  let failing = seed.l;
  let passing = lighter ? 1 : 0;
  let result = toRgb({ ...seed, l: passing });
  for (let step = 0; step < 12; step++) {
    const l = (failing + passing) / 2;
    const candidate = toRgb({ ...seed, l });
    if (meets(candidate)) {
      passing = l;
      result = candidate;
    } else failing = l;
  }
  return result;
}

function css(rgb: RGB): string {
  return `rgb(${rgb.join(", ")})`;
}

/**
 * 从两个独立校验的宿主种子生成完整主题，状态色由独立 CSS 管理。
 *
 * Args:
 *   value: Bridge 传入的未知对象；每个缺失、透明或无效种子独立回退中央默认值。
 *   isDark: 宿主明暗模式，同一对种子在两种模式共用派生规则。
 *
 * Returns:
 *   完整不透明 RGB 变量，包含原始品牌输入、实际表面、可读墨色、操作渐变与分类色。
 */
export function getHostThemeStyles(value: unknown, isDark: boolean): ThemeStyles {
  const parsed = themeSchema.safeParse(value);
  const seeds: { primary: RGB; secondary: RGB } = { primary: [0, 0, 0], secondary: [0, 0, 0] };
  for (const key of ["primary", "secondary"] as const) {
    const fallback = DEFAULT_THEME_COLORS[key];
    seeds[key] = [
      Number.parseInt(fallback.slice(1, 3), 16),
      Number.parseInt(fallback.slice(3, 5), 16),
      Number.parseInt(fallback.slice(5, 7), 16),
    ];
    const raw = parsed.success ? parsed.data[key] : undefined;
    const candidate =
      typeof raw === "string" && raw.length <= 128 ? color.parse(raw.trim()) : undefined;
    if (candidate?.length === 4 && candidate[3] === 1 && candidate.every(Number.isFinite)) {
      const [r, g, b] = candidate;
      if ([r, g, b].every((channel) => channel >= 0 && channel <= 255))
        seeds[key] = [Math.round(r), Math.round(g), Math.round(b)];
    }
  }
  const cacheKey = `${isDark}:${seeds.primary.join(",")}:${seeds.secondary.join(",")}`;
  const cached = cache.get(cacheKey);
  if (cached) return { ...cached };
  const primary = toOklch(seeds.primary);
  const secondary = toOklch(seeds.secondary);
  const ambient = blend(primary, secondary, 0.4);
  const primaryTone = blend(primary, secondary, 0.18);
  const secondaryTone = blend(secondary, primary, 0.18);
  const related = Math.abs(((secondaryTone.h - primaryTone.h + 540) % 360) - 180);
  const extension = 42 * Math.max(0, 1 - related / 45);
  // 内容图标沿用宿主主辅色关系；类别标签与图表可使用受控色相展开。
  const reportTone = blend(primary, secondary, 0.32);
  const mediaTone = blend(secondary, primary, 0.32);
  const surface = (tone: Oklch, light: number, dark: number, amount: number) =>
    toRgb({
      ...tone,
      l: (isDark ? dark : light) + (tone.l - 0.65) * (isDark ? 0.018 : 0.008),
      c: Math.min(0.06, tone.c * amount),
    });
  // 大面积表面只随明暗模式变化，品牌色仅进入操作、图标和局部强调。
  const background: RGB = isDark ? [22, 22, 24] : [250, 251, 247];
  const card: RGB = isDark ? [30, 30, 33] : [255, 255, 255];
  const muted: RGB = isDark ? [36, 36, 39] : [241, 241, 236];
  const primarySoft = surface(primaryTone, 0.937, 0.32, 0.28);
  const secondarySoft = surface(secondaryTone, 0.945, 0.315, 0.24);
  const surfacePrimary = surface(primaryTone, 0.974, 0.275, isDark ? 0.13 : 0.12);
  const surfaceSecondary = surface(secondaryTone, 0.974, 0.275, isDark ? 0.13 : 0.12);
  const reportSoft = surface(reportTone, 0.947, 0.31, 0.24);
  const mediaSoft = surface(mediaTone, 0.947, 0.31, 0.24);
  const surfaces = [
    background,
    card,
    muted,
    primarySoft,
    secondarySoft,
    surfacePrimary,
    surfaceSecondary,
    reportSoft,
    mediaSoft,
  ];
  const ink = (tone: Oklch, l: number, minimum = 4.5) =>
    readable({ ...tone, l, c: Math.min(tone.c, 0.17) }, surfaces, minimum, isDark);
  const primaryInk = ink(primaryTone, isDark ? 0.84 : 0.45);
  const secondaryInk = ink(secondaryTone, isDark ? 0.84 : 0.45);
  const foreground: RGB = isDark ? [232, 232, 237] : [32, 33, 36];
  const mutedForeground: RGB = isDark ? [170, 170, 180] : [98, 102, 108];
  const reportInk = ink(reportTone, isDark ? 0.84 : 0.45);
  const mediaInk = ink(mediaTone, isDark ? 0.84 : 0.45);
  // 公共识别元素使用独立用途色，近似主辅色只轻微展开，不借用触发来源或状态色。
  const layoutTone = { ...ambient, h: ambient.h + extension * 0.65 };
  const layoutSoft = surface(layoutTone, 0.95, 0.31, 0.22);
  const layoutInk = readable(
    { ...layoutTone, l: isDark ? 0.84 : 0.45, c: Math.min(layoutTone.c, 0.13) },
    [background, card, muted, layoutSoft],
    4.5,
    isDark,
  );
  // 触发来源是类别而非运行状态；只给小标签展开近邻色，无彩色种子仍保持无彩色。
  const triggerTones = [
    primaryTone,
    { ...secondaryTone, h: secondaryTone.h + extension },
    { ...ambient, h: ambient.h - 36 },
  ];
  const triggerColors = triggerTones.map((tone) => {
    const soft = surface(tone, 0.945, 0.31, 0.3);
    const text = readable(
      { ...tone, l: isDark ? 0.84 : 0.45, c: Math.min(tone.c, 0.15) },
      [background, card, muted, soft],
      4.5,
      isDark,
    );
    return { soft: css(soft), text: css(text) };
  });
  const controlSeed = blend(primary, secondary, 0.15);
  const endSeed = blend(primary, secondary, 0.3);
  // 操作面位于较明亮的感知区间，保留主色相并通过色域映射避免荧光裁色。
  const controlL =
    (isDark ? 0.79 : 0.755) +
    Math.max(-0.02, Math.min(isDark ? 0.07 : 0.08, (controlSeed.l - 0.65) * 0.28));
  const control = toRgb({ ...controlSeed, l: controlL, c: Math.min(0.19, controlSeed.c * 1.12) });
  const controlEnd = toRgb({
    ...endSeed,
    l: controlL + 0.045,
    c: Math.min(0.17, endSeed.c * 1.05),
  });
  const controlHover = toRgb({
    ...controlSeed,
    l: controlL + 0.025,
    c: Math.min(0.19, controlSeed.c * 1.12),
  });
  const controlHoverEnd = toRgb({
    ...endSeed,
    l: controlL + 0.065,
    c: Math.min(0.17, endSeed.c * 1.05),
  });
  // sRGB 渐变各通道都在端点范围内，通道下界给出亮度的保守下界，覆盖整条渐变。
  const controls = [control, controlEnd, controlHover, controlHoverEnd];
  const minimumControl: RGB = [
    Math.min(...controls.map((rgb) => rgb[0])),
    Math.min(...controls.map((rgb) => rgb[1])),
    Math.min(...controls.map((rgb) => rgb[2])),
  ];
  const controlForeground = readable(
    { ...ambient, l: 0.22, c: ambient.c * 0.12 },
    [...controls, minimumControl],
    4.5,
    false,
  );
  const inputSeed = {
    ...primaryTone,
    c: Math.min(primaryTone.c * 1.12, 0.2),
    l: isDark ? 0.79 : 0.59,
  };
  const outputSeed = {
    ...secondaryTone,
    c: Math.min(secondaryTone.c * 1.12, 0.2),
    h: secondaryTone.h + extension,
    l: isDark ? 0.69 : 0.49,
  };
  const chartInput = readable(inputSeed, surfaces, 3, isDark);
  const chartOutput = readable(outputSeed, surfaces, 3, isDark);
  const series: RGB[] = [];
  for (let index = 0; index < 7; index++) {
    if (index === 0) series.push(chartInput);
    else if (index === 1) series.push(chartOutput);
    else {
      const anchor = index % 2 ? secondaryTone : primaryTone;
      const direction = index % 2 ? 1 : -1;
      const spread = (16 + extension / 2) * Math.ceil(index / 2);
      const l = isDark ? 0.64 + index * 0.035 : 0.42 + index * 0.028;
      series.push(
        readable(
          { ...anchor, h: anchor.h + direction * spread, c: Math.min(anchor.c * 1.08, 0.18), l },
          surfaces,
          3,
          isDark,
        ),
      );
    }
  }
  const primaryForeground: RGB =
    contrast(seeds.primary, [0, 0, 0]) >= contrast(seeds.primary, [255, 255, 255])
      ? [0, 0, 0]
      : [255, 255, 255];
  const styles: ThemeStyles = {
    "--primary": css(seeds.primary),
    "--primary-foreground": css(primaryForeground),
    "--secondary-color": css(seeds.secondary),
    "--background": css(background),
    "--card": css(card),
    "--muted": css(muted),
    "--foreground": css(foreground),
    "--muted-foreground": css(mutedForeground),
    "--border": css(isDark ? [56, 56, 61] : [222, 223, 215]),
    "--input": css(ink({ ...ambient, c: ambient.c * 0.2 }, isDark ? 0.65 : 0.62, 3)),
    "--primary-ink": css(primaryInk),
    "--secondary-ink": css(secondaryInk),
    "--primary-soft": css(primarySoft),
    "--secondary-soft": css(secondarySoft),
    "--primary-line": css(ink(primaryTone, isDark ? 0.65 : 0.62, 3)),
    "--secondary-line": css(ink(secondaryTone, isDark ? 0.65 : 0.62, 3)),
    "--accent": css(primarySoft),
    "--secondary": css(secondarySoft),
    "--ring": css(primaryInk),
    "--surface-primary": css(surfacePrimary),
    "--surface-secondary": css(surfaceSecondary),
    "--primary-control": css(control),
    "--primary-control-end": css(controlEnd),
    "--primary-control-hover": css(controlHover),
    "--primary-control-hover-end": css(controlHoverEnd),
    "--primary-control-foreground": css(controlForeground),
    "--primary-control-border": css(ink(primaryTone, isDark ? 0.65 : 0.62, 3)),
    "--content-report": css(reportInk),
    "--content-report-soft": css(reportSoft),
    "--content-media": css(mediaInk),
    "--content-media-soft": css(mediaSoft),
    "--layout-accent": css(layoutInk),
    "--layout-accent-soft": css(layoutSoft),
    "--trigger-console": triggerColors[0].text,
    "--trigger-console-soft": triggerColors[0].soft,
    "--trigger-manual": triggerColors[1].text,
    "--trigger-manual-soft": triggerColors[1].soft,
    "--trigger-automatic": triggerColors[2].text,
    "--trigger-automatic-soft": triggerColors[2].soft,
    "--chart-input": css(chartInput),
    "--chart-output": css(chartOutput),
    // 数值与系列共用色相，文字单独满足 4.5:1，不能直接复用图形的 3:1 颜色。
    "--chart-input-ink": css(ink(inputSeed, isDark ? 0.84 : 0.45)),
    "--chart-output-ink": css(ink(outputSeed, isDark ? 0.84 : 0.45)),
    "--chart-trend-input": css(chartInput),
    "--chart-trend-output": css(chartOutput),
    "--chart-series-1": css(series[0]),
    "--chart-series-2": css(series[1]),
    "--chart-series-3": css(series[2]),
    "--chart-series-4": css(series[3]),
    "--chart-series-5": css(series[4]),
    "--chart-series-6": css(series[5]),
    "--chart-series-7": css(series[6]),
  };
  // 最多保留 32 对输入；返回副本，调用者不能污染下一次主题计算。
  if (cache.size >= 32) cache.delete(cache.keys().next().value!);
  cache.set(cacheKey, styles);
  return { ...styles };
}
