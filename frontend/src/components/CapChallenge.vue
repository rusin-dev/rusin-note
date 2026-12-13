<script setup lang="ts">
/**
 * Cap 人机验证（自托管 CAPTCHA，https://trycap.dev）。
 *
 * 渲染一个 `<cap-widget>`：游客点一下勾选框，浏览器在 Web Worker + WASM 里完成
 * 工作量证明与浏览器指纹校验，成功后组件持有一次性 token。父组件在提交前调用
 * `ensure()`——已解出就直接复用，没解出就现场解一次（失败抛错，不静默放行）。
 *
 * token 一次性、2 小时有效：服务端校验失败后要 `reset()`，让用户重新验证。
 * 资源全部自托管，见 `@/lib/cap` 与 `app/static/cap/`。
 */
import { onBeforeUnmount, onMounted, ref } from 'vue';
import type { CapWidget } from 'cap-widget';

import '@/lib/cap';
import { capLang } from '@/lib/cap';
import 'cap-widget';

const props = defineProps<{ endpoint: string }>();

const host = ref<HTMLElement | null>(null);
const solving = ref(false);
const message = ref('');
const solved = ref(false);

let widget: CapWidget | null = null;
let pending: Promise<string> | null = null;

function onSolve(): void {
    solved.value = true;
    solving.value = false;
    message.value = '';
}

function onError(event: Event): void {
    const detail = (event as CustomEvent<{ message?: string }>).detail || {};
    solved.value = false;
    solving.value = false;
    message.value = detail.message || '人机验证失败，请重试';
}

function onProgress(): void {
    solving.value = true;
    message.value = '';
}

function onReset(): void {
    solved.value = false;
    solving.value = false;
}

onMounted(() => {
    if (!customElements.get('cap-widget')) {
        message.value = '人机验证组件加载失败，请刷新页面重试';
        return;
    }
    const element = document.createElement('cap-widget');
    element.setAttribute('data-cap-api-endpoint', props.endpoint);
    element.setAttribute('data-cap-lang', capLang(navigator.language.toLowerCase().startsWith('zh') ? 'zh' : 'en'));
    element.addEventListener('solve', onSolve);
    element.addEventListener('error', onError);
    element.addEventListener('progress', onProgress);
    element.addEventListener('reset', onReset);
    host.value?.appendChild(element);
    widget = element;
});

onBeforeUnmount(() => {
    widget?.remove();
    widget = null;
});

/** 取一个可提交的 token：已有就复用，没有就现解一次；解不出来就抛错。 */
function ensure(): Promise<string> {
    const element = widget;
    if (!element) {
        return Promise.reject(new Error('人机验证组件未就绪，请刷新页面重试'));
    }
    if (element.token) return Promise.resolve(element.token);
    if (pending) return pending;

    solving.value = true;
    message.value = '';
    pending = element
        .solve()
        .then((result) => {
            if (!result?.success || !result.token) {
                throw new Error('人机验证未通过，请重试');
            }
            solved.value = true;
            return result.token;
        })
        .catch((error: unknown) => {
            solved.value = false;
            message.value = error instanceof Error && error.message
                ? error.message
                : '人机验证未通过，请重试';
            throw error;
        })
        .finally(() => {
            solving.value = false;
            pending = null;
        });
    return pending;
}

/** 丢弃当前 token（服务端已判定无效或过期时用），下次提交会重新求解。 */
function reset(): void {
    widget?.reset();
    solved.value = false;
    solving.value = false;
    message.value = '';
}

defineExpose({ ensure, reset });
</script>

<template>
    <div class="cap-field">
        <div ref="host" class="cap-host"></div>
        <p v-if="message" class="field-error" role="alert">{{ message }}</p>
        <p v-else-if="solving" class="cap-hint">正在验证…</p>
        <p v-else-if="solved" class="cap-hint">验证通过，可提交</p>
        <p v-else class="cap-hint">请先勾选上方「验证你是真人」</p>
    </div>
</template>

<style scoped>
.cap-field {
    display: flex;
    flex-direction: column;
    gap: 6px;
}

.cap-host {
    display: flex;
    min-height: 44px;
}

.cap-host :deep(cap-widget) {
    display: block;
    --cap-background: var(--ui-control-color, #fff);
    --cap-border-color: var(--ui-border-color);
    --cap-color: var(--ui-text-color);
}

.cap-hint {
    margin: 0;
    font-size: 12.5px;
    color: var(--ui-muted-text-color);
}
</style>
