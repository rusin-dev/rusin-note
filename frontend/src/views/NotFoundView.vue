<script setup lang="ts">
import { Compass, Home } from 'lucide-vue-next';
</script>

<template>
    <div class="empty-state notfound">
        <Compass :size="34" />
        <h1 class="notfound-code">404</h1>
        <p class="empty-title">页面不存在</p>
        <p class="empty-hint">链接可能已失效，或者这个地址从来没有对应的页面。</p>
        <RouterLink class="btn btn-primary btn-sm" to="/"><Home :size="14" /> 返回工作台</RouterLink>
    </div>
</template>

<style scoped>
.notfound {
    padding-top: 12vh;
}

.notfound-code {
    font-size: 40px;
    font-weight: 700;
    letter-spacing: -0.03em;
    color: var(--ui-primary-color);
    line-height: 1;
}
</style>
