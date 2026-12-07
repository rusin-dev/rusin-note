<script setup lang="ts">
/**
 * 登录/注册验证码：图形码与滑动拼图两套交互，按服务端下发的 type 切换。
 *
 * - image：内联 SVG（服务端已做变形混淆）+ 输入框，点击图片或刷新按钮换一张。
 * - slide：拖拽滑块把拼图送到缺口，松手即向 `/auth/captcha/verify` 预校验；
 *   通过后服务端在会话里记下 token，提交表单免二次校验。缺口坐标只存服务端，
 *   前端不做任何「对齐猜测」。
 *
 * 提交字段（与 app/core/captcha.py::verify_form 对齐）：
 *   image → captcha_token + captcha
 *   slide → captcha_token + captcha_x + captcha_traj
 * 父组件只需调用 `payload()`，不必关心类型分支。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { ChevronsRight, RotateCw } from 'lucide-vue-next';

import {
    ApiError,
    fetchCaptcha,
    verifySlideCaptcha,
    type CaptchaChallenge,
    type SlideChallenge
} from '@/api/client';

const challenge = ref<CaptchaChallenge | null>(null);
const loading = ref(false);
const loadError = ref('');
const imageCode = ref('');

const stageRef = ref<HTMLElement | null>(null);
const thumbRef = ref<HTMLElement | null>(null);
const slide = ref<SlideChallenge | null>(null);
const stageWidth = ref(0);

const d = ref(0);
const traj = ref<{ x: number; y: number; t: number }[]>([]);
const dragging = ref(false);
const locked = ref(false);
const checking = ref(false);
const slideState = ref<'idle' | 'ok' | 'fail'>('idle');
const slideHint = ref('拖动滑块，把拼图补到缺口处');

const isSlide = computed(() => challenge.value?.type === 'slide');
const isImage = computed(() => challenge.value?.type === 'image');

const scale = computed(() => {
    const width = stageWidth.value || slide.value?.W || 320;
    return width / (slide.value?.W || 320);
});

const pieceWidth = computed(() => {
    const s = slide.value;
    return s ? `${s.pw * scale.value}px` : '0px';
});

const pieceHeight = computed(() => {
    const s = slide.value;
    return s ? `${s.ph * scale.value}px` : '0px';
});

const pieceTop = computed(() => {
    const s = slide.value;
    return s ? `${s.y_top * scale.value}px` : '0px';
});

const pieceLeft = computed(() => `${curveValue(d.value) * scale.value}px`);

const thumbLeft = computed(() => `${d.value * scale.value}px`);

const fillWidth = computed(() => {
    const s = slide.value;
    if (!s) return '0px';
    return `${d.value * scale.value + (s.pw * scale.value) / 2}px`;
});

const thumbMax = computed(() => slide.value?.S ?? 0);

const hintText = computed(() => {
    if (checking.value) return '校验中…';
    return slideHint.value;
});

function curveValue(x: number): number {
    const points = slide.value?.curve;
    if (!points || !points.length) return x;
    const first = points[0];
    if (x <= first[0]) return first[1];
    const last = points[points.length - 1];
    if (x >= last[0]) return last[1];
    for (let i = 0; i < points.length - 1; i += 1) {
        const a = points[i];
        const b = points[i + 1];
        if (x >= a[0] && x <= b[0]) {
            const span = b[0] - a[0] || 1;
            return a[1] + ((b[1] - a[1]) * (x - a[0])) / span;
        }
    }
    return last[1];
}

function measure() {
    stageWidth.value = stageRef.value?.clientWidth ?? 0;
}

function resetSlide() {
    d.value = 0;
    traj.value = [];
    dragging.value = false;
    locked.value = false;
    checking.value = false;
    slideState.value = 'idle';
    slideHint.value = '拖动滑块，把拼图补到缺口处';
}

let observer: ResizeObserver | null = null;

function observeStage() {
    observer?.disconnect();
    if (!stageRef.value) return;
    observer = new ResizeObserver(() => measure());
    observer.observe(stageRef.value);
    measure();
}

async function refresh() {
    if (loading.value) return;
    loading.value = true;
    loadError.value = '';
    try {
        const data = await fetchCaptcha();
        challenge.value = data;
        slide.value = data.slide;
        imageCode.value = '';
        resetSlide();
        await nextTick();
        if (data.type === 'slide') observeStage();
    } catch (error) {
        challenge.value = null;
        slide.value = null;
        loadError.value = error instanceof Error ? error.message : '验证码加载失败';
    } finally {
        loading.value = false;
    }
}

/* ---------------- 滑动拼图 ---------------- */

