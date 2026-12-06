<script setup lang="ts">
/** 移动端顶栏：只在 ≤768px 出现，替代侧边栏（与源站一致的移动导航形态）。 */
import { Menu, Palette } from 'lucide-vue-next';

import { useSessionStore } from '@/stores/session';

defineProps<{ title?: string }>();
const emit = defineEmits<{ 'open-drawer': []; 'open-theme': [] }>();

const session = useSessionStore();
</script>

<template>
    <header class="mobile-topbar">
        <button type="button" class="icon-ghost" aria-label="打开导航" @click="emit('open-drawer')">
            <Menu :size="20" />
        </button>
        <span class="mobile-title">{{ title || session.siteName }}</span>
        <button type="button" class="icon-ghost" aria-label="主题编辑器" @click="emit('open-theme')">
            <Palette :size="18" />
        </button>
    </header>
</template>
