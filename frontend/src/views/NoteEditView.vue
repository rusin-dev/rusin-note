<script setup lang="ts">
/**
 * 笔记编辑器（v2.0 核心剪贴板流程）：
 * - 正文编辑与预览都由 casket-star 的同一个实例承担（CodeMirror 编辑器 + remark 预览器）；
 * - 顶部的「编辑 / 分栏 / 预览」直接驱动该实例的 showEditor / showViewer，
 *   预览不再是另起的 v-html 容器，避免两套 Markdown 渲染管线与两套排版；
 * - 键入即自动保存（800ms 防抖），Ctrl/⌘+S 立即保存；
 * - 支持粘贴/拖入图片、上传附件，插入的 Markdown 指向 v2 接口路径；
 * - 空内容保存等价于删除，与旧版 `write_note` 语义一致。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
    ArrowLeft,
    Check,
    CloudOff,
    Globe,
    Link2,
    Loader2,
    Paperclip,
    Save,
    Share2,
    Trash2
} from 'lucide-vue-next';

import {
    CasketStar,
    EditorView,
    ToolFullScreen,
    ToolHelp,
    getDefaultPlugins,
    placeholder,
    zhCN,
    type Plugins
} from 'casket-star';
import 'casket-star/themes/casket/light.css';

import {
    api,
    type NoteDetail,
    type SaveResult,
    type ShareRow
} from '@/api/client';
import { useConfirm } from '@/composables/useConfirm';
import { useToast } from '@/composables/useToast';
import { copyToClipboard, countWords, formatSize, formatRelative } from '@/lib/format';
import { useSessionStore } from '@/stores/session';


type EditorMode = 'split' | 'edit' | 'preview';
type SaveState = 'idle' | 'dirty' | 'saving' | 'saved' | 'error';

const route = useRoute();
const router = useRouter();
const toast = useToast();
const confirm = useConfirm();
const session = useSessionStore();

const noteId = ref('');
const content = ref('');
const tags = ref('');
const folder = ref('');
const exists = ref(false);
const pinned = ref(false);
const mtime = ref(0);
/** 是否已公开（/p/<用户>/<笔记ID> 匿名可读）；公开开关独立于内容自动保存。 */
const isPublic = ref(false);
const publishing = ref(false);

const loading = ref(true);
const loaded = ref(false);
const saveState = ref<SaveState>('idle');
const savedAt = ref(0);
const mode = ref<EditorMode>('split');
const uploading = ref(false);
const sharing = ref(false);

const fileInputRef = ref<HTMLInputElement | null>(null);

/**
 * casket-star 实例句柄：插入上传结果时要按需取当前的 CodeMirror 视图
 * （切到「仅预览」会销毁 CodeMirror，回到编辑态又会重建，缓存引用不可靠）。
 */
type CasketHandle = {
    getCodemirror?: () => InstanceType<typeof EditorView> | undefined;
    /** 内部状态对象（reactive），全屏开关就挂在它上面。 */
    getCasketStar?: () => { fullScreen: boolean } | undefined;
};

const casketRef = ref<CasketHandle | null>(null);

let saveTimer = 0;

const lines = computed(() => content.value.split('\n').length);
const words = computed(() => countWords(content.value));
const bytes = computed(() => new TextEncoder().encode(content.value).length);
const maxBytes = computed(() => (session.limits.max_note_size_kb || 5120) * 1024);
const overLimit = computed(() => bytes.value > maxBytes.value);

const statusText = computed(() => {
    if (saveState.value === 'saving') return '保存中…';
    if (saveState.value === 'dirty') return '未保存';
    if (saveState.value === 'error') return '保存失败';
    if (saveState.value === 'saved' || savedAt.value) return `已保存 · ${formatRelative(savedAt.value)}`;
    return '尚未保存';
});

const modeOptions: { value: EditorMode; label: string }[] = [
    { value: 'edit', label: '编辑' },
    { value: 'split', label: '分栏' },
    { value: 'preview', label: '预览' }
];

