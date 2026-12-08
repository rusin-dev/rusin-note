<script setup lang="ts">
/**
 * 应用外壳：左侧导航（可折叠 / 覆盖 / 移动抽屉）+ 内容区 + 主题抽屉 + 全局提示。
 *
 * 断点行为与源站一致：
 * - ≥1280px：侧边栏常驻，可在 240px 与 64px 轨道之间折叠；
 * - 768–1279px：侧边栏默认收成 64px 轨道，点击展开为 240px 覆盖层（带遮罩，
 *   正文预留宽度仍是 64px，不跟随挤压）；
 * - ≤768px：隐藏侧边栏，改用顶部栏 + 抽屉。
 *
 * 注意：侧边栏宽度与「collapsed」必须来自同一个 effectiveCollapsed，
 * 否则会出现 64px 轨道里渲染完整文字的错位（分组标题被挤成竖排）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import AppSidebar from '@/components/AppSidebar.vue';
import ConfirmDialog from '@/components/ConfirmDialog.vue';
import MobileTopBar from '@/components/MobileTopBar.vue';
import ThemeDrawer from '@/components/ThemeDrawer.vue';
import ToastHost from '@/components/ToastHost.vue';
import { useLocalStorage } from '@/composables/useLocalStorage';
import { SIDEBAR_COLLAPSED_STORAGE_KEY } from '@/lib/storageKeys';
import { useSessionStore } from '@/stores/session';

const route = useRoute();
const router = useRouter();
const session = useSessionStore();

const width = ref(typeof window !== 'undefined' ? window.innerWidth : 1440);
const isMobile = computed(() => width.value <= 768);
const isWide = computed(() => width.value >= 1280);

const collapsedStored = useLocalStorage<boolean>(SIDEBAR_COLLAPSED_STORAGE_KEY, false);
const overlayOpen = ref(false);
const drawerOpen = ref(false);
const themeOpen = ref(false);
const navigating = ref(false);
const unread = ref(0);

const bare = computed(() => Boolean(route.meta.bare));

/**
 * 收起态：宽屏由用户偏好决定，中窄屏则是「覆盖层是否展开」的反面。
 * 这个值必须同时驱动侧边栏宽度与内部排版（collapsed prop），
 * 否则会出现「64px 轨道里渲染完整文字」的错位。
 */
const effectiveCollapsed = computed(() => {
    if (isWide.value) return collapsedStored.value === true;
    return !overlayOpen.value;
});

/**
 * 正文预留宽度：中窄屏始终只让出 64px 轨道，展开的 240px 侧边栏以覆盖层浮在
 * 正文之上，避免点开导航时整页被挤压位移。
 */
const reservedWidth = computed(() => {
    if (isMobile.value || bare.value) return 0;
    if (!isWide.value) return 64;
    return effectiveCollapsed.value ? 64 : 240;
});

const shellStyle = computed(() => ({ '--ui-sider-current-width': `${reservedWidth.value}px` }));

/**
 * 侧边栏高亮项默认跟路由的 meta.navKey 走。
 * 例外：从「新建笔记」进来的编辑器会先落在 /notes/new、再被 replace 成 /notes/<随机id>，
 * 那一步之后 meta.navKey 是 notes，高亮会跳回「我的笔记」，看起来像点了没生效。
 * 所以新建流程会在 URL 上留 `?from=new`，只要这个标记还在，就继续高亮「新建笔记」。
 */
const activeKey = computed(() => {
    if (route.query.from === 'new') return 'new';
    return (route.meta.navKey as string | undefined) || '';
});

function onResize() {
    width.value = window.innerWidth;
    if (isWide.value) overlayOpen.value = false;
    if (!isMobile.value) drawerOpen.value = false;
}

function toggleCollapse() {
    if (isWide.value) {
        collapsedStored.value = !(collapsedStored.value === true);
    } else {
        overlayOpen.value = !overlayOpen.value;
    }
}

function openTheme() {
    themeOpen.value = true;
    drawerOpen.value = false;
}

function onKeydown(event: KeyboardEvent) {
    if (event.key === '[' && !event.metaKey && !event.ctrlKey && !event.altKey) {
        const target = event.target as HTMLElement | null;
        if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return;
        if (target?.isContentEditable) return;
        event.preventDefault();
        toggleCollapse();
        return;
    }
    if (event.key === 'Escape') {
        overlayOpen.value = false;
        drawerOpen.value = false;
        themeOpen.value = false;
    }
}

