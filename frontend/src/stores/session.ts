/** 会话仓库：用户、CSRF、站点信息与功能开关。 */
import { defineStore } from 'pinia';

import { api, setCsrfToken, type OAuthProvider, type SessionInfo, type SessionUser } from '@/api/client';

/** 并发的 bootstrap 共用同一个 Promise，避免首屏被多个守卫重复请求拖慢。 */
let bootstrapPromise: Promise<void> | null = null;

interface SessionState {
    ready: boolean;
    user: SessionUser | null;
    csrf: string;
    siteName: string;
    features: Record<string, boolean>;
    limits: Record<string, number>;
    captchaRequired: boolean;
    /** Cap widget 的挑战端点；captchaRequired 为 false 时为空 */
    capEndpoint: string;
    /** 可用的第三方登录平台（登录页/注册页渲染入口） */
    oauthProviders: OAuthProvider[];
    lastError: string;
}

export const useSessionStore = defineStore('session', {
    state: (): SessionState => ({
        ready: false,
        user: null,
        csrf: '',
        siteName: '如形の笔记',
        features: {},
        limits: {},
        captchaRequired: false,
        capEndpoint: '',
        oauthProviders: [],
        lastError: ''
    }),
    getters: {
        isLoggedIn: (state) => Boolean(state.user),
        username: (state) => state.user?.name ?? '',
        isAdmin: (state) => Boolean(state.user?.is_admin),
        feature: (state) => (key: string) => Boolean(state.features[key])
    },
    actions: {
        apply(info: SessionInfo) {
            this.user = info.user;
            this.csrf = info.csrf;
            this.siteName = info.site?.name || this.siteName;
            this.features = info.features || {};
            this.limits = info.limits || {};
            this.captchaRequired = Boolean(info.captcha);
            this.capEndpoint = info.cap_endpoint || '';
            this.oauthProviders = info.oauth_providers || [];
            setCsrfToken(info.csrf);
            document.title = info.site?.name || '如形の笔记';
        },
        bootstrap() {
            if (!bootstrapPromise) {
                bootstrapPromise = (async () => {
                    try {
                        const info = await api.get<SessionInfo>('/auth/session');
                        this.apply(info);
                        this.lastError = '';
                    } catch (error) {
                        this.lastError = error instanceof Error ? error.message : '会话初始化失败';
                    } finally {
                        this.ready = true;
                    }
                })();
            }
            return bootstrapPromise;
        },
        /** 登录/登出/设置变更后强制重新拉取一次会话。 */
        refresh() {
            bootstrapPromise = null;
            return this.bootstrap();
        },
        async login(username: string, password: string, capToken?: string) {
            const result = await api.post<{ user: SessionUser; csrf: string }>('/auth/login', {
                username,
                password,
                ...(capToken ? { cap_token: capToken } : {})
            });
            this.csrf = result.csrf;
            setCsrfToken(result.csrf);
            await this.refresh();
            return result.user;
        },
        async register(payload: {
            username: string;
            password: string;
            confirm: string;
            agree_terms: boolean;
        }, capToken?: string) {
            const result = await api.post<{ user: SessionUser; csrf: string }>(
                '/auth/register',
                { ...payload, ...(capToken ? { cap_token: capToken } : {}) }
            );
            this.csrf = result.csrf;
            setCsrfToken(result.csrf);
            await this.refresh();
            return result.user;
        },
        async logout() {
            try {
                await api.post('/auth/logout');
            } finally {
                this.user = null;
                await this.refresh();
            }
        },
        async changePassword(current: string, next: string, confirm: string) {
            await api.post('/auth/password', { current, new: next, confirm });
        }
    }
});
