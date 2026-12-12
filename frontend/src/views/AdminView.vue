<script setup lang="ts">
/**
 * 管理后台：功能开关 / 站点概览 / 用户目录 / 全站通知。
 *
 * 与旧版 `/admin/features` 行为一致：保存后立即生效（服务端写存储并清页面缓存），
 * 非管理员由路由守卫挡在 404（服务端同样返回 404，双重防线）。
 * 开关状态先写进本地草稿，点「保存更改」才提交，避免每次点击都打接口。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
    Activity,
    AlertCircle,
    Anchor,
    BookOpen,
    Circle,
    Code,
    FileDown,
    Folder,
    GitBranch,
    Globe,
    IdCard,
    Image as ImageIcon,
    LayoutGrid,
    Link2,
    ListChecks,
    Mail,
    Megaphone,
    MessageCircle,
    MessageSquare,
    MessagesSquare,
    Monitor,
    Paperclip,
    Pin,
    Save,
    Search,
    Share2,
    Shield,
    Sigma,
    Smartphone,
    StickyNote,
    Tag,
    User,
    UserPlus,
    Users
} from 'lucide-vue-next';

import {
    api,
    type AdminFeature,
    type AdminFeatureGroup,
    type AdminFeatures,
    type AdminNoticesPage,
    type AdminOverview,
    type AdminUserPage
} from '@/api/client';
import { useSessionStore } from '@/stores/session';
import { useToast } from '@/composables/useToast';

type Tab = 'features' | 'overview' | 'users' | 'notices';

const TABS: Tab[] = ['features', 'overview', 'users', 'notices'];

const session = useSessionStore();
const toast = useToast();
const route = useRoute();
const router = useRouter();

function normalizeTab(value: unknown): Tab {
    return TABS.includes(value as Tab) ? (value as Tab) : 'features';
}

/** 面板可用 `?tab=overview|users|notices` 深链，刷新后保持当前位置 */
const tab = ref<Tab>(normalizeTab(route.query.tab));
const loading = ref(false);
const saving = ref(false);
const filter = ref('');

const features = ref<AdminFeatures | null>(null);
const overview = ref<AdminOverview | null>(null);
const users = ref<AdminUserPage | null>(null);

// 全站通知：仅超级管理员可见的发布 / 撤回面板
const notices = ref<AdminNoticesPage | null>(null);
const noticeTitle = ref('');
const noticeBody = ref('');
const noticeUrl = ref('');
const publishing = ref(false);
const withdrawingId = ref('');

/** key -> 待保存值（初始化自服务端，保存成功后与响应同步） */
const draft = reactive<Record<string, boolean>>({});

/** FontAwesome 类名 → lucide 组件；未收录的落到圆点，不影响功能 */
const ICONS: Record<string, unknown> = {
    'fa-globe': Globe,
    'fa-share-nodes': Share2,
    'fa-link': Link2,
    'fa-tags': Tag,
    'fa-folder': Folder,
    'fa-thumbtack': Pin,
    'fa-file-export': FileDown,
    'fa-desktop': Monitor,
    'fa-anchor': Anchor,
    'fa-circle-exclamation': AlertCircle,
    'fa-square-root-variable': Sigma,
    'fa-code': Code,
    'fa-image': ImageIcon,
    'fa-paperclip': Paperclip,
    'fa-sticky-note': StickyNote,
    'fa-comments': MessagesSquare,
    'fa-book': BookOpen,
    'fa-user-plus': UserPlus,
    'fa-user': User,
    'fa-users': Users,
    'fa-cloud-arrow-up': Monitor,
    'fa-code-branch': GitBranch,
    'fa-comment': MessageCircle,
    'fa-comment-dots': MessageSquare,
    'fa-id-card': IdCard,
    'fa-shield-halved': Shield,
    'fa-envelope': Mail,
    'fa-mobile-screen': Smartphone
};

function iconOf(feature: AdminFeature) {
    return ICONS[feature.icon] || Circle;
}

