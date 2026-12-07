<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import { ArrowRight, BookMarked, FileText, FolderOpen, Globe, Plus, Share2, Tags } from 'lucide-vue-next';

import NoteRow from '@/components/NoteRow.vue';
import { api, type Overview } from '@/api/client';
import { formatSize } from '@/lib/format';
import { useSessionStore } from '@/stores/session';
import { useToast } from '@/composables/useToast';

const session = useSessionStore();
const router = useRouter();
const toast = useToast();

const data = ref<Overview | null>(null);
const loading = ref(true);

const greeting = computed(() => {
    const hour = new Date().getHours();
    if (hour < 6) return '夜深了';
    if (hour < 11) return '早上好';
    if (hour < 14) return '中午好';
    if (hour < 18) return '下午好';
    return '晚上好';
});

const stats = computed(() => [
    { label: '笔记', value: data.value?.note_count ?? 0, icon: FileText },
    { label: '置顶', value: data.value?.pinned_count ?? 0, icon: ArrowRight },
    { label: '标签', value: data.value?.tags_count ?? 0, icon: Tags },
    { label: '文件夹', value: data.value?.folders_count ?? 0, icon: FolderOpen }
]);

const quickActions = computed(() =>
    [
        { label: '新建笔记', desc: '立刻开始记录', to: '/notes/new', icon: Plus, show: true },
        { label: '我的笔记', desc: '浏览全部剪贴板', to: '/notes', icon: FileText, show: true },
        {
            label: '分享管理',
            desc: '查看已创建的分享链接',
            to: '/shares',
            icon: Share2,
            show: session.feature('share_links')
        },
        {
            label: '公开笔记',
            desc: '浏览作者主动公开的笔记',
            to: '/explore',
            icon: Globe,
            show: session.feature('public_notes')
        },
        {
            label: '犇犇动态',
            desc: '看看大家在聊什么',
            to: '/benben',
            icon: BookMarked,
            show: session.feature('benben')
        }
    ].filter((item) => item.show)
);

/** 近 12 周热力图：列=周，行=星期，颜色深浅表示当天新建/更新的笔记数。 */
const heatmap = computed(() => {
    const counts = data.value?.heatmap || {};
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const cells: { date: string; count: number; level: number; label: string }[] = [];
    const start = new Date(today);
    start.setDate(start.getDate() - 83);
    // 对齐到周一，保证每列 7 行完整
    const offset = (start.getDay() + 6) % 7;
    start.setDate(start.getDate() - offset);

    for (let i = 0; i < 84; i += 1) {
        const day = new Date(start);
        day.setDate(start.getDate() + i);
        const key = `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(
            day.getDate()
        ).padStart(2, '0')}`;
        const count = counts[key] || 0;
        const level = count === 0 ? 0 : count < 2 ? 1 : count < 4 ? 2 : count < 7 ? 3 : 4;
        cells.push({ date: key, count, level, label: `${key} · ${count} 篇` });
    }
    return cells;
});

async function load() {
    loading.value = true;
    try {
        data.value = await api.get<Overview>('/overview');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '加载工作台失败');
    } finally {
        loading.value = false;
    }
}

function openNote(id: string) {
    router.push(`/notes/${id}`);
}

onMounted(load);
</script>

