import { effectScope, ref, watch, type Ref } from 'vue';

const COOKIE_MAX_AGE_SECONDS = 60 * 60 * 24 * 365;
const sharedRefs = new Map<string, Ref<unknown>>();
const persistenceScope = effectScope(true);

export function readCookie(key: string): string | null {
    if (typeof document === 'undefined') return null;
    const prefix = `${encodeURIComponent(key)}=`;
    for (const part of document.cookie.split(';')) {
        const trimmed = part.trim();
        if (!trimmed.startsWith(prefix)) continue;
        try {
            return decodeURIComponent(trimmed.slice(prefix.length));
        } catch {
            return trimmed.slice(prefix.length);
        }
    }
    return null;
}

export function writeCookie(key: string, value: string): void {
    if (typeof document === 'undefined') return;
    document.cookie = `${encodeURIComponent(key)}=${encodeURIComponent(value)}; path=/; max-age=${COOKIE_MAX_AGE_SECONDS}; SameSite=Lax`;
}

function removeCookie(key: string): void {
    if (typeof document === 'undefined') return;
    document.cookie = `${encodeURIComponent(key)}=; path=/; max-age=0; SameSite=Lax`;
}

export function listCookieKeys(): string[] {
    if (typeof document === 'undefined') return [];
    return document.cookie
        .split(';')
        .map(part => part.trim().split('=', 1)[0] ?? '')
        .filter(Boolean)
        .map(key => {
            try {
                return decodeURIComponent(key);
            } catch {
                return key;
            }
        });
}

/** Removes every persisted preference whose key starts with `prefix`. */
export function removeCookiesByPrefix(prefix: string): void {
    for (const key of listCookieKeys()) {
        if (key.startsWith(prefix)) removeCookie(key);
    }
}

function readStoredValue<T>(key: string, initialValue: T): T {
    const storedValue = readCookie(key);
    if (storedValue === null) return initialValue;

    if (typeof initialValue === 'number') {
        const parsed = Number(storedValue);
        return Number.isNaN(parsed) ? initialValue : (parsed as T);
    }
    if (typeof initialValue === 'boolean') {
        if (storedValue === 'true') return true as T;
        if (storedValue === 'false') return false as T;
        return initialValue;
    }
    try {
        return JSON.parse(storedValue) as T;
    } catch {
        return storedValue as T;
    }
}

/**
 * Cookie-backed reactive preference store. The legacy name is kept for import compatibility.
 */
export function useLocalStorage<T>(key: string, initialValue: T): Ref<T | null> {
    const existing = sharedRefs.get(key);
    if (existing) return existing as Ref<T | null>;

    const value = ref<T | null>(readStoredValue(key, initialValue)) as Ref<T | null>;
    sharedRefs.set(key, value as Ref<unknown>);

    persistenceScope.run(() => {
        watch(
            value,
            newValue => {
                if (newValue === undefined || newValue === null) {
                    removeCookie(key);
                } else {
                    writeCookie(key, JSON.stringify(newValue));
                }
            },
            { deep: true, flush: 'sync' }
        );
    });

    return value;
}
