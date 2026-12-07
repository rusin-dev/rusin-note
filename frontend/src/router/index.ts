import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router';

import { useSessionStore } from '@/stores/session';

/**
 * 路由与页面组织
 * ----------------
 * 页面级全部懒加载，首屏只加载外壳；每个路由用 meta.navKey 标记侧边栏激活项，
 * meta.title 用于 document.title，meta.requiresAuth 交给全局守卫。
 */
const routes: RouteRecordRaw[] = [
    {
        path: '/',
        name: 'home',
        component: () => import('@/views/HomeView.vue'),
        meta: { title: '工作台', navKey: 'home', requiresAuth: true }
    },
    {
        path: '/notes',
        name: 'notes',
        component: () => import('@/views/NotesView.vue'),
        meta: { title: '我的笔记', navKey: 'notes', requiresAuth: true }
    },
    {
        path: '/notes/:id',
        name: 'note-edit',
        component: () => import('@/views/NoteEditView.vue'),
        meta: { title: '编辑笔记', navKey: 'notes', requiresAuth: true }
    },
    {
        path: '/shares',
        name: 'shares',
        component: () => import('@/views/SharesView.vue'),
        meta: { title: '分享管理', navKey: 'shares', requiresAuth: true }
    },
    {
        path: '/notifications',
        name: 'notifications',
        component: () => import('@/views/NotificationsView.vue'),
        meta: { title: '通知', navKey: 'notifications', requiresAuth: true }
    },
    {
        path: '/settings',
        name: 'settings',
        component: () => import('@/views/SettingsView.vue'),
        meta: { title: '设置', navKey: 'settings', requiresAuth: true }
    },
    {
        path: '/admin',
        name: 'admin',
        component: () => import('@/views/AdminView.vue'),
        meta: { title: '管理后台', navKey: 'admin', requiresAuth: true, adminOnly: true }
    },
    // 旧版书签兼容：/admin/features 是唯一的原管理页
    { path: '/admin/features', redirect: { path: '/admin', query: { tab: 'features' } } },
    {
        path: '/benben',
        name: 'benben',
        component: () => import('@/views/BenbenView.vue'),
        meta: { title: '犇犇', navKey: 'benben' }
    },
    {
        path: '/disclaimer',
        name: 'disclaimer',
        component: () => import('@/views/DisclaimerView.vue'),
        meta: { title: '免责声明与服务协议', bare: true }
    },
    {
        path: '/share/:token',
        name: 'share',
        component: () => import('@/views/PublicShareView.vue'),
        meta: { title: '分享笔记', bare: true }
    },
    // 公开笔记：/p/<作者>/<笔记ID> 由作者在编辑器里一键公开，匿名可读
    {
        path: '/p/:user/:id',
        name: 'public-note',
        component: () => import('@/views/PublicNoteView.vue'),
        meta: { title: '公开笔记', bare: true }
    },
    {
        path: '/explore',
        name: 'explore',
        component: () => import('@/views/ExploreView.vue'),
        meta: { title: '公开笔记', bare: true }
    },
    {
        path: '/login',
        name: 'login',
        component: () => import('@/views/LoginView.vue'),
        meta: { title: '登录', guestOnly: true, bare: true }
    },
    {
        path: '/register',
        name: 'register',
        component: () => import('@/views/RegisterView.vue'),
        meta: { title: '注册', guestOnly: true, bare: true }
    },
    {
        path: '/:pathMatch(.*)*',
        name: 'not-found',
        component: () => import('@/views/NotFoundView.vue'),
        meta: { title: '页面不存在' }
    }
];

const router = createRouter({
    history: createWebHistory(),
    routes,
    scrollBehavior(to, from, saved) {
        if (saved) return saved;
        if (to.hash) return { el: to.hash, behavior: 'smooth' };
        return { top: 0 };
    }
});

router.beforeEach(async (to) => {
    const session = useSessionStore();
    if (!session.ready) {
        await session.bootstrap();
    }

    if (to.meta.requiresAuth && !session.isLoggedIn) {
        return { path: '/login', query: { next: to.fullPath } };
    }
    if (to.meta.guestOnly && session.isLoggedIn) {
        return { path: '/' };
    }
    // 管理后台：非管理员落到 404，与旧版「不泄漏管理页存在」一致
    if (to.meta.adminOnly && !session.isAdmin) {
        return { name: 'not-found' };
    }
    return true;
});

router.afterEach((to) => {
    const session = useSessionStore();
    const title = (to.meta.title as string | undefined) || '';
    document.title = title ? `${title} · ${session.siteName}` : session.siteName;
});

export default router;