function syncDraft(data: AdminFeatures) {
    for (const group of data.groups) {
        for (const feature of group.features) {
            draft[feature.key] = feature.enabled;
        }
    }
}

/** 与上次保存/加载的结果相比有变化的键 */
const changedKeys = computed(() => {
    if (!features.value) return [] as string[];
    const out: string[] = [];
    for (const group of features.value.groups) {
        for (const feature of group.features) {
            if ((draft[feature.key] ?? feature.enabled) !== feature.enabled) {
                out.push(feature.key);
            }
        }
    }
    return out;
});

const dirty = computed(() => changedKeys.value.length > 0);

const enabledCount = computed(() => {
    if (!features.value) return 0;
    let n = 0;
    for (const group of features.value.groups) {
        for (const feature of group.features) {
            if (draft[feature.key] ?? feature.enabled) n += 1;
        }
    }
    return n;
});

/** 按关键字过滤功能项；整组无命中时该组隐藏 */
const visibleGroups = computed<AdminFeatureGroup[]>(() => {
    const list = features.value?.groups ?? [];
    const needle = filter.value.trim().toLowerCase();
    if (!needle) return list;
    return list
        .map((group) => ({
            ...group,
            features: group.features.filter(
                (f) =>
                    f.label.toLowerCase().includes(needle) ||
                    f.key.toLowerCase().includes(needle)
            )
        }))
        .filter((group) => group.features.length > 0);
});

const userQuery = ref('');
const userPage = ref(1);

const statCards = computed(() => {
    const s = overview.value?.stats;
    if (!s) return [];
    return [
        { label: '用户', value: s.users, hint: '已注册账号' },
        { label: '笔记总数', value: s.notes_total, hint: `公开 ${s.public_notes} · 私有 ${s.private_notes}` },
        { label: '占用空间', value: s.public_size_text, hint: `私有 ${s.private_size_text}` },
        { label: '犇犇动态', value: s.benben_posts, hint: '累计发布条数' },
        { label: '已启用功能', value: `${overview.value?.features.enabled ?? 0}/${overview.value?.features.total ?? 0}`, hint: '由功能开关控制' }
    ];
});

async function loadFeatures() {
    const data = await api.get<AdminFeatures>('/admin/features');
    features.value = data;
    syncDraft(data);
}

async function loadOverview() {
    overview.value = await api.get<AdminOverview>('/admin/overview');
}

async function loadUsers(page = 1) {
    const data = await api.get<AdminUserPage>('/admin/users', {
        q: userQuery.value.trim(),
        page,
        per_page: 20
    });
    users.value = data;
    userPage.value = data.page;
}

async function loadNotices() {
    notices.value = await api.get<AdminNoticesPage>('/admin/notices');
}

async function publishNotice() {
    if (publishing.value || !noticeTitle.value.trim()) return;
    publishing.value = true;
    try {
        await api.post('/admin/notices', {
            title: noticeTitle.value.trim(),
            body: noticeBody.value.trim(),
            url: noticeUrl.value.trim()
        });
        noticeTitle.value = '';
        noticeBody.value = '';
        noticeUrl.value = '';
        await loadNotices();
        // 管理员本人也会收到该公告，刷新侧栏红点
        window.dispatchEvent(new Event('notifications-changed'));
        toast.success('全站通知已发布');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '发布失败');
    } finally {
        publishing.value = false;
    }
}

async function withdrawNotice(id: string) {
    if (withdrawingId.value) return;
    withdrawingId.value = id;
    try {
        await api.post(`/admin/notices/${encodeURIComponent(id)}/withdraw`);
        await loadNotices();
        window.dispatchEvent(new Event('notifications-changed'));
        toast.success('通知已撤回，用户端不再展示');
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '撤回失败');
    } finally {
        withdrawingId.value = '';
    }
}

async function initialLoad() {
    loading.value = true;
    try {
        await Promise.all([loadFeatures(), loadOverview(), loadUsers(1)]);
        if (tab.value === 'notices') await loadNotices();
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '加载管理数据失败');
    } finally {
        loading.value = false;
    }
}

