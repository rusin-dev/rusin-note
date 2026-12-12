<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { Check, KeyRound, Link2, Palette, RotateCcw, Save, Trophy } from 'lucide-vue-next';

import { api, type OAuthAccountsInfo, type SettingsInfo } from '@/api/client';
import { oauthMessage, oauthResultMessage } from '@/lib/oauthMessages';
import { useTheme } from '@/lib/theme';
import { useSessionStore } from '@/stores/session';
import { useToast } from '@/composables/useToast';
import type { UiThemeMode, UiThemePresetName } from '@/styles/theme/themeKeys';

const theme = useTheme();
const session = useSessionStore();
const toast = useToast();

const route = useRoute();
const router = useRouter();

const info = ref<SettingsInfo | null>(null);
const loading = ref(true);
const savingPrefs = ref(false);
const savingPassword = ref(false);

// 第三方账号（CP OAuth 等）：providers 可绑定，accounts 为已绑定记录
const oauth = ref<OAuthAccountsInfo | null>(null);
const oauthBusy = ref(false);
const oauthNotice = ref('');

const password = reactive({ current: '', next: '', confirm: '' });
const passwordError = ref('');

const surfaceOptions = [
    { label: '卡片式', value: 'card' as const },
    { label: '扁平式', value: 'flat' as const }
];

const modeOptions: { label: string; value: UiThemeMode }[] = [
    { label: '跟随系统', value: 'auto' },
    { label: '浅色', value: 'light' },
    { label: '深色', value: 'dark' }
];

const currentPreset = computed(() => theme.preset.value);

async function load() {
    loading.value = true;
    try {
        info.value = await api.get<SettingsInfo>('/settings');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '加载设置失败');
    } finally {
        loading.value = false;
    }
}

async function toggleSimpleMode() {
    if (!info.value || savingPrefs.value) return;
    savingPrefs.value = true;
    try {
        const next = !info.value.simple_mode;
        await api.put('/settings', { simple_mode: next });
        info.value.simple_mode = next;
        toast.success(next ? '已开启简洁模式' : '已关闭简洁模式');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '保存失败');
    } finally {
        savingPrefs.value = false;
    }
}

async function changePassword() {
    passwordError.value = '';
    if (!password.next) {
        passwordError.value = '请输入新密码';
        return;
    }
    if (password.next !== password.confirm) {
        passwordError.value = '两次输入的新密码不一致';
        return;
    }
    savingPassword.value = true;
    try {
        await session.changePassword(password.current, password.next, password.confirm);
        password.current = '';
        password.next = '';
        password.confirm = '';
        toast.success('密码已更新，其他设备需重新登录');
    } catch (error) {
        passwordError.value = error instanceof Error ? error.message : '修改失败';
    } finally {
        savingPassword.value = false;
    }
}

function pickPreset(name: UiThemePresetName) {
    theme.preset.value = name;
}

function swatch(name: UiThemePresetName) {
    const palette = theme.presetMeta[name][theme.isDark.value ? 'dark' : 'light'];
    return [palette.primaryColor, palette.cardColor, palette.bodyColor];
}

function oauthAccountOf(provider: string) {
    return oauth.value?.accounts.find((item) => item.provider === provider);
}

function oauthIcon(key: string) {
    return key === 'cpoauth' ? Trophy : Link2;
}

async function loadOAuth() {
    try {
        oauth.value = await api.get<OAuthAccountsInfo>('/auth/oauth/accounts');
    } catch {
        // 未开启任何第三方登录时接口可能 404/401：静默跳过，不影响设置页其它区块
        oauth.value = null;
    }
}

async function unlinkOAuth(provider: string) {
    if (oauthBusy.value) return;
    oauthBusy.value = true;
    oauthNotice.value = '';
    try {
        await api.post(`/auth/oauth/${encodeURIComponent(provider)}/unlink`);
        await loadOAuth();
        toast.success('已解绑第三方账号');
    } catch (error) {
        oauthNotice.value = error instanceof Error ? error.message : '解绑失败';
    } finally {
        oauthBusy.value = false;
    }
}

/** 处理绑定回调带回的 ?oauth=linked / ?oauth_error=...，随后清掉查询串。 */
function consumeOAuthQuery() {
    const result = oauthResultMessage(route.query.oauth);
    const failure = oauthMessage(route.query.oauth_error);
    if (result) toast.success(result);
    if (failure) {
        toast.error(failure);
        oauthNotice.value = failure;
    }
    if (result || failure) {
        const query = { ...route.query };
        delete query.oauth;
        delete query.oauth_error;
        void router.replace({ path: route.path, query });
    }
}

