import { createApp } from 'vue';
import { createPinia } from 'pinia';

import App from '@/App.vue';
import router from '@/router';
import { initTheme } from '@/lib/theme';
import { useSessionStore } from '@/stores/session';
import '@/styles/base.css';
import '@/styles/ui.css';
import '@/styles/layout.css';
import '@/styles/flat.css';
import '@/styles/markdown.css';

// 主题必须先于挂载应用：首帧就带上正确的令牌，避免亮色闪烁
initTheme();

const app = createApp(App);
const pinia = createPinia();
app.use(pinia);
app.use(router);

// 先拉取会话（含 CSRF 令牌），会话失败也继续挂载 —— 页面仍可展示登录入口
const session = useSessionStore(pinia);
session.bootstrap().finally(() => {
    app.mount('#app');
});