/**
 * casket-star 插件配置：
 * - 沿用其默认扩展（GFM、Markdown 语法高亮、工具栏左组）；
 * - 追加 placeholder 与 domEventHandlers，接管「粘贴/拖入图片」；
 * - 右组只保留全屏与语法帮助 —— 组件自带的 localStorage 历史会与本页服务端
 *   自动保存打架，故 `AutoSave` 工具不挂载；「仅编辑 / 仅预览」也由本站顶部开关驱动。
 */
const casketBasePlugins = getDefaultPlugins();

const casketPlugins: Plugins = {
    ...casketBasePlugins,
    codemirror: [
        ...(casketBasePlugins.codemirror ?? []),
        placeholder('开始输入…（支持 Markdown；Ctrl/⌘+S 立即保存；可直接粘贴图片）'),
        EditorView.domEventHandlers({
            paste: (event, view) => {
                cmView = view;
                return handlePasteImages(event);
            },
            drop: (event, view) => {
                cmView = view;
                return handleDropImages(event);
            }
        })
    ],
    toolbarR: [[ToolFullScreen, ToolHelp]]
};

/** 兜底缓存：事件回调里拿到的视图，用于 getCodemirror() 不可用的瞬间。 */
let cmView: InstanceType<typeof EditorView> | null = null;

function currentView() {
    const view = casketRef.value?.getCodemirror?.() ?? cmView;
    // 切到「仅预览」时 CodeMirror 被销毁，旧引用不可再 dispatch
    return view && view.dom?.isConnected ? view : null;
}

/** 把一段 Markdown 插入到编辑器光标处；编辑器不可用时追加到末尾并回到编辑态。 */
function insertText(text: string) {
    const view = currentView();
    if (!view) {
        content.value += text;
        if (mode.value === 'preview') mode.value = 'split';
        return;
    }
    const selection = view.state.selection.main;
    view.dispatch({
        changes: { from: selection.from, to: selection.to, insert: text },
        selection: { anchor: selection.from + text.length },
        scrollIntoView: true
    });
    view.focus();
}

function isImage(file: File | null): file is File {
    return file !== null && file.type.startsWith('image/');
}

function pickImageFiles(files: FileList | null | undefined): File[] {
    return files ? Array.from(files).filter(isImage) : [];
}

/** 粘贴事件：仅接管图片，文本粘贴仍交给 CodeMirror 默认处理。 */
function handlePasteImages(event: ClipboardEvent): boolean {
    if (!session.feature('note_images')) return false;
    const files = Array.from(event.clipboardData?.items ?? [])
        .filter((item) => item.type.startsWith('image/'))
        .map((item) => item.getAsFile())
        .filter(isImage);
    if (!files.length) return false;
    event.preventDefault();
    void uploadImages(files);
    return true;
}

/** 拖入事件：同样只接管图片文件。 */
function handleDropImages(event: DragEvent): boolean {
    if (!session.feature('note_images')) return false;
    const files = pickImageFiles(event.dataTransfer?.files);
    if (!files.length) return false;
    event.preventDefault();
    void uploadImages(files);
    return true;
}

async function uploadImages(files: File[]) {
    if (uploading.value) return;
    uploading.value = true;
    try {
        for (const file of files) {
            const form = new FormData();
            form.append('file', file);
            const result = await api.upload<{ markdown: string }>('/images', form);
            insertText(`\n${result.markdown}\n`);
        }
        toast.success(files.length > 1 ? `${files.length} 张图片已上传` : '图片已上传');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '图片上传失败');
    } finally {
        uploading.value = false;
    }
}

function scheduleSave() {
    window.clearTimeout(saveTimer);
    if (!loaded.value) return;
    saveState.value = 'dirty';
    saveTimer = window.setTimeout(() => {
        void save(true);
    }, 800);
}

