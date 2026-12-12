<script setup lang="ts">
/**
 * 第三方登录入口（登录页 / 注册页复用）。
 *
 * 必须用整页跳转（`<a href>`）而不是 fetch：Provider 只接受浏览器重定向，
 * 且授权完成后要写本站会话 Cookie。`next` 只接受站内绝对路径。
 */
import { computed, type Component } from 'vue';
import { Link2, Trophy } from 'lucide-vue-next';

import { useSessionStore } from '@/stores/session';

const props = defineProps<{ next?: string }>();

const session = useSessionStore();

const providers = computed(() => session.oauthProviders);

const PROVIDER_ICONS: Record<string, Component> = {
    cpoauth: Trophy
};

function iconOf(key: string): Component {
    return PROVIDER_ICONS[key] || Link2;
}

function href(key: string): string {
    const next = props.next || '';
    const safe = next.startsWith('/') && !next.startsWith('//') ? next : '';
    return safe ? `/oauth/${key}?next=${encodeURIComponent(safe)}` : `/oauth/${key}`;
}
</script>

<template>
    <div v-if="providers.length" class="oauth-block">
        <div class="oauth-sep"><span>或使用第三方账号</span></div>
        <a v-for="provider in providers" :key="provider.key" class="oauth-btn" :href="href(provider.key)">
            <component :is="iconOf(provider.key)" :size="16" aria-hidden="true" />
            <span>使用 {{ provider.label }} 登录</span>
        </a>
        <p class="oauth-terms">
            使用第三方账号登录即视为已阅读并同意
            <a href="/disclaimer" target="_blank" rel="noopener noreferrer">服务条款与免责声明</a>
        </p>
    </div>
</template>

<style scoped>
.oauth-block {
    margin-top: 20px;
    display: flex;
    flex-direction: column;
    gap: 10px;
}

.oauth-sep {
    display: flex;
    align-items: center;
    gap: 12px;
    color: var(--ui-muted-text-color);
    font-size: 12.5px;
}

.oauth-sep::before,
.oauth-sep::after {
    content: '';
    flex: 1;
    height: 1px;
    background: var(--ui-border-color);
}

.oauth-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    min-height: 38px;
    padding: 9px 14px;
    border: 1px solid var(--ui-border-color);
    border-radius: var(--ui-button-radius, 10px);
    background: var(--ui-card-color);
    color: var(--ui-text-color);
    font-size: 13.5px;
    font-weight: 550;
    text-decoration: none;
    transition: border-color 0.16s ease, background 0.16s ease, box-shadow 0.16s ease;
}

.oauth-btn:hover {
    border-color: var(--ui-primary-color);
    background: color-mix(in srgb, var(--ui-primary-color) 6%, var(--ui-card-color));
}

.oauth-btn:focus-visible {
    outline: 2px solid var(--ui-primary-color);
    outline-offset: 2px;
}

.oauth-terms {
    margin: 0;
    color: var(--ui-muted-text-color);
    font-size: 12px;
    line-height: 1.65;
    text-align: center;
}

.oauth-terms a {
    color: var(--ui-primary-color);
    text-decoration: underline;
}
</style>
