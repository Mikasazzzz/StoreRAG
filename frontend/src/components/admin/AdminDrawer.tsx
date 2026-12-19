import { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock3,
  Cpu,
  FlaskConical,
  Gauge,
  LockKeyhole,
  RefreshCw,
  ScrollText,
  ShieldCheck,
  Timer,
  UserPlus,
} from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { Drawer } from '@/components/common/Drawer'
import { EmptyState } from '@/components/common/EmptyState'
import { Skeleton } from '@/components/common/Skeleton'
import { UserManagementPanel } from '@/components/admin/UserManagementPanel'
import { canViewAdmin } from '@/config/roles'
import { describeError } from '@/lib/http'
import { cn } from '@/lib/cn'
import { formatDateTime, formatDuration, shortId } from '@/lib/format'
import type {
  AppUser,
  ObservabilitySummary,
  ToolAuditEvent,
  ToolAuditEventName,
} from '@/types/api'
import type { WorkspaceBackend } from '@/types/workspace'

export type AdminTab = 'audit' | 'system' | 'users'

interface AdminDrawerProps {
  open: boolean
  onClose: () => void
  backend: WorkspaceBackend
  user: AppUser
  initialTab: AdminTab
  onTabChange?: (tab: AdminTab) => void
}

const EVENT_META: Record<
  ToolAuditEventName,
  { label: string; tone: 'green' | 'amber' | 'blue' | 'red' | 'gray' | 'brand' }
> = {
  requested: { label: '已申请', tone: 'blue' },
  confirmed: { label: '已确认', tone: 'amber' },
  executed: { label: '已执行', tone: 'green' },
  failed: { label: '执行失败', tone: 'red' },
  expired: { label: '已过期', tone: 'gray' },
  permission_denied: { label: '权限拒绝', tone: 'red' },
}

function Stat({
  label,
  value,
  hint,
  icon: Icon,
}: {
  label: string
  value: string
  hint?: string
  icon: typeof Activity
}) {
  return (
    <div className="rounded-xl border border-line bg-paper px-3 py-3">
      <div className="flex items-center justify-between">
        <span className="text-[9.5px] text-ink-muted">{label}</span>
        <Icon className="size-3.5 text-brand-400" strokeWidth={1.8} />
      </div>
      <p className="mt-1.5 text-[18px] font-semibold leading-none tracking-tight text-ink">
        {value}
      </p>
      {hint && <p className="mt-1 text-[9px] text-ink-muted">{hint}</p>}
    </div>
  )
}

