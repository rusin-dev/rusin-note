<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { Copy, ExternalLink, Link2, Trash2 } from 'lucide-vue-next';

import { api, type ShareRow } from '@/api/client';
import { useConfirm } from '@/composables/useConfirm';
import { useToast } from '@/composables/useToast';
import { copyToClipboard, formatRelative } from '@/lib/format';

const toast = useToast();
const confirm = useConfirm();

const items = ref<ShareRow[]>([]);
const loading = ref(true);

async function load() {
    loading.value = true;
    try {
        const data = await api.get<{ items: ShareRow[] }>('/shares');
        items.value = data.items;
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '加载分享失败');
    } finally {
        loading.value = false;
    }
}

async function copy(item: ShareRow) {
    const url = `${window.location.origin}/share/${item.token}`;
    const ok = await copyToClipboard(url);
    toast[ok ? 'success' : 'info'](ok ? '链接已复制' : `链接：${url}`);
}

async function revoke(item: ShareRow) {
    const ok = await confirm.confirm({
        title: '撤销这条分享链接？',
        message: '撤销后访客将无法再通过该链接访问笔记，笔记本身不受影响。',
        confirmText: '撤销',
        danger: true
    });
    if (!ok) return;
    try {
        await api.del(`/shares/${item.token}`);
        items.value = items.value.filter((row) => row.token !== item.token);
        toast.success('已撤销');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '撤销失败');
    }
}

onMounted(load);
</script>

<template>
    <div class="stack">
        <header class="page-head">
            <div>
                <h1 class="page-title">分享管理</h1>
                <p class="page-sub">分享链接会实时反映笔记最新内容（不可编辑模式为只读）</p>
            </div>
            <RouterLink class="btn" to="/notes"><Link2 :size="15" /> 去笔记里创建</RouterLink>
        </header>

        <div v-if="loading" class="stack">
            <div v-for="i in 3" :key="i" class="skeleton skeleton-row"></div>
        </div>

        <div v-else-if="items.length === 0" class="empty-state card">
            <Link2 :size="26" />
            <p class="empty-title">还没有分享链接</p>
            <p class="empty-hint">在笔记编辑器右上角点「分享」，即可生成一条只读链接</p>
        </div>

        <div v-else class="share-list">
            <div v-for="item in items" :key="item.token" class="share-row card">
                <div class="share-main">
                    <p class="share-title">{{ item.title || item.note_id }}</p>
                    <p class="share-meta">
                        <span class="mono">/share/{{ item.token }}</span>
                        <span class="dot-divider">·</span>
                        <span>{{ item.editable ? '可编辑' : '只读' }}</span>
                        <span class="dot-divider">·</span>
                        <span>{{ formatRelative(item.created_at) }}创建</span>
                        <span class="dot-divider">·</span>
                        <span>{{ item.views }} 次访问</span>
                    </p>
                </div>
                <div class="share-actions">
                    <button type="button" class="btn btn-sm" @click="copy(item)"><Copy :size="13" /> 复制</button>
                    <RouterLink class="btn btn-sm" :to="`/share/${item.token}`" target="_blank">
                        <ExternalLink :size="13" /> 打开
                    </RouterLink>
                    <button type="button" class="icon-ghost" title="撤销" aria-label="撤销" @click="revoke(item)">
                        <Trash2 :size="15" />
                    </button>
                </div>
            </div>
        </div>
    </div>
</template>

<style scoped>
.share-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
}

.share-row {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    padding: 14px 16px;
}

.share-main {
    flex: 1;
    min-width: 220px;
}

.share-title {
    font-size: 13.5px;
    font-weight: 600;
}

.share-meta {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    margin-top: 3px;
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
}

.share-actions {
    display: flex;
    align-items: center;
    gap: 6px;
}
</style>
