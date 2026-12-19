import { useState, type FormEvent } from 'react'
import {
  BookOpenCheck,
  Building2,
  Eye,
  EyeOff,
  FileLock2,
  LockKeyhole,
  Mail,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import { BrandLockup, BrandMark } from '@/components/brand/Brand'
import { Button } from '@/components/common/Button'
import { appConfig } from '@/config/env'
import { useAuth } from '@/context/AuthContext'
import { describeError } from '@/lib/http'
import { cn } from '@/lib/cn'

const FEATURES = [
  {
    icon: BookOpenCheck,
    title: '可追溯的门店知识',
    text: '每个回答附带 SOP 引用与原文片段。',
  },
  {
    icon: FileLock2,
    title: '文档级访问控制',
    text: '只检索你被授权阅读的门店文档。',
  },
  {
    icon: ShieldCheck,
    title: '受控操作与审计',
    text: '删除需二次确认，关键操作全部留痕。',
  },
]

export function LoginScreen() {
  const { login } = useAuth()
  const [organizationSlug, setOrganizationSlug] = useState(appConfig.defaultOrganizationSlug)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (submitting) return

    const org = organizationSlug.trim()
    const account = email.trim()

    if (!org || !account || !password) {
      setError('请填写组织标识、邮箱和密码')
      return
    }

    setSubmitting(true)
    setError(null)
    try {
      await login({ email: account, password, organizationSlug: org })
    } catch (loginError) {
      setError(describeError(loginError))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="flex min-h-[100dvh] items-center justify-center bg-[#e8ede7] p-0 sm:p-4">
      <div className="flex min-h-[100dvh] w-full max-w-[1120px] overflow-hidden border border-line/80 bg-paper shadow-float sm:min-h-0 sm:rounded-[28px]">
        <aside className="relative hidden w-[44%] shrink-0 flex-col justify-between overflow-hidden bg-brand-800 p-8 text-[#f4f1e8] lg:flex">
          <div className="pointer-events-none absolute -right-20 -top-24 size-72 rounded-full border border-white/[0.06]" />
          <div className="pointer-events-none absolute -bottom-32 -left-20 size-80 rounded-full border border-white/[0.05]" />
          <div className="relative">
            <BrandLockup tone="dark" />
            <p className="mt-14 text-[10px] font-semibold tracking-[0.18em] text-apricot uppercase">
              BranchWise Workspace
            </p>
            <h1 className="mt-3 text-[32px] font-semibold leading-[1.25] tracking-[-0.03em]">
              把总部制度，
              <span className="block text-[#e9c79b]">问清楚。</span>
            </h1>
            <p className="mt-4 max-w-[340px] text-[12.5px] leading-relaxed text-[#b8cdc6]">
              面向门店运营的智能知识助手。登录后，检索范围、文档共享和操作权限都与你的组织身份一致。
            </p>
          </div>

          <div className="relative mt-10 space-y-3">
            {FEATURES.map((feature) => (
              <div
                key={feature.title}
                className="flex items-start gap-3 rounded-xl border border-white/[0.08] bg-white/[0.035] px-3 py-2.5"
              >
                <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-white/[0.08] text-apricot">
                  <feature.icon className="size-3.5" strokeWidth={1.8} />
                </span>
                <div>
                  <p className="text-[11px] font-medium text-[#eef4ef]">{feature.title}</p>
                  <p className="mt-0.5 text-[10px] leading-relaxed text-[#8fb0a7]">
                    {feature.text}
                  </p>
                </div>
              </div>
            ))}
          </div>

          <p className="relative mt-10 text-[9.5px] tracking-wide text-[#7fa39a]">
            JWT 身份认证 · RBAC 角色权限 · 文档级 ACL
          </p>
        </aside>

        <section className="flex flex-1 flex-col justify-center px-5 py-8 sm:px-10 lg:px-14">
          <div className="mx-auto w-full max-w-[390px]">
            <div className="mb-7 flex items-center gap-2.5 lg:hidden">
              <BrandMark size={34} />
              <div>
                <p className="text-[17px] font-semibold tracking-tight text-ink">门店知行</p>
                <p className="text-[9.5px] tracking-[0.12em] text-ink-muted">BRANCHWISE</p>
              </div>
            </div>

            <div className="inline-flex items-center gap-1.5 rounded-full border border-line bg-cream px-2.5 py-1 text-[9.5px] font-medium text-ink-soft">
              <Sparkles className="size-3 text-brand-500" />
              运营工作台
            </div>
            <h2 className="mt-3 text-[24px] font-semibold tracking-[-0.02em] text-ink">
              登录门店知行
            </h2>
            <p className="mt-1.5 text-[12px] leading-relaxed text-ink-muted">
              使用组织管理员创建的账号登录。登录状态在当前标签页内有效。
            </p>

            <form onSubmit={handleSubmit} className="mt-6 space-y-3.5">
              <div>
                <label
                  htmlFor="login-org"
                  className="mb-1.5 flex items-center gap-1 text-[11px] font-medium text-ink-soft"
                >
                  <Building2 className="size-3 text-ink-muted" />
                  组织标识
                </label>
                <input
                  id="login-org"
                  value={organizationSlug}
                  onChange={(event) => setOrganizationSlug(event.target.value)}
                  placeholder="例如：branchwise"
                  autoComplete="organization"
                  spellCheck={false}
                  className="h-11 w-full rounded-xl border border-line bg-cream/60 px-3 text-[13px] text-ink outline-none transition-colors placeholder:text-[#9aa59f] focus:border-brand-300 focus:bg-white"
                />
              </div>

              <div>
                <label
                  htmlFor="login-email"
                  className="mb-1.5 flex items-center gap-1 text-[11px] font-medium text-ink-soft"
                >
                  <Mail className="size-3 text-ink-muted" />
                  邮箱
                </label>
                <input
                  id="login-email"
                  type="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="you@company.com"
                  autoComplete="username"
                  className="h-11 w-full rounded-xl border border-line bg-cream/60 px-3 text-[13px] text-ink outline-none transition-colors placeholder:text-[#9aa59f] focus:border-brand-300 focus:bg-white"
                />
              </div>

              <div>
                <label
                  htmlFor="login-password"
                  className="mb-1.5 flex items-center gap-1 text-[11px] font-medium text-ink-soft"
                >
                  <LockKeyhole className="size-3 text-ink-muted" />
                  密码
                </label>
                <div className="relative">
                  <input
                    id="login-password"
                    type={showPassword ? 'text' : 'password'}
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    placeholder="输入登录密码"
                    autoComplete="current-password"
                    className="h-11 w-full rounded-xl border border-line bg-cream/60 px-3 pr-10 text-[13px] text-ink outline-none transition-colors placeholder:text-[#9aa59f] focus:border-brand-300 focus:bg-white"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((value) => !value)}
                    aria-label={showPassword ? '隐藏密码' : '显示密码'}
                    className="absolute right-2 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-md text-ink-muted hover:bg-ink/5 hover:text-ink"
                  >
                    {showPassword ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                  </button>
                </div>
              </div>

              {error && (
                <div
                  role="alert"
                  className={cn(
                    'rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] px-3 py-2.5',
                    'text-[11px] leading-relaxed text-[#8e352b]',
                  )}
                >
                  {error}
                </div>
              )}

              <Button
                type="submit"
                size="lg"
                className="mt-2 w-full"
                loading={submitting}
                disabled={submitting}
              >
                {submitting ? '正在登录…' : '登录工作台'}
              </Button>
            </form>

            <div className="mt-5 space-y-2 border-t border-line/80 pt-4">
              <p className="flex items-start gap-1.5 text-[9.5px] leading-relaxed text-ink-muted">
                <ShieldCheck className="mt-[1px] size-3 shrink-0 text-brand-500" />
                登录后后端会根据 JWT 与数据库中的组织成员关系判断角色和文档权限，前端不保存角色依据。
              </p>
              <p className="text-[9px] leading-relaxed text-ink-muted">
                首次部署请先在服务器运行 <code className="font-mono">scripts/bootstrap_admin.py</code>{' '}
                创建组织管理员。
              </p>
            </div>
          </div>
        </section>
      </div>
    </div>
  )
}

export function AuthLoadingScreen() {
  return (
    <div className="flex min-h-[100dvh] flex-col items-center justify-center gap-4 bg-[#e8ede7]">
      <BrandMark size={46} />
      <div className="flex items-center gap-2 text-[12px] text-ink-soft">
        <span className="size-3 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600" />
        正在验证登录状态…
      </div>
    </div>
  )
}
