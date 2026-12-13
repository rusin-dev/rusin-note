/**
 * Cap 人机验证的运行时配置（必须在 `cap-widget` 之前执行）。
 *
 * Cap widget 默认从 jsDelivr 拉 WASM 与 pako 兜底，而 jsDelivr 在国内基本不可达，
 * 所以这里把两个 `.wasm` 与 pako 指到本站自托管副本（见 `app/static/cap/`）。
 * 这些全局变量是 widget 在「求解时」读取的，因此在模块顶部赋值即可。
 */

interface CapGlobals {
    CAP_CUSTOM_WASM_URL?: string;
    CAP_CUSTOM_HASHWX_URL?: string;
    CAP_PAKO_URL?: string;
    CAP_SCRIPT_NONCE?: string;
    CAP_CSS_NONCE?: string;
    CAP_LANG?: string;
}

const capWindow = window as unknown as CapGlobals;

capWindow.CAP_CUSTOM_WASM_URL = '/static/cap/cap_wasm_bg.wasm';
capWindow.CAP_CUSTOM_HASHWX_URL = '/static/cap/hashwx.wasm';
capWindow.CAP_PAKO_URL = '/static/cap/pako_inflate.min.js';

/**
 * 站点若改用 nonce 型 CSP：在 index.html 的启动脚本里把同一份 nonce 写进
 * `window.CAP_SCRIPT_NONCE` / `window.CAP_CSS_NONCE`（widget 需要它来执行
 * 每次挑战动态下发的仪表化脚本与自己的 <style>）。本项目当前不下发 CSP 头，
 * 故不设置；一旦启用 CSP，除了 nonce 还要允许 `'wasm-unsafe-eval'`、
 * `worker-src blob:`，并在 connect-src 里放行 Cap 服务端。
 */

/** widget 语言：本站只有中英双语，zh 用 zh-cn（Cap 只有 zh-CN 有中文翻译）。 */
export function capLang(lang: string): string {
    return lang === 'zh' ? 'zh-cn' : 'en';
}
