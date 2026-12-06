<script setup lang="ts">
/**
 * 主题编辑器抽屉：预设网格 + 明暗模式 + 表面样式 + 低对比度（灰度）开关 + 重置。
 * 所有选项写入 Cookie 并即时改变 CSS 变量，不需要刷新页面。
 */
import { computed } from 'vue';
import { Check, X } from 'lucide-vue-next';

import { useTheme } from '@/lib/theme';
import type { UiThemeMode, UiThemePresetName } from '@/styles/theme/themeKeys';

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ 'update:open': [value: boolean] }>();

const theme = useTheme();

const modeOptions: { label: string; value: UiThemeMode; hint: string }[] = [
    { label: '跟随系统', value: 'auto', hint: '随操作系统深浅色自动切换' },
    { label: '浅色', value: 'light', hint: '始终使用浅色配色' },
    { label: '深色', value: 'dark', hint: '始终使用深色配色' }
];

const surfaceOptions = [
    { label: '卡片式', value: 'card' as const, hint: '圆角卡片 + 柔和投影' },
    { label: '扁平式', value: 'flat' as const, hint: '去掉阴影与渐变，分隔线更清晰' }
];

function swatches(name: UiThemePresetName) {
    const preset = theme.presetMeta[name];
    const scheme = theme.isDark.value ? 'dark' : 'light';
    const palette = preset[scheme];
    return [palette.primaryColor, palette.cardColor, palette.bodyColor, palette.textColor];
}

function pickPreset(name: UiThemePresetName) {
    theme.preset.value = name;
}

const activePreset = computed(() => theme.preset.value);
</script>

<template>
    <Teleport to="body">
        <Transition name="fade">
            <div v-if="props.open" class="drawer-backdrop" @click="emit('update:open', false)"></div>
        </Transition>
        <Transition name="slide-right">
            <aside v-if="props.open" class="theme-drawer" role="dialog" aria-label="主题编辑器" aria-modal="true">
                <header class="drawer-head">
                    <div>
                        <p class="drawer-eyebrow">外观</p>
                        <h2 class="drawer-title">主题编辑器</h2>
                    </div>
                    <button type="button" class="icon-ghost" aria-label="关闭" @click="emit('update:open', false)">
                        <X :size="18" />
                    </button>
                </header>

                <div class="drawer-body">
                    <section class="drawer-section">
                        <h3 class="section-title">颜色模式</h3>
                        <div class="segmented">
                            <button
                                v-for="option in modeOptions"
                                :key="option.value"
                                type="button"
                                class="segment"
                                :class="{ 'is-active': theme.mode.value === option.value }"
                                :title="option.hint"
                                @click="theme.mode.value = option.value"
                            >
                                {{ option.label }}
                            </button>
                        </div>
                    </section>

                    <section class="drawer-section">
                        <h3 class="section-title">表面样式</h3>
                        <div class="segmented">
                            <button
                                v-for="option in surfaceOptions"
                                :key="option.value"
                                type="button"
                                class="segment"
                                :class="{ 'is-active': theme.surfaceStyle.value === option.value }"
                                :title="option.hint"
                                @click="theme.surfaceStyle.value = option.value"
                            >
                                {{ option.label }}
                            </button>
                        </div>
                    </section>

                    <section class="drawer-section">
                        <div class="switch-row">
                            <div>
                                <h3 class="section-title">低对比度模式</h3>
                                <p class="section-hint">降低饱和与对比，长时间阅读更省眼</p>
                            </div>
                            <button
                                type="button"
                                class="switch"
                                role="switch"
                                :aria-checked="theme.grayscaleEnabled.value"
                                :class="{ 'is-on': theme.grayscaleEnabled.value }"
                                @click="theme.grayscaleEnabled.value = !theme.grayscaleEnabled.value"
                            >
                                <span class="switch-thumb"></span>
                            </button>
                        </div>
                    </section>

                    <section class="drawer-section">
                        <h3 class="section-title">配色预设</h3>
                        <div class="preset-grid">
                            <button
                                v-for="preset in theme.presetList"
                                :key="preset.name"
                                type="button"
                                class="preset-card"
                                :class="{ 'is-active': activePreset === preset.name }"
                                @click="pickPreset(preset.name)"
                            >
                                <span class="preset-swatches">
                                    <i
                                        v-for="(color, index) in swatches(preset.name)"
                                        :key="index"
                                        class="preset-swatch"
                                        :style="{ background: color }"
                                    ></i>
                                </span>
                                <span class="preset-meta">
                                    <span class="preset-label">{{ preset.label }}</span>
                                    <span class="preset-tag">{{ preset.tag }}</span>
                                </span>
                                <Check v-if="activePreset === preset.name" class="preset-check" :size="15" />
                                <span class="preset-desc">{{ preset.description }}</span>
                            </button>
                        </div>
                    </section>
                </div>

                <footer class="drawer-foot">
                    <button type="button" class="btn btn-ghost" @click="theme.resetTheme()">恢复默认</button>
                    <button type="button" class="btn btn-primary" @click="emit('update:open', false)">完成</button>
                </footer>
            </aside>
        </Transition>
    </Teleport>
</template>
