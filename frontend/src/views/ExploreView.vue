<script setup lang="ts">
/**
 * 公开笔记广场（/explore）：列出所有「作者主动公开」的笔记。
 *
 * 匿名可访问（与 /p/:user/:id 同一套公开语义），因此本页同样是 bare 布局，
 * 不依赖登录态；已登录时右上角给一个回工作台的入口。
 */
import { onMounted, ref } from 'vue';
import { Globe, RefreshCw } from 'lucide-vue-next';

import { api, type PublicNoteSummary } from '@/api/client';
import { formatRelative } from '@/lib/format';
import { useToast } from '@/composables/useToast';
import { useSessionStore } from '@/stores/session';

const toast = useToast();
const session = useSessionStore();

const items = ref<PublicNoteSummary[]>([]);
const loading = ref(true);
const error = ref('');

async function load() {
    loading.value = true;
    error.value = '';
    try {
        const data = await api.get<{ items: PublicNoteSummary[] }>('/public/notes');
        items.value = data.items ?? [];
    } catch (err) {
        error.value = err instanceof Error ? err.message : '加载失败';
        toast.error(error.value);
    } finally {
        loading.value = false;
    }
}

onMounted(load);
</script>

<template>
    <div class="explore-shell">
        <header class="explore-top">
            <RouterLink class="explore-brand" to="/">
                <img src="/logo.webp" alt="" width="24" height="24" decoding="async" />
                <span>{{ session.siteName }}</span>
            </RouterLink>
            <div class="explore-actions">
                <button type="button" class="btn btn-sm" :disabled="loading" @click="load">
                    <RefreshCw :size="13" /> 刷新
                </button>
                <RouterLink v-if="!session.isLoggedIn" class="btn btn-sm btn-primary" to="/login">登录</RouterLink>
                <RouterLink v-else class="btn btn-sm btn-primary" to="/">工作台</RouterLink>
            </div>
        </header>

        <main class="explore-main">
            <div class="explore-intro">
                <h1 class="explore-title"><Globe :size="20" /> 公开笔记</h1>
                <p class="explore-sub">作者主动公开的笔记，任何人都能阅读（无需登录）。</p>
            </div>

            <div v-if="loading" class="explore-grid">
                <div v-for="n in 4" :key="n" class="card stack">
                    <div class="skeleton skeleton-line" style="width: 55%"></div>
                    <div class="skeleton skeleton-line"></div>
                    <div class="skeleton skeleton-line" style="width: 80%"></div>
                </div>
            </div>

            <div v-else-if="error" class="card empty-state">
                <p class="empty-title">加载失败</p>
                <p class="empty-hint">{{ error }}</p>
                <button type="button" class="btn btn-sm" @click="load">重试</button>
            </div>

            <div v-else-if="!items.length" class="card empty-state">
                <p class="empty-title">还没有公开笔记</p>
                <p class="empty-hint">在笔记编辑器里点「公开」，这篇笔记就会出现在这里。</p>
                <RouterLink class="btn btn-sm" :to="session.isLoggedIn ? '/notes' : '/login'">
                    {{ session.isLoggedIn ? '去我的笔记' : '登录后创建' }}
                </RouterLink>
            </div>

            <div v-else class="explore-grid">
                <RouterLink
                    v-for="item in items"
                    :key="`${item.owner}/${item.id}`"
                    class="card explore-card"
                    :to="`/p/${item.owner}/${item.id}`"
                >
                    <p class="explore-card-title">{{ item.title || item.id }}</p>
                    <p class="explore-card-excerpt">{{ item.excerpt || '（无正文摘要）' }}</p>
                    <p class="explore-card-meta">
                        <span>{{ item.owner }}</span>
                        <span class="dot-divider">·</span>
                        <span>{{ formatRelative(item.mtime) }}</span>
                    </p>
                </RouterLink>
            </div>
        </main>
    </div>
</template>

<style scoped>
.explore-shell {
    min-height: 100dvh;
    display: flex;
    flex-direction: column;
    background: var(--ui-body-color);
}

.explore-top {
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

.explore-brand {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-weight: 600;
    font-size: 13.5px;
    color: var(--ui-text-color);
}

.explore-brand img {
    border-radius: 6px;
}

.explore-actions {
    display: flex;
    align-items: center;
    gap: 6px;
}

.explore-main {
    flex: 1;
    width: 100%;
    max-width: 1080px;
    margin: 0 auto;
    padding: clamp(18px, 4vw, 40px) clamp(14px, 4vw, 28px) 60px;
}

.explore-intro {
    margin-bottom: 18px;
}

.explore-title {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 21px;
}

.explore-sub {
    margin-top: 6px;
    font-size: 12.5px;
    color: var(--ui-muted-text-color);
}

.explore-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
    gap: 12px;
}

.explore-card {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 16px;
    color: var(--ui-text-color);
    text-decoration: none;
    transition: border-color 0.16s ease, transform 0.16s ease, box-shadow 0.16s ease;
}

.explore-card:hover {
    border-color: color-mix(in srgb, var(--ui-primary-color) 32%, var(--ui-border-color));
    box-shadow: var(--ui-card-shadow, 0 4px 14px rgba(15, 23, 42, 0.08));
    transform: translateY(-1px);
}

.explore-card-title {
    font-size: 14px;
    font-weight: 600;
    line-height: 1.4;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
}

.explore-card-excerpt {
    font-size: 12.5px;
    line-height: 1.65;
    color: var(--ui-muted-text-color);
    display: -webkit-box;
    -webkit-line-clamp: 3;
    -webkit-box-orient: vertical;
    overflow: hidden;
}

.explore-card-meta {
    margin-top: auto;
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
}
</style>
