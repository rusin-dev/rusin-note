# Cap 人机验证的自托管资源

登录、注册、第三方登录发起前的人机验证走自托管的 [Cap](https://github.com/tiagozip/cap)
（Apache-2.0）。Cap widget 默认从 jsDelivr 取脚本与 WASM，而 jsDelivr 在国内基本不可达，
因此这里放一份固定版本的副本，由本站 `/static/cap/` 直接分发。

| 文件 | 来源 | 版本 |
|---|---|---|
| `cap-widget-0.1.66.min.js` | npm `cap-widget` 的 `cap.min.js` | 0.1.66 |
| `cap_wasm_bg.wasm` | npm `@cap.js/wasm` 的 `browser/cap_wasm_bg.wasm` | 0.0.8（widget 内部常量 `WASM_VERSION`） |
| `hashwx.wasm` | npm `@cap.js/wasm` 的 `browser/hashwx.wasm` | 0.0.8 |
| `pako_inflate.min.js` | npm `pako` 的 `dist/pako_inflate.min.js`（无 DecompressionStream 的浏览器兜底） | 2.1.0 |

- 旧版 Jinja 页面通过 `templates/partials/_cap_js.html` 引用上面的脚本；
  SPA 用 `frontend/` 的 npm 依赖 `cap-widget`（同一版本），并通过
  `frontend/src/lib/cap.ts` 把 WASM / pako 指向本目录。
- 升级步骤：改 `frontend/package.json` 的 `cap-widget` 版本 → `npm install` →
  按新版 `WASM_VERSION` 重新下载两个 `.wasm` → 覆盖本目录并同步文件名里的版本号。
- 服务端校验见 `app/core/cap.py`；密钥（`CAP_SECRET`）只走环境变量，与本目录无关。