function toggle(feature: AdminFeature) {
    draft[feature.key] = !(draft[feature.key] ?? feature.enabled);
}

function resetDraft() {
    if (features.value) syncDraft(features.value);
}

async function save() {
    if (!dirty.value || saving.value) return;
    const flags: Record<string, boolean> = {};
    for (const key of changedKeys.value) flags[key] = Boolean(draft[key]);

    saving.value = true;
    try {
        const data = await api.put<AdminFeatures>('/admin/features', { flags });
        features.value = data;
        syncDraft(data);
        toast.success(`已保存 ${data.changed?.length ?? 0} 项开关，立即生效`);
        // 功能开关影响侧栏与各页入口，刷新会话里的 features
        await session.refresh();
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '保存失败');
    } finally {
        saving.value = false;
    }
}

function switchTab(next: Tab) {
    tab.value = next;
    if (normalizeTab(route.query.tab) !== next) {
        void router.replace({ query: { ...route.query, tab: next } });
    }
    if (next === 'overview' && !overview.value) void loadOverview();
    if (next === 'users' && !users.value) void loadUsers(1);
    if (next === 'notices' && !notices.value) void loadNotices();
}

watch(
    () => route.query.tab,
    (value) => {
        const next = normalizeTab(value);
        if (next !== tab.value) {
            tab.value = next;
            if (next === 'overview' && !overview.value) void loadOverview();
            if (next === 'users' && !users.value) void loadUsers(1);
            if (next === 'notices' && !notices.value) void loadNotices();
        }
    }
);

function searchUsers() {
    void loadUsers(1);
}

function gotoPage(page: number) {
    if (!users.value) return;
    if (page < 1 || page > users.value.pages || page === users.value.page) return;
    void loadUsers(page);
}

onMounted(initialLoad);
</script>

