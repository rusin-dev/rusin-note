<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { ArrowLeft } from 'lucide-vue-next';

import { api } from '@/api/client';

const html = ref('');
const loading = ref(true);
const error = ref('');

onMounted(async () => {
    try {
        const data = await api.get<{ html: string }>('/disclaimer');
        html.value = data.html;
    } catch (err) {
        error.value = err instanceof Error ? err.message : '加载失败';
    } finally {
        loading.value = false;
    }
});
</script>

<template>
    <div class="legal-page">
        <div class="legal-card card">
            <RouterLink class="back-link" to="/register"><ArrowLeft :size="14" /> 返回注册</RouterLink>
            <div v-if="loading" class="stack">
                <div v-for="i in 6" :key="i" class="skeleton skeleton-row"></div>
            </div>
            <p v-else-if="error" class="error-text">{{ error }}</p>
            <!-- 内容由服务端渲染并已过 bleach 白名单，与旧版同源 -->
            <article v-else class="markdown-body" v-html="html"></article>
        </div>
    </div>
</template>

<style scoped>
.legal-page {
    display: flex;
    justify-content: center;
    padding: 40px 18px 64px;
    background: var(--ui-body-color);
    min-height: 100vh;
}

.legal-card {
    width: 100%;
    max-width: 760px;
    padding: 28px 32px 36px;
}

.back-link {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 12.5px;
    color: var(--ui-muted-text-color);
    margin-bottom: 14px;
}

.back-link:hover {
    color: var(--ui-primary-color);
}

.error-text {
    color: var(--ui-error-color);
    font-size: 13px;
}
</style>