onMounted(async () => {
    consumeOAuthQuery();
    await Promise.all([load(), loadOAuth()]);
});
</script>

<template>
    <div class="stack">
        <header class="page-head">
            <div>
                <h1 class="page-title">设置</h1>
                <p class="page-sub">外观偏好保存在本机 Cookie，账号信息随账号同步</p>
            </div>
        </header>

        <section class="card">
            <div class="card-head">
                <div>
                    <h2 class="card-title"><Palette :size="15" /> 外观</h2>
                    <p class="card-subtitle">预设立即生效，无需刷新</p>
                </div>
                <button type="button" class="btn btn-sm btn-ghost" @click="theme.resetTheme()">
                    <RotateCcw :size="13" /> 恢复默认
                </button>
            </div>

            <div class="settings-grid">
                <div class="setting-block">
                    <p class="field-label">颜色模式</p>
                    <div class="segmented">
                        <button
                            v-for="option in modeOptions"
                            :key="option.value"
                            type="button"
                            class="segment"
                            :class="{ 'is-active': theme.mode.value === option.value }"
                            @click="theme.mode.value = option.value"
                        >
                            {{ option.label }}
                        </button>
                    </div>
                </div>

                <div class="setting-block">
                    <p class="field-label">表面样式</p>
                    <div class="segmented">
                        <button
                            v-for="option in surfaceOptions"
                            :key="option.value"
                            type="button"
                            class="segment"
                            :class="{ 'is-active': theme.surfaceStyle.value === option.value }"
                            @click="theme.surfaceStyle.value = option.value"
                        >
                            {{ option.label }}
                        </button>
                    </div>
                </div>

                <div class="setting-block">
                    <p class="field-label">低对比度模式</p>
                    <div class="row" style="gap: 10px">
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
                        <span class="small muted">{{ theme.grayscaleEnabled.value ? '已开启（降饱和）' : '关闭' }}</span>
                    </div>
                </div>

                <div class="setting-block">
                    <p class="field-label">简洁模式</p>
                    <div class="row" style="gap: 10px">
                        <button
                            type="button"
                            class="switch"
                            role="switch"
                            :aria-checked="info?.simple_mode ?? false"
                            :class="{ 'is-on': info?.simple_mode }"
                            :disabled="loading || savingPrefs"
                            @click="toggleSimpleMode"
                        >
                            <span class="switch-thumb"></span>
                        </button>
                        <span class="small muted">{{ info?.simple_mode ? '只保留核心入口' : '关闭' }}</span>
                    </div>
                </div>
            </div>

            <div class="preset-row">
                <button
                    v-for="preset in theme.presetList"
                    :key="preset.name"
                    type="button"
                    class="preset-pill"
                    :class="{ 'is-active': currentPreset === preset.name }"
                    @click="pickPreset(preset.name)"
                >
                    <span class="preset-swatches mini">
                        <i v-for="(color, index) in swatch(preset.name)" :key="index" class="preset-swatch" :style="{ background: color }"></i>
                    </span>
                    {{ preset.label }}
                    <Check v-if="currentPreset === preset.name" :size="13" />
                </button>
            </div>
        </section>

        <section class="card">
            <div class="card-head">
                <div>
                    <h2 class="card-title"><KeyRound :size="15" /> 账号与安全</h2>
                    <p class="card-subtitle">当前账号：{{ info?.username || session.username }}</p>
                </div>
            </div>

            <form class="password-form" @submit.prevent="changePassword">
                <label class="field">
                    <span class="field-label">当前密码</span>
                    <input v-model="password.current" class="input" type="password" autocomplete="current-password" />
                </label>
                <label class="field">
                    <span class="field-label">新密码</span>
                    <input v-model="password.next" class="input" type="password" autocomplete="new-password" />
                </label>
                <label class="field">
                    <span class="field-label">确认新密码</span>
                    <input v-model="password.confirm" class="input" type="password" autocomplete="new-password" />
                </label>
                <p v-if="passwordError" class="field-error">{{ passwordError }}</p>
                <button type="submit" class="btn btn-primary" :disabled="savingPassword">
                    <Save :size="15" /> {{ savingPassword ? '提交中…' : '更新密码' }}
                </button>
            </form>
        </section>

        <section v-if="oauth && oauth.providers.length" class="card">
            <div class="card-head">
                <div>
                    <h2 class="card-title"><Link2 :size="15" /> 第三方账号</h2>
                    <p class="card-subtitle">绑定后可直接用该平台账号登录本账号，无需再输入密码</p>
                </div>
            </div>

            <ul class="oauth-rows">
                <li v-for="provider in oauth.providers" :key="provider.key" class="oauth-row">
                    <span class="oauth-provider">
                        <component :is="oauthIcon(provider.key)" :size="15" aria-hidden="true" />
                        {{ provider.label }}
                    </span>
                    <span class="oauth-state">
                        <template v-if="oauthAccountOf(provider.key)">
                            已绑定<template v-if="oauthAccountOf(provider.key)?.display">
                                · {{ oauthAccountOf(provider.key)?.display }}
                            </template>
                        </template>
                        <template v-else>未绑定</template>
                    </span>
                    <button
                        v-if="oauthAccountOf(provider.key)"
                        type="button"
                        class="btn btn-sm btn-danger"
                        :disabled="oauthBusy"
                        @click="unlinkOAuth(provider.key)"
                    >
                        解绑
                    </button>
                    <a v-else class="btn btn-sm" :href="provider.link_url">绑定</a>
                </li>
            </ul>

            <p v-if="oauthNotice" class="field-error" role="alert">{{ oauthNotice }}</p>
            <p class="oauth-hint">
                绑定会跳转到第三方授权页；一个平台只保留一个绑定，换绑请先解绑。
            </p>
        </section>

        <section v-if="info" class="card">
            <div class="card-head">
                <h2 class="card-title">配额</h2>
            </div>
            <table class="table">
                <tbody>
                    <tr>
                        <td>单篇笔记上限</td>
                        <td>{{ info.limits.max_note_size_kb }} KB</td>
                    </tr>
                    <tr>
                        <td>单张图片 / 图床总量</td>
                        <td>{{ info.limits.max_image_size_kb }} KB / {{ info.limits.max_image_total_kb }} KB</td>
                    </tr>
                    <tr>
                        <td>单个附件 / 附件总量</td>
                        <td>{{ info.limits.max_attachment_size_kb }} KB / {{ info.limits.max_attachment_total_kb }} KB</td>
                    </tr>
                    <tr>
                        <td>单篇笔记附件上限</td>
                        <td>{{ info.limits.max_note_size_kb }} KB 内容 · 附件合计受站点策略限制</td>
                    </tr>
                </tbody>
            </table>
        </section>
    </div>
