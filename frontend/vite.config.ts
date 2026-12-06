import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';

/**
 * 构建产物直接落到 Flask 的静态目录：`app/static/spa`。
 * 服务端把 /static/spa/* 交给 Flask static，把前端路由交给 web 蓝图回退
 * index.html，因此 base 必须是 /static/spa/（资源引用前缀）。
 */
export default defineConfig({
    base: '/static/spa/',
    plugins: [vue()],
    resolve: {
        alias: {
            '@': fileURLToPath(new URL('./src', import.meta.url))
        }
    },
    build: {
        outDir: '../app/static/spa',
        emptyOutDir: true,
        assetsDir: 'assets',
        sourcemap: false,
        chunkSizeWarningLimit: 1300,
        rollupOptions: {
            output: {
                manualChunks: {
                    vendor: ['vue', 'vue-router', 'pinia'],
                    icons: ['lucide-vue-next'],
                    // 笔记编辑器库（CodeMirror + unified/remark）体积大，单独成 chunk：
                    // 编辑器页面外壳先渲染，编辑器并行加载且可跨版本缓存
                    casket: ['casket-star']
                }
            }
        }
    },
    server: {
        port: 5173,
        proxy: {
            // 本地联调：前端 dev server 把接口与二进制资源转发给 Flask
            '/api': 'http://127.0.0.1:8080'
        }
    }
});
