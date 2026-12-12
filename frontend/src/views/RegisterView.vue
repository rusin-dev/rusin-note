<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRouter } from 'vue-router';
import { UserPlus } from 'lucide-vue-next';

import { ApiError } from '@/api/client';
import AuthShell from '@/components/AuthShell.vue';
import CaptchaBox from '@/components/CaptchaBox.vue';
import OAuthButtons from '@/components/OAuthButtons.vue';
import { useSessionStore } from '@/stores/session';

const session = useSessionStore();
const router = useRouter();

const username = ref('');
const password = ref('');
const confirm = ref('');
const agree = ref(false);
const captchaRef = ref<InstanceType<typeof CaptchaBox> | null>(null);
const error = ref('');
const loading = ref(false);

const registrationOpen = computed(() => session.feature('open_register'));

async function submit() {
    if (loading.value) return;
    error.value = '';
    if (!username.value.trim() || !password.value) {
        error.value = '请填写用户名和密码';
        return;
    }
    if (password.value !== confirm.value) {
        error.value = '两次输入的密码不一致';
        return;
    }
    if (!agree.value) {
        error.value = '请先阅读并同意服务条款';
        return;
    }
    if (session.captchaRequired && captchaRef.value && !captchaRef.value.isReady()) {
        error.value = '请先填写验证码';
        return;
    }
    loading.value = true;
    try {
        const captcha = session.captchaRequired ? captchaRef.value?.payload() : undefined;
        await session.register(
            {
                username: username.value.trim(),
                password: password.value,
                confirm: confirm.value,
                agree_terms: agree.value
            },
            captcha
        );
        router.replace('/');
    } catch (err) {
        error.value = err instanceof Error ? err.message : '注册失败';
        if (err instanceof ApiError && err.code === 'captcha') captchaRef.value?.refresh();
    } finally {
        loading.value = false;
    }
}
</script>

<template>
    <AuthShell>
        <header class="form-head">
            <h1 class="form-title">注册</h1>
            <p class="form-sub">创建一个账号，开始使用云端剪贴板</p>
        </header>

        <div v-if="!registrationOpen" class="panel-muted">
            <p class="small">本站当前未开放注册。请联系管理员开通账号。</p>
            <RouterLink class="btn btn-sm" to="/login" style="margin-top: 10px">返回登录</RouterLink>
        </div>

        <form v-else class="form-body" @submit.prevent="submit">
            <label class="field">
                <span class="field-label">用户名</span>
                <input v-model="username" class="input" type="text" autocomplete="username" autofocus placeholder="字母、数字、下划线或短横线" />
                <span class="field-hint">注册后用户名不可随意更改，请谨慎填写</span>
            </label>
            <label class="field">
                <span class="field-label">密码</span>
                <input v-model="password" class="input" type="password" autocomplete="new-password" placeholder="设置一个强密码" />
            </label>
            <label class="field">
                <span class="field-label">确认密码</span>
                <input v-model="confirm" class="input" type="password" autocomplete="new-password" placeholder="再输入一次" />
            </label>

            <label class="checkbox-row">
                <input v-model="agree" type="checkbox" />
                <span>我已阅读并同意 <a href="/disclaimer" target="_blank" rel="noopener">服务条款与免责声明</a></span>
            </label>

            <CaptchaBox v-if="session.captchaRequired" ref="captchaRef" />

            <p v-if="error" class="field-error" role="alert">{{ error }}</p>

            <button class="btn btn-primary btn-block" type="submit" :disabled="loading">
                <UserPlus :size="16" />
                {{ loading ? '注册中…' : '创建账号' }}
            </button>
        </form>

        <!-- 开放注册关闭时第三方入口也隐藏，避免走到「未绑定且无法自动注册」 -->
        <OAuthButtons v-if="registrationOpen" />

        <footer class="form-foot">
            已有账号？
            <RouterLink to="/login">去登录</RouterLink>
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
