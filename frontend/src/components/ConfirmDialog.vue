<script setup lang="ts">
/** 全局确认框；在 App.vue 挂一次即可，任何页面用 useConfirm() 唤起。 */
import { AlertTriangle } from 'lucide-vue-next';

import { useConfirm } from '@/composables/useConfirm';

const { state, accept, cancel } = useConfirm();

function onKeydown(event: KeyboardEvent) {
    if (!state.value.open) return;
    if (event.key === 'Escape') cancel();
    if (event.key === 'Enter') accept();
}
</script>

<template>
    <Teleport to="body">
        <Transition name="fade">
            <div v-if="state.open" class="confirm-backdrop" @click.self="cancel" @keydown="onKeydown">
                <div class="confirm-card" role="dialog" aria-modal="true">
                    <div class="confirm-head">
                        <span class="confirm-icon" :class="{ 'is-danger': state.danger }">
                            <AlertTriangle :size="18" />
                        </span>
                        <h2 class="confirm-title">{{ state.title }}</h2>
                    </div>
                    <p v-if="state.message" class="confirm-message">{{ state.message }}</p>
                    <div class="confirm-actions">
                        <button type="button" class="btn btn-ghost" @click="cancel">
                            {{ state.cancelText || '取消' }}
                        </button>
                        <button
                            type="button"
                            class="btn"
                            :class="state.danger ? 'btn-danger-solid' : 'btn-primary'"
                            autofocus
                            @click="accept"
                        >
                            {{ state.confirmText || '确定' }}
                        </button>
                    </div>
                </div>
            </div>
        </Transition>
    </Teleport>
</template>

<style scoped>
.confirm-backdrop {
    position: fixed;
    inset: 0;
    z-index: 1300;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 20px;
    background: rgba(9, 14, 24, 0.45);
    backdrop-filter: blur(2px);
}

.confirm-card {
    width: min(420px, 100%);
    padding: 20px;
    border-radius: 14px;
    background: var(--ui-card-color);
    border: 1px solid var(--ui-border-color);
    box-shadow: var(--ui-elevated-shadow, 0 18px 48px rgba(9, 14, 24, 0.24));
}

.confirm-head {
    display: flex;
    align-items: center;
    gap: 10px;
}

.confirm-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 32px;
    height: 32px;
    border-radius: 9px;
    background: color-mix(in srgb, var(--ui-primary-color) 12%, transparent);
    color: var(--ui-primary-color);
}

.confirm-icon.is-danger {
    background: color-mix(in srgb, var(--ui-error-color) 14%, transparent);
    color: var(--ui-error-color);
}

.confirm-title {
    font-size: 15.5px;
}

.confirm-message {
    margin: 12px 0 0;
    font-size: 13px;
    line-height: 1.6;
    color: var(--ui-secondary-text-color);
}

.confirm-actions {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    margin-top: 18px;
}

.btn-danger-solid {
    background: var(--ui-error-color);
    border-color: var(--ui-error-color);
    color: #fff;
}

.btn-danger-solid:hover {
    background: color-mix(in srgb, var(--ui-error-color) 88%, #000);
    color: #fff;
}
</style>