export function AdminDrawer({
  open,
  onClose,
  backend,
  user,
  initialTab,
  onTabChange,
}: AdminDrawerProps) {
  const [tab, setTab] = useState<AdminTab>(initialTab)
  const [audit, setAudit] = useState<ToolAuditEvent[]>([])
  const [summary, setSummary] = useState<ObservabilitySummary | null>(null)
  const [loadingAudit, setLoadingAudit] = useState(false)
  const [loadingSummary, setLoadingSummary] = useState(false)
  const [auditError, setAuditError] = useState<string | null>(null)
  const [summaryError, setSummaryError] = useState<string | null>(null)

  const isAdmin = canViewAdmin(user.role)

  useEffect(() => {
    if (!open) return
    setTab(initialTab)
  }, [open, initialTab])

  const loadAudit = useCallback(async () => {
    setLoadingAudit(true)
    setAuditError(null)
    try {
      setAudit(await backend.tools.listAudit(100))
    } catch (error) {
      setAuditError(describeError(error))
    } finally {
      setLoadingAudit(false)
    }
  }, [backend])

  const loadSummary = useCallback(async () => {
    setLoadingSummary(true)
    setSummaryError(null)
    try {
      setSummary(await backend.observability.summary(20))
    } catch (error) {
      setSummaryError(describeError(error))
    } finally {
      setLoadingSummary(false)
    }
  }, [backend])

  useEffect(() => {
    if (!open || !isAdmin) return
    if (tab === 'audit') void loadAudit()
    else if (tab === 'system') void loadSummary()
  }, [isAdmin, loadAudit, loadSummary, open, tab])

  const refresh = () => {
    if (tab === 'audit') void loadAudit()
    else if (tab === 'system') void loadSummary()
  }

  const loading =
    tab === 'audit' ? loadingAudit : tab === 'system' ? loadingSummary : false
  const number = new Intl.NumberFormat('zh-CN')

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width="xl"
      title={tab === 'audit' ? '删除审计' : tab === 'system' ? '系统运行' : '用户管理'}
      subtitle={
        tab === 'audit'
          ? '受控删除的申请、确认、执行与失败记录'
          : tab === 'system'
            ? '请求延迟、Token、错误与最近 Trace'
            : '创建组织成员并分配 RBAC 角色'
      }
      icon={
        tab === 'audit' ? (
          <ScrollText className="size-4" />
        ) : tab === 'system' ? (
          <Activity className="size-4" />
        ) : (
          <UserPlus className="size-4" />
        )
      }
      actions={
        isAdmin && tab !== 'users' ? (
          <Button
            size="icon-sm"
            variant="outline"
            aria-label="刷新管理数据"
            title="刷新"
            onClick={refresh}
            disabled={loading}
          >
            <RefreshCw className={cn('size-3.5', loading && 'animate-spin')} />
          </Button>
        ) : undefined
      }
      bodyClassName="p-0"
    >
      {!isAdmin ? (
        <EmptyState
          icon={LockKeyhole}
          title="仅管理员可查看"
          description="审计记录与系统运行指标只对管理员开放。当前演示角色没有该权限。"
          className="py-20"
        />
      ) : (
        <div className="flex h-full min-h-0 flex-col">
          <div className="flex shrink-0 items-center gap-1 border-b border-line/80 bg-paper/60 px-4">
            {(
              [
                { id: 'audit' as const, label: '审计记录', icon: ScrollText },
                { id: 'system' as const, label: '系统运行', icon: Activity },
                { id: 'users' as const, label: '用户管理', icon: UserPlus },
              ] as const
            ).map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setTab(item.id)
                  onTabChange?.(item.id)
                }}
                className={cn(
                  'relative flex items-center gap-1.5 px-3 py-3 text-[11.5px] font-medium transition-colors',
                  tab === item.id
                    ? 'text-brand-700'
                    : 'text-ink-muted hover:text-ink',
                )}
              >
                <item.icon className="size-3.5" strokeWidth={1.8} />
                {item.label}
                {tab === item.id && (
                  <span className="absolute inset-x-2 bottom-0 h-[2px] rounded-t-full bg-brand-600" />
                )}
              </button>
            ))}
            <span className="ml-auto hidden text-[9.5px] text-ink-muted sm:block">
              {tab === 'users'
                ? '管理员专用'
                : backend.mode === 'mock'
                  ? '演示数据'
                  : '进程内数据 · 重启后清空'}
            </span>
          </div>

          {backend.mode === 'mock' && (
            <div className="mx-4 mt-3 flex items-start gap-2 rounded-xl border border-[#f2dfc2] bg-[#fdf8ee] px-3 py-2">
              <FlaskConical className="mt-0.5 size-3.5 shrink-0 text-apricot-deep" />
              <p className="text-[10px] leading-relaxed text-[#87642f]">
                {tab === 'users'
                  ? '演示模式不会创建真实组织成员；请切换到 API 模式并使用管理员账号。'
                  : '演示模式：以下审计事件与运行指标为 Mock 数据，不代表真实后端状态。'}
              </p>
            </div>
          )}

          <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto p-4">
            {tab === 'users' ? (
              backend.mode === 'mock' ? (
                <EmptyState
                  icon={UserPlus}
                  title="演示模式不创建真实成员"
                  description="用户创建会写入真实组织和用户表。请切换到 API 模式，使用管理员账号登录后操作。"
                  className="py-16"
                />
              ) : (
                <UserManagementPanel />
              )
            ) : tab === 'audit' ? (
              loadingAudit ? (
                <div className="space-y-2">
                  {[0, 1, 2, 3].map((index) => (
                    <Skeleton key={index} className="h-20 w-full rounded-xl" />
                  ))}
                </div>
              ) : auditError ? (
                <div className="rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] p-3 text-[11px] text-[#8e352b]">
                  <p className="font-medium">审计记录加载失败</p>
                  <p className="mt-1 leading-relaxed">{auditError}</p>
                  <Button size="sm" variant="outline" className="mt-2" onClick={() => void loadAudit()}>
                    重试
                  </Button>
                </div>
              ) : audit.length === 0 ? (
                <EmptyState
                  icon={ScrollText}
                  title="还没有审计事件"
                  description="受控删除的申请、确认、执行或权限拒绝会写入这里。"
                  className="py-16"
                />
              ) : (
                <div className="space-y-2">
                  <p className="mb-1 text-[10px] text-ink-muted">
                    共 {audit.length} 条事件 · 按时间倒序 · 不含确认令牌或问题正文
                  </p>
                  {audit.map((event) => {
                    const meta = EVENT_META[event.event] ?? {
                      label: event.event,
                      tone: 'gray' as const,
                    }
                    return (
                      <article
                        key={event.event_id}
                        className="rounded-xl border border-line bg-paper px-3.5 py-3"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge tone={meta.tone} dot>
                            {meta.label}
                          </Badge>
                          <span className="text-[10.5px] font-medium text-ink">
                            {event.tool_name}
                          </span>
                          <span className="ml-auto flex items-center gap-1 text-[9px] text-ink-muted">
                            <Clock3 className="size-2.5" />
                            {formatDateTime(event.occurred_at)}
                          </span>
                        </div>
                        <p className="mt-1.5 text-[11px] leading-relaxed text-ink-soft">
                          {event.outcome}
                        </p>
                        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[9px] text-ink-muted">
                          <span>
                            操作{' '}
                            <span className="font-mono">
                              {event.operation_id ? shortId(event.operation_id, 10) : '—'}
                            </span>
                          </span>
                          <span>
                            文档{' '}
                            <span className="font-mono">
                              {event.document_id ? shortId(event.document_id, 10) : '—'}
                            </span>
                          </span>
                          <span>
                            Actor <span className="font-mono">{event.actor_hash}</span>
                          </span>
                          {event.trace_id && (
                            <span>
                              Trace <span className="font-mono">{shortId(event.trace_id, 10)}</span>
                            </span>
                          )}
                          {event.error_type && (
                            <span className="text-[#a33f34]">{event.error_type}</span>
                          )}
                        </div>
                      </article>
                    )
                  })}
                </div>
              )
            ) : loadingSummary ? (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {Array.from({ length: 6 }).map((_, index) => (
                  <Skeleton key={index} className="h-24 rounded-xl" />
                ))}
              </div>
            ) : summaryError ? (
              <div className="rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] p-3 text-[11px] text-[#8e352b]">
                <p className="font-medium">运行指标加载失败</p>
                <p className="mt-1 leading-relaxed">{summaryError}</p>
                <Button size="sm" variant="outline" className="mt-2" onClick={() => void loadSummary()}>
                  重试
                </Button>
              </div>
            ) : summary ? (
              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                  <Stat
                    label="请求总数"
                    value={number.format(summary.requests_total)}
                    hint={`进行中 ${summary.requests_in_progress} · 错误 ${summary.request_errors_total}`}
                    icon={Activity}
                  />
                  <Stat
                    label="平均延迟"
                    value={formatDuration(summary.average_latency_ms)}
                    hint={`P50 ${formatDuration(summary.p50_latency_ms)}`}
                    icon={Timer}
                  />
                  <Stat
                    label="P95 延迟"
                    value={formatDuration(summary.p95_latency_ms)}
                    hint="进程内最近请求"
                    icon={Gauge}
                  />
                  <Stat
                    label="LLM 调用"
                    value={number.format(summary.llm_calls_total)}
                    hint={`失败 ${summary.llm_errors_total}`}
                    icon={Cpu}
                  />
                  <Stat
                    label="Token 总量"
                    value={number.format(summary.total_tokens)}
                    hint={`输入 ${number.format(summary.prompt_tokens_total)} · 输出 ${number.format(summary.completion_tokens_total)}`}
                    icon={ScrollText}
                  />
                  <Stat
                    label="Span 错误"
                    value={number.format(summary.span_errors_total)}
                    hint={`共 ${number.format(summary.span_total)} 个 Span`}
                    icon={AlertTriangle}
                  />
                </div>

                <section className="rounded-xl border border-line bg-paper p-3">
                  <h3 className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold text-ink">
                    <Activity className="size-3.5 text-brand-500" />
                    接口请求分布
                  </h3>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-[10px]">
                      <thead className="text-[9px] text-ink-muted">
                        <tr>
                          <th className="pb-1.5 pr-3 font-medium">方法</th>
                          <th className="pb-1.5 pr-3 font-medium">路径</th>
                          <th className="pb-1.5 pr-3 font-medium">状态</th>
                          <th className="pb-1.5 text-right font-medium">次数</th>
                        </tr>
                      </thead>
                      <tbody>
                        {summary.endpoint_requests.map((endpoint) => (
                          <tr
                            key={`${endpoint.method}-${endpoint.path}-${endpoint.status_code}`}
                            className="border-t border-line/60"
                          >
                            <td className="py-1.5 pr-3 font-mono text-brand-600">
                              {endpoint.method}
                            </td>
                            <td className="py-1.5 pr-3 font-mono text-ink-soft">
                              {endpoint.path}
                            </td>
                            <td className="py-1.5 pr-3">
                              <span
                                className={cn(
                                  'font-mono',
                                  endpoint.status_code >= 400
                                    ? 'text-[#a33f34]'
                                    : 'text-[#3d8a5f]',
                                )}
                              >
                                {endpoint.status_code}
                              </span>
                            </td>
                            <td className="py-1.5 text-right tabular-nums text-ink">
                              {number.format(endpoint.count)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section className="rounded-xl border border-line bg-paper p-3">
                  <h3 className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold text-ink">
                    <ShieldCheck className="size-3.5 text-brand-500" />
                    最近 Trace
                  </h3>
                  {summary.recent_traces.length === 0 ? (
                    <p className="py-3 text-center text-[10px] text-ink-muted">
                      暂无 Trace 记录
                    </p>
                  ) : (
                    <div className="space-y-1.5">
                      {summary.recent_traces.map((trace) => (
                        <div
                          key={trace.trace_id}
                          className="flex flex-wrap items-center gap-2 rounded-lg bg-[#fbfcf9] px-2.5 py-2 text-[10px]"
                        >
                          {trace.status === 'ok' ? (
                            <CheckCircle2 className="size-3 text-[#3d8a5f]" />
                          ) : (
                            <AlertTriangle className="size-3 text-[#a33f34]" />
                          )}
                          <span className="font-mono text-brand-600">{trace.method}</span>
                          <span className="min-w-0 max-w-[260px] truncate font-mono text-ink-soft">
                            {trace.path}
                          </span>
                          <span className="ml-auto text-ink-muted">
                            {trace.status_code ?? '—'} · {formatDuration(trace.duration_ms)} ·{' '}
                            {trace.total_tokens} tokens
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                  <p className="mt-2 text-[9px] leading-relaxed text-ink-muted">
                    当前数据源：{summary.source}。Trace 不保存问题正文、回答正文、API Key
                    或确认令牌。
                  </p>
                </section>
              </div>
            ) : null}
          </div>
        </div>
      )}
    </Drawer>
  )
}
