<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { Loader2, MessagesSquare, Send } from 'lucide-vue-next';

import { api, type BenbenItem } from '@/api/client';
import { useSessionStore } from '@/stores/session';
import { useToast } from '@/composables/useToast';
import { formatRelative } from '@/lib/format';

const session = useSessionStore();
const toast = useToast();

const items = ref<BenbenItem[]>([]);
const page = ref(1);
const hasMore = ref(false);
const loading = ref(true);
const posting = ref(false);
const content = ref('');
const maxLength = ref(1024);

const remaining = computed(() => Math.max(0, maxLength.value - content.value.length));

async function load(next = false) {
    if (next) {
        loading.value = false;
    } else {
        loading.value = true;
    }
    try {
        const data = await api.get<{
            items: BenbenItem[];
            page: number;
            has_more: boolean;
            max_length: number;
        }>('/benben', { page: next ? page.value + 1 : 1 });
        items.value = next ? [...items.value, ...data.items] : data.items;
        page.value = data.page;
        hasMore.value = data.has_more;
        maxLength.value = data.max_length || maxLength.value;
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '加载动态失败');
    } finally {
        loading.value = false;
    }
}

async function post() {
    if (posting.value || !content.value.trim()) return;
    posting.value = true;
    try {
        await api.post('/benben', { content: content.value });
        content.value = '';
        await load();
        toast.success('已发布');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '发布失败');
    } finally {
        posting.value = false;
    }
}

onMounted(() => load());
</script>

<template>
    <div class="stack">
        <header class="page-head">
            <div>
                <h1 class="page-title">犇犇</h1>
                <p class="page-sub">站内短动态，支持 Markdown</p>
            </div>
        </header>

        <section v-if="session.isLoggedIn" class="card composer">
            <textarea
                v-model="content"
                class="textarea composer-input"
                :maxlength="maxLength"
                placeholder="说点什么…（支持 Markdown）"
            ></textarea>
            <div class="composer-foot">
                <span class="small muted">{{ remaining }} 字可用</span>
                <button type="button" class="btn btn-primary btn-sm" :disabled="posting || !content.trim()" @click="post">
                    <Loader2 v-if="posting" class="spin" :size="14" />
                    <Send v-else :size="14" />
                    {{ posting ? '发布中…' : '发布' }}
                </button>
            </div>
        </section>
        <section v-else class="card">
            <p class="small muted">登录后即可发布动态。<RouterLink to="/login">去登录</RouterLink></p>
        </section>

        <div v-if="loading" class="stack">
            <div v-for="i in 3" :key="i" class="skeleton skeleton-row" style="height: 78px"></div>
        </div>

        <div v-else-if="items.length === 0" class="empty-state card">
            <MessagesSquare :size="26" />
            <p class="empty-title">还没有动态</p>
            <p class="empty-hint">成为第一个发布的人</p>
        </div>

        <div v-else class="feed">
            <article v-for="(item, index) in items" :key="`${item.username}-${item.time}-${index}`" class="card feed-item">
                <header class="feed-head">
                    <span class="feed-user">{{ item.username }}</span>
                    <span class="feed-time">{{ formatRelative(item.time) }}</span>
                </header>
                <div class="markdown-body feed-content" v-html="item.html"></div>
            </article>
        </div>

        <button v-if="hasMore" type="button" class="btn load-more" @click="load(true)">加载更多</button>
    </div>
</template>

<style scoped>
.composer-input {
    min-height: 96px;
    font-family: var(--ui-font-family);
}

.composer-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-top: 10px;
}

.feed {
    display: flex;
    flex-direction: column;
    gap: 10px;
}

.feed-item {
    padding: 16px 18px;
}

.feed-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 8px;
}

.feed-user {
    font-size: 13px;
    font-weight: 650;
}

.feed-time {
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
}

.feed-content {
    font-size: 13.5px;
}

.load-more {
    align-self: center;
}

.spin {
    animation: spin 0.9s linear infinite;
}

@keyframes spin {
    to {
        transform: rotate(360deg);
    }
}
</style>
