<script setup lang="ts">
import { ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { LogIn } from 'lucide-vue-next';

import AuthShell from '@/components/AuthShell.vue';
import { useSessionStore } from '@/stores/session';

const session = useSessionStore();
const router = useRouter();
const route = useRoute();

const username = ref('');
const password = ref('');
const error = ref('');
const loading = ref(false);

async function submit() {
    if (loading.value) return;
    error.value = '';
    if (!username.value.trim() || !password.value) {
        error.value = '请填写用户名和密码';
        return;
    }
    loading.value = true;
    try {
        await session.login(username.value.trim(), password.value);
        const next = (route.query.next as string) || '/';
        router.replace(next.startsWith('/') ? next : '/');
    } catch (err) {
        error.value = err instanceof Error ? err.message : '登录失败';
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

            <p v-if="session.captchaRequired" class="field-hint">
                该站点启用了登录验证码，v2.0 界面暂未提供验证码交互，请使用旧版页面登录。
            </p>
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