async function refreshUnread() {
    if (!session.isLoggedIn) {
        unread.value = 0;
        return;
    }
    try {
        const data = await import('@/api/client').then(({ api }) =>
            api.get<{ unread: number }>('/notifications/unread')
        );
        unread.value = data.unread || 0;
    } catch {
        /* 未读数失败不影响主流程 */
    }
}

const removeBefore = router.beforeEach(() => {
    navigating.value = true;
    return true;
});
const removeAfter = router.afterEach(() => {
    window.setTimeout(() => {
        navigating.value = false;
    }, 220);
    overlayOpen.value = false;
    drawerOpen.value = false;
    refreshUnread();
});

let unreadTimer: number | undefined;

onMounted(() => {
    window.addEventListener('resize', onResize, { passive: true });
    window.addEventListener('keydown', onKeydown);
    // 通知页标记已读、管理端撤回/发布后立即刷新铃铛红点
    window.addEventListener('notifications-changed', refreshUnread);
    // 其他用户被撤回公告时没有推送通道：页面可见时每分钟拉一次轻量未读数
    unreadTimer = window.setInterval(() => {
        if (document.visibilityState === 'visible') void refreshUnread();
    }, 60000);
    refreshUnread();
});

onBeforeUnmount(() => {
    window.removeEventListener('resize', onResize);
    window.removeEventListener('keydown', onKeydown);
    window.removeEventListener('notifications-changed', refreshUnread);
    if (unreadTimer !== undefined) window.clearInterval(unreadTimer);
    removeBefore();
    removeAfter();
});

watch(() => session.isLoggedIn, refreshUnread);
</script>

<template>
    <div class="app-shell" :class="{ 'is-mobile': isMobile, 'is-bare': bare }" :style="shellStyle">
        <div class="route-progress" :class="{ 'is-active': navigating }" aria-hidden="true"></div>

        <template v-if="!bare">
            <aside
                v-if="!isMobile"
                class="desktop-sider"
                :class="{ 'is-collapsed': effectiveCollapsed, 'is-overlay': !isWide && overlayOpen }"
                aria-label="站点侧边栏"
            >
                <AppSidebar
                    :collapsed="effectiveCollapsed"
                    mode="desktop"
                    :active-key="activeKey"
                    :unread="unread"
                    @toggle="toggleCollapse"
                    @open-theme="openTheme"
                />
            </aside>

            <Transition name="fade">
                <button
                    v-if="!isWide && overlayOpen"
                    type="button"
                    class="sider-backdrop"
                    aria-label="收起侧边栏"
                    @click="overlayOpen = false"
                ></button>
            </Transition>

            <template v-if="isMobile">
                <MobileTopBar @open-drawer="drawerOpen = true" @open-theme="openTheme" />
                <Transition name="slide-left">
                    <div v-if="drawerOpen" class="mobile-drawer">
                        <button type="button" class="mobile-drawer-backdrop" aria-label="关闭导航" @click="drawerOpen = false"></button>
                        <div class="mobile-drawer-panel">
                            <AppSidebar
                                mode="mobile"
                                :active-key="activeKey"
                                :unread="unread"
                                @close="drawerOpen = false"
                                @open-theme="openTheme"
                            />
                        </div>
                    </div>
                </Transition>
            </template>
        </template>

        <main class="app-main">
            <div class="page-container" :class="{ 'is-bare': bare }">
                <RouterView v-slot="{ Component }">
                    <!-- bare 页（登录/注册/公开页）首屏不做路由过渡，避免非合成动画与布局偏移 -->
                    <Transition :name="bare ? '' : 'page'" mode="out-in">
                        <component :is="Component" />
                    </Transition>
                </RouterView>
            </div>
            <footer v-if="!bare" class="app-footer">
                <span>{{ session.siteName }}</span>
                <span class="footer-dot">·</span>
                <span>v2.0 单页版</span>
            </footer>
        </main>

        <ThemeDrawer v-model:open="themeOpen" />
        <ConfirmDialog />
        <ToastHost />
    </div>
</template>
