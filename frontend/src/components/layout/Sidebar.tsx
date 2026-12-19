import { useState } from 'react'
import {
  Activity,
  BookOpenText,
  Check,
  ChevronsUpDown,
  FlaskConical,
  History,
  LockKeyhole,
  LogOut,
  MessageSquareText,
  PlugZap,
  ScrollText,
  ShieldCheck,
  Users,
  Wrench,
} from 'lucide-react'
import { BrandLockup, BrandMark } from '@/components/brand/Brand'
import { ROLE_META, ROLE_OPTIONS, canViewAdmin, canRequestDelete } from '@/config/roles'
import { cn } from '@/lib/cn'
import { formatRelativeTime } from '@/lib/format'
import type { AppUser, DataMode, Role } from '@/types/api'

export type WorkspaceSection =
  | 'chat'
  | 'knowledge'
  | 'maintenance'
  | 'history'
  | 'audit'
  | 'system'
  | 'users'

interface SidebarProps {
  active: WorkspaceSection
  user: AppUser
  mode: DataMode
  sessionCount: number
  latestSessionAt?: string | null
  onNavigate: (section: WorkspaceSection) => void
  onChangeRole: (role: Role) => void
  onLogout?: () => void
  embedded?: boolean
}

function NavButton({
  icon: Icon,
  label,
  active,
  badge,
  onClick,
}: {
  icon: typeof MessageSquareText
  label: string
  active: boolean
  badge?: string
  onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'group relative flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[13px] transition-all duration-150',
        active
          ? 'bg-white/[0.11] text-white shadow-[inset_0_1px_0_rgb(255_255_255_/_0.06)]'
          : 'text-[#c8dcd5] hover:bg-white/[0.06] hover:text-white',
      )}
      aria-current={active ? 'page' : undefined}
    >
      {active && (
        <span className="absolute left-0 top-1/2 h-4 w-[3px] -translate-y-1/2 rounded-r-full bg-apricot" />
      )}
      <Icon
        className={cn(
          'size-[17px] shrink-0 transition-colors',
          active ? 'text-apricot' : 'text-[#9dbbb2] group-hover:text-[#d9e8e3]',
        )}
        strokeWidth={1.8}
      />
      <span className="min-w-0 flex-1 truncate font-medium">{label}</span>
      {badge && (
        <span className="rounded-full bg-white/[0.09] px-1.5 py-0.5 text-[10px] tabular-nums text-[#d4e3de]">
          {badge}
        </span>
      )}
    </button>
  )
}

function SectionLabel({ children }: { children: string }) {
  return (
    <p className="px-3 pb-1.5 pt-4 text-[10px] font-semibold tracking-[0.14em] text-[#86aaa1] uppercase">
      {children}
    </p>
  )
}

