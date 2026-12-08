<script setup lang="ts">
/**
 * 管理后台 · 审计日志：各用户的操作记录。
 *
 * 每条记录展示用户名、IP 地址、操作内容与操作时间（服务端按时间倒序分页）。
 * IP 为 127.0.0.1 的记录由服务端过滤（`audit.exclude_ips`），不在列表中出现。
 * 非管理员由路由守卫挡在 404（服务端接口同样返回 404，双重防线）。
 */
import { onMounted, ref } from 'vue';
import { RefreshCw, ScrollText, Search } from 'lucide-vue-next';

import { api, type AdminAuditPage } from '@/api/client';
import { useToast } from '@/composables/useToast';
import { formatRelative } from '@/lib/format';

const toast = useToast();

const loading = ref(false);
const query = ref('');
const logs = ref<AdminAuditPage | null>(null);

async function load(page = 1) {
    if (loading.value) return;
    loading.value = true;
    try {
        logs.value = await api.get<AdminAuditPage>('/admin/audit-logs', {
            q: query.value.trim(),
            page,
            per_page: 20
        });
    } catch (error) {
        toast.error(error instanceof Error ? error.message : '加载审计日志失败');
    } finally {
        loading.value = false;
    }
}

function search() {
    void load(1);
}

function reset() {
    query.value = '';
    void load(1);
}

function gotoPage(page: number) {
    if (!logs.value) return;
    if (page < 1 || page > logs.value.pages || page === logs.value.page) return;
    void load(page);
}

onMounted(() => void load(1));
</script>

<template>
    <div class="stack">
        <header class="page-head">
            <div>
                <h1 class="page-title">审计日志</h1>
                <p class="page-sub">
                    各用户的操作记录 · 共 {{ logs?.total ?? 0 }} 条
                    <template v-if="logs?.excluded_ips.length">
                        · 已隐藏 IP {{ logs.excluded_ips.join('、') }} 的记录
                    </template>
                </p>
            </div>
            <div class="page-actions">
                <button type="button" class="btn btn-ghost" :disabled="loading" @click="load(logs?.page ?? 1)">
                    <RefreshCw :size="15" />
                    {{ loading ? '刷新中…' : '刷新' }}
                </button>
            </div>
        </header>

        <section class="card">
            <div class="card-head">
                <div>
                    <h2 class="card-title"><ScrollText :size="15" /> 操作记录</h2>
                    <p class="card-subtitle">只记录写操作（新建 / 修改 / 删除等），按时间倒序</p>
                </div>
                <div class="row" style="gap: 8px">
                    <div class="audit-search">
                        <Search :size="14" class="audit-search-icon" />
                        <input
                            v-model="query"
                            class="input"
                            type="search"
                            placeholder="搜索用户名 / IP / 操作"
                            @keyup.enter="search"
                        />
                    </div>
                    <button type="button" class="btn btn-sm" :disabled="loading" @click="search">搜索</button>
                    <button type="button" class="btn btn-sm btn-ghost" :disabled="!query" @click="reset">清空</button>
                </div>
            </div>

            <p v-if="loading && !logs" class="empty-hint">加载中…</p>
            <p v-else-if="!logs?.items.length" class="empty-hint">暂无操作记录</p>

            <div v-else class="audit-table-wrap">
                <table class="table">
                    <thead>
                        <tr>
                            <th>用户名</th>
                            <th>IP 地址</th>
                            <th>操作内容</th>
                            <th>操作时间</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr v-for="item in logs.items" :key="item.id || `${item.user}-${item.time}`">
                            <td class="mono">{{ item.user || '—' }}</td>
                            <td class="mono">{{ item.ip || '—' }}</td>
                            <td>
                                <span class="audit-action">{{ item.action || '—' }}</span>
                                <span v-if="item.path" class="audit-path mono">{{ item.method }} {{ item.path }}</span>
                            </td>
                            <td>
                                <span class="mono">{{ item.time_text || '—' }}</span>
                                <span v-if="item.time" class="audit-rel">{{ formatRelative(item.time) }}</span>
                            </td>
                        </tr>
                    </tbody>
                </table>
            </div>

            <div v-if="logs && logs.pages > 1" class="audit-pager">
                <button
                    type="button"
                    class="btn btn-sm btn-ghost"
                    :disabled="logs.page <= 1 || loading"
                    @click="gotoPage(logs.page - 1)"
                >
                    上一页
                </button>
                <span class="small muted">{{ logs.page }} / {{ logs.pages }}</span>
                <button
                    type="button"
                    class="btn btn-sm btn-ghost"
                    :disabled="logs.page >= logs.pages || loading"
                    @click="gotoPage(logs.page + 1)"
                >
                    下一页
                </button>
            </div>
        </section>
    </div>
</template>

<style scoped>
.audit-search {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: 6px;
}

.audit-search .input {
    padding-left: 28px;
    min-width: 200px;
}

.audit-search-icon {
    position: absolute;
    left: 9px;
    color: var(--ui-muted-text-color);
    pointer-events: none;
}

.audit-table-wrap {
    overflow-x: auto;
}

.audit-action {
    display: block;
    font-size: 13px;
}

.audit-path {
    display: block;
    margin-top: 2px;
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
    word-break: break-all;
}

.audit-rel {
    display: block;
    margin-top: 2px;
    font-size: 11.5px;
    color: var(--ui-muted-text-color);
}

.audit-pager {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 10px;
    margin-top: 12px;
}
</style>
