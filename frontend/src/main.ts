import { createApp } from 'vue';
import { createPinia } from 'pinia';

import App from '@/App.vue';
import router from '@/router';
import { initTheme } from '@/lib/theme';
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

// 首屏不再等待会话接口：JS 一就绪就挂载，路由守卫只在真正需要登录态时
// 等待同一个 bootstrap Promise。会话接口并行拉取，失败也不影响页面展示。
app.mount('#app');