async function save(silent = false) {
    if (!noteId.value || !loaded.value || overLimit.value) return;
    if (!content.value && !exists.value) {
        saveState.value = 'idle';
        return;
    }
    saveState.value = 'saving';
    try {
        const result = await api.put<SaveResult>(`/notes/${noteId.value}`, {
            content: content.value,
            tags: tags.value
                .split(',')
                .map((tag) => tag.trim())
                .filter(Boolean),
            folder: folder.value.trim()
        });
        exists.value = result.exists;
        isPublic.value = result.public;
        mtime.value = result.mtime;
        savedAt.value = Date.now() / 1000;
        saveState.value = 'saved';
        if (!silent) toast.success('已保存');
        if (!result.exists) {
            toast.info('内容为空，笔记已删除');
            router.replace('/notes');
        }
    } catch (error) {
        saveState.value = 'error';
        toast.error(error instanceof Error ? error.message : '保存失败');
    }
}

watch(content, () => {
    if (!loaded.value) return;
    scheduleSave();
});

watch([tags, folder], () => {
    if (!loaded.value) return;
    scheduleSave();
});

async function load(id: string) {
    loading.value = true;
    loaded.value = false;
    try {
        const detail = await api.get<NoteDetail>(`/notes/${id}`);
        noteId.value = detail.id;
        content.value = detail.content;
        tags.value = detail.tags.join(', ');
        folder.value = detail.folder;
        exists.value = detail.exists;
        pinned.value = detail.pinned;
        isPublic.value = detail.public;
        mtime.value = detail.mtime;
        saveState.value = 'idle';
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '加载笔记失败');
    } finally {
        loading.value = false;
        loaded.value = true;
    }
}

async function boot() {
    const raw = String(route.params.id || '');
    if (raw === 'new') {
        try {
            const created = await api.post<{ id: string }>('/notes');
            // 带上 from=new：地址换成了随机 id，但侧边栏仍要停在高亮的「新建笔记」上（见 App.vue 的 activeKey）
            await router.replace({ path: `/notes/${created.id}`, query: { from: 'new' } });
            await load(created.id);
        } catch (error) {
            toast.error(error instanceof Error ? error.message : '新建笔记失败');
            loading.value = false;
        }
        return;
    }
    await load(raw);
}

/** casket 的全屏状态由组件内部持有，宿主只能经它暴露的句柄读取/改写。 */
function casketFullScreen(): { fullScreen: boolean } | null {
    const handle = casketRef.value?.getCasketStar?.();
    return handle ?? null;
}

function onKeydown(event: KeyboardEvent) {
    const meta = event.ctrlKey || event.metaKey;
    if (meta && event.key.toLowerCase() === 's') {
        event.preventDefault();
        void save();
        return;
    }
    // 全屏态下 Esc 直接退出：组件自身没接管 Esc，不给出口的话只能去点工具栏那个小按钮
    if (event.key === 'Escape') {
        const handle = casketFullScreen();
        if (handle?.fullScreen) {
            handle.fullScreen = false;
            event.preventDefault();
        }
    }
}

/**
 * 编辑页要占用比常规正文更宽的画布（约半个视口，宽屏下才展开），
 * 而 `.page-container` 的宽度由全局 `--ui-content-width` 控制、供所有页面共用，
 * 所以只在本页挂载期间给容器挂一个标记类，离开即摘掉，其它页面布局不受影响。
 */
function markWideCanvas(on: boolean) {
    document.querySelector('.page-container')?.classList.toggle('is-note-editor', on);
}

async function onAttachmentPick(event: Event) {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    uploading.value = true;
    try {
        const form = new FormData();
        form.append('file', file);
        form.append('content', content.value);
        const result = await api.upload<{ markdown: string }>('/attachments', form);
        insertText(`\n${result.markdown}\n`);
        toast.success('附件已上传');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '附件上传失败');
    } finally {
        uploading.value = false;
    }
}