<template>
    <div class="stack">
        <header class="page-head">
            <div>
                <h1 class="page-title">管理后台</h1>
                <p class="page-sub">
                    功能开关、站点概览、用户目录与全站通知 · 当前超级管理员
                    <strong>{{ session.username }}</strong>
                </p>
            </div>
            <div class="page-actions">
                <button
                    v-if="tab === 'features'"
                    type="button"
                    class="btn btn-primary"
                    :disabled="!dirty || saving"
                    @click="save"
                >
                    <Save :size="15" />
                    {{ saving ? '保存中…' : dirty ? `保存更改（${changedKeys.length}）` : '已保存' }}
                </button>
            </div>
        </header>

        <div class="segmented admin-tabs">
            <button
                type="button"
                class="segment"
                :class="{ 'is-active': tab === 'features' }"
                @click="switchTab('features')"
            >
                <ListChecks :size="14" /> 功能开关
            </button>
            <button
                type="button"
                class="segment"
                :class="{ 'is-active': tab === 'overview' }"
                @click="switchTab('overview')"
            >
                <LayoutGrid :size="14" /> 站点概览
            </button>
            <button
                type="button"
                class="segment"
                :class="{ 'is-active': tab === 'users' }"
                @click="switchTab('users')"
            >
                <Users :size="14" /> 用户目录
            </button>
            <button
                type="button"
                class="segment"
                :class="{ 'is-active': tab === 'notices' }"
                @click="switchTab('notices')"
            >
                <Megaphone :size="14" /> 全站通知
            </button>
        </div>

        <!-- 功能开关 -->
        <template v-if="tab === 'features'">
            <section class="card">
                <div class="card-head">
                    <div>
                        <h2 class="card-title">功能状态</h2>
                        <p class="card-subtitle">
                            共 {{ features?.total ?? 0 }} 项，已启用 {{ enabledCount }} 项；保存后立即生效
                        </p>
                    </div>
                    <div class="row" style="gap: 8px">
                        <div class="admin-search">
                            <Search :size="14" class="admin-search-icon" />
                            <input v-model="filter" class="input" type="search" placeholder="搜索功能" />
                        </div>
                        <button type="button" class="btn btn-sm btn-ghost" :disabled="!dirty" @click="resetDraft">
                            撤销改动
                        </button>
                    </div>
                </div>

                <p v-if="loading" class="empty-hint">加载中…</p>
                <p v-else-if="!visibleGroups.length" class="empty-hint">没有匹配的功能</p>

                <div v-for="group in visibleGroups" :key="group.id" class="ff-group">
                    <div class="ff-group-head">
                        <span class="ff-group-name">{{ group.label }}</span>
                        <span class="ff-group-stat">
                            {{ group.features.filter((f) => draft[f.key] ?? f.enabled).length }}/{{ group.features.length }}
                        </span>
                    </div>
                    <div class="ff-list">
                        <div
                            v-for="feature in group.features"
                            :key="feature.key"
                            class="ff-row"
                            :class="{ 'is-pending': !feature.implemented }"
                        >
                            <component :is="iconOf(feature)" :size="15" class="ff-icon" />
                            <span class="ff-name">
                                {{ feature.label }}
                                <span v-if="!feature.implemented" class="ff-badge" title="v2.0 尚未提供该功能的页面入口">
                                    本版本未接入
                                </span>
                                <span v-if="feature.hint" class="ff-hint">{{ feature.hint }}</span>
                            </span>
                            <button
                                type="button"
                                class="switch"
                                role="switch"
                                :aria-checked="Boolean(draft[feature.key] ?? feature.enabled)"
                                :aria-label="feature.label"
                                :class="{ 'is-on': draft[feature.key] ?? feature.enabled }"
                                @click="toggle(feature)"
                            >
                                <span class="switch-thumb"></span>
                            </button>
                        </div>
                    </div>
                </div>

                <p class="section-hint">
                    带「本版本未接入」标记的功能，开关仍会写入存储并影响后端（渲染、配额、路由 404 等），
                    但重构版暂未提供对应页面入口。
                </p>
            </section>
        </template>

        <!-- 站点概览 -->
        <template v-else-if="tab === 'overview'">
            <section class="stat-grid">
                <div v-for="card in statCards" :key="card.label" class="stat-card">
                    <span class="stat-label">{{ card.label }}</span>
                    <span class="stat-value">{{ card.value }}</span>
                    <span class="stat-hint">{{ card.hint }}</span>
                </div>
            </section>

            <section v-if="overview" class="card">
                <div class="card-head">
                    <h2 class="card-title"><Activity :size="15" /> 运行环境</h2>
                </div>
                <table class="table">
                    <tbody>
                        <tr>
                            <td>站点名称</td>
                            <td>{{ overview.site.name }}</td>
                        </tr>
                        <tr>
                            <td>存储后端</td>
                            <td class="mono">{{ overview.site.storage }}</td>
                        </tr>
                        <tr>
                            <td>数据目录</td>
                            <td class="mono">{{ overview.site.data_dir }}</td>
                        </tr>
                        <tr>
                            <td>功能开关</td>
                            <td>
                                已启用 {{ overview.features.enabled }} / {{ overview.features.total }}，
                                其中 {{ overview.features.pending }} 项本版本未接入
                            </td>
                        </tr>
                        <tr>
                            <td>管理员</td>
                            <td class="mono">{{ features?.admin_users.join('、') || '—' }}</td>
                        </tr>
                    </tbody>
                </table>
            </section>
        </template>

        <!-- 全站通知 -->
        <template v-else-if="tab === 'notices'">
            <section class="card">
                <div class="card-head">
                    <div>
                        <h2 class="card-title"><Megaphone :size="15" /> 发布全站通知</h2>
                        <p class="card-subtitle">
                            仅超级管理员可发布；发布后所有用户的通知铃铛显示未读小红点，时间统一按 UTC+8 显示
                        </p>
                    </div>
                </div>
                <div class="notice-form">
                    <label class="field">
                        <span class="field-label">标题</span>
                        <input v-model="noticeTitle" class="input" maxlength="200" placeholder="例如：系统维护公告" />
                    </label>
                    <label class="field">
                        <span class="field-label">内容（可选）</span>
                        <textarea v-model="noticeBody" class="input" rows="4" maxlength="1000" placeholder="通知正文"></textarea>
                    </label>
                    <label class="field">
                        <span class="field-label">跳转地址（可选）</span>
                        <input v-model="noticeUrl" class="input" placeholder="站内绝对路径，如 /notes" />
                    </label>
                    <div class="notice-form-actions">
                        <button
                            type="button"
                            class="btn btn-primary"
                            :disabled="publishing || !noticeTitle.trim()"
                            @click="publishNotice"
                        >
                            <Megaphone :size="15" />
                            {{ publishing ? '发布中…' : '发布通知' }}
                        </button>
                        <span class="small muted">历史通知永久保留，不会被新通知覆盖</span>
                    </div>
                </div>
            </section>

            <section class="card">
                <div class="card-head">
                    <div>
                        <h2 class="card-title">历史通知</h2>
                        <p class="card-subtitle">共 {{ notices?.total ?? 0 }} 条，按发布时间从新到旧</p>
                    </div>
                    <button type="button" class="btn btn-sm btn-ghost" @click="loadNotices">刷新</button>
                </div>

                <p v-if="!notices?.items.length" class="empty-hint">还没有发布过全站通知</p>
                <div v-else class="notice-table-wrap">
                    <table class="table">
                        <thead>
                            <tr>
                                <th>发布时间（UTC+8）</th>
                                <th>标题 / 内容</th>
                                <th>发布人</th>
                                <th>状态</th>
                                <th>操作</th>
                            </tr>
                        </thead>
                        <tbody>
                            <tr v-for="item in notices.items" :key="item.id" :class="{ 'is-withdrawn': item.withdrawn }">
                                <td class="mono">{{ item.time_text || '—' }}</td>
                                <td>
                                    <span class="notice-item-title">{{ item.title }}</span>
                                    <span v-if="item.body" class="notice-item-body">{{ item.body }}</span>
                                </td>
                                <td class="mono">{{ item.publisher || '—' }}</td>
                                <td>
                                    <span v-if="item.withdrawn" class="tag">已撤回</span>
                                    <span v-else class="muted">已发布</span>
                                </td>
                                <td>
                                    <button
                                        v-if="!item.withdrawn"
                                        type="button"
                                        class="btn btn-sm btn-ghost"
                                        :disabled="withdrawingId === item.id"
                                        @click="withdrawNotice(item.id)"
                                    >
                                        {{ withdrawingId === item.id ? '撤回中…' : '撤回' }}
                                    </button>
                                    <span v-else class="muted">—</span>
                                </td>
                            </tr>
                        </tbody>
                    </table>
                </div>
            </section>
        </template>

        <!-- 用户目录 -->
        <template v-else>
            <section class="card">
                <div class="card-head">
                    <div>
                        <h2 class="card-title">用户目录</h2>
                        <p class="card-subtitle">
                            共 {{ users?.total ?? 0 }} 个账号，只读视图
                        </p>
                    </div>
                    <div class="admin-search">
                        <Search :size="14" class="admin-search-icon" />
                        <input
                            v-model="userQuery"
                            class="input"
                            type="search"
                            placeholder="按用户名搜索"
                            @keyup.enter="searchUsers"
                        />
                        <button type="button" class="btn btn-sm" @click="searchUsers">搜索</button>
                    </div>
                </div>

                <p v-if="!users?.items.length" class="empty-hint">没有匹配的用户</p>
                <table v-else class="table">
                    <thead>
                        <tr>
                            <th>用户名</th>
                            <th>角色</th>
                            <th>笔记数</th>
                            <th>密码</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr v-for="user in users.items" :key="user.name">
                            <td class="mono">{{ user.name }}</td>
                            <td>
                                <span v-if="user.is_admin" class="tag">管理员</span>
                                <span v-else class="muted">普通用户</span>
                            </td>
                            <td>{{ user.note_count }}</td>
                            <td>
                                <span :class="user.has_password ? 'muted' : 'field-error'">
                                    {{ user.has_password ? '已设置' : '未设置' }}
                                </span>
                            </td>
                        </tr>
                    </tbody>
                </table>

                <div v-if="users && users.pages > 1" class="admin-pager">
                    <button type="button" class="btn btn-sm btn-ghost" :disabled="users.page <= 1" @click="gotoPage(users.page - 1)">
                        上一页
                    </button>
                    <span class="small muted">{{ users.page }} / {{ users.pages }}</span>
                    <button
                        type="button"
                        class="btn btn-sm btn-ghost"
                        :disabled="users.page >= users.pages"
                        @click="gotoPage(users.page + 1)"
                    >
                        下一页
                    </button>
                </div>
            </section>
        </template>
    </div>
