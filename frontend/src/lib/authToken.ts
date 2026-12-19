export interface StoredAuthSession {
  accessToken: string
  expiresAt: number
  organizationSlug: string
}

const STORAGE_KEY = 'branchwise.auth.session.v1'

let memorySession: StoredAuthSession | null = null
let unauthorizedHandler: (() => void) | null = null

function isSessionUsable(session: StoredAuthSession | null): session is StoredAuthSession {
  return Boolean(
    session &&
      session.accessToken &&
      Number.isFinite(session.expiresAt) &&
      session.expiresAt > Date.now() + 1_000,
  )
}

function readFromStorage(): StoredAuthSession | null {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<StoredAuthSession>
    if (
      typeof parsed.accessToken !== 'string' ||
      typeof parsed.expiresAt !== 'number' ||
      typeof parsed.organizationSlug !== 'string'
    ) {
      return null
    }
    return {
      accessToken: parsed.accessToken,
      expiresAt: parsed.expiresAt,
      organizationSlug: parsed.organizationSlug,
    }
  } catch {
    return null
  }
}

/** 读取当前标签页缓存的 JWT；过期后立即清除。 */
export function getAuthSession(): StoredAuthSession | null {
  if (!memorySession) {
    memorySession = readFromStorage()
  }
  if (!isSessionUsable(memorySession)) {
    clearAuthSession()
    return null
  }
  return memorySession
}

export function getAccessToken(): string | null {
  return getAuthSession()?.accessToken ?? null
}

export function saveAuthSession(session: StoredAuthSession): void {
  memorySession = session
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session))
  } catch {
    // 隐私模式或存储配额不足时保留内存态；刷新后需重新登录。
  }
}

export function clearAuthSession(): void {
  memorySession = null
  try {
    window.sessionStorage.removeItem(STORAGE_KEY)
  } catch {
    // ignore
  }
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

/** 后端返回 401 时统一清除登录态，由 AuthProvider 切回登录页。 */
export function notifyUnauthorized(): void {
  clearAuthSession()
  unauthorizedHandler?.()
}
