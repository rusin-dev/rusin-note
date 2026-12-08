<script setup lang="ts">
import { ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { LogIn } from 'lucide-vue-next';

import { ApiError } from '@/api/client';
import AuthShell from '@/components/AuthShell.vue';
import CaptchaBox from '@/components/CaptchaBox.vue';
import { useSessionStore } from '@/stores/session';

const session = useSessionStore();
const router = useRouter();
const route = useRoute();

const username = ref('');
const password = ref('');
const captchaRef = ref<InstanceType<typeof CaptchaBox> | null>(null);
const error = ref('');
const loading = ref(false);

async function submit() {
    if (loading.value) return;
    error.value = '';
    if (!username.value.trim() || !password.value) {
        error.value = '请填写用户名和密码';
        return;
    }
    if (session.captchaRequired && captchaRef.value && !captchaRef.value.isReady()) {
        error.value = '请先填写验证码';
        return;
    }
    loading.value = true;
    try {
        const captcha = session.captchaRequired ? captchaRef.value?.payload() : undefined;
        await session.login(username.value.trim(), password.value, captcha);
        // 只接受站内绝对路径：`//evil.com` 会被浏览器当成协议相对外链
        const next = typeof route.query.next === 'string' ? route.query.next : '';
        router.replace(next.startsWith('/') && !next.startsWith('//') ? next : '/');
    } catch (err) {
        error.value = err instanceof Error ? err.message : '登录失败';
        // 验证码一次性：无论过期还是填错，都换一张再让用户重试
        if (err instanceof ApiError && err.code === 'captcha') captchaRef.value?.refresh();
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

            <CaptchaBox v-if="session.captchaRequired" ref="captchaRef" />
            <p v-if="error" class="field-error" role="alert">{{ error }}</p>

            <button class="btn btn-primary btn-block" type="submit" :disabled="loading">
                <LogIn :size="16" />
                {{ loading ? '登录中…' : '登录' }}
            </button>
        </form>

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