<template>
    <div class="stack">
        <header class="hero">
            <img
                v-if="session.user?.avatar"
                class="avatar hero-avatar"
                :src="session.user.avatar"
                alt=""
                width="52"
                height="52"
                referrerpolicy="no-referrer"
            />
            <div class="hero-text">
                <p class="hero-greeting">{{ greeting }}，{{ session.username }}</p>
                <h1 class="hero-title">今天想记点什么？</h1>
                <p class="hero-sub">
                    共 {{ data?.note_count ?? 0 }} 篇笔记 · 占用 {{ formatSize(data?.total_size ?? 0) }}
                </p>
            </div>
            <div class="hero-actions">
                <RouterLink class="btn btn-primary" to="/notes/new"><Plus :size="16" /> 新建笔记</RouterLink>
            </div>
        </header>

        <section class="stat-grid">
            <div v-for="item in stats" :key="item.label" class="stat-card">
                <span class="stat-icon"><component :is="item.icon" :size="15" /></span>
                <span class="stat-value">{{ loading ? '—' : item.value }}</span>
                <span class="stat-label">{{ item.label }}</span>
            </div>
        </section>

        <section class="two-col">
            <div class="card">
                <div class="card-head">
                    <div>
                        <h2 class="card-title">最近修改</h2>
                        <p class="card-subtitle">按保存时间倒序</p>
                    </div>
                    <RouterLink class="small" to="/notes">全部 <ArrowRight :size="13" /></RouterLink>
                </div>

                <div v-if="loading" class="stack">
                    <div class="skeleton skeleton-row"></div>
                    <div class="skeleton skeleton-row"></div>
                    <div class="skeleton skeleton-row"></div>
                </div>
                <div v-else-if="!data || data.recent.length === 0" class="empty-state">
                    <FileText :size="26" />
                    <p class="empty-title">还没有笔记</p>
                    <p class="empty-hint">新建一篇，内容会自动保存到你的账号下</p>
                    <RouterLink class="btn btn-sm btn-primary" to="/notes/new">开始写</RouterLink>
                </div>
                <div v-else class="stack-tight">
                    <NoteRow
                        v-for="note in data.recent"
                        :key="note.id"
                        :note="note"
                        compact
                        @open="openNote"
                    />
                </div>
            </div>

            <div class="card">
                <div class="card-head">
                    <div>
                        <h2 class="card-title">更新热力图</h2>
                        <p class="card-subtitle">近 12 周有更新的日期</p>
                    </div>
                </div>
                <div class="heatmap">
                    <div
                        v-for="cell in heatmap"
                        :key="cell.date"
                        class="heat-cell"
                        :class="`level-${cell.level}`"
                        :title="cell.label"
                    ></div>
                </div>
                <div class="heat-legend">
                    <span class="small muted">少</span>
                    <i class="heat-cell level-0"></i>
                    <i class="heat-cell level-1"></i>
                    <i class="heat-cell level-2"></i>
                    <i class="heat-cell level-3"></i>
                    <i class="heat-cell level-4"></i>
                    <span class="small muted">多</span>
                </div>
            </div>
        </section>

        <section>
            <div class="quick-grid">
                <RouterLink
                    v-for="action in quickActions"
                    :key="action.to"
                    class="quick-card card card-hoverable"
                    :to="action.to"
                >
                    <span class="quick-icon"><component :is="action.icon" :size="16" /></span>
                    <span class="quick-body">
                        <span class="quick-title">{{ action.label }}</span>
                        <span class="quick-desc">{{ action.desc }}</span>
                    </span>
                    <ArrowRight class="quick-arrow" :size="14" />
                </RouterLink>
            </div>
        </section>
    </div>
</template>

<style scoped>
.hero {
    display: flex;
    align-items: center;
    gap: 14px;
    flex-wrap: wrap;
    padding: 4px 2px 2px;
}

.hero-avatar {
    width: 52px;
    height: 52px;
    border-radius: 14px;
}

.hero-text {
    flex: 1;
    min-width: 200px;
}

.hero-greeting {
    font-size: 12.5px;
    color: var(--ui-muted-text-color);
}

.hero-title {
    font-size: 23px;
    margin-top: 2px;
}

.hero-sub {
    margin-top: 4px;
    font-size: 12.5px;
    color: var(--ui-muted-text-color);
}

.stat-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: 10px;
}

.stat-card {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 14px 16px;
    border-radius: var(--ui-card-radius, 12px);
    background: var(--ui-card-color);
    border: 1px solid var(--ui-border-color);
    box-shadow: var(--ui-card-shadow, none);
}

.stat-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 28px;
    height: 28px;
    border-radius: 8px;
    background: color-mix(in srgb, var(--ui-primary-color) 10%, transparent);
    color: var(--ui-primary-color);
}

.stat-value {
    font-size: 20px;
    font-weight: 650;
    letter-spacing: -0.02em;
}

.stat-label {
    font-size: 12px;
    color: var(--ui-muted-text-color);
    margin-left: auto;
}

.two-col {
    display: grid;
    grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
    gap: 14px;
}

.stack-tight {
    display: flex;
    flex-direction: column;
}

.heatmap {
    display: grid;
    grid-template-rows: repeat(7, 20px);
    grid-auto-flow: column;
    grid-auto-columns: 20px;
    gap: 6px;
    overflow-x: auto;
    padding: 4px 2px 8px;
}

.heat-cell {
    width: 20px;
    height: 20px;
    border-radius: 5px;
    background: color-mix(in srgb, var(--ui-text-color) 7%, transparent);
}

.heat-cell.level-1 {
    background: color-mix(in srgb, var(--ui-primary-color) 26%, transparent);
}

.heat-cell.level-2 {
    background: color-mix(in srgb, var(--ui-primary-color) 45%, transparent);
}

.heat-cell.level-3 {
    background: color-mix(in srgb, var(--ui-primary-color) 68%, transparent);
}

.heat-cell.level-4 {
    background: var(--ui-primary-color);
}

.heat-legend {
    display: flex;
    align-items: center;
    gap: 4px;
    margin-top: 6px;
}

.heat-legend .heat-cell {
    display: inline-block;
}

.quick-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 10px;
}

.quick-card {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 14px 16px;
    color: var(--ui-text-color);
}

.quick-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 34px;
    height: 34px;
    border-radius: 9px;
    background: var(--ui-panel-color, rgba(15, 23, 42, 0.05));
    color: var(--ui-primary-color);
}

.quick-body {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
}

.quick-title {
    font-size: 13.5px;
    font-weight: 600;
}

.quick-desc {
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
}

.quick-arrow {
    color: var(--ui-muted-text-color);
}

@media (max-width: 900px) {
    .two-col {
        grid-template-columns: 1fr;
    }
}
</style>
