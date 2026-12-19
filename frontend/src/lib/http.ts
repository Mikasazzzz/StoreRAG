import { appConfig } from '@/config/env'
import {
  getAccessToken,
  notifyUnauthorized,
} from '@/lib/authToken'

export type ApiErrorKind =
  | 'http'
  | 'timeout'
  | 'network'
  | 'aborted'
  | 'invalid-response'

interface ApiErrorInit {
  status?: number
  kind: ApiErrorKind
  detail?: string
  requestId?: string | null
  traceId?: string | null
}

export class ApiError extends Error {
  readonly status: number | null
  readonly kind: ApiErrorKind
  readonly detail: string
  readonly requestId: string | null
  readonly traceId: string | null

  constructor(message: string, init: ApiErrorInit) {
    super(message)
    this.name = 'ApiError'
    this.status = init.status ?? null
    this.kind = init.kind
    this.detail = init.detail ?? message
    this.requestId = init.requestId ?? null
    this.traceId = init.traceId ?? null
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError
}

/** 把后端 detail 字符串、对象或校验错误数组转换为可展示文案。 */
function extractDetail(payload: unknown): string | null {
  if (payload == null) return null

  if (typeof payload === 'string') {
    const trimmed = payload.trim()
    return trimmed.length > 0 ? trimmed : null
  }

  if (Array.isArray(payload)) {
    const messages = payload
      .map((item) => {
        if (typeof item === 'string') return item
        if (item && typeof item === 'object' && 'msg' in item) {
          return String((item as { msg: unknown }).msg)
        }
        return null
      })
      .filter((item): item is string => Boolean(item))
    return messages.length > 0 ? messages.join('；') : null
  }

  if (typeof payload === 'object') {
    const record = payload as Record<string, unknown>
    if ('detail' in record) {
      return extractDetail(record.detail)
    }
    if (typeof record.message === 'string') {
      return record.message
    }
    try {
      return JSON.stringify(payload).slice(0, 300)
    } catch {
      return null
    }
  }

  return String(payload)
}

export interface ApiRequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  formData?: FormData
  headers?: Record<string, string>
  signal?: AbortSignal
  timeoutMs?: number
  /** 登录等接口不携带旧 JWT。 */
  skipAuth?: boolean
  /** 登录页自行展示 401；默认由全局处理器清除登录态。 */
  handleUnauthorized?: boolean
}

/**
 * 统一请求层：拼接 API 地址、注入 JWT、绑定超时、标准化错误与响应。
 * 角色和权限由后端根据 JWT + PostgreSQL 判断，前端不发送自报身份头。
 */
export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const {
    method = 'GET',
    body,
    formData,
    headers = {},
    signal,
    timeoutMs = appConfig.apiTimeoutMs,
    skipAuth = false,
    handleUnauthorized = true,
  } = options

  const url = `${appConfig.apiBaseUrl}${path.startsWith('/') ? path : `/${path}`}`
  const controller = new AbortController()
  let timedOut = false

  const timer = window.setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)

  const forwardAbort = () => controller.abort()
  signal?.addEventListener('abort', forwardAbort, { once: true })

  const finalHeaders: Record<string, string> = { Accept: 'application/json', ...headers }
  if (!skipAuth) {
    const token = getAccessToken()
    if (token) finalHeaders.Authorization = `Bearer ${token}`
  }
  let requestBody: BodyInit | undefined

  if (formData) {
    requestBody = formData
  } else if (body !== undefined) {
    finalHeaders['Content-Type'] = 'application/json'
    requestBody = JSON.stringify(body)
  }

  try {
    const response = await fetch(url, {
      method,
      headers: finalHeaders,
      body: requestBody,
      signal: controller.signal,
    })

    const requestId = response.headers.get('X-Request-ID')
    const raw = await response.text()
    let payload: unknown = null

    if (raw.trim().length > 0) {
      try {
        payload = JSON.parse(raw)
      } catch {
        payload = raw
      }
    }

    if (!response.ok) {
      if (response.status === 401 && handleUnauthorized && !skipAuth) {
        notifyUnauthorized()
      }
      const detail = extractDetail(payload) ?? `请求失败（HTTP ${response.status}）`
      throw new ApiError(detail, {
        kind: 'http',
        status: response.status,
        detail,
        requestId,
      })
    }

    return payload as T
  } catch (error) {
    if (error instanceof ApiError) throw error

    if (timedOut) {
      throw new ApiError('请求超时，请检查网络或稍后重试', {
        kind: 'timeout',
        detail: `超过 ${Math.round(timeoutMs / 1000)} 秒未响应`,
      })
    }

    if (signal?.aborted) {
      throw new ApiError('请求已取消', { kind: 'aborted', detail: '用户取消了本次请求' })
    }

    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError('请求已取消', { kind: 'aborted', detail: '请求被中止' })
    }

    throw new ApiError('无法连接到后端服务，请确认 API 已启动或切换到演示模式', {
      kind: 'network',
      detail: error instanceof Error ? error.message : String(error),
    })
  } finally {
    window.clearTimeout(timer)
    signal?.removeEventListener('abort', forwardAbort)
  }
}

/** 将错误转换为界面可读文案；保留后端 detail，但绝不展示敏感头信息。 */
export function describeError(error: unknown): string {
  if (isApiError(error)) {
    if (error.kind === 'timeout') return '请求超时，后端可能仍在处理，请稍后重试'
    if (error.kind === 'network') return '连接不到后端服务，请检查 API 地址或网络'
    if (error.kind === 'aborted') return '请求已取消'
    switch (error.status) {
      case 401:
        return error.detail || '登录状态无效，请重新登录'
      case 403:
        return error.detail || '当前角色没有执行该操作的权限'
      case 404:
        return error.detail || '请求的资源不存在'
      case 409:
        return error.detail || '当前状态与请求冲突，请刷新后重试'
      case 410:
        return error.detail || '确认窗口已过期，请重新发起申请'
      case 422:
        return error.detail || '提交的内容不符合要求'
      case 503:
        return error.detail || '相关能力暂不可用，请稍后重试'
      default:
        return error.detail || '服务暂不可用，请稍后重试'
    }
  }

  return error instanceof Error ? error.message : '发生未知错误'
}
