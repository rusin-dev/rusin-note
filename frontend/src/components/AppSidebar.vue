<script setup lang="ts">
/**
 * 侧边栏：分组导航 + 折叠 rail + 移动抽屉共用同一份结构。
 *
 * 交互对齐源站：品牌区可点回首页；展开态有「收起」按钮，收起后顶部出现
 * 「展开」按钮；导航项带左侧 2px 激活指示条；底部是主题/设置/账号工具区。
 */
import { computed } from 'vue';
import { useRouter } from 'vue-router';
import {
    Bell,
    ChevronsLeft,
    FileText,
    House,
    LogOut,
    MessagesSquare,
    Palette,
    PanelLeftOpen,
    ScrollText,
    Settings,
    Share2,
    Shield,
    SquarePlus,
    X
} from 'lucide-vue-next';

import { useSessionStore } from '@/stores/session';

/** 导航项：children 用于「管理后台」下的二级入口（如审计日志） */
interface NavItem {
    key: string;
    label: string;
    to: string;
    icon: unknown;
    children?: NavItem[];
}

interface NavGroup {
    key: string;
    label: string;
    items: NavItem[];
}

const props = withDefaults(
    defineProps<{
        collapsed?: boolean;
        mode?: 'desktop' | 'mobile';
        activeKey?: string;
        unread?: number;
    }>(),
    { collapsed: false, mode: 'desktop', activeKey: 'home', unread: 0 }
);

const emit = defineEmits<{
    toggle: [];
    close: [];
    'open-theme': [];
}>();

const session = useSessionStore();
const router = useRouter();

const showText = computed(() => !props.collapsed || props.mode === 'mobile');

const navGroups = computed<NavGroup[]>(() => [
    {
        key: 'notes',
        label: '笔记',
        items: [
            { key: 'home', label: '工作台', to: '/', icon: House },
            { key: 'notes', label: '我的笔记', to: '/notes', icon: FileText },
            { key: 'new', label: '新建笔记', to: '/notes/new', icon: SquarePlus },
            ...(session.feature('share_links')
                ? [{ key: 'shares', label: '分享管理', to: '/shares', icon: Share2 }]
                : [])
        ]
    },
    {
        key: 'community',
        label: '社区',
        items: [
            ...(session.feature('benben')
                ? [{ key: 'benben', label: '犇犇', to: '/benben', icon: MessagesSquare }]
                : []),
            { key: 'notifications', label: '通知', to: '/notifications', icon: Bell }
        ]
    },
    // 管理入口仅对 config.json 的 admin_users 可见（服务端同样校验）
    ...(session.isAdmin
        ? [
              {
                  key: 'admin',
                  label: '管理',
                  items: [
                      {
                          key: 'admin',
                          label: '管理后台',
                          to: '/admin',
                          icon: Shield,
                          // 「管理后台」下的二级入口
                          children: [
                              {
                                  key: 'admin-audit',
                                  label: '审计日志',
                                  to: '/admin/audit-logs',
                                  icon: ScrollText
                              }
                          ]
                      }
                  ]
              }
          ]
        : [])
]);

function isActive(key: string): boolean {
    return props.activeKey === key;
}

/** 父项下有激活的子项时，父项保持弱高亮（避免只剩子项亮着显得突兀） */
function hasActiveChild(item: NavItem): boolean {
    return Boolean(item.children?.some((child) => isActive(child.key)));
}

async function handleLogout() {
    await session.logout();
    emit('close');
    router.push('/login');
}
</script>

