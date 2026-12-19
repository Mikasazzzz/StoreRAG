import type { WorkspaceBackend } from '@/types/workspace'
import { appConfig } from '@/config/env'
import { ApiBackend } from './api/ApiBackend'
import { MockBackend } from './mock/MockBackend'

export { MockBackend } from './mock/MockBackend'

/**
 * 严格分离两种数据来源：
 * - mock：浏览器内存演示数据，默认模式；
 * - api：真实 FastAPI，地址由 VITE_API_BASE_URL 或 Vite 代理决定。
 */
export function createBackend(): WorkspaceBackend {
  if (appConfig.isMock) {
    return new MockBackend({ role: appConfig.demoRole })
  }
  return new ApiBackend()
}
