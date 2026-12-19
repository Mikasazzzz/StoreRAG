import type { DataMode, Role } from '@/types/api'

const env = import.meta.env

function trimTrailingSlash(value: string): string {
  return value.replace(/\/+$/, '')
}

function readRole(value: string | undefined, fallback: Role): Role {
  return value === 'viewer' || value === 'editor' || value === 'admin' ? value : fallback
}

function readPositiveInt(value: string | undefined, fallback: number): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) && parsed > 0 ? Math.round(parsed) : fallback
}

const rawMode = (env.VITE_DATA_MODE ?? 'mock').trim().toLowerCase()
const dataMode: DataMode = rawMode === 'api' ? 'api' : 'mock'

export const appConfig = {
  dataMode,
  apiBaseUrl: trimTrailingSlash(env.VITE_API_BASE_URL ?? ''),
  apiTimeoutMs: readPositiveInt(env.VITE_API_TIMEOUT_MS, 20_000),
  chatTimeoutMs: readPositiveInt(env.VITE_CHAT_TIMEOUT_MS, 300_000),
  defaultOrganizationSlug: (env.VITE_DEFAULT_ORG_SLUG ?? '').trim(),
  demoRole: readRole(env.VITE_DEMO_ROLE, 'editor'),
  maxUploadMb: readPositiveInt(env.VITE_MAX_UPLOAD_MB, 10),
  isMock: dataMode === 'mock',
} as const

export const storageKeys = {
  sessions: 'branchwise.sessions.v1',
} as const

/** 会话历史按用户隔离，避免同一浏览器切换账号后互相看到对话。 */
export function sessionStorageKey(scope: string): string {
  const safeScope = scope.replace(/[^A-Za-z0-9_-]/g, '').slice(0, 64) || 'anonymous'
  return `${storageKeys.sessions}.${safeScope}`
}
