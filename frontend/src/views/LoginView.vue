<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { LogIn } from 'lucide-vue-next';

import { ApiError } from '@/api/client';
import AuthShell from '@/components/AuthShell.vue';
import CapChallenge from '@/components/CapChallenge.vue';
import OAuthButtons from '@/components/OAuthButtons.vue';
import { oauthMessage } from '@/lib/oauthMessages';
import { useSessionStore } from '@/stores/session';

const session = useSessionStore();
const router = useRouter();
const route = useRoute();

const username = ref('');
const password = ref('');
const capRef = ref<InstanceType<typeof CapChallenge> | null>(null);
// 第三方登录失败时服务端以 ?oauth_error=<key> 回跳，直接展示对应文案
const error = ref(oauthMessage(route.query.oauth_error));
const loading = ref(false);

/** 登录成功后的回跳路径：只接受站内绝对路径（`//evil.com` 会被当外链）。 */
const nextPath = computed(() => {
    const next = typeof route.query.next === 'string' ? route.query.next : '';
    return next.startsWith('/') && !next.startsWith('//') ? next : '';
});

/** 取一个人机验证 token：未开启验证时返回空串，开启但没解出来就抛错（不放行）。 */
async function ensureVerify(): Promise<string> {
    if (!session.captchaRequired) return '';
    if (!capRef.value) throw new Error('人机验证组件未就绪，请刷新页面重试');
    return capRef.value.ensure();
}

async function submit() {
    if (loading.value) return;
    error.value = '';
    if (!username.value.trim() || !password.value) {
        error.value = '请填写用户名和密码';
        return;
    }
    loading.value = true;
    try {
        const capToken = await ensureVerify();
        await session.login(username.value.trim(), password.value, capToken);
        // 服务端路由（如 /oauth/... 的第三方绑定入口）没有对应前端路由，
        // 必须整页跳转，否则 SPA 会落到 NotFound
        const target = nextPath.value || '/';
        if (/^\/(oauth|api)\//.test(target)) {
            window.location.assign(target);
            return;
        }
        router.replace(target);
    } catch (err) {
        error.value = err instanceof Error ? err.message : '登录失败';
        // token 一次性：被服务端拒绝或已过期就作废，让用户重新验证一次
        if (err instanceof ApiError && err.code === 'captcha') capRef.value?.reset();
    } finally {
        loading.value = false;
    }
}
</script>

<template>
    <AuthShell>
        <header class="form-head">
            <h1 class="form-title">登录</h1>
            <p class="form-sub">使用你的账号继续使用剪贴板</p>
        </header>

        <form class="form-body" @submit.prevent="submit">
            <label class="field">
                <span class="field-label">用户名</span>
                <input
                    v-model="username"
                    class="input"
                    type="text"
                    autocomplete="username"
                    autofocus
                    placeholder="你的用户名"
                />
            </label>
            <label class="field">
                <span class="field-label">密码</span>
                <input
                    v-model="password"
                    class="input"
                    type="password"
                    autocomplete="current-password"
                    placeholder="••••••••"
                />
            </label>

            <CapChallenge v-if="session.captchaRequired" ref="capRef" :endpoint="session.capEndpoint" />
            <p v-if="error" class="field-error" role="alert">{{ error }}</p>

            <button class="btn btn-primary btn-block" type="submit" :disabled="loading">
                <LogIn :size="16" />
                {{ loading ? '登录中…' : '登录' }}
            </button>
        </form>

        <OAuthButtons :next="nextPath" :ensure-verify="ensureVerify" />

        <footer class="form-foot">
            还没有账号？
            <RouterLink to="/register">立即注册</RouterLink>
        </footer>
    </AuthShell>
</template>

<style scoped>
.form-head {
    margin-bottom: 20px;
}

.form-title {
    font-size: 22px;
}

.form-sub {
    margin-top: 4px;
    font-size: 13px;
    color: var(--ui-muted-text-color);
}

.form-body {
    display: flex;
    flex-direction: column;
    gap: 14px;
}

.form-foot {
    margin-top: 18px;
    font-size: 12.5px;
    color: var(--ui-muted-text-color);
}
</style>