let startX = 0;
let startY = 0;
let startD = 0;
let t0 = 0;

function sample(clientY: number) {
    traj.value.push({
        x: Math.round(d.value * 100) / 100,
        y: Math.round((clientY - startY) * 100) / 100,
        t: Math.round(performance.now() - t0)
    });
    if (traj.value.length > 400) traj.value.splice(0, traj.value.length - 400);
}

function onPointerDown(event: PointerEvent) {
    if (locked.value || checking.value || !slide.value) return;
    dragging.value = true;
    startX = event.clientX;
    startY = event.clientY;
    startD = d.value;
    t0 = performance.now();
    traj.value = [];
    try {
        thumbRef.value?.setPointerCapture(event.pointerId);
    } catch {
        /* 某些浏览器不支持指针捕获，document 监听已足够 */
    }
    sample(event.clientY);
    event.preventDefault();
}

function onPointerMove(event: PointerEvent) {
    if (!dragging.value || !slide.value) return;
    const delta = (event.clientX - startX) / (scale.value || 1);
    d.value = Math.max(0, Math.min(slide.value.S, startD + delta));
    sample(event.clientY);
    event.preventDefault();
}

function onPointerUp(event: PointerEvent) {
    if (!dragging.value) return;
    dragging.value = false;
    sample(event.clientY);
    void commit();
}

function onPointerCancel() {
    if (!dragging.value) return;
    dragging.value = false;
    resetSlide();
    void refresh();
}

async function commit() {
    const current = challenge.value;
    if (!current || !slide.value || locked.value || checking.value) return;
    // 没拖动就没有可校验的位移，交给表单提交时由服务端判定
    if (d.value <= 0.5) return;

    locked.value = true;
    checking.value = true;
    slideState.value = 'idle';
    try {
        await verifySlideCaptcha({
            captcha_token: current.token,
            captcha_x: String(Math.round(d.value * 100) / 100),
            captcha_traj: JSON.stringify(traj.value)
        });
        slideState.value = 'ok';
        slideHint.value = '验证通过，可提交';
        checking.value = false;
    } catch (error) {
        checking.value = false;
        // 图形码站点不该走预校验；真遇到就退回「提交时校验」
        if (error instanceof ApiError && error.code === 'captcha_type') {
            slideState.value = 'ok';
            slideHint.value = '提交时校验';
            return;
        }
        slideState.value = 'fail';
        slideHint.value = '未对齐，正在更换拼图';
        window.setTimeout(() => {
            void refresh();
        }, 700);
    }
}

function onThumbKeydown(event: KeyboardEvent) {
    const current = slide.value;
    if (!current || locked.value || checking.value) return;
    const step = current.S / 24;
    if (event.key === 'ArrowRight' || event.key === 'ArrowUp') {
        d.value = Math.min(current.S, d.value + step);
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowDown') {
        d.value = Math.max(0, d.value - step);
    } else if (event.key === 'Enter' || event.key === ' ') {
        void commit();
        event.preventDefault();
        return;
    } else {
        return;
    }
    if (!t0) {
        t0 = performance.now();
        startY = 0;
        traj.value = [];
    }
    traj.value.push({
        x: Math.round(d.value * 100) / 100,
        y: (traj.value.length % 3) - 1,
        t: Math.round(performance.now() - t0)
    });
    event.preventDefault();
}

/* ---------------- 对外接口 ---------------- */