/** 公开页地址：服务端返回相对路径，拼上当前 origin 便于直接复制。 */
function publicUrl(path: string): string {
    return `${window.location.origin}${path}`;
}

/**
 * 公开 / 取消公开：
 * - 公开是不可撤销错觉的源头，打开前先确认（「任何人都能看」）；
 * - 开关本身是一次独立请求，与内容自动保存解耦（避免自动保存把开关状态覆盖掉）；
 * - 公开成功后立刻把链接复制进剪贴板，省掉「再点一次复制」。
 */
async function togglePublic() {
    if (publishing.value) return;
    if (!content.value) {
        toast.error('空笔记无法公开，请先保存内容');
        return;
    }
    if (!isPublic.value) {
        const ok = await confirm.confirm({
            title: '公开这篇笔记？',
            message: '公开后任何人（含未登录访客）都能通过链接阅读；取消公开立即失效。',
            confirmText: '公开'
        });
        if (!ok) return;
    }
    if (saveState.value !== 'saved') {
        await save(true);
    }
    publishing.value = true;
    try {
        const result = await api.post<{ public: boolean; url: string }>(
            `/notes/${noteId.value}/publish`,
            { public: !isPublic.value }
        );
        isPublic.value = result.public;
        if (result.public) {
            const url = publicUrl(result.url);
            const copied = await copyToClipboard(url);
            toast.success(copied ? '已公开，链接已复制' : `已公开：${url}`);
        } else {
            toast.success('已取消公开');
        }
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '操作失败');
    } finally {
        publishing.value = false;
    }
}

async function copyPublicLink() {
    const url = publicUrl(`/p/${session.username}/${noteId.value}`);
    const copied = await copyToClipboard(url);
    toast[copied ? 'success' : 'info'](copied ? '公开链接已复制' : `公开链接：${url}`);
}

async function createShare() {
    if (sharing.value) return;
    if (!content.value) {
        toast.error('空笔记无法分享');
        return;
    }
    if (saveState.value !== 'saved') {
        await save(true);
    }
    sharing.value = true;
    try {
        const share = await api.post<ShareRow>('/shares', { note_id: noteId.value, editable: false });
        const url = `${window.location.origin}/share/${share.token}`;
        const copied = await copyToClipboard(url);
        toast.success(copied ? '分享链接已复制' : `分享链接：${url}`);
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '创建分享失败');
    } finally {
        sharing.value = false;
    }
}

async function removeNote() {
    const ok = await confirm.confirm({
        title: '删除这篇笔记？',
        message: '内容与指向它的分享链接都会失效，且无法恢复。',
        confirmText: '删除',
        danger: true
    });
    if (!ok) return;
    try {
        await api.del(`/notes/${noteId.value}`);
        toast.success('已删除');
        router.replace('/notes');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '删除失败');
    }
}

onMounted(() => {
    markWideCanvas(true);
    window.addEventListener('keydown', onKeydown);
    void boot();
});

onBeforeUnmount(() => {
    markWideCanvas(false);
    window.removeEventListener('keydown', onKeydown);
    window.clearTimeout(saveTimer);
    if (saveState.value === 'dirty') {
        void save(true);
    }
});
</script>

