<script setup lang="ts">
/** 登录/注册共用的两栏外壳：左侧品牌面板，右侧表单卡片（≤900px 收起品牌面板）。 */
import { computed } from 'vue';

import { useTheme } from '@/lib/theme';
import { useSessionStore } from '@/stores/session';

const session = useSessionStore();
const theme = useTheme();

const highlights = computed(() => [
    { title: '即时剪贴板', desc: '输入自动保存，跨设备打开即读' },
    { title: 'Markdown 渲染', desc: '服务端着色，代码与表格都清晰' },
    { title: '可定制外观', desc: `${theme.presetList.length} 套配色 · 明暗 · 扁平 · 低对比` }
]);
</script>

<template>
    <div class="auth-shell">
        <aside class="auth-brand">
            <div class="auth-brand-inner">
                <div class="auth-logo">
                    <img src="/logo.webp" alt="" width="34" height="34" decoding="async" />
                    <span>{{ session.siteName }}</span>
                </div>
                <h1 class="auth-tagline">把碎片想法<br />放进一个随时可用的剪贴板</h1>
                <ul class="auth-points">
                    <li v-for="item in highlights" :key="item.title">
                        <strong>{{ item.title }}</strong>
                        <span>{{ item.desc }}</span>
                    </li>
                </ul>
                <p class="auth-foot">rusin-note v2.0 · 单页应用重构版</p>
            </div>
        </aside>
        <main class="auth-panel">
            <div class="auth-card">
                <slot />
            </div>
        </main>
    </div>
</template>

<style scoped>
.auth-shell {
    display: grid;
    grid-template-columns: minmax(320px, 0.95fr) minmax(360px, 1.05fr);
    min-height: 100dvh;
}

.auth-brand {
    position: relative;
    display: flex;
    align-items: center;
    padding: 48px clamp(28px, 5vw, 72px);
    overflow: hidden;
    color: var(--ui-primary-foreground, #fff);
    background: linear-gradient(
        150deg,
        var(--ui-primary-color-pressed, #1f4f8f),
        var(--ui-primary-color, #2f6db5) 52%,
        var(--ui-primary-color-suppl, #8ab7dd)
    );
}

.auth-brand::after {
    content: '';
    position: absolute;
    inset: auto -20% -30% auto;
    width: 420px;
    height: 420px;
    border-radius: 50%;
    background: rgba(255, 255, 255, 0.14);
    filter: blur(4px);
}

.auth-brand-inner {
    position: relative;
    z-index: 1;
    display: flex;
    flex-direction: column;
    gap: 26px;
    max-width: 420px;
}

.auth-logo {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    font-weight: 650;
    font-size: 15px;
}

.auth-logo img {
    width: 34px;
    height: 34px;
    border-radius: 9px;
    background: rgba(255, 255, 255, 0.16);
}

.auth-tagline {
    font-size: clamp(24px, 2.6vw, 32px);
    line-height: 1.3;
    font-weight: 650;
    letter-spacing: -0.01em;
    color: inherit;
}

.auth-points {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 14px;
}

.auth-points li {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding-left: 14px;
    border-left: 2px solid rgba(255, 255, 255, 0.42);
}

.auth-points strong {
    font-size: 13.5px;
    font-weight: 600;
}

.auth-points span {
    font-size: 12.5px;
    opacity: 0.86;
}

.auth-foot {
    font-size: 11.5px;
    opacity: 0.72;
}

.auth-panel {
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 40px clamp(20px, 4vw, 56px);
    background: var(--ui-body-color);
}

.auth-card {
    width: 100%;
    max-width: 400px;
    padding: 30px 28px;
    border-radius: var(--ui-card-radius, 14px);
    background: var(--ui-card-color);
    border: 1px solid var(--ui-border-color);
    box-shadow: var(--ui-card-shadow, 0 10px 30px rgba(15, 23, 42, 0.08));
}

@media (max-width: 900px) {
    .auth-shell {
        grid-template-columns: 1fr;
    }

    .auth-brand {
        display: none;
    }

    .auth-panel {
        padding: 24px 18px;
        align-items: flex-start;
    }

    .auth-card {
        margin-top: 24px;
    }
}
</style>