export function Sidebar({
  active,
  user,
  mode,
  sessionCount,
  latestSessionAt,
  onNavigate,
  onChangeRole,
  onLogout,
  embedded = false,
}: SidebarProps) {
  const [roleMenuOpen, setRoleMenuOpen] = useState(false)
  const isMock = mode === 'mock'
  const roleMeta = ROLE_META[user.role]

  return (
    <div className="flex h-full min-h-0 flex-col bg-brand-800 text-[#f4f1e8]">
      {!embedded && (
        <div className="flex items-center justify-between px-5 pb-4 pt-5">
          <BrandLockup tone="dark" />
        </div>
      )}

      <nav className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-3 pb-2">
        <SectionLabel>工作台</SectionLabel>
        <div className="space-y-1">
          <NavButton
            icon={MessageSquareText}
            label="智能问答"
            active={active === 'chat'}
            onClick={() => onNavigate('chat')}
          />
          <NavButton
            icon={BookOpenText}
            label="运营知识库"
            active={active === 'knowledge'}
            onClick={() => onNavigate('knowledge')}
          />
          <NavButton
            icon={History}
            label="历史会话"
            active={active === 'history'}
            badge={sessionCount > 0 ? String(sessionCount) : undefined}
            onClick={() => onNavigate('history')}
          />
        </div>

        {latestSessionAt && (
          <p className="px-3 pt-2 text-[10px] text-[#86aaa1]">
            上次对话 · {formatRelativeTime(latestSessionAt)}
          </p>
        )}

        {user.role !== 'viewer' && (
          <>
            <SectionLabel>管理功能</SectionLabel>
            <div className="space-y-1">
              {canRequestDelete(user.role) && (
                <NavButton
                  icon={Wrench}
                  label="文档维护"
                  active={active === 'maintenance'}
                  onClick={() => onNavigate('maintenance')}
                />
              )}
              {canViewAdmin(user.role) && (
                <>
                  <NavButton
                    icon={ScrollText}
                    label="删除审计"
                    active={active === 'audit'}
                    onClick={() => onNavigate('audit')}
                  />
                  <NavButton
                    icon={Activity}
                    label="系统运行"
                    active={active === 'system'}
                    onClick={() => onNavigate('system')}
                  />
                  <NavButton
                    icon={Users}
                    label="用户管理"
                    active={active === 'users'}
                    onClick={() => onNavigate('users')}
                  />
                </>
              )}
            </div>
          </>
        )}

        <div className="mx-3 mt-5 rounded-xl border border-white/[0.08] bg-white/[0.035] p-3">
          <div className="flex items-center gap-1.5 text-[10px] font-medium text-[#b7cec7]">
            <ShieldCheck className="size-3.5 text-apricot" strokeWidth={1.8} />
            可追溯回答
          </div>
          <p className="mt-1 text-[10.5px] leading-relaxed text-[#8fb0a7]">
            每个回答都附带知识库引用，可在证据面板核对原文。
          </p>
        </div>
      </nav>

      <div className="shrink-0 space-y-2.5 px-3 pb-3">
        <div className="flex items-center gap-2 rounded-xl border border-white/[0.08] bg-white/[0.035] px-3 py-2">
          <span
            className={cn(
              'size-1.5 rounded-full',
              isMock ? 'bg-apricot' : 'bg-[#74c69d]',
            )}
          />
          {isMock ? (
            <FlaskConical className="size-3.5 text-[#b7cec7]" strokeWidth={1.8} />
          ) : (
            <PlugZap className="size-3.5 text-[#b7cec7]" strokeWidth={1.8} />
          )}
          <div className="min-w-0 flex-1">
            <p className="text-[11px] font-medium text-[#dbe9e4]">
              {isMock ? '演示模式' : '真实 API 模式'}
            </p>
            <p className="truncate text-[9.5px] text-[#86aaa1]">
              {isMock ? 'Mock 数据 · 不调用大模型' : 'JWT 已认证 · 权限由后端校验'}
            </p>
          </div>
        </div>

        <div className="rounded-2xl border border-white/[0.1] bg-white/[0.055] p-2.5">
          {isMock && roleMenuOpen && (
            <div className="mb-2 rounded-xl border border-line bg-paper p-1.5 text-ink shadow-float">
              <p className="px-2 pb-1 pt-0.5 text-[10px] font-medium text-ink-muted">
                演示角色 · 仅改变界面与 Mock 权限
              </p>
              {ROLE_OPTIONS.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  onClick={() => {
                    onChangeRole(option.value)
                    setRoleMenuOpen(false)
                  }}
                  className={cn(
                    'flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left transition-colors',
                    option.value === user.role ? 'bg-brand-50' : 'hover:bg-[#f4f6f1]',
                  )}
                >
                  <span className="flex-1">
                    <span className="block text-[11.5px] font-medium text-ink">
                      {option.label}
                    </span>
                    <span className="block text-[9.5px] text-ink-muted">{option.hint}</span>
                  </span>
                  {option.value === user.role && (
                    <Check className="size-3.5 text-brand-600" strokeWidth={2.2} />
                  )}
                </button>
              ))}
              <p className="px-2 pt-1 text-[9px] leading-relaxed text-ink-muted">
                角色切换不构成真实后端身份或权限依据。
              </p>
            </div>
          )}

          <button
            type="button"
            onClick={() => isMock && setRoleMenuOpen((open) => !open)}
            disabled={!isMock}
            className={cn(
              'flex w-full items-center gap-2.5 rounded-xl text-left',
              isMock && 'transition-colors hover:bg-white/[0.05]',
              !isMock && 'cursor-default',
            )}
            aria-label={isMock ? '切换演示角色' : '当前登录身份'}
          >
            <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-[#f3eee1] text-[13px] font-semibold text-brand-700">
              {user.name.slice(0, 1)}
            </span>
            <span className="min-w-0 flex-1">
              <span className="flex items-center gap-1.5">
                <span className="truncate text-[12.5px] font-medium text-white">
                  {user.name}
                </span>
                <span className="shrink-0 rounded-full bg-white/[0.1] px-1.5 py-[1px] text-[9px] text-[#d9e7e2]">
                  {roleMeta.shortLabel}
                </span>
              </span>
              <span className="mt-0.5 block truncate text-[9.5px] text-[#8fb0a7]">
                {user.department}
              </span>
            </span>
            {isMock ? (
              <ChevronsUpDown className="size-3.5 shrink-0 text-[#9dbbb2]" />
            ) : (
              <LockKeyhole className="size-3 shrink-0 text-[#9dbbb2]" />
            )}
          </button>
          <p className="mt-1.5 flex items-center gap-1 border-t border-white/[0.06] pt-1.5 text-[9px] text-[#7fa39a]">
            <BrandMark size={12} variant="dark" />
            <span className="min-w-0 truncate">
              {isMock ? '演示身份，仅用于界面展示' : (user.email ?? user.id)}
            </span>
          </p>
          {!isMock && onLogout && (
            <button
              type="button"
              onClick={onLogout}
              className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-lg border border-white/[0.08] py-1.5 text-[10px] text-[#b7cec7] transition-colors hover:bg-white/[0.06] hover:text-white"
            >
              <LogOut className="size-3" />
              退出登录
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
