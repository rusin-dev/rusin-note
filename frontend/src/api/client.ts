/**
 * 接口客户端：统一信封解析、CSRF 头注入与错误抛出。
 *
 * 服务端返回 `{ ok: true, data }` 或 `{ ok: false, error, code }`（见 app/apps/api）。
 * 写请求必须带 `X-CSRFToken`，令牌来自 `GET /api/v1/auth/session`。
 */

export interface ApiEnvelope<T> {
    ok: boolean;
    data?: T;
    error?: string;
    code?: string;
}

export class ApiError extends Error {
    status: number;
    code: string;

    constructor(message: string, status: number, code = '') {
        super(message);
        this.name = 'ApiError';
        this.status = status;
        this.code = code;
    }
}

let csrfToken = '';

export function setCsrfToken(token: string): void {
    csrfToken = token || '';
}

export function getCsrfToken(): string {
    return csrfToken;
}

/** 接口前缀：与 Flask 蓝图 ``url_prefix`` 保持一致（见 app/apps/api/__init__.py）。 */
const API_BASE = '/api/v1';

type Query = Record<string, string | number | boolean | undefined | null>;

function withQuery(path: string, query?: Query): string {
    if (!query) return path;
    const params = new URLSearchParams();
    Object.entries(query).forEach(([key, value]) => {
        if (value === undefined || value === null || value === '') return;
        params.set(key, String(value));
    });
    const qs = params.toString();
    return qs ? `${path}?${qs}` : path;
}

async function request<T>(
    path: string,
    init: RequestInit = {},
    query?: Query
): Promise<T> {
    const headers = new Headers(init.headers || {});
    headers.set('Accept', 'application/json');
    if (init.body && !(init.body instanceof FormData)) {
        headers.set('Content-Type', 'application/json');
    }
    const method = (init.method || 'GET').toUpperCase();
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method) && csrfToken) {
        headers.set('X-CSRFToken', csrfToken);
    }

    let response: Response;
    try {
        response = await fetch(API_BASE + withQuery(path, query), {
            credentials: 'same-origin',
            ...init,
            method,
            headers
        });
    } catch (error) {
        throw new ApiError('网络连接失败，请检查网络后重试', 0, 'network');
    }

    const contentType = response.headers.get('Content-Type') || '';
    if (!contentType.includes('application/json')) {
        throw new ApiError(
            `接口返回了非 JSON 响应（HTTP ${response.status}）`,
            response.status,
            'bad_response'
        );
    }

    const payload = (await response.json()) as ApiEnvelope<T>;
    if (!response.ok || payload.ok === false) {
        throw new ApiError(
            payload.error || `请求失败（HTTP ${response.status}）`,
            response.status,
            payload.code || `http_${response.status}`
        );
    }
    return payload.data as T;
}

export const api = {
    get<T>(path: string, query?: Query) {
        return request<T>(path, { method: 'GET' }, query);
    },
    post<T>(path: string, bodyValue?: unknown) {
        return request<T>(path, {
            method: 'POST',
            body: bodyValue === undefined ? undefined : JSON.stringify(bodyValue)
        });
    },
    put<T>(path: string, bodyValue?: unknown) {
        return request<T>(path, {
            method: 'PUT',
            body: bodyValue === undefined ? undefined : JSON.stringify(bodyValue)
        });
    },
    del<T>(path: string) {
        return request<T>(path, { method: 'DELETE' });
    },
    upload<T>(path: string, form: FormData) {
        return request<T>(path, { method: 'POST', body: form });
    }
};

// ---------------- 领域类型 ----------------

export interface SessionUser {
    name: string;
    avatar: string;
    is_admin: boolean;
    simple_mode: boolean;
    created_at: number;
    has_password: boolean;
}

/** 可用的第三方登录平台（总开关 ∧ 功能开关 ∧ 凭据已配置） */
export interface OAuthProvider {
    key: string;
    label: string;
    icon?: string;
}

export interface SessionInfo {
    authenticated: boolean;
    user: SessionUser | null;
    csrf: string;
    site: { name: string };
    features: Record<string, boolean>;
    limits: Record<string, number>;
    captcha: boolean;
    oauth_providers?: OAuthProvider[];
}

/** 滑动拼图挑战：服务端只下发图片与阻尼曲线，缺口坐标始终是服务端机密。 */
export interface SlideChallenge {
    bg: string;
    piece: string;
    y_top: number;
    pw: number;
    ph: number;
    /** 控制点 [[滑块位移, 拼图位移], ...]，端点 (0,0) → (S, tm) */
    curve: [number, number][];
    /** 滑块总行程 */
    S: number;
    tm: number;
    W: number;
    H: number;
}

/** 登录/注册验证码挑战（图形码给 svg，滑动拼图给 slide）。 */
export interface CaptchaChallenge {
    type: 'image' | 'slide';
    token: string;
    svg: string;
    slide: SlideChallenge | null;
}

/** 取一张新验证码挑战（开关关闭时接口返回 404）。 */
export function fetchCaptcha(): Promise<CaptchaChallenge> {
    return api.get<CaptchaChallenge>('/auth/captcha');
}

/** 滑动拼图松手预校验：通过后服务端在会话里记下 token，提交表单免二次校验。 */
export function verifySlideCaptcha(payload: {
    captcha_token: string;
    captcha_x: string;
    captcha_traj: string;
}): Promise<{ verified: boolean }> {
    return api.post<{ verified: boolean }>('/auth/captcha/verify', payload);
}

