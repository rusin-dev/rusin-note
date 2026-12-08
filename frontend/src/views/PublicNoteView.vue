<script setup lang="ts">
/**
 * 公开笔记只读页（/p/:user/:id）。
 *
 * 与「分享链接」页的区别：地址由「作者 + 笔记 ID」构成，没有 token，作者在
 * 编辑器里一键公开/取消公开即可生效；因此本页不需要任何凭据，未登录访客
 * 直接可读。数据来自 /api/v1/public/notes/:user/:id。
 */
import { computed, onMounted, ref } from 'vue';
import { useRoute } from 'vue-router';
import { ArrowLeft, ExternalLink, Pencil, Undo2 } from 'lucide-vue-next';

import { api, type PublicNote } from '@/api/client';
import { copyToClipboard, formatRelative } from '@/lib/format';
import { useToast } from '@/composables/useToast';
import { useSessionStore } from '@/stores/session';

const route = useRoute();
const toast = useToast();
const session = useSessionStore();

const data = ref<PublicNote | null>(null);
const loading = ref(true);
const error = ref('');

const title = computed(() => data.value?.title || String(route.params.id || ''));

/** 作者本人打开自己的公开页时给一个回编辑器的入口（其它访客看不到）。 */
const isOwner = computed(
    () => Boolean(data.value) && session.isLoggedIn && session.username === data.value?.owner
);

async function load() {
    loading.value = true;
    error.value = '';
    try {
        data.value = await api.get<PublicNote>(
            `/public/notes/${encodeURIComponent(String(route.params.user))}/${encodeURIComponent(String(route.params.id))}`
        );
    } catch (err) {
        error.value = err instanceof Error ? err.message : '加载失败';
    } finally {
        loading.value = false;
    }
}

async function copyLink() {
    const ok = await copyToClipboard(window.location.href);
    toast[ok ? 'success' : 'info'](ok ? '链接已复制' : window.location.href);
}

function goBack() {
    if (window.history.length > 1) window.history.back();
    else window.location.href = '/explore';
}

onMounted(load);
</script>

<template>
    <div class="public-shell">
        <header class="public-top">
            <RouterLink class="public-brand" to="/">
                <img src="/logo.webp" alt="" width="24" height="24" decoding="async" />
                <span>{{ session.siteName }}</span>
            </RouterLink>
            <div class="public-actions">
                <button type="button" class="btn btn-sm" @click="goBack"><Undo2 :size="13" /> 返回</button>
                <RouterLink class="btn btn-sm" to="/explore">公开笔记</RouterLink>
                <button type="button" class="btn btn-sm" @click="copyLink"><ExternalLink :size="13" /> 复制链接</button>
                <RouterLink v-if="!session.isLoggedIn" class="btn btn-sm btn-primary" to="/login">登录</RouterLink>
                <RouterLink v-else-if="isOwner" class="btn btn-sm btn-primary" :to="`/notes/${data?.id}`">
                    <Pencil :size="13" /> 编辑
                </RouterLink>
                <RouterLink v-else class="btn btn-sm btn-primary" to="/">工作台</RouterLink>
            </div>
        </header>

        <main class="public-main">
            <div v-if="loading" class="card stack">
                <div class="skeleton skeleton-line" style="width: 40%"></div>
                <div class="skeleton skeleton-line"></div>
                <div class="skeleton skeleton-line"></div>
                <div class="skeleton skeleton-line" style="width: 85%"></div>
            </div>

            <div v-else-if="error" class="card empty-state">
                <p class="empty-title">无法打开这篇公开笔记</p>
                <p class="empty-hint">{{ error }}</p>
                <p class="empty-hint">链接可能已失效：作者取消公开或删除了笔记。</p>
                <RouterLink class="btn btn-sm" to="/explore">看看其它公开笔记</RouterLink>
            </div>

            <article v-else-if="data" class="card public-card">
                <header class="public-head">
                    <p class="public-kicker">
                        公开笔记 · {{ data.owner }}
                    </p>
                    <h1 class="public-title">{{ title }}</h1>
                    <p class="public-meta">
                        <span class="mono">{{ data.id }}</span>
                        <span class="dot-divider">·</span>
                        <span>{{ data.mtime ? `更新于 ${formatRelative(data.mtime)}` : '尚无修改时间' }}</span>
                        <span class="dot-divider">·</span>
                        <span>只读</span>
                    </p>
                </header>
                <div class="markdown-body" v-html="data.html"></div>
            </article>
        </main>

        <footer class="public-foot">
            <RouterLink to="/explore">公开笔记广场</RouterLink>
            <span class="dot-divider">·</span>
            <RouterLink to="/">{{ session.isLoggedIn ? '工作台' : '首页' }}</RouterLink>
        </footer>
    </div>
</template>

<style scoped>
.public-shell {
    min-height: 100dvh;
    display: flex;
    flex-direction: column;
    background: var(--ui-body-color);
}

.public-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    padding: 12px clamp(14px, 4vw, 32px);
    border-bottom: 1px solid var(--ui-border-color);
    background: color-mix(in srgb, var(--ui-card-color) 86%, transparent);
    backdrop-filter: blur(10px);
    position: sticky;
    top: 0;
    z-index: 10;
}

.public-brand {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-weight: 600;
    font-size: 13.5px;
    color: var(--ui-text-color);
}

.public-brand img {
    border-radius: 6px;
}

.public-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
}

.public-main {
    flex: 1;
    width: 100%;
    max-width: 860px;
    margin: 0 auto;
    padding: clamp(18px, 4vw, 40px) clamp(14px, 4vw, 28px) 48px;
}

.public-card {
    padding: clamp(20px, 3vw, 34px);
}

.public-head {
    padding-bottom: 14px;
    margin-bottom: 18px;
    border-bottom: 1px solid var(--ui-border-color);
}

.public-kicker {
    font-size: 11.5px;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--ui-muted-text-color);
}

.public-title {
    font-size: 23px;
    margin-top: 4px;
}

.public-meta {
    margin-top: 6px;
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    font-size: 12px;
    color: var(--ui-muted-text-color);
}

.public-foot {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    padding: 16px;
    font-size: 12px;
    color: var(--ui-muted-text-color);
    border-top: 1px solid var(--ui-border-color);
}

@media (max-width: 640px) {
    .public-actions .btn span {
        display: none;
    }
}
</style>
