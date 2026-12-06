<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { Bell, CheckCheck } from 'lucide-vue-next';

import { api, type NotificationItem } from '@/api/client';
import { useToast } from '@/composables/useToast';
import { formatRelative } from '@/lib/format';

const toast = useToast();

const items = ref<NotificationItem[]>([]);
const unread = ref(0);
const loading = ref(true);

const hasUnread = computed(() => unread.value > 0);

function timeOf(item: NotificationItem): number {
    return (item.created_at || item.time || 0) as number;
}

async function load() {
    loading.value = true;
    try {
        const data = await api.get<{ items: NotificationItem[]; unread: number }>('/notifications');
        items.value = data.items;
        unread.value = data.unread;
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '加载通知失败');
    } finally {
        loading.value = false;
    }
}

async function markAll() {
    try {
        const data = await api.post<{ unread: number }>('/notifications/read', { all: true });
        unread.value = data.unread;
        items.value = items.value.map((item) => ({ ...item, read: true }));
        toast.success('已全部标记为已读');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '操作失败');
    }
}

async function markOne(item: NotificationItem) {
    if (item.read) return;
    try {
        const data = await api.post<{ unread: number }>('/notifications/read', { id: item.id });
        unread.value = data.unread;
        item.read = true;
    } catch {
        /* 静默失败，不打断阅读 */
    }
}

onMounted(load);
</script>

<template>
    <div class="stack">
        <header class="page-head">
            <div>
                <h1 class="page-title">通知</h1>
                <p class="page-sub">{{ hasUnread ? `${unread} 条未读` : '暂无未读通知' }}</p>
            </div>
            <div class="page-actions">
                <button type="button" class="btn btn-sm" :disabled="!hasUnread" @click="markAll">
                    <CheckCheck :size="14" /> 全部已读
                </button>
            </div>
        </header>

        <div v-if="loading" class="stack">
            <div v-for="i in 3" :key="i" class="skeleton skeleton-row"></div>
        </div>

        <div v-else-if="items.length === 0" class="empty-state card">
            <Bell :size="26" />
            <p class="empty-title">还没有通知</p>
            <p class="empty-hint">系统公告与账号相关提醒会出现在这里</p>
        </div>

        <div v-else class="notice-list">
            <button
                v-for="item in items"
                :key="item.id"
                type="button"
                class="notice-row card"
                :class="{ 'is-unread': !item.read }"
                @click="markOne(item)"
            >
                <span class="notice-dot" :class="{ 'is-on': !item.read }"></span>
                <span class="notice-body">
                    <span class="notice-title">{{ item.title || '通知' }}</span>
                    <span v-if="item.body" class="notice-text">{{ item.body }}</span>
                    <span class="notice-time">{{ formatRelative(timeOf(item)) }}</span>
                </span>
            </button>
        </div>
    </div>
</template>

<style scoped>
.notice-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
}

.notice-row {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    width: 100%;
    padding: 14px 16px;
    text-align: left;
    cursor: pointer;
}

.notice-row.is-unread {
    border-color: color-mix(in srgb, var(--ui-primary-color) 28%, var(--ui-border-color));
}

.notice-dot {
    width: 7px;
    height: 7px;
    margin-top: 6px;
    border-radius: 50%;
    background: transparent;
    flex-shrink: 0;
}

.notice-dot.is-on {
    background: var(--ui-primary-color);
}

.notice-body {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
}

.notice-title {
    font-size: 13.5px;
    font-weight: 600;
}

.notice-text {
    font-size: 12.5px;
    color: var(--ui-secondary-text-color);
    line-height: 1.6;
}

.notice-time {
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
}
</style>