</template>

<style scoped>
.admin-tabs {
    align-self: flex-start;
}

.admin-tabs .segment {
    display: inline-flex;
    align-items: center;
    gap: 6px;
}

.notice-form {
    display: flex;
    flex-direction: column;
    gap: 14px;
    max-width: 680px;
}

.notice-form textarea.input {
    resize: vertical;
    min-height: 84px;
}

.notice-form-actions {
    display: flex;
    align-items: center;
    gap: 14px;
}

.notice-table-wrap {
    overflow-x: auto;
}

.notice-item-title {
    display: block;
    font-size: 13px;
    font-weight: 600;
}

.notice-item-body {
    display: block;
    margin-top: 3px;
    font-size: 12px;
    color: var(--ui-muted-text-color);
    white-space: pre-wrap;
    word-break: break-word;
}

.table tbody tr.is-withdrawn {
    opacity: 0.55;
}

.admin-search {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: 6px;
}

.admin-search .input {
    padding-left: 28px;
    min-width: 168px;
}

.admin-search-icon {
    position: absolute;
    left: 9px;
    color: var(--ui-muted-text-color);
    pointer-events: none;
}

.ff-group {
    margin-top: 18px;
    border-top: 1px solid var(--ui-border-color);
    padding-top: 14px;
}

.ff-group:first-of-type {
    border-top: 0;
    margin-top: 6px;
}