export interface NoteRow {
    id: string;
    title: string;
    mtime: number;
    size: number;
    tags: string[];
    folder: string;
    pinned: boolean;
    pinned_at: number;
    /** 是否已公开（/p/<user>/<id> 对匿名访客可读） */
    public: boolean;
}

export interface NoteListResult {
    items: NoteRow[];
    total: number;
    tags: { name: string; count: number }[];
    folders: string[];
    query: string;
}

export interface NoteDetail {
    id: string;
    exists: boolean;
    content: string;
    html: string;
    title: string;
    mtime: number;
    tags: string[];
    folder: string;
    pinned: boolean;
    public: boolean;
}

export interface SaveResult {
    id: string;
    exists: boolean;
    mtime: number;
    size: number;
    title: string;
    tags: string[];
    folder: string;
    public: boolean;
}

/** 公开笔记详情（匿名可读，来自 /api/v1/public/notes/<owner>/<id>）。 */
export interface PublicNote {
    owner: string;
    id: string;
    title: string;
    content: string;
    html: string;
    mtime: number;
    published_at: number;
    url: string;
}

/** 公开笔记广场条目（来自 /api/v1/public/notes）。 */
export interface PublicNoteSummary {
    owner: string;
    id: string;
    title: string;
    excerpt: string;
    mtime: number;
    published_at: number;
    url: string;
}

export interface Overview {
    greeting_user: string;
    note_count: number;
    total_size: number;
    pinned_count: number;
    folders_count: number;
    tags_count: number;
    recent: NoteRow[];
    heatmap: Record<string, number>;
    stats: {
        public_notes: number;
        private_notes: number;
        notes_bytes: number;
        users: number;
        benben_posts: number;
    };
}

export interface ShareRow {
    token: string;
    note_id: string;
    title?: string;
    editable: boolean;
    views: number;
    created_at: number;
    url: string;
}

export interface PublicShare {
    token: string;
    owner: string;
    note_id: string;
    title: string;
    content: string;
    html: string;
    editable: boolean;
    mtime: number;
}

export interface NotificationItem {
    id: string;
    kind?: string;
    title?: string;
    body?: string;
    url?: string;
    read?: boolean;
    created_at?: number;
    /** UTC+8 的具体发布时间 YYYY-MM-DD HH:MM:SS */
    time_text?: string;
    publisher?: string;
    time?: number;
}

export interface BenbenItem {
    username: string;
    time: number;
    time_text: string;
    content: string;
    html: string;
}

export interface SettingsInfo {
    username: string;
    simple_mode: boolean;
    has_password: boolean;
    limits: Record<string, number>;
}

/** 设置页「第三方账号」：可绑定的平台（带跳转地址）+ 已绑定记录 */
export interface OAuthAccountsInfo {
    providers: (OAuthProvider & { start_url: string; link_url: string })[];
    accounts: { provider: string; label: string; icon: string; display: string; linked_at?: number }[];
}

// ---------------- 管理后台 ----------------

export interface AdminFeature {
    key: string;
    label: string;
    icon: string;
    enabled: boolean;
    /** v2.0 是否已接入页面入口；false = 开关可切换但本版本无对应界面 */
    implemented: boolean;
    /** 补充说明（易被误读的开关才有，空串表示无） */
    hint?: string;
}

export interface AdminFeatureGroup {
    id: string;
    label: string;
    features: AdminFeature[];
    enabled_count: number;
}

export interface AdminFeatures {
    groups: AdminFeatureGroup[];
    total: number;
    enabled: number;
    admin_users: string[];
    current: string | null;
    saved?: boolean;
    changed?: string[];
    ignored?: string[];
}

export interface AdminOverview {
    site: { name: string; storage: string; data_dir: string };
    stats: {
        public_notes: number;
        public_size: number;
        public_size_text: string;
        private_notes: number;
        private_size: number;
        private_size_text: string;
        notes_total: number;
        users: number;
        benben_posts: number;
    };
    features: { total: number; enabled: number; pending: number };
}

export interface AdminUser {
    name: string;
    is_admin: boolean;
    has_password: boolean;
    note_count: number;
}

export interface AdminUserPage {
    items: AdminUser[];
    total: number;
    page: number;
    per_page: number;
    pages: number;
    query: string;
}

/** 管理端全站通知（含撤回状态） */
export interface AdminSiteNotice {
    id: string;
    kind: string;
    title: string;
    body: string;
    url: string;
    publisher: string;
    created_at: number;
    /** UTC+8 的具体发布时间 */
    time_text: string;
    withdrawn: boolean;
    withdrawn_at: number;
}

export interface AdminNoticesPage {
    items: AdminSiteNotice[];
    total: number;
}

/** 审计日志单条记录：用户名 / IP / 操作内容 / 操作时间 */
export interface AdminAuditItem {
    id: string;
    user: string;
    ip: string;
    action: string;
    method: string;
    path: string;
    /** Unix 秒 */
    time: number;
    time_text: string;
}

export interface AdminAuditPage {
    items: AdminAuditItem[];
    total: number;
    page: number;
    per_page: number;
    pages: number;
    query: string;
    /** 展示时被过滤掉的 IP（默认含 127.0.0.1） */
    excluded_ips: string[];
}
