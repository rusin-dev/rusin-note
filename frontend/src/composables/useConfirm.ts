/** 全局确认对话框：返回 Promise<boolean>，避免每个页面各写一套弹窗。 */
import { readonly, ref } from 'vue';

export interface ConfirmOptions {
    title: string;
    message?: string;
    confirmText?: string;
    cancelText?: string;
    danger?: boolean;
}

interface ConfirmState extends ConfirmOptions {
    open: boolean;
}

const state = ref<ConfirmState>({ open: false, title: '' });
let resolver: ((value: boolean) => void) | null = null;

export function useConfirm() {
    const confirm = (options: ConfirmOptions): Promise<boolean> => {
        resolver?.(false);
        state.value = { ...options, open: true };
        return new Promise<boolean>((resolve) => {
            resolver = resolve;
        });
    };

    const settle = (value: boolean) => {
        state.value = { ...state.value, open: false };
        resolver?.(value);
        resolver = null;
    };

    return {
        state: readonly(state),
        confirm,
        accept: () => settle(true),
        cancel: () => settle(false)
    };
}