<template>
    <div class="editor-page">
        <header class="editor-head">
            <div class="editor-head-left">
                <RouterLink class="btn btn-ghost btn-sm" to="/notes"><ArrowLeft :size="15" /> 返回</RouterLink>
                <div>
                    <p class="editor-id mono">{{ noteId || '…' }}</p>
                    <p class="editor-status" :class="`is-${saveState}`">
                        <Loader2 v-if="saveState === 'saving'" class="spin" :size="12" />
                        <Check v-else-if="saveState === 'saved'" :size="12" />
                        <CloudOff v-else-if="saveState === 'error'" :size="12" />
                        {{ statusText }}
                    </p>
                </div>
            </div>
            <div class="editor-head-right">
                <div class="segmented mode-switch">
                    <button
                        v-for="option in modeOptions"
                        :key="option.value"
                        type="button"
                        class="segment"
                        :class="{ 'is-active': mode === option.value }"
                        @click="mode = option.value"
                    >
                        {{ option.label }}
                    </button>
                </div>
                <button type="button" class="btn btn-sm" @click="fileInputRef?.click()" :disabled="uploading || !session.feature('note_attachments')">
                    <Paperclip :size="14" /> 附件
                </button>
                <button type="button" class="btn btn-sm" @click="save()">
                    <Save :size="14" /> 保存
                </button>
                <template v-if="session.feature('public_notes')">
                    <button
                        type="button"
                        class="btn btn-sm"
                        :class="{ 'btn-primary': isPublic }"
                        :disabled="publishing"
                        :title="isPublic ? '点击取消公开' : '公开后任何人（含未登录访客）都能通过链接阅读'"
                        @click="togglePublic"
                    >
                        <Globe :size="14" /> {{ isPublic ? '已公开' : '公开' }}
                    </button>
                    <button v-if="isPublic" type="button" class="btn btn-sm" @click="copyPublicLink">
                        <Link2 :size="14" /> 链接
                    </button>
                </template>
                <button
                    v-if="session.feature('share_links')"
                    type="button"
                    class="btn btn-sm btn-primary"
                    :disabled="sharing"
                    @click="createShare"
                >
                    <Share2 :size="14" /> 分享
                </button>
                <button type="button" class="icon-ghost" title="删除" aria-label="删除" @click="removeNote">
                    <Trash2 :size="16" />
                </button>
            </div>
        </header>

        <div class="editor-meta">
            <label v-if="session.feature('note_tags')" class="meta-field">
                <span class="meta-label">标签</span>
                <input v-model="tags" class="input meta-input" placeholder="逗号分隔，如：读书, 待办" />
            </label>
            <label v-if="session.feature('note_folders')" class="meta-field">
                <span class="meta-label">文件夹</span>
                <input v-model="folder" class="input meta-input" placeholder="未归类" />
            </label>
            <span v-if="pinned" class="tag">已置顶</span>
            <span v-if="isPublic" class="tag"><Globe :size="11" /> 任何持链接者均可阅读</span>
            <span v-if="uploading" class="tag"><Loader2 class="spin" :size="12" /> 上传中</span>
        </div>

        <div v-if="overLimit" class="panel-muted limit-warn">
            内容已超过 {{ Math.round(maxBytes / 1024) }} KB 上限，当前保存会被拒绝。
        </div>

        <!--
          同一个 casket-star 实例承载「编辑 + 预览」：
          三个按钮只是把它内部的 showEditor / showViewer 摆到对应组合，
          预览区因此与编辑器共享同一份 Markdown 管线、同一套排版与主题变量。
        -->
        <div class="editor-body">
            <CasketStar
                ref="casketRef"
                v-model="content"
                class="note-casket"
                :show-editor="mode !== 'preview'"
                :show-viewer="mode !== 'edit'"
                :disabled="loading || mode === 'preview'"
                :responsive="false"
                :lang="zhCN"
                :plugins="casketPlugins"
                hide-footer
                height="auto"
            />
        </div>

        <footer class="editor-foot">
            <span>{{ lines }} 行 · {{ words }} 字 · {{ formatSize(bytes) }} / {{ Math.round(maxBytes / 1024) }} KB</span>
            <span class="muted">{{ mtime ? `最后修改 ${formatRelative(mtime)}` : '尚未保存到服务器' }}</span>
        </footer>

        <input ref="fileInputRef" type="file" class="visually-hidden" @change="onAttachmentPick" />
    </div>
</template>

<style scoped>
.editor-page {
    display: flex;
    flex-direction: column;
    gap: 10px;
    min-height: calc(100dvh - 180px);
}