<template>
    <div class="sidebar-surface" :class="{ 'is-collapsed': collapsed, 'is-mobile': mode === 'mobile' }">
        <div class="sidebar-header">
            <RouterLink to="/" class="brand-lockup" aria-label="返回工作台" @click="emit('close')">
                <img class="brand-logo" src="/logo.webp" alt="" width="26" height="26" decoding="async" />
                <span v-if="showText" class="brand-text">{{ session.siteName }}</span>
            </RouterLink>
            <button
                v-if="mode === 'desktop' && !collapsed"
                type="button"
                class="header-icon-btn"
                aria-label="收起侧边栏"
                title="收起侧边栏 ([)"
                @click="emit('toggle')"
            >
                <ChevronsLeft :size="18" />
            </button>
            <button
                v-if="mode === 'mobile'"
                type="button"
                class="header-icon-btn"
                aria-label="关闭导航"
                @click="emit('close')"
            >
                <X :size="20" />
            </button>
        </div>

        <div v-if="mode === 'desktop' && collapsed" class="sidebar-top-controls">
            <button
                type="button"
                class="rail-control-btn"
                aria-label="展开侧边栏"
                title="展开侧边栏 ([)"
                @click="emit('toggle')"
            >
                <PanelLeftOpen :size="18" />
            </button>
        </div>

        <nav class="sidebar-nav" aria-label="主导航">
            <div v-for="(group, index) in navGroups" :key="group.key" class="nav-group">
                <div v-if="showText" class="nav-group-label">{{ group.label }}</div>
                <div v-else-if="index > 0" class="rail-divider" role="separator" aria-hidden="true"></div>
                <ul class="nav-list">
                    <li v-for="item in group.items" :key="item.key">
                        <RouterLink
                            :to="item.to"
                            class="nav-link"
                            :class="{ 'is-active': isActive(item.key), 'has-active-child': hasActiveChild(item) }"
                            :title="collapsed ? item.label : undefined"
                            :aria-label="item.label"
                            @click="emit('close')"
                        >
                            <span v-if="item.key === 'notifications'" class="nav-icon-wrap">
                                <component :is="item.icon" class="nav-icon" :size="17" />
                                <span
                                    v-if="unread > 0"
                                    class="nav-unread-dot"
                                    :title="`${unread} 条未读通知`"
                                    :aria-label="`${unread} 条未读通知`"
                                ></span>
                            </span>
                            <component v-else :is="item.icon" class="nav-icon" :size="17" />
                            <span v-if="showText" class="nav-label">{{ item.label }}</span>
                        </RouterLink>
                        <!-- 二级入口：仅展开态渲染，收起成 64px 轨道时只留父项图标 -->
                        <ul v-if="showText && item.children?.length" class="nav-sublist">
                            <li v-for="sub in item.children" :key="sub.key">
                                <RouterLink
                                    :to="sub.to"
                                    class="nav-link nav-sublink"
                                    :class="{ 'is-active': isActive(sub.key) }"
                                    :aria-label="sub.label"
                                    @click="emit('close')"
                                >
                                    <component :is="sub.icon" class="nav-icon" :size="17" />
                                    <span class="nav-label">{{ sub.label }}</span>
                                </RouterLink>
                            </li>
                        </ul>
                    </li>
                </ul>
            </div>
        </nav>

        <div class="sidebar-footer">
            <button
                type="button"
                class="utility-btn"
                aria-label="主题编辑器"
                title="主题编辑器"
                @click="emit('open-theme')"
            >
                <Palette :size="17" />
                <span v-if="showText" class="utility-label">主题</span>
            </button>
            <RouterLink
                to="/settings"
                class="utility-btn"
                :class="{ 'is-active': activeKey === 'settings' }"
                title="设置"
                @click="emit('close')"
            >
                <Settings :size="17" />
                <span v-if="showText" class="utility-label">设置</span>
            </RouterLink>
            <div v-if="showText" class="sidebar-account">
                <img v-if="session.user?.avatar" class="avatar" :src="session.user.avatar" alt="" width="26" height="26" referrerpolicy="no-referrer" />
                <span class="account-name">{{ session.username }}</span>
                <button type="button" class="icon-ghost" title="退出登录" aria-label="退出登录" @click="handleLogout">
                    <LogOut :size="16" />
                </button>
            </div>
            <button v-else type="button" class="utility-btn" title="退出登录" aria-label="退出登录" @click="handleLogout">
                <LogOut :size="17" />
            </button>
        </div>
    </div>
</template>

<style scoped>
/* 通知铃铛右上角未读小红点：随图标定位，展开/收起态都贴着图标 */
.nav-icon-wrap {
    position: relative;
    display: inline-flex;
    flex-shrink: 0;
}

.nav-unread-dot {
    position: absolute;
    top: -2px;
    right: -2px;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #ef4444;
    box-shadow: 0 0 0 2px var(--ui-card-color, #fff);
    pointer-events: none;
}
</style>
