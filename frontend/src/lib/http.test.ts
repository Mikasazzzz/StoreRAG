import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiRequest } from './http'
import {
  clearAuthSession,
  getAccessToken,
  saveAuthSession,
} from './authToken'

function stubResponse(payload: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'X-Request-ID': 'trace-test-1' }),
    text: async () => (typeof payload === 'string' ? payload : JSON.stringify(payload)),
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
  clearAuthSession()
})

describe('apiRequest', () => {
  it('parses a successful JSON response and sends JSON body', async () => {
    const fetchMock = vi.fn().mockResolvedValue(stubResponse({ answer: 'ok' }))
    vi.stubGlobal('fetch', fetchMock)

    const result = await apiRequest<{ answer: string }>('/api/v1/chat', {
      method: 'POST',
      body: { question: 'test' },
    })

    expect(result.answer).toBe('ok')
    const [, init] = fetchMock.mock.calls[0]
    expect(init.method).toBe('POST')
    expect(init.headers['Content-Type']).toBe('application/json')
    expect(init.body).toBe(JSON.stringify({ question: 'test' }))
  })

  it('maps FastAPI detail into ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(stubResponse({ detail: '文档不存在' }, 404)))

    await expect(apiRequest('/api/v1/documents/missing')).rejects.toMatchObject({
      name: 'ApiError',
      status: 404,
      detail: '文档不存在',
      kind: 'http',
    })
  })

  it('maps validation error arrays into readable detail', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        stubResponse({ detail: [{ msg: '问题不能为空' }, { msg: '字段过短' }] }, 422),
      ),
    )

    await expect(apiRequest('/api/v1/chat', { method: 'POST', body: {} })).rejects.toMatchObject({
      status: 422,
      detail: '问题不能为空；字段过短',
    })
  })

  it('aborts with a timeout ApiError', async () => {
    vi.useFakeTimers()
    vi.stubGlobal(
      'fetch',
      vi.fn(
        (_url: string, init: RequestInit) =>
          new Promise((_resolve, reject) => {
            init.signal?.addEventListener('abort', () => {
              reject(new DOMException('Aborted', 'AbortError'))
            })
          }),
      ),
    )

    const request = apiRequest('/slow', { timeoutMs: 20 })
    const assertion = expect(request).rejects.toMatchObject({ kind: 'timeout' })
    await vi.advanceTimersByTimeAsync(25)
    await assertion
  })

  it('keeps network failures distinguishable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))

    await expect(apiRequest('/api/v1/chat')).rejects.toMatchObject({
      kind: 'network',
    })
  })

  it('exposes request id from response headers', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(stubResponse({ detail: '权限不足' }, 403)))

    try {
      await apiRequest('/api/v1/tools/audit')
      throw new Error('should throw')
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError)
      expect((error as ApiError).requestId).toBe('trace-test-1')
    }
  })

  it('attaches the JWT bearer token to authenticated requests', async () => {
    saveAuthSession({
      accessToken: 'jwt-token-for-test',
      expiresAt: Date.now() + 60_000,
      organizationSlug: 'branchwise',
    })
    const fetchMock = vi.fn().mockResolvedValue(stubResponse({ role: 'admin' }))
    vi.stubGlobal('fetch', fetchMock)

    await apiRequest('/api/v1/auth/me')

    const [, init] = fetchMock.mock.calls[0]
    expect(init.headers.Authorization).toBe('Bearer jwt-token-for-test')
  })

  it('does not attach a token to the login request', async () => {
    saveAuthSession({
      accessToken: 'stale-token',
      expiresAt: Date.now() + 60_000,
      organizationSlug: 'branchwise',
    })
    const fetchMock = vi.fn().mockResolvedValue(stubResponse({ access_token: 'new' }))
    vi.stubGlobal('fetch', fetchMock)

    await apiRequest('/api/v1/auth/login', {
      method: 'POST',
      body: { email: 'a@b.com' },
      skipAuth: true,
      handleUnauthorized: false,
    })

    const [, init] = fetchMock.mock.calls[0]
    expect(init.headers.Authorization).toBeUndefined()
  })

  it('clears the cached session when the backend returns 401', async () => {
    saveAuthSession({
      accessToken: 'expired-token',
      expiresAt: Date.now() + 60_000,
      organizationSlug: 'branchwise',
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(stubResponse({ detail: '登录已过期' }, 401)))

    await expect(apiRequest('/api/v1/documents/')).rejects.toMatchObject({
      status: 401,
    })
    expect(getAccessToken()).toBeNull()
  })
})
