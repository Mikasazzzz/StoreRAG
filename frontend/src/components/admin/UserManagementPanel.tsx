import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  Check,
  Copy,
  KeyRound,
  Mail,
  ShieldCheck,
  UserPlus,
  Users,
} from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { Skeleton } from '@/components/common/Skeleton'
import { describeError } from '@/lib/http'
import { authService } from '@/services/api/authService'
import type { AuthUserListItem, AuthUserView, Role } from '@/types/api'

const CREATE_ROLES: Array<{ value: Role; label: string; hint: string }> = [
  { value: 'viewer', label: '门店员工', hint: '只读问答与被共享的文档' },
  { value: 'editor', label: '运营编辑', hint: '上传、共享和删除自己的文档' },
  { value: 'admin', label: '管理员', hint: '管理成员、审计和运行指标' },
]

const ROLE_LABEL: Record<Role, string> = {
  viewer: '门店员工',
  editor: '运营编辑',
  admin: '管理员',
}

export function UserManagementPanel() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<Role>('viewer')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [created, setCreated] = useState<AuthUserView | null>(null)
  const [copied, setCopied] = useState(false)
  const [users, setUsers] = useState<AuthUserListItem[]>([])
  const [loadingUsers, setLoadingUsers] = useState(true)
  const [usersError, setUsersError] = useState<string | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)

  const loadUsers = useCallback(async () => {
    setLoadingUsers(true)
    setUsersError(null)
    try {
      setUsers(await authService.listUsers())
    } catch (loadError) {
      setUsersError(describeError(loadError))
    } finally {
      setLoadingUsers(false)
    }
  }, [])

  useEffect(() => {
    void loadUsers()
  }, [loadUsers])

  const copyUserIdValue = async (value: string) => {
    try {
      await navigator.clipboard.writeText(value)
      setCopiedId(value)
      window.setTimeout(() => setCopiedId(null), 1500)
    } catch {
      setCopiedId(null)
    }
  }

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (submitting) return
    setError(null)

    if (!email.trim() || password.length < 12) {
      setError('请输入有效邮箱，密码至少 12 位')
      return
    }

    setSubmitting(true)
    try {
      const user = await authService.createUser({
        email: email.trim().toLowerCase(),
        password,
        role,
      })
      setCreated(user)
      setEmail('')
      setPassword('')
      setCopied(false)
      await loadUsers()
    } catch (createError) {
      setError(describeError(createError))
    } finally {
      setSubmitting(false)
    }
  }

  const copyUserId = async () => {
    if (!created) return
    try {
      await navigator.clipboard.writeText(created.user_id)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1600)
    } catch {
      setCopied(false)
    }
  }

  return (
    <div className="mx-auto max-w-[560px] space-y-4">
      <div className="rounded-xl border border-line bg-paper p-4">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-1.5 text-[12.5px] font-semibold text-ink">
              <Users className="size-3.5 text-brand-500" />
              组织成员
            </h3>
            <p className="mt-0.5 text-[10px] text-ink-muted">
              当前组织的成员与 RBAC 角色，共享文档时可直接复制用户 ID。
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadUsers()}
            className="rounded-lg border border-line px-2 py-1 text-[9.5px] text-ink-soft hover:border-brand-200"
          >
            刷新
          </button>
        </div>

        {loadingUsers ? (
          <div className="mt-3 space-y-1.5">
            <Skeleton className="h-9 w-full rounded-lg" />
            <Skeleton className="h-9 w-4/5 rounded-lg" />
          </div>
        ) : usersError ? (
          <p className="mt-3 rounded-lg border border-[#f0d6d0] bg-[#fdf6f3] px-2.5 py-2 text-[10px] text-[#8e352b]">
            {usersError}
          </p>
        ) : (
          <div className="mt-3 space-y-1.5">
            {users.map((user) => (
              <div
                key={user.user_id}
                className="flex items-center gap-2 rounded-lg border border-line/70 bg-[#fbfcf9] px-2.5 py-2"
              >
                <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-brand-50 text-[10px] font-semibold text-brand-700">
                  {(user.email ?? '?').slice(0, 1).toUpperCase()}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[10.5px] font-medium text-ink">
                    {user.email ?? user.user_id}
                  </p>
                  <p className="truncate font-mono text-[8.5px] text-ink-muted">
                    {user.user_id}
                  </p>
                </div>
                <Badge tone={user.role === 'admin' ? 'apricot' : 'gray'}>
                  {ROLE_LABEL[user.role]}
                </Badge>
                {!user.is_active && <Badge tone="red">已停用</Badge>}
                <button
                  type="button"
                  onClick={() => void copyUserIdValue(user.user_id)}
                  aria-label={`复制 ${user.email ?? user.user_id} 的用户 ID`}
                  className="flex size-6 shrink-0 items-center justify-center rounded-md text-ink-muted hover:bg-ink/5"
                >
                  {copiedId === user.user_id ? (
                    <Check className="size-3 text-[#3d8a5f]" />
                  ) : (
                    <Copy className="size-3" />
                  )}
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="rounded-xl border border-line bg-paper p-4">
        <div className="flex items-start gap-2.5">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600">
            <UserPlus className="size-4" />
          </span>
          <div>
            <h3 className="text-[12.5px] font-semibold text-ink">创建组织成员</h3>
            <p className="mt-0.5 text-[10px] leading-relaxed text-ink-muted">
              新用户只会加入你当前所在的组织。角色权限由后端 RBAC 统一判断。
            </p>
          </div>
        </div>

        <form onSubmit={submit} className="mt-4 space-y-3">
          <div>
            <label htmlFor="new-user-email" className="mb-1 block text-[10.5px] font-medium text-ink-soft">
              邮箱
            </label>
            <div className="relative">
              <Mail className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-muted" />
              <input
                id="new-user-email"
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="member@company.com"
                autoComplete="off"
                className="h-10 w-full rounded-xl border border-line bg-cream/50 pl-8 pr-3 text-[12px] text-ink outline-none focus:border-brand-300 focus:bg-white"
              />
            </div>
          </div>

          <div>
            <label htmlFor="new-user-password" className="mb-1 block text-[10.5px] font-medium text-ink-soft">
              初始密码 <span className="text-ink-muted">（至少 12 位）</span>
            </label>
            <div className="relative">
              <KeyRound className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-muted" />
              <input
                id="new-user-password"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder="设置一个至少 12 位的密码"
                autoComplete="new-password"
                className="h-10 w-full rounded-xl border border-line bg-cream/50 pl-8 pr-3 text-[12px] text-ink outline-none focus:border-brand-300 focus:bg-white"
              />
            </div>
          </div>

          <fieldset>
            <legend className="mb-1.5 text-[10.5px] font-medium text-ink-soft">角色</legend>
            <div className="grid gap-1.5 sm:grid-cols-3">
              {CREATE_ROLES.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  onClick={() => setRole(item.value)}
                  className={`rounded-xl border px-2.5 py-2 text-left transition-colors ${
                    role === item.value
                      ? 'border-brand-300 bg-brand-50'
                      : 'border-line bg-paper hover:border-brand-200'
                  }`}
                >
                  <span className="flex items-center gap-1">
                    <span className="text-[10.5px] font-medium text-ink">{item.label}</span>
                    {role === item.value && <Check className="size-3 text-brand-600" />}
                  </span>
                  <span className="mt-0.5 block text-[8.5px] leading-snug text-ink-muted">
                    {item.hint}
                  </span>
                </button>
              ))}
            </div>
          </fieldset>

          {error && (
            <div
              role="alert"
              className="rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] px-3 py-2 text-[10.5px] leading-relaxed text-[#8e352b]"
            >
              {error}
            </div>
          )}

          <div className="flex items-center justify-between gap-2 pt-1">
            <p className="text-[9px] text-ink-muted">创建后请通过安全渠道把初始密码交给成员。</p>
            <Button type="submit" size="sm" loading={submitting} disabled={submitting}>
              创建成员
            </Button>
          </div>
        </form>
      </div>

      {created && (
        <div className="rounded-xl border border-[#d7e7dc] bg-[#f4faf5] p-3.5">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold text-[#2f6b4f]">
            <ShieldCheck className="size-3.5" />
            成员创建成功
          </div>
          <div className="mt-2 space-y-1.5 text-[10.5px]">
            <p className="flex items-center justify-between gap-3">
              <span className="text-ink-muted">邮箱</span>
              <span className="font-medium text-ink">{created.email}</span>
            </p>
            <p className="flex items-center justify-between gap-3">
              <span className="text-ink-muted">角色</span>
              <Badge tone="brand">{created.role}</Badge>
            </p>
            <div className="flex items-center justify-between gap-2">
              <span className="shrink-0 text-ink-muted">用户 ID</span>
              <span className="min-w-0 flex-1 truncate text-right font-mono text-[9.5px] text-ink-soft">
                {created.user_id}
              </span>
              <button
                type="button"
                onClick={() => void copyUserId()}
                className="flex shrink-0 items-center gap-1 rounded-md border border-line bg-paper px-1.5 py-1 text-[9px] text-ink-soft hover:border-brand-200"
              >
                {copied ? <Check className="size-2.5 text-[#3d8a5f]" /> : <Copy className="size-2.5" />}
                {copied ? '已复制' : '复制'}
              </button>
            </div>
          </div>
          <p className="mt-2 flex items-start gap-1.5 border-t border-[#d7e7dc] pt-2 text-[9px] leading-relaxed text-[#4f715e]">
            <Users className="mt-[1px] size-3 shrink-0" />
            在文档共享中使用用户 ID 授权；团队成员列表会显示在上方。
          </p>
        </div>
      )}
    </div>
  )
}
