import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type PropsWithChildren,
} from 'react'
import { appConfig } from '@/config/env'
import { DEMO_USERS, ROLE_META, isRole } from '@/config/roles'
import { useBackend } from '@/context/BackendContext'
import {
  clearAuthSession,
  getAuthSession,
  saveAuthSession,
  setUnauthorizedHandler,
} from '@/lib/authToken'
import { authService } from '@/services/api/authService'
import { MockBackend } from '@/services/mock/MockBackend'
import type { AppUser, AuthUserView, Role } from '@/types/api'

export type AuthStatus = 'loading' | 'authenticated' | 'unauthenticated'

export interface LoginPayload {
  email: string
  password: string
  organizationSlug: string
}

interface AuthContextValue {
  status: AuthStatus
  user: AppUser | null
  token: string | null
  isMock: boolean
  organizationSlug: string | null
  demoRole: Role | null
  login: (payload: LoginPayload) => Promise<void>
  logout: () => void
  changeDemoRole: (role: Role) => void
}

const AuthContext = createContext<AuthContextValue | null>(null)

function nameFromEmail(email: string | null | undefined): string {
  if (!email) return '当前用户'
  return email.split('@')[0] || '当前用户'
}

function mapAuthUser(view: AuthUserView, organizationSlug: string): AppUser {
  const role: Role = isRole(view.role) ? view.role : 'viewer'
  return {
    id: view.user_id,
    name: nameFromEmail(view.email),
    role,
    department: `${organizationSlug || '当前组织'} · ${ROLE_META[role].label}`,
    email: view.email,
    organizationId: view.organization_id,
    organizationSlug,
    isDemo: false,
  }
}

function demoUser(role: Role): AppUser {
  return {
    id: DEMO_USERS[role].id,
    name: DEMO_USERS[role].name,
    role,
    department: ROLE_META[role].department,
    email: `${DEMO_USERS[role].id}@branchwise.demo`,
    organizationId: 'demo-organization',
    organizationSlug: 'branchwise-demo',
    organizationName: '门店知行业务演示',
    isDemo: true,
  }
}

export function AuthProvider({ children }: PropsWithChildren) {
  const backend = useBackend()
  const isMock = backend.mode === 'mock'
  const [status, setStatus] = useState<AuthStatus>(() => {
    if (isMock) return 'authenticated'
    return getAuthSession() ? 'loading' : 'unauthenticated'
  })
  const [user, setUser] = useState<AppUser | null>(() =>
    isMock ? demoUser(appConfig.demoRole) : null,
  )
  const [demoRole, setDemoRole] = useState<Role>(appConfig.demoRole)
  const [token, setToken] = useState<string | null>(null)
  const [expiresAt, setExpiresAt] = useState<number | null>(null)
  const [organizationSlug, setOrganizationSlug] = useState<string | null>(null)

  // Mock 模式：角色切换只改变演示界面与 Mock 权限。
  useEffect(() => {
    if (!isMock) return
    if (backend instanceof MockBackend) {
      backend.setDemoRole(demoRole)
    }
    setUser(demoUser(demoRole))
    setStatus('authenticated')
  }, [backend, demoRole, isMock])

  const logout = useCallback(() => {
    clearAuthSession()
    setToken(null)
    setExpiresAt(null)
    setOrganizationSlug(null)
    setUser(null)
    setStatus('unauthenticated')
  }, [])

  const login = useCallback(
    async (payload: LoginPayload) => {
      const response = await authService.login({
        email: payload.email,
        password: payload.password,
        organization_slug: payload.organizationSlug,
      })

      const nextSession = {
        accessToken: response.access_token,
        expiresAt: Date.now() + response.expires_in * 1000,
        organizationSlug: payload.organizationSlug,
      }
      saveAuthSession(nextSession)
      setToken(nextSession.accessToken)
      setExpiresAt(nextSession.expiresAt)
      setOrganizationSlug(payload.organizationSlug)

      try {
        const current = await authService.me()
        setUser(mapAuthUser(current, payload.organizationSlug))
        setStatus('authenticated')
      } catch (error) {
        clearAuthSession()
        setToken(null)
        setExpiresAt(null)
        setOrganizationSlug(null)
        setStatus('unauthenticated')
        throw error
      }
    },
    [],
  )

  const changeDemoRole = useCallback(
    (role: Role) => {
      if (!isMock) return
      setDemoRole(role)
    },
    [isMock],
  )

  // 统一处理 401：token 过期、用户被禁用或成员资格失效时回到登录页。
  useEffect(() => {
    if (isMock) return
    setUnauthorizedHandler(() => {
      setToken(null)
      setExpiresAt(null)
      setOrganizationSlug(null)
      setUser(null)
      setStatus('unauthenticated')
    })
    return () => setUnauthorizedHandler(null)
  }, [isMock])

  // 启动时用已保存的 JWT 调用 /auth/me 校验用户、组织与角色。
  useEffect(() => {
    if (isMock) return
    const session = getAuthSession()
    if (!session) {
      setStatus('unauthenticated')
      return
    }

    let alive = true
    setStatus('loading')
    setToken(session.accessToken)
    setExpiresAt(session.expiresAt)
    setOrganizationSlug(session.organizationSlug)

    authService
      .me()
      .then((current) => {
        if (!alive) return
        setUser(mapAuthUser(current, session.organizationSlug))
        setStatus('authenticated')
      })
      .catch(() => {
        if (!alive) return
        clearAuthSession()
        setToken(null)
        setExpiresAt(null)
        setOrganizationSlug(null)
        setStatus('unauthenticated')
      })

    return () => {
      alive = false
    }
  }, [isMock])

  // JWT 到期后自动登出，避免继续发送必然失败的请求。
  useEffect(() => {
    if (isMock || status !== 'authenticated' || !expiresAt) return
    const remaining = expiresAt - Date.now()
    if (remaining <= 0) {
      logout()
      return
    }
    const timer = window.setTimeout(logout, remaining)
    return () => window.clearTimeout(timer)
  }, [expiresAt, isMock, logout, status])

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      token,
      isMock,
      organizationSlug,
      demoRole: isMock ? demoRole : null,
      login,
      logout,
      changeDemoRole,
    }),
    [changeDemoRole, demoRole, isMock, login, logout, organizationSlug, status, token, user],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth 必须在 AuthProvider 内使用')
  return value
}
