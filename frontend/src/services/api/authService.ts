import { apiRequest } from '@/lib/http'
import type {
  AuthUserListItem,
  AuthUserView,
  CreateUserInput,
  LoginInput,
  TokenResponse,
} from '@/types/api'

/**
 * 认证接口。登录请求不携带旧 JWT，401 由登录页自行展示；
 * 其余请求由统一请求层附加 Bearer Token。
 */
export const authService = {
  login(input: LoginInput): Promise<TokenResponse> {
    return apiRequest<TokenResponse>('/api/v1/auth/login', {
      method: 'POST',
      body: input,
      skipAuth: true,
      handleUnauthorized: false,
    })
  },

  me(): Promise<AuthUserView> {
    return apiRequest<AuthUserView>('/api/v1/auth/me', {
      handleUnauthorized: false,
    })
  },

  listUsers(): Promise<AuthUserListItem[]> {
    return apiRequest<AuthUserListItem[]>('/api/v1/auth/users')
  },

  createUser(input: CreateUserInput): Promise<AuthUserView> {
    return apiRequest<AuthUserView>('/api/v1/auth/users', {
      method: 'POST',
      body: input,
    })
  },
}
