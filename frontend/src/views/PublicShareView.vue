<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { ExternalLink, Save } from 'lucide-vue-next';

import { api, type PublicShare } from '@/api/client';
import { copyToClipboard, formatRelative } from '@/lib/format';
import { useToast } from '@/composables/useToast';
import { useRoute } from 'vue-router';

const route = useRoute();
const toast = useToast();

const data = ref<PublicShare | null>(null);
const loading = ref(true);
const error = ref('');
const editing = ref(false);
const draft = ref('');
const saving = ref(false);

async function load() {
    loading.value = true;
    error.value = '';
    try {
        data.value = await api.get<PublicShare>(`/public/${route.params.token}`);
        draft.value = data.value.content;
    } catch (err) {
        error.value = err instanceof Error ? err.message : '加载失败';
    } finally {
        loading.value = false;
    }
}

async function save() {
    if (saving.value) return;
    saving.value = true;
    try {
        const result = await api.put<{ saved: boolean; html: string }>(
            `/public/${route.params.token}`,
            { content: draft.value }
        );
        if (data.value) {
            data.value.content = draft.value;
            data.value.html = result.html;
        }
        editing.value = false;
        toast.success('已保存');
    } catch (err) {
        toast.error(err instanceof Error ? err.message : '保存失败');
    } finally {
        saving.value = false;
    }
}

async function copyLink() {
    const ok = await copyToClipboard(window.location.href);
    toast[ok ? 'success' : 'info'](ok ? '链接已复制' : window.location.href);
}

onMounted(load);
</script>

<template>
    <div class="share-shell">
        <header class="share-top">
            <RouterLink class="share-brand" to="/">
                <img src="/logo.webp" alt="" width="24" height="24" decoding="async" />
                <span>如形の笔记</span>
            </RouterLink>
            <div class="share-actions">
                <button type="button" class="btn btn-sm" @click="copyLink"><ExternalLink :size="13" /> 复制链接</button>
                <RouterLink class="btn btn-sm btn-primary" to="/login">登录</RouterLink>
            </div>
        </header>

        <main class="share-main">
            <div v-if="loading" class="card stack">
                <div class="skeleton skeleton-line" style="width: 40%"></div>
                <div class="skeleton skeleton-line"></div>
                <div class="skeleton skeleton-line" style="width: 85%"></div>
            </div>

            <div v-else-if="error" class="card empty-state">
                <p class="empty-title">无法打开该分享</p>
                <p class="empty-hint">{{ error }}</p>
                <RouterLink class="btn btn-sm" to="/">返回首页</RouterLink>
            </div>

            <template v-else-if="data">
                <div class="card share-card">
                    <header class="share-head">
                        <div>
                            <p class="share-kicker">分享笔记 · {{ data.owner }}</p>
                            <h1 class="share-title">{{ data.title || data.note_id }}</h1>
                            <p class="share-meta">
                                {{ data.editable ? '可编辑分享' : '只读分享' }}
                                <span class="dot-divider">·</span>
                                {{ data.mtime ? `更新于 ${formatRelative(data.mtime)}` : '' }}
                            </p>
                        </div>
                        <button
                            v-if="data.editable"
                            type="button"
                            class="btn btn-sm"
                            :class="{ 'btn-primary': !editing }"
                            @click="editing = !editing"
                        >
                            {{ editing ? '取消编辑' : '编辑内容' }}
                        </button>
                    </header>

                    <div v-if="editing" class="share-edit">
                        <textarea v-model="draft" class="textarea share-textarea"></textarea>
                        <div class="row" style="justify-content: flex-end; margin-top: 10px">
                            <button type="button" class="btn btn-primary btn-sm" :disabled="saving" @click="save">
                                <Save :size="14" /> {{ saving ? '保存中…' : '保存' }}
                            </button>
                        </div>
                    </div>
                    <article v-else class="markdown-body" v-html="data.html"></article>
                </div>
            </template>
        </main>
    </div>
</template>

<style scoped>
.share-shell {
    min-height: 100dvh;
    display: flex;
    flex-direction: column;
    background: var(--ui-body-color);
}

.share-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px clamp(14px, 4vw, 32px);
    border-bottom: 1px solid var(--ui-border-color);
    background: color-mix(in srgb, var(--ui-card-color) 86%, transparent);
    backdrop-filter: blur(10px);
    position: sticky;
    top: 0;
    z-index: 10;
}

.share-brand {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-weight: 600;
    font-size: 13.5px;
    color: var(--ui-text-color);
}

.share-brand img {
    border-radius: 6px;
}

.share-actions {
    display: flex;
    align-items: center;
    gap: 8px;
}

.share-main {
    flex: 1;
    width: 100%;
    max-width: 820px;
    margin: 0 auto;
    padding: clamp(18px, 4vw, 40px) clamp(14px, 4vw, 28px) 60px;
}

.share-card {
    padding: clamp(20px, 3vw, 32px);
}

.share-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 14px;
    flex-wrap: wrap;
    padding-bottom: 14px;
    margin-bottom: 18px;
    border-bottom: 1px solid var(--ui-border-color);
}

.share-kicker {
    font-size: 11.5px;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--ui-muted-text-color);
}

.share-title {
    font-size: 21px;
    margin-top: 4px;
}

.share-meta {
    margin-top: 5px;
    font-size: 12px;
    color: var(--ui-muted-text-color);
}

.share-textarea {
    min-height: 320px;
}
</style>