.ff-group-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 6px;
}

.ff-group-name {
    font-size: 13px;
    font-weight: 600;
    color: var(--ui-secondary-text-color);
}

.ff-group-stat {
    font-size: 11.5px;
    font-family: var(--ui-font-family-mono);
    color: var(--ui-muted-text-color);
}

.ff-list {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
    gap: 2px 18px;
}

.ff-row {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 7px 0;
    border-bottom: 1px dashed transparent;
}

.ff-icon {
    color: var(--ui-muted-text-color);
    flex: 0 0 auto;
}

.ff-name {
    flex: 1 1 auto;
    font-size: 13px;
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    min-width: 0;
}

.ff-row.is-pending .ff-icon,
.ff-row.is-pending .ff-name {
    opacity: 0.62;
}

.ff-hint {
    flex: 0 0 100%;
    margin-top: 2px;
    font-size: 11.5px;
    font-weight: 400;
    line-height: 1.5;
    color: var(--ui-muted-text-color);
}

.ff-badge {
    font-size: 10.5px;
    line-height: 1;
    padding: 3px 6px;
    border-radius: 999px;
    border: 1px solid var(--ui-border-color);
    color: var(--ui-muted-text-color);
    white-space: nowrap;
}

.stat-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 12px;
}

.stat-card {
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding: 14px 16px;
    background: var(--ui-card-color);
    border: 1px solid var(--ui-border-color);
    border-radius: var(--ui-card-radius);
    box-shadow: var(--ui-card-shadow);
}

.stat-label {
    font-size: 12px;
    color: var(--ui-muted-text-color);
}

.stat-value {
    font-size: 22px;
    font-weight: 600;
    line-height: 1.2;
    color: var(--ui-text-color, inherit);
}

.stat-hint {
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
}

.admin-pager {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 10px;
    margin-top: 12px;
}
</style>