</template>

<style scoped>
.settings-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 16px;
}

.setting-block {
    display: flex;
    flex-direction: column;
    gap: 8px;
}

.preset-row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 18px;
    padding-top: 16px;
    border-top: 1px solid var(--ui-border-color);
}

.preset-pill {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 6px 12px 6px 8px;
    border: 1px solid var(--ui-border-color);
    border-radius: 999px;
    background: var(--ui-card-color);
    font-size: 12.5px;
    color: var(--ui-secondary-text-color);
}

.preset-pill.is-active {
    border-color: var(--ui-primary-color);
    color: var(--ui-primary-color);
    background: color-mix(in srgb, var(--ui-primary-color) 8%, transparent);
}

.preset-swatches {
    display: inline-flex;
    gap: 3px;
}

.preset-swatches.mini .preset-swatch {
    width: 10px;
    height: 10px;
    border-radius: 3px;
}

.oauth-rows {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
}

.oauth-row {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 10px 0;
    border-bottom: 1px solid var(--ui-border-color);
}

.oauth-row:last-child {
    border-bottom: none;
}

.oauth-provider {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    font-size: 13.5px;
    font-weight: 550;
    color: var(--ui-text-color);
    min-width: 120px;
}

.oauth-state {
    flex: 1;
    font-size: 12.5px;
    color: var(--ui-muted-text-color);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.oauth-hint {
    margin: 10px 0 0;
    font-size: 12px;
    line-height: 1.6;
    color: var(--ui-muted-text-color);
}

.password-form {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: 12px;
    align-items: end;
}

.password-form .btn {
    grid-column: 1 / -1;
    justify-self: start;
}
</style>
