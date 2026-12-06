<script setup lang="ts">
import { X } from 'lucide-vue-next';

import { useToast } from '@/composables/useToast';

const toast = useToast();
</script>

<template>
    <Teleport to="body">
        <div class="toast-host" aria-live="polite">
            <TransitionGroup name="toast">
                <div
                    v-for="item in toast.items.value"
                    :key="item.id"
                    class="toast"
                    :class="`toast-${item.kind}`"
                >
                    <span class="toast-message">{{ item.message }}</span>
                    <button type="button" class="toast-close" aria-label="关闭" @click="toast.dismiss(item.id)">
                        <X :size="14" />
                    </button>
                </div>
            </TransitionGroup>
        </div>
    </Teleport>
</template>
