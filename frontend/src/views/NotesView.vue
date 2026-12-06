<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { FileText, Plus, Search, X } from 'lucide-vue-next';

import NoteRow from '@/components/NoteRow.vue';
import { api, type NoteListResult, type SaveResult } from '@/api/client';
import { useConfirm } from '@/composables/useConfirm';
import { useToast } from '@/composables/useToast';

const router = useRouter();
const toast = useToast();
const { confirm } = useConfirm();

const data = ref<NoteListResult | null>(null);
const loading = ref(true);
const creating = ref(false);
const query = ref('');
const activeTag = ref('');

let searchTimer = 0;

const visibleItems = computed(() => {
    const items = data.value?.items ?? [];
    if (!activeTag.value) return items;
    return items.filter((item) => item.tags.includes(activeTag.value));
});

async function load() {
    loading.value = true;
    try {
        data.value = await api.get<NoteListResult>('/notes', { q: query.value || undefined });
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '加载笔记失败');
    } finally {
        loading.value = false;
    }
}

watch(query, () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(load, 280);
});

async function createNote() {
    if (creating.value) return;
    creating.value = true;
    try {
        const result = await api.post<{ id: string }>('/notes');
        router.push(`/notes/${result.id}`);
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '新建笔记失败');
    } finally {
        creating.value = false;
    }
}

async function togglePin(id: string) {
    try {
        const result = await api.post<{ pinned: boolean }>(`/notes/${id}/pin`);
        if (data.value) {
            data.value.items = data.value.items.map((item) =>
                item.id === id ? { ...item, pinned: result.pinned } : item
            );
        }
        toast.success(result.pinned ? '已置顶' : '已取消置顶');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '操作失败');
    }
}

async function removeNote(id: string) {
    const ok = await confirm({
        title: '删除这篇笔记？',
        message: '删除后内容与指向它的分享链接都会失效，且无法恢复。',
        confirmText: '删除',
        danger: true
    });
    if (!ok) return;
    try {
        await api.del<{ deleted: boolean }>(`/notes/${id}`);
        if (data.value) {
            data.value.items = data.value.items.filter((item) => item.id !== id);
            data.value.total = data.value.items.length;
        }
        toast.success('已删除');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '删除失败');
    }
}

function openNote(id: string) {
    router.push(`/notes/${id}`);
}

onMounted(load);
</script>

<template>
    <div class="stack">
        <header class="page-head">
            <div>
                <h1 class="page-title">我的笔记</h1>
                <p class="page-sub">
                    {{ data?.total ?? 0 }} 篇 · 内容在输入时自动保存，空内容保存即删除
                </p>
            </div>
            <div class="page-actions">
                <button type="button" class="btn btn-primary" :disabled="creating" @click="createNote">
                    <Plus :size="16" /> {{ creating ? '创建中…' : '新建笔记' }}
                </button>
            </div>
        </header>

        <div class="toolbar">
            <div class="search-box">
                <Search :size="15" class="search-icon" />
                <input v-model="query" class="input search-input" type="search" placeholder="搜索笔记 ID 或标题…" />
                <button v-if="query" type="button" class="icon-ghost search-clear" aria-label="清空搜索" @click="query = ''">
                    <X :size="14" />
                </button>
            </div>
        </div>

        <div v-if="data && data.tags.length" class="tag-strip">
            <button type="button" class="tag tag-btn" :class="{ 'is-active': !activeTag }" @click="activeTag = ''">
                全部
            </button>
            <button
                v-for="tag in data.tags"
                :key="tag.name"
                type="button"
                class="tag tag-btn"
                :class="{ 'is-active': activeTag === tag.name }"
                @click="activeTag = activeTag === tag.name ? '' : tag.name"
            >
                {{ tag.name }}
                <span class="tag-count">{{ tag.count }}</span>
            </button>
        </div>

        <div v-if="loading" class="stack">
            <div v-for="i in 5" :key="i" class="skeleton skeleton-row"></div>
        </div>

        <div v-else-if="visibleItems.length === 0" class="empty-state card">
            <FileText :size="28" />
            <p class="empty-title">{{ query ? '没有匹配的笔记' : '还没有笔记' }}</p>
            <p class="empty-hint">
                {{ query ? '换个关键词试试，或清空搜索' : '新建一篇开始记录，输入即自动保存' }}
            </p>
            <button v-if="!query" type="button" class="btn btn-primary btn-sm" @click="createNote">新建笔记</button>
        </div>

        <div v-else class="note-list">
            <NoteRow
                v-for="note in visibleItems"
                :key="note.id"
                :note="note"
                show-actions
                @open="openNote"
                @pin="togglePin"
                @remove="removeNote"
            />
        </div>
    </div>
</template>

<style scoped>
.search-box {
    position: relative;
    flex: 1;
    min-width: 220px;
}

.search-icon {
    position: absolute;
    left: 11px;
    top: 50%;
    transform: translateY(-50%);
    color: var(--ui-muted-text-color);
    pointer-events: none;
}

.search-input {
    padding-left: 34px;
    padding-right: 34px;
}

.search-clear {
    position: absolute;
    right: 4px;
    top: 50%;
    transform: translateY(-50%);
    width: 26px;
    height: 26px;
}

.tag-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 4px;
}

.tag-count {
    opacity: 0.6;
    font-size: 10.5px;
}

.note-list {
    display: flex;
    flex-direction: column;
    gap: 6px;
}
</style>
