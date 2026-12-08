import {
    createRouter,
    createWebHistory,
    type RouteLocationNormalized,
    type RouteRecordRaw
} from 'vue-router';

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
        path: '/admin/audit-logs',
        name: 'admin-audit',
        component: () => import('@/views/AdminAuditView.vue'),
        meta: { title: '审计日志', navKey: 'admin-audit', requiresAuth: true, adminOnly: true }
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

/**
 * 服务端在写登录 Cookie 时同步写一个非 HttpOnly 的 `rusin_auth_hint`。
 * 它只是"这个浏览器可能持有会话"的性能提示，**绝不能当作登录态来源**：
 * 老会话（提示 Cookie 上线前登录的）、换过浏览器/清过 Cookie、后端进程未重启
 * 等情况都会让提示缺失，而会话本身完全有效。
 */
function hasAuthHint(): boolean {
    return document.cookie.split(';').some((part) => part.trim() === 'rusin_auth_hint=1');
}

/** 需要先知道"到底有没有登录"才能决定渲染哪一页的路由。 */
function needsSession(to: RouteLocationNormalized): boolean {
    return Boolean(to.meta.requiresAuth || to.meta.guestOnly || to.meta.adminOnly);
}

function decide(to: RouteLocationNormalized, session: ReturnType<typeof useSessionStore>) {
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
}

router.beforeEach(async (to) => {
    const session = useSessionStore();
    if (!session.ready) {
        // 关键：**不要先猜一个页面、等会话回来再纠正**。
        // 猜"未登录"会先把登录页渲染出来（用户看到闪一下登录框），而纠正导航
        // 落到 /login 时又会被 guestOnly 规则改写成 `/`——于是从被刷新的页面
        // 被甩到工作台。受保护页/仅访客页/管理页因此必须等会话接口返回。
        if (needsSession(to) || hasAuthHint()) {
            await session.bootstrap();
        } else {
            // 匿名可读页（公开笔记、分享、犇犇…）：不必等会话，先渲染内容。
            // bootstrap 仍在并行进行，回来后侧边栏等由响应式状态自然更新。
            void session.bootstrap();
        }
    }
    return decide(to, session);
});

router.afterEach((to) => {
    const session = useSessionStore();
    const title = (to.meta.title as string | undefined) || '';
    document.title = title ? `${title} · ${session.siteName}` : session.siteName;
});

export default router;
