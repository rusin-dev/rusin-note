<script setup lang="ts">
/**
 * 第三方登录入口（登录页 / 注册页复用）。
 *
 * 必须整页跳转（不能 fetch）：Provider 只接受浏览器重定向，且授权完成后要写本站会话
 * Cookie。授权入口是 **POST 表单**——Cap 的 token 一次性且不能出现在 URL 里（否则会被
 * 访问日志与 Referer 带走）。点击时先从人机验证组件取 token 填进隐藏域，再原生提交。
 * `next` 只接受站内绝对路径。
 */
import { computed, ref, type Component } from 'vue';
import { Link2, Trophy } from 'lucide-vue-next';

import { useSessionStore } from '@/stores/session';

const props = defineProps<{
    next?: string;
    /** 由页面传入：取一个人机验证 token（未开启验证时返回空串） */
    ensureVerify: () => Promise<string>;
}>();

const session = useSessionStore();

const providers = computed(() => session.oauthProviders);
const busy = ref('');

const PROVIDER_ICONS: Record<string, Component> = {
    cpoauth: Trophy
};

function iconOf(key: string): Component {
    return PROVIDER_ICONS[key] || Link2;
}

const target = computed(() => {
    const next = props.next || '';
    return next.startsWith('/') && !next.startsWith('//') ? next : '';
});

async function onSubmit(event: Event, key: string): Promise<void> {
    const form = event.target as HTMLFormElement;
    event.preventDefault();
    if (busy.value) return;
    busy.value = key;
    try {
        const token = await props.ensureVerify();
        const field = form.querySelector<HTMLInputElement>('input[name="cap-token"]');
        if (field) field.value = token;
        form.submit(); // 原生提交：不再触发本监听
    } catch {
        // 失败文案已在人机验证组件里展示，这里停在当前页即可
        busy.value = '';
    }
}
</script>

<template>
    <div v-if="providers.length" class="oauth-block">
        <div class="oauth-sep"><span>或使用第三方账号</span></div>
        <form
            v-for="provider in providers"
            :key="provider.key"
            class="oauth-form"
            method="POST"
            :action="`/oauth/${provider.key}`"
            @submit="onSubmit($event, provider.key)"
        >
            <input type="hidden" name="csrf_token" :value="session.csrf" />
            <input type="hidden" name="cap-token" value="" />
            <input v-if="target" type="hidden" name="next" :value="target" />
            <button class="oauth-btn" type="submit" :disabled="Boolean(busy)">
                <component :is="iconOf(provider.key)" :size="16" aria-hidden="true" />
                <span>{{ busy === provider.key ? '正在验证…' : `使用 ${provider.label} 登录` }}</span>
            </button>
        </form>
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

.oauth-form {
    margin: 0;
}

.oauth-btn {
    width: 100%;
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
    cursor: pointer;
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

.oauth-btn:disabled {
    cursor: progress;
    opacity: 0.75;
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
