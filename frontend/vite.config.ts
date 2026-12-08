import { fileURLToPath, URL } from 'node:url';
import { defineConfig, type Plugin } from 'vite';
import vue from '@vitejs/plugin-vue';

/**
 * 把入口 CSS 内联进 index.html。
 * 原本的 `<link rel=stylesheet>` 是渲染阻塞请求：Lighthouse 实测 8.3 KiB /
 * 740ms 才完成。内联后首帧不再等第二次网络往返，也不会出现无样式闪烁；
 * 路由级 CSS 仍由 Vite 按需异步加载，不受影响。
 */
function inlineEntryCss(): Plugin {
    return {
        name: 'inline-entry-css',
        apply: 'build',
        enforce: 'post',
        transformIndexHtml: {
            order: 'post',
            handler(html, ctx) {
                const bundle = ctx.bundle;
                if (!bundle) return html;
                const cssName = Object.keys(bundle).find((name) =>
                    /^assets\/index-.*\.css$/.test(name)
                );
                if (!cssName) return html;
                const asset = bundle[cssName];
                if (!asset || asset.type !== 'asset') return html;
                const css =
                    typeof asset.source === 'string'
                        ? asset.source
                        : new TextDecoder().decode(asset.source as Uint8Array);
                return html.replace(/<link rel="stylesheet"[^>]*>/, `<style>${css}</style>`);
            }
        }
    };
}

/**
 * lucide-vue-next 等依赖会在单个 chunk 里重复几十份完全相同的 @license
 * 注释（实测 78 份 ≈ 2.6 KiB gzip）。保留一份，其余移除，既减小体积又保留声明。
 */
function dedupeLicenseComments(): Plugin {
    const licenseRe = /\/\*\*\s*\r?\n\s*\*\s*@license[\s\S]*?\*\//g;
    return {
        name: 'dedupe-license-comments',
        apply: 'build',
        renderChunk(code) {
            const seen = new Set<string>();
            return code.replace(licenseRe, (match) => {
                const key = match.replace(/\s+/g, ' ');
                if (seen.has(key)) return '';
                seen.add(key);
                return match;
            });
        }
    };
}

/**
 * 构建产物直接落到 Flask 的静态目录：`app/static/spa`。
 * 服务端把 /static/spa/* 交给 Flask static，把前端路由交给 web 蓝图回退
 * index.html，因此 base 必须是 /static/spa/（资源引用前缀）。
 */
export default defineConfig({
    base: '/static/spa/',
    plugins: [vue(), inlineEntryCss(), dedupeLicenseComments()],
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
