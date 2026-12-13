/** 第三方登录错误文案：服务端以 `oauth_error=<key>` 回跳，前端负责翻译成中文。 */
const OAUTH_ERRORS: Record<string, string> = {
    err_oauth_denied: '已取消第三方授权',
    err_oauth_captcha: '第三方登录前需先完成人机验证，请重试',
    err_oauth_state: '授权状态校验失败，请重新发起登录',
    err_oauth_failed: '第三方登录失败，请稍后重试',
    err_oauth_no_account: '该第三方账号尚未绑定任何本站账号，请先用密码登录后在设置中绑定',
    err_oauth_taken: '该第三方账号已绑定到其他账号',
    err_oauth_already_linked: '当前账号已绑定该平台的另一个账号，请先解绑后再绑定',
    err_oauth_twofa: '该账号已开启双因素认证，请先在旧版界面完成验证后再用第三方账号登录',
    err_oauth_unlink_needs_password: '该账号没有密码，解绑唯一的第三方登录方式后将无法登录，请先设置密码'
};

/** 把错误 key 翻译为可展示文案；未知 key 回退为通用失败提示。 */
export function oauthMessage(key: unknown): string {
    if (typeof key !== 'string' || !key) return '';
    return OAUTH_ERRORS[key] || '第三方登录失败，请稍后重试';
}

/** 绑定结果提示（`?oauth=linked|unlinked`）。 */
export function oauthResultMessage(value: unknown): string {
    if (value === 'linked') return '第三方账号已绑定，可直接用它登录本账号';
    if (value === 'unlinked') return '已解绑第三方账号';
    return '';
}
