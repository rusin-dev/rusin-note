/** 轻量提示队列：接口错误与操作反馈统一走这里，避免各页面各写一套。 */
import { readonly, ref } from 'vue';

export type ToastKind = 'info' | 'success' | 'error';

export interface ToastItem {
    id: number;
    kind: ToastKind;
    message: string;
}

const items = ref<ToastItem[]>([]);
let seq = 0;

function push(kind: ToastKind, message: string, timeout = 3200) {
    const id = ++seq;
    items.value = [...items.value, { id, kind, message }];
    window.setTimeout(() => {
        items.value = items.value.filter((item) => item.id !== id);
    }, timeout);
}

export function useToast() {
    return {
        items: readonly(items),
        info: (message: string) => push('info', message),
        success: (message: string) => push('success', message),
        error: (message: string) => push('error', message, 4200),
        dismiss: (id: number) => {
            items.value = items.value.filter((item) => item.id !== id);
        }
    };
}
