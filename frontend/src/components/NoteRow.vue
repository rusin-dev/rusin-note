<script setup lang="ts">
/** 笔记列表行：标题/ID + 时间/体积/标签 + 置顶与更多操作。 */
import { computed } from 'vue';
import { FileText, Globe, Pin, PinOff, Trash2 } from 'lucide-vue-next';

import type { NoteRow } from '@/api/client';
import { formatRelative, formatSize } from '@/lib/format';

const props = defineProps<{
    note: NoteRow;
    compact?: boolean;
    showActions?: boolean;
}>();

const emit = defineEmits<{
    open: [id: string];
    pin: [id: string];
    remove: [id: string];
}>();

const title = computed(() => {
    const raw = props.note.title || props.note.id;
    return raw.length > 64 ? `${raw.slice(0, 64)}…` : raw;
});
</script>

<template>
    <div class="note-row" :class="{ 'is-compact': compact }">
        <span class="note-icon"><FileText :size="15" /></span>
        <button type="button" class="note-main" @click="emit('open', note.id)">
            <span class="note-title">{{ title }}</span>
            <span class="note-meta">
                <span class="mono note-id">{{ note.id }}</span>
                <span class="dot-divider">·</span>
                <span>{{ formatRelative(note.mtime) }}</span>
                <span class="dot-divider">·</span>
                <span>{{ formatSize(note.size) }}</span>
                <template v-if="note.folder">
                    <span class="dot-divider">·</span>
                    <span>{{ note.folder }}</span>
                </template>
                <span v-if="note.public" class="public-chip" title="公开笔记：未登录访客也能阅读">
                    <Globe :size="11" /> 公开
                </span>
            </span>
        </button>
        <span v-if="note.tags.length" class="note-tags">
            <span v-for="tag in note.tags.slice(0, 2)" :key="tag" class="tag">{{ tag }}</span>
        </span>
        <div v-if="showActions" class="note-actions">
            <button
                type="button"
                class="icon-ghost"
                :class="{ 'is-pinned': note.pinned }"
                :title="note.pinned ? '取消置顶' : '置顶'"
                :aria-label="note.pinned ? '取消置顶' : '置顶'"
                @click.stop="emit('pin', note.id)"
            >
                <PinOff v-if="note.pinned" :size="15" />
                <Pin v-else :size="15" />
            </button>
            <button type="button" class="icon-ghost" title="删除" aria-label="删除" @click.stop="emit('remove', note.id)">
                <Trash2 :size="15" />
            </button>
        </div>
    </div>
</template>

<style scoped>
.note-row {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 10px 12px;
    border-radius: 9px;
    background: var(--ui-card-color);
    border: 1px solid transparent;
    transition: background 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
}

.note-row:hover {
    border-color: color-mix(in srgb, var(--ui-primary-color) 26%, var(--ui-border-color));
    box-shadow: var(--ui-card-shadow, 0 2px 8px rgba(15, 23, 42, 0.06));
}

.note-row.is-compact {
    background: transparent;
    border-bottom: 1px solid color-mix(in srgb, var(--ui-text-color) 7%, transparent);
    border-radius: 0;
    padding: 9px 4px;
}

.note-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 30px;
    height: 30px;
    flex-shrink: 0;
    border-radius: 8px;
    background: var(--ui-panel-color, rgba(15, 23, 42, 0.05));
    color: var(--ui-primary-color);
}

.note-main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 0;
    border: 0;
    background: none;
    text-align: left;
}

.note-title {
    font-size: 13.5px;
    font-weight: 550;
    color: var(--ui-text-color);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.note-meta {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
    overflow: hidden;
    white-space: nowrap;
}

.note-id {
    max-width: 160px;
    overflow: hidden;
    text-overflow: ellipsis;
}

.note-tags {
    display: inline-flex;
    gap: 4px;
    flex-shrink: 0;
}

/* 公开标记：与时间/体积同处一行，用主色区分于普通元信息 */
.public-chip {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    flex-shrink: 0;
    color: var(--ui-primary-color);
    font-size: 11px;
}

.note-actions {
    display: flex;
    align-items: center;
    gap: 2px;
    opacity: 0;
    transition: opacity 0.16s ease;
}

.note-row:hover .note-actions,
.note-actions:focus-within {
    opacity: 1;
}

.icon-ghost.is-pinned {
    color: var(--ui-primary-color);
}

@media (max-width: 640px) {
    .note-tags,
    .note-id {
        display: none;
    }

    .note-actions {
        opacity: 1;
    }
}
</style>