function payload(): Record<string, string> {
    const current = challenge.value;
    if (!current) return {};
    if (current.type === 'slide') {
        return {
            captcha_token: current.token,
            captcha_x: String(Math.round(d.value * 100) / 100),
            captcha_traj: JSON.stringify(traj.value)
        };
    }
    return { captcha_token: current.token, captcha: imageCode.value.trim() };
}

function isReady(): boolean {
    const current = challenge.value;
    if (!current) return false;
    if (current.type === 'image') return imageCode.value.trim().length > 0;
    return true;
}

defineExpose({ refresh, payload, isReady });

onMounted(() => {
    void refresh();
    document.addEventListener('pointermove', onPointerMove);
    document.addEventListener('pointerup', onPointerUp);
    document.addEventListener('pointercancel', onPointerCancel);
});

onBeforeUnmount(() => {
    observer?.disconnect();
    document.removeEventListener('pointermove', onPointerMove);
    document.removeEventListener('pointerup', onPointerUp);
    document.removeEventListener('pointercancel', onPointerCancel);
});
</script>

<template>
    <div class="field captcha-field">
        <span class="field-label">{{ isSlide ? '滑动拼图验证' : '验证码' }}</span>

        <div v-if="loadError" class="captcha-state">
            <span class="field-hint">{{ loadError }}</span>
            <button type="button" class="btn btn-sm" @click="refresh">
                <RotateCw :size="13" />
                重试
            </button>
        </div>

        <div v-else-if="!challenge" class="captcha-state">
            <span class="field-hint">验证码加载中…</span>
        </div>

        <template v-else-if="isImage">
            <div class="captcha-row">
                <input
                    v-model="imageCode"
                    class="input"
                    type="text"
                    maxlength="8"
                    placeholder="请输入图中字符"
                    autocomplete="off"
                    autocapitalize="none"
                    spellcheck="false"
                />
                <button
                    type="button"
                    class="captcha-img"
                    title="看不清？点击刷新"
                    aria-label="刷新验证码"
                    v-html="challenge.svg"
                    @click="refresh"
                ></button>
                <button
                    type="button"
                    class="captcha-refresh"
                    title="看不清？点击刷新"
                    aria-label="刷新验证码"
                    @click="refresh"
                >
                    <RotateCw :size="14" />
                </button>
            </div>
        </template>

        <div
            v-else
            class="slide-captcha"
            :class="{
                'is-dragging': dragging,
                'is-checking': checking,
                'is-ok': slideState === 'ok',
                'is-fail': slideState === 'fail'
            }"
        >
            <div class="slide-stage">
                <div ref="stageRef" class="slide-bg" v-html="slide?.bg"></div>
                <div
                    class="slide-piece"
                    :style="{ top: pieceTop, left: pieceLeft, width: pieceWidth, height: pieceHeight }"
                    v-html="slide?.piece"
                ></div>
                <button
                    type="button"
                    class="captcha-refresh slide-refresh"
                    title="换一张"
                    aria-label="换一张"
                    @click="refresh"
                >
                    <RotateCw :size="13" />
                </button>
            </div>
            <div class="slide-track">
                <div class="slide-track-fill" :style="{ width: fillWidth }"></div>
                <span class="slide-hint">{{ hintText }}</span>
                <div
                    ref="thumbRef"
                    class="slide-thumb"
                    :style="{ left: thumbLeft, width: pieceWidth }"
                    role="slider"
                    tabindex="0"
                    aria-label="滑动拼图验证"
                    aria-valuemin="0"
                    :aria-valuemax="Math.round(thumbMax)"
                    :aria-valuenow="Math.round(d)"
                    @pointerdown="onPointerDown"
                    @keydown="onThumbKeydown"
                >
                    <ChevronsRight :size="16" />
                </div>
            </div>
        </div>
    </div>
</template>

<style scoped>
.captcha-field {
    display: flex;
    flex-direction: column;
    gap: 6px;
}

.captcha-state {
    display: flex;
    align-items: center;
    gap: 10px;
}

.captcha-row {
    display: flex;
    align-items: center;
    gap: 10px;
}

.captcha-row .input {
    flex: 1 1 auto;
    min-width: 0;
    width: auto;
}

