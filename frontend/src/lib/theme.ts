/**
 * 主题状态机（移植自源站 App.vue 的 theme 逻辑，语义逐条保留）：
 *
 * 1. 预设（8 套）× 颜色模式（auto/light/dark）→ 基础令牌；
 * 2. 低对比度（灰度）模式：用单色基线覆盖颜色，但保留预设的表面键与用户的
 *    非颜色设置（圆角/阴影/代码主题）；
 * 3. 扁平化（flat）：在最终令牌上把渐变压成卡片色、阴影归零、圆角收窄、
 *    半透明卡片变实色 —— 与源站 `effectiveThemeVars` 的行为一致；
 * 4. 结果写到 `<html>` 的 CSS 变量与 data-* 属性上，CSS 只认这些变量。
 *
 * 持久化：preset / mode / overrides / surface / grayscale 全部写 Cookie，
 * 键名与源站相同，值均为 JSON 编码（useLocalStorage 负责）。
 */
import { computed, readonly, ref, watch } from 'vue';

import { useLocalStorage } from '@/composables/useLocalStorage';
import {
    THEME_PRESET_LIST,
    THEME_MODE_OPTIONS,
    normalizeThemeMode,
    normalizeThemePresetName,
    presets,
    resolveEffectiveColorScheme,
    resolvePresetThemeVars
} from '@/styles/theme/presets';
import { resolveMonochromeThemeVars } from '@/styles/theme/monochrome';
import type {
    UiThemeColorScheme,
    UiThemeMode,
    UiThemePresetName,
    UiThemeVars
} from '@/styles/theme/themeKeys';
import {
    GRAYSCALE_MODE_STORAGE_KEY,
    SURFACE_STYLE_STORAGE_KEY,
    THEME_MODE_STORAGE_KEY,
    THEME_PRESET_STORAGE_KEY,
    THEME_STORAGE_KEY
} from '@/lib/storageKeys';

export type UiSurfaceStyle = 'card' | 'flat';

const presetStorage = useLocalStorage<string>(THEME_PRESET_STORAGE_KEY, 'default');
const modeStorage = useLocalStorage<string | null>(THEME_MODE_STORAGE_KEY, null);
const overridesStorage = useLocalStorage<Partial<UiThemeVars> | null>(THEME_STORAGE_KEY, null);
const surfaceStorage = useLocalStorage<UiSurfaceStyle>(SURFACE_STYLE_STORAGE_KEY, 'card');
const grayscaleStorage = useLocalStorage<boolean>(GRAYSCALE_MODE_STORAGE_KEY, false);

const systemPrefersDark = ref(
    typeof window !== 'undefined' && window.matchMedia
        ? window.matchMedia('(prefers-color-scheme: dark)').matches
        : false
);

if (typeof window !== 'undefined' && window.matchMedia) {
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = (event: MediaQueryListEvent) => {
        systemPrefersDark.value = event.matches;
    };
    if (typeof media.addEventListener === 'function') {
        media.addEventListener('change', onChange);
    } else if (typeof (media as any).addListener === 'function') {
        (media as any).addListener(onChange);
    }
}

const preset = computed<UiThemePresetName>({
    get: () => normalizeThemePresetName(presetStorage.value),
    set: (value) => {
        presetStorage.value = value;
    }
});

const mode = computed<UiThemeMode>({
    get: () => normalizeThemeMode(modeStorage.value ?? 'auto'),
    set: (value) => {
        modeStorage.value = value;
    }
});

const surfaceStyle = computed<UiSurfaceStyle>({
    get: () => (surfaceStorage.value === 'flat' ? 'flat' : 'card'),
    set: (value) => {
        surfaceStorage.value = value;
    }
});

const grayscaleEnabled = computed<boolean>({
    get: () => grayscaleStorage.value === true,
    set: (value) => {
        grayscaleStorage.value = Boolean(value);
    }
});

const effectiveColorScheme = computed<UiThemeColorScheme>(() =>
    resolveEffectiveColorScheme(mode.value, systemPrefersDark.value)
);

const userVars = computed<UiThemeVars>(() => {
    const base = resolvePresetThemeVars(preset.value, mode.value, systemPrefersDark.value);
    const stored = overridesStorage.value;
    return stored ? { ...base, ...stored } : base;
});

const effectiveThemeVars = computed<UiThemeVars>(() => {
    const base = userVars.value;
    const withMode = grayscaleEnabled.value
        ? resolveMonochromeThemeVars(effectiveColorScheme.value, base, base)
        : base;

    if (surfaceStyle.value !== 'flat') {
        return withMode;
    }

    return {
        ...withMode,
        bodyGradientStart: withMode.cardColor,
        bodyGradientEnd: withMode.cardColor,
        translucentCardColor: withMode.cardColor,
        cardShadow: 'none',
        elevatedShadow: grayscaleEnabled.value
            ? '0 2px 8px rgba(0, 0, 0, 0.1)'
            : '0 2px 8px rgba(15, 23, 42, 0.08)',
        cardRadius: '6px'
    };
});

const isDark = computed(() => effectiveColorScheme.value === 'dark');

const primaryForeground = computed(() =>
    grayscaleEnabled.value && isDark.value ? '#111111' : '#ffffff'
);

/** camelCase 令牌名 → CSS 变量名（bodyColor → --ui-body-color）。 */
function cssVarName(key: string): string {
    return `--ui-${key.replace(/[A-Z]/g, (char) => `-${char.toLowerCase()}`)}`;
}

function applyTheme(): void {
    if (typeof document === 'undefined') return;
    const root = document.documentElement;
    const vars = effectiveThemeVars.value;

    (Object.keys(vars) as Array<keyof UiThemeVars>).forEach((key) => {
        if (key === 'codeTheme') return;
        const value = vars[key];
        if (typeof value === 'string') {
            root.style.setProperty(cssVarName(key), value);
        }
    });
    root.style.setProperty('--ui-primary-foreground', primaryForeground.value);

    root.dataset.uiColorScheme = effectiveColorScheme.value;
    root.dataset.uiCodeTheme = vars.codeTheme;
    root.dataset.uiSurface = surfaceStyle.value;
    root.dataset.uiGrayscale = grayscaleEnabled.value ? 'on' : 'off';
    root.dataset.uiThemePreset = preset.value;
    root.style.colorScheme = effectiveColorScheme.value;
}

export function initTheme(): void {
    applyTheme();
    // 只监听影响最终令牌的输入；Cookie 写入由 useLocalStorage 内部 watcher 负责
    watch(
        [preset, mode, surfaceStyle, grayscaleEnabled, effectiveThemeVars],
        () => applyTheme(),
        { flush: 'sync' }
    );
}

function resetTheme(): void {
    presetStorage.value = 'default';
    modeStorage.value = 'auto';
    overridesStorage.value = null;
    surfaceStorage.value = 'card';
    grayscaleStorage.value = false;
}

export function useTheme() {
    return {
        preset,
        mode,
        surfaceStyle,
        grayscaleEnabled,
        effectiveThemeVars: readonly(effectiveThemeVars),
        effectiveColorScheme,
        isDark,
        presetList: THEME_PRESET_LIST,
        presetMeta: presets,
        modeOptions: THEME_MODE_OPTIONS,
        resetTheme
    };
}