.editor-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
}

.editor-head-left {
    display: flex;
    align-items: center;
    gap: 10px;
}

.editor-id {
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ui-text-color);
    max-width: 260px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.editor-status {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
}

.editor-status.is-saved {
    color: var(--ui-success-color, #1a7f37);
}

.editor-status.is-error {
    color: var(--ui-error-color, #c02b2b);
}

.editor-head-right {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
}

.mode-switch {
    width: auto;
}

.mode-switch .segment {
    padding: 5px 12px;
}

.editor-meta {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
}

.meta-field {
    display: inline-flex;
    align-items: center;
    gap: 6px;
}

.meta-label {
    font-size: 12px;
    color: var(--ui-muted-text-color);
    white-space: nowrap;
}

.meta-input {
    width: 190px;
    padding: 6px 10px;
    font-size: 12.5px;
}

.limit-warn {
    color: var(--ui-error-color);
    font-size: 12.5px;
}

/* 编辑器容器：给定高度，casket 内部再按 编辑区 / 预览区 自行分栏 */
.editor-body {
    flex: 1 1 auto;
    display: flex;
    min-height: 420px;
}

.note-casket {
    flex: 1 1 auto;
    min-width: 0;
    min-height: 420px;
    height: calc(100dvh - 300px);
}

.editor-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
}

.spin {
    animation: spin 0.9s linear infinite;
}

@keyframes spin {
    to {
        transform: rotate(360deg);
    }
}

@media (max-width: 640px) {
    .editor-head-right .btn span {
        display: none;
    }

    .meta-input {
        width: 150px;
    }
}
</style>

<!--
  casket-star 主题适配（非 scoped）：
  1. 主题包自带黄色配色与 2px 粗边框，这里把 casket 的调色令牌统一映射到本站的
     --ui-* 设计令牌，亮/暗色切换与换肤都能自动跟随；弹窗经 teleport 挂到 body，
     因此变量选择器不加 .editor-page 前缀（全站仅此一处使用 casket）。
  2. 预览区（.cs-viewer > .lfe-marked）的正文排版复用 styles/markdown.css 里
     `.markdown-body` 那一套规则（该文件已把选择器扩成 :is(.markdown-body, .lfe-marked)），
     这样预览不再是浏览器默认样式的“白框”。
  3. 提升/降低标题级别两个按钮共用 faHeading 图标，仅靠图标无法区分方向，
     这里用 data-tool 钩子在右下角补一个 ▲ / ▼ 角标。
-->
<style>
/*
 * 编辑页的默认画布放宽到约半个视口。
 * `.page-container` 是所有页面共用的（max-width 取 --ui-content-width，默认 920px），
 * 这里只在本页挂载期间用 `.is-note-editor` 覆盖（见 markWideCanvas），
 * 并且用 max() 兜底：小窗口下不会比原来更窄，只有宽屏才真正展开到半个屏幕。
 */
.page-container.is-note-editor {
    max-width: max(920px, 50vw);
}

.casket {
    --casket-color: var(--ui-primary-color);
    --casket-color-l1: color-mix(in srgb, var(--ui-primary-color) 18%, transparent);
    --casket-color-l2: color-mix(in srgb, var(--ui-primary-color) 6%, var(--ui-card-color));
    --casket-color-d1: var(--ui-border-color);
    --casket-color-d2: var(--ui-muted-text-color);
    --casket-tl-color: var(--ui-text-color);
    --casket-sp-color: var(--ui-border-color);
    --casket-bg-color: var(--ui-card-color);

    color: var(--ui-text-color);
    font-family: inherit;
}

/*
 * 帮助文档等 casket 弹窗走 <teleport to="body">，挂在 body 下，主题里只给了 z-index: 100。
 * 编辑器全屏是 1180，所以「全屏里点右上角 ?」时弹窗会被编辑器整个盖住（只剩半透明遮罩）。
 * 抬到 1300：高于全屏编辑器，仍低于站点自己的弹窗 1400，不抢确认框/主题面板的层级。
 */
.casket .cs-dialog-container {
    z-index: 1300;
}

.editor-page .casket.cs-main {
    display: flex;
    flex-direction: column;
    height: 100%;
    overflow: hidden;
    background: var(--ui-card-color);
    border: 1px solid var(--ui-border-color);
    border-radius: var(--ui-card-radius, 12px);
}

/*
 * 全屏（工具栏最右侧按钮）。
 * casket 主题把 `.cs-full-screen` 写成 `position: fixed; inset: 0; height: 100vh`，
 * 但它的 z-index 只有 50，低于站点外壳（顶栏 1050 / 侧栏 1100 / 抽屉 1200），
 * 于是「进了全屏，导航栏还压在上面」。这里：
 * - `inset: 0` + `height: auto`：真正铺满视口（高度交回 flex，cs-content 自己撑开）；
 * - `z-index: 1180`：盖住顶栏、侧栏、侧栏遮罩，但仍低于抽屉 1200、
 *   toast 1210、弹窗 1400，全屏里弹 toast / 确认框不会被埋掉；
 * - 去掉圆角与外边距：全屏时它就是视口本身。
 * 退出靠工具栏的全屏按钮或 Esc（见 onKeydown）。
 */
.editor-page .casket.cs-main.cs-full-screen {
    position: fixed;
    inset: 0;
    height: auto !important;
    max-height: 100dvh;
    z-index: 1180;
    border: 0;
    border-radius: 0;
}

/*
 * 全屏期间锁住背后页面的滚动：否则视口右侧那条 12px 滚动条会把「整屏」挖掉一块，
 * 编辑器看起来没有铺满。只锁滚动，不改文档尺寸，退出后浏览位置原样保留。
 */
html:has(.casket.cs-main.cs-full-screen) {
    overflow: hidden;
}

.editor-page .casket.cs-main.cs-full-screen .cs-content {
    height: auto !important;
    flex: 1 1 auto;
    min-height: 0;
}

.editor-page .casket.cs-main.cs-full-screen .cs-editor,
.editor-page .casket.cs-main.cs-full-screen .cs-viewer {
    min-height: 0;
}

.editor-page .casket.cs-main.cs-full-screen .cs-editor .cm-editor {
    height: 100%;
}

.editor-page .casket.cs-main.cs-full-screen .cs-editor .cm-scroller {
    overflow: auto;
}

/*
 * 分栏态全屏时，把编辑区从默认的 50% 拉到 62%：
 * 全屏本来就是「专注写」的场景，预览退成参考条即可；只改视觉比例，
 * 不碰 showEditor / showViewer，预览内容与编辑内容仍然一一对应。
 */
.editor-page .casket.cs-main.cs-full-screen .cs-editor.cs-zone-half {
    width: 62%;
}

.editor-page .casket.cs-main.cs-full-screen .cs-viewer.cs-zone-half {
    width: 38%;
}

/* 全屏时给正文更多呼吸空间：字号、行距、左右留白都比常规态宽松一档 */
.editor-page .casket.cs-main.cs-full-screen .cs-editor {
    font-size: 19px;
}

.editor-page .casket.cs-main.cs-full-screen .cs-editor .cm-content {
    padding: 18px 26px 80px;
}

.editor-page .casket.cs-main.cs-full-screen .cs-editor .cm-line {
    line-height: 1.85;
}

.editor-page .casket .cs-header {
    border-bottom: 1px solid var(--ui-border-color);
    border-radius: 0;
    background: var(--ui-card-color);
}

.editor-page .casket .cs-content {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
}

.editor-page .casket .cs-editor,
.editor-page .casket .cs-viewer {
    min-height: 0;
    background: var(--ui-card-color);
}

/*
 * CodeMirror 自带一套 &light 的灰底（.cm-gutters #f5f5f5、.cm-activeLine #cceeff44 等），
 * 落在这个白卡片里会像“另一个底色”。这里把编辑器内部各层底色统一清空，
 * 只保留由站点令牌决定的选区色与分栏细线。
 */
.editor-page .casket .cs-editor * {
    background-image: none !important;
}

.editor-page .casket .cs-editor .cm-editor,
.editor-page .casket .cs-editor .cm-scroller,
.editor-page .casket .cs-editor .cm-content,
.editor-page .casket .cs-editor .cm-lines,
.editor-page .casket .cs-editor .cm-line,
.editor-page .casket .cs-editor .cm-layer,
.editor-page .casket .cs-editor .cm-gutters {
    background-color: transparent !important;
}

.editor-page .casket .cm-gutters {
    border-right: 1px solid color-mix(in srgb, var(--ui-text-color) 8%, transparent);
    color: var(--ui-muted-text-color);
}

/* 分栏中缝改用设计令牌色 */
.editor-page .casket .cs-editor.cs-midline {
    border-right: 1px solid var(--ui-border-color);
}

.editor-page .casket .cs-viewer {
    padding: 0;
}

.editor-page .casket .cs-viewer .lfe-marked {
    padding: 14px 18px 24px;
}

.editor-page .casket .cs-toolbar-tool {
    color: var(--ui-text-color);
}

.editor-page .casket .cs-toolbar-tool:hover,
.editor-page .casket .cs-toolbar-tool.active {
    background: color-mix(in srgb, var(--ui-text-color) 8%, transparent);
}

.editor-page .casket .cs-toolbar-group:not(:last-child) {
    border-right-color: var(--ui-border-color);
}

.editor-page .casket .cs-tooltip {
    background: var(--ui-text-color);
    color: var(--ui-card-color);
}

.editor-page .casket .cs-editor {
    font-size: 13.5px;
}

/* 标题级别升降：图标是同一个 faHeading，方向靠右下角 ▲ / ▼ 角标表达 */
.editor-page .casket .cs-toolbar-tool[data-tool='increase-level'] .cs-icon,
.editor-page .casket .cs-toolbar-tool[data-tool='decrease-level'] .cs-icon {
    width: 15px;
    height: 15px;
    transform: translate(-1px, -1px);
}

.editor-page .casket .cs-toolbar-tool[data-tool='increase-level']::after,
.editor-page .casket .cs-toolbar-tool[data-tool='decrease-level']::after {
    content: '';
    position: absolute;
    right: 2px;
    bottom: 3px;
    width: 0;
    height: 0;
    border-left: 3.5px solid transparent;
    border-right: 3.5px solid transparent;
}

.editor-page .casket .cs-toolbar-tool[data-tool='increase-level']::after {
    border-bottom: 5px solid var(--ui-text-color);
}

.editor-page .casket .cs-toolbar-tool[data-tool='decrease-level']::after {
    border-top: 5px solid var(--ui-text-color);
}

/* 主题固定写死 .cs-editor{font-size:large}，CodeMirror 也需显式跟随亮/暗色 */
.editor-page .casket .cm-editor {
    background: transparent;
    color: var(--ui-text-color);
}

.editor-page .casket .cm-content {
    padding: 12px 14px;
    color: var(--ui-text-color);
    caret-color: var(--ui-primary-color);
    font-family: var(--ui-font-family-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
    font-size: 13px;
    line-height: 1.7;
}

.editor-page .casket .cm-line {
    padding: 0;
}

.editor-page .casket .cm-scroller {
    font-family: inherit;
}

.editor-page .casket .cm-placeholder {
    color: var(--ui-muted-text-color);
    font-style: normal;
}

.editor-page .casket .cm-selectionBackground,
.editor-page .casket .cm-editor.cm-focused .cm-selectionBackground {
    background: color-mix(in srgb, var(--ui-primary-color) 22%, transparent) !important;
}
</style>