.captcha-img {
    flex: 0 0 auto;
    padding: 0;
    line-height: 0;
    border-radius: 10px;
    border: 1px solid var(--ui-border-color);
    background: var(--ui-control-color, #fff);
    overflow: hidden;
    cursor: pointer;
}

.captcha-refresh {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 40px;
    height: 44px;
    padding: 0;
    border-radius: 10px;
    border: 1px solid var(--ui-border-color);
    background: var(--ui-control-color, #fff);
    color: var(--ui-secondary-text-color);
    cursor: pointer;
}

.captcha-refresh:hover {
    background: color-mix(in srgb, var(--ui-primary-color) 7%, var(--ui-control-color, #fff));
    border-color: var(--ui-control-border-hover-color, var(--ui-border-color));
}

.slide-captcha {
    position: relative;
    width: 100%;
    max-width: 320px;
    user-select: none;
    -webkit-user-select: none;
}

.slide-stage {
    position: relative;
    line-height: 0;
}

.slide-bg {
    position: relative;
    width: 100%;
    border-radius: 10px;
    overflow: hidden;
    border: 1px solid var(--ui-border-color);
    background: var(--ui-card-color, #fff);
}

.slide-bg :deep(img),
.slide-bg :deep(svg) {
    width: 100%;
    height: auto;
    display: block;
}

.slide-piece {
    position: absolute;
    left: 0;
    line-height: 0;
    pointer-events: none;
    filter: drop-shadow(0 1px 2px rgba(0, 0, 0, 0.45));
}

.slide-piece :deep(img),
.slide-piece :deep(svg) {
    width: 100%;
    height: 100%;
    display: block;
}

.slide-refresh {
    position: absolute;
    top: 6px;
    right: 6px;
    width: 30px;
    height: 30px;
    border-radius: 8px;
    z-index: 3;
}

.slide-track {
    position: relative;
    height: 42px;
    margin-top: 10px;
    border-radius: 10px;
    border: 1px solid var(--ui-border-color);
    background: color-mix(in srgb, var(--ui-text-color) 5%, var(--ui-control-color, #fff));
    overflow: hidden;
}

.slide-track-fill {
    position: absolute;
    inset: 0 auto 0 0;
    width: 0;
    background: var(--ui-primary-color);
    opacity: 0.22;
}

.slide-hint {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 13px;
    color: var(--ui-muted-text-color);
    pointer-events: none;
    z-index: 1;
}

.slide-thumb {
    position: absolute;
    left: 0;
    top: 0;
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    border-radius: 10px;
    border: 1px solid var(--ui-border-color);
    background: var(--ui-card-color, #fff);
    color: var(--ui-text-color);
    cursor: grab;
    touch-action: none;
    z-index: 2;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.18);
}

.slide-thumb:active {
    cursor: grabbing;
}

.slide-thumb:focus-visible {
    outline: 2px solid var(--ui-primary-color);
    outline-offset: 2px;
}

.slide-captcha.is-dragging .slide-thumb {
    border-color: var(--ui-primary-color);
}

.slide-captcha.is-checking .slide-thumb {
    border-color: var(--ui-primary-color);
    cursor: progress;
}

.slide-captcha.is-checking .slide-hint {
    color: var(--ui-primary-color);
}

.slide-captcha.is-ok .slide-thumb {
    background: var(--ui-primary-color);
    border-color: var(--ui-primary-color);
    color: var(--ui-primary-foreground, #fff);
}

.slide-captcha.is-ok .slide-track-fill {
    opacity: 0.32;
}

.slide-captcha.is-ok .slide-hint {
    color: var(--ui-primary-color);
    font-weight: 600;
}

.slide-captcha.is-fail .slide-thumb {
    border-color: var(--ui-error-color, #c02b2b);
    color: var(--ui-error-color, #c02b2b);
}

.slide-captcha.is-fail .slide-hint {
    color: var(--ui-error-color, #c02b2b);
    font-weight: 600;
}

.slide-captcha.is-ok .slide-thumb,
.slide-captcha.is-fail .slide-thumb {
    cursor: default;
}
</style>
