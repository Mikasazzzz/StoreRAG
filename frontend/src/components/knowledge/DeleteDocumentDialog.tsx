import { useEffect, useRef, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  Clock3,
  FileText,
  FlaskConical,
  KeyRound,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { Modal } from '@/components/common/Modal'
import { formatCountdown, formatDateTime, documentStatusMeta, shortId } from '@/lib/format'
import { describeError, isApiError, type ApiError } from '@/lib/http'
import { createDeleteIdempotencyKey } from '@/lib/id'
import { cn } from '@/lib/cn'
import type { DocumentItem, ToolOperation } from '@/types/api'
import type { WorkspaceBackend } from '@/types/workspace'

type Phase = 'form' | 'requesting' | 'preview' | 'confirming' | 'result'

interface ResultError {
  title: string
  message: string
  canRetryConfirm: boolean
  canRestart: boolean
  status: number | null
}

interface DeleteDocumentDialogProps {
  open: boolean
  document: DocumentItem | null
  backend: WorkspaceBackend
  onClose: () => void
  onExecuted: (operation: ToolOperation) => void
}

function ModeNotice({ mode }: { mode: 'api' | 'mock' }) {
  if (mode === 'mock') {
    return (
      <div className="flex items-start gap-2 rounded-xl border border-[#f2dfc2] bg-[#fdf8ee] px-3 py-2.5">
        <FlaskConical className="mt-0.5 size-3.5 shrink-0 text-apricot-deep" />
        <p className="text-[10.5px] leading-relaxed text-[#87642f]">
          演示模式：请求与确认都由浏览器内的 Mock 后端处理，只在当前页面生效，
          <strong className="font-semibold">不会调用真实的删除接口</strong>。
        </p>
      </div>
    )
  }
  return (
    <div className="flex items-start gap-2 rounded-xl border border-[#d7e7dc] bg-[#f4faf5] px-3 py-2.5">
      <ShieldCheck className="mt-0.5 size-3.5 shrink-0 text-[#3d8a5f]" />
      <p className="text-[10.5px] leading-relaxed text-[#4f715e]">
        真实 API 模式：确认后将调用 `/api/v1/tools/operations/…/confirm`，
        由后端校验身份、一次性令牌与确认窗口。
      </p>
    </div>
  )
}

function DetailRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line/60 py-2 last:border-0">
      <dt className="shrink-0 text-[10px] text-ink-muted">{label}</dt>
      <dd className="max-w-[68%] break-all text-right text-[11px] font-medium text-ink">
        {value}
      </dd>
    </div>
  )
}

export function DeleteDocumentDialog({
  open,
  document,
  backend,
  onClose,
  onExecuted,
}: DeleteDocumentDialogProps) {
  const [phase, setPhase] = useState<Phase>('form')
  const [reason, setReason] = useState('')
  const [operation, setOperation] = useState<ToolOperation | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [tokenMissing, setTokenMissing] = useState(false)
  const [resultError, setResultError] = useState<ResultError | null>(null)
  const [now, setNow] = useState(() => Date.now())

  const idempotencyKeyRef = useRef('')
  const tokenRef = useRef<string | null>(null)

  const busy = phase === 'requesting' || phase === 'confirming'

  useEffect(() => {
    if (!open || !document) return
    idempotencyKeyRef.current = createDeleteIdempotencyKey(document.document_id)
    tokenRef.current = null
    setPhase('form')
    setReason('文档已过期，申请从知识库移除')
    setOperation(null)
    setFormError(null)
    setTokenMissing(false)
    setResultError(null)
    setNow(Date.now())
  }, [open, document?.document_id])

  useEffect(() => {
    if (open) return
    tokenRef.current = null
    idempotencyKeyRef.current = ''
  }, [open])

  useEffect(() => {
    if (!open || phase !== 'preview' || !operation) return
    const timer = window.setInterval(() => setNow(Date.now()), 1_000)
    return () => window.clearInterval(timer)
  }, [open, operation, phase])

  if (!document) return null

  const remainingMs = operation
    ? Math.max(0, Date.parse(operation.expires_at) - now)
    : 0
  const totalWindowMs = operation
    ? Math.max(1, Date.parse(operation.expires_at) - Date.parse(operation.created_at))
    : 1
  const expired =
    operation?.status === 'expired' || (operation != null && remainingMs <= 0)
  const meta = documentStatusMeta(document.status)

  const requestPreview = async () => {
    if (!document || busy) return
    const cleanReason = reason.trim()
    if (cleanReason.length < 3) {
      setFormError('请填写至少 3 个字符的删除原因')
      return
    }
    if (cleanReason.length > 500) {
      setFormError('删除原因不能超过 500 个字符')
      return
    }

    setPhase('requesting')
    setFormError(null)
    try {
      const created = await backend.tools.requestDelete({
        documentId: document.document_id,
        reason: cleanReason,
        idempotencyKey: idempotencyKeyRef.current,
      })
      tokenRef.current = created.confirmation_token ?? null
      setTokenMissing(!created.confirmation_token)
      setOperation(created)
      setNow(Date.now())
      setPhase('preview')
    } catch (error) {
      setFormError(describeError(error))
      setPhase('form')
    }
  }

  const confirmDelete = async () => {
    if (!operation || busy) return
    const token = tokenRef.current
    if (!token) {
      setTokenMissing(true)
      return
    }
    if (expired) return

    setPhase('confirming')
    setResultError(null)
    try {
      const result = await backend.tools.confirmDelete(operation.operation_id, token)
      tokenRef.current = null
      setOperation(result)
      setPhase('result')
      if (result.status === 'executed') {
        onExecuted(result)
      } else {
        setResultError({
          title: '删除未完成',
          message: `后端返回状态：${result.status}`,
          canRetryConfirm: false,
          canRestart: true,
          status: null,
        })
      }
    } catch (error) {
      const apiError = isApiError(error) ? (error as ApiError) : null
      const status = apiError?.status ?? null
      const canRetryConfirm =
        apiError != null &&
        (apiError.kind === 'timeout' ||
          apiError.kind === 'network' ||
          (status !== null && status >= 500))
      if (!canRetryConfirm) tokenRef.current = null

      setResultError({
        title:
          status === 410
            ? '确认窗口已过期'
            : status === 403
              ? '当前身份无法确认'
              : status === 409
                ? '操作状态冲突'
                : status === 404
                  ? '操作或文档不存在'
                  : '删除执行失败',
        message: describeError(error),
        canRetryConfirm,
        canRestart: status === 410 || status === 409 || status === 404,
        status,
      })
      setPhase('result')
    }
  }

  const restartIntent = () => {
    if (!document) return
    tokenRef.current = null
    idempotencyKeyRef.current = createDeleteIdempotencyKey(document.document_id)
    setOperation(null)
    setResultError(null)
    setTokenMissing(false)
    setFormError(null)
    setReason('文档已过期，申请从知识库移除')
    setPhase('form')
  }

  const requestClose = () => {
    if (busy) return
    tokenRef.current = null
    idempotencyKeyRef.current = ''
    onClose()
  }

  const title =
    phase === 'result'
      ? '删除操作结果'
      : phase === 'preview'
        ? '确认删除预览'
        : phase === 'confirming'
          ? '正在执行删除'
          : '申请删除文档'

  const footer = (() => {
    if (phase === 'form' || phase === 'requesting') {
      return (
        <>
          <span className="mr-auto hidden text-[9.5px] text-ink-muted sm:block">
            下一步只生成预览，不会删除数据
          </span>
          <Button variant="ghost" onClick={requestClose} disabled={busy}>
            取消
          </Button>
          <Button
            onClick={() => void requestPreview()}
            loading={phase === 'requesting'}
            disabled={busy || reason.trim().length < 3}
            data-testid="delete-request-button"
          >
            {phase === 'requesting' ? '正在生成预览…' : '生成删除预览'}
          </Button>
        </>
      )
    }

    if (phase === 'preview') {
      return (
        <>
          <Button variant="ghost" onClick={requestClose} disabled={busy}>
            取消
          </Button>
          {tokenMissing || expired ? (
            <Button variant="secondary" onClick={restartIntent}>
              重新发起申请
            </Button>
          ) : (
            <Button
              variant="danger"
              leftIcon={<Trash2 className="size-4" />}
              onClick={() => void confirmDelete()}
              disabled={busy}
              data-testid="delete-confirm-button"
            >
              确认删除（不可撤销）
            </Button>
          )}
        </>
      )
    }

    if (phase === 'confirming') {
      return (
        <>
          <Button variant="ghost" disabled>
            取消
          </Button>
          <Button variant="danger" loading disabled>
            正在执行删除…
          </Button>
        </>
      )
    }

    if (phase === 'result' && operation?.status === 'executed' && !resultError) {
      return (
        <Button onClick={requestClose} data-testid="delete-result-done">
          完成
        </Button>
      )
    }

    return (
      <>
        <Button variant="ghost" onClick={requestClose}>
          关闭
        </Button>
        {resultError?.canRestart && (
          <Button variant="secondary" onClick={restartIntent}>
            重新发起申请
          </Button>
        )}
        {resultError?.canRetryConfirm && (
          <Button
            variant="danger"
            leftIcon={<Trash2 className="size-4" />}
            onClick={() => void confirmDelete()}
          >
            重试确认
          </Button>
        )}
      </>
    )
  })()

  return (
    <Modal
      open={open}
      onClose={requestClose}
      closeOnBackdrop={!busy}
      hideClose={busy}
      title={title}
      eyebrow="受控删除"
      description={
        phase === 'form'
          ? '删除不会立即执行，需要先查看后端预览并二次确认。'
          : phase === 'preview'
            ? '请核对后端返回的预览信息，确认后才会真正删除。'
            : undefined
      }
      icon={
        phase === 'result' && operation?.status === 'executed' && !resultError ? (
          <CheckCircle2 className="size-5 text-[#3d8a5f]" />
        ) : (
          <ShieldAlert className="size-5" />
        )
      }
      size="lg"
      footer={footer}
    >
      {phase === 'form' || phase === 'requesting' ? (
        <div className="space-y-4">
          <ModeNotice mode={backend.mode} />

          <div className="flex items-start gap-3 rounded-xl border border-line bg-[#fbfcf9] p-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-line bg-paper text-brand-600">
              <FileText className="size-4" />
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge tone={meta.tone}>{meta.label}</Badge>
                {document.version && <Badge tone="apricot">版本 {document.version}</Badge>}
              </div>
              <p className="mt-1 break-words text-[12px] font-medium text-ink">
                {document.filename}
              </p>
              <p className="mt-0.5 break-all font-mono text-[9px] text-ink-muted">
                {document.document_id}
              </p>
            </div>
          </div>

          <div className="rounded-xl border border-[#f0dfc5] bg-[#fdf8ee] p-3.5">
            <p className="flex items-center gap-1.5 text-[11px] font-semibold text-[#8a622d]">
              <ShieldAlert className="size-3.5" />
              删除影响
            </p>
            <ul className="mt-2 space-y-1 pl-4 text-[10.5px] leading-relaxed text-[#7c633f]">
              <li className="list-disc">
                从 FAISS 索引移除该文档的 <strong>{document.total_chunks}</strong> 个
                Chunk，后续问答将不再引用它
              </li>
              <li className="list-disc">软删除数据库记录，并移除原始文件</li>
              <li className="list-disc">操作会写入管理员可见的审计记录</li>
              <li className="list-disc">确认后不可撤销，请先确认是否已有替代制度</li>
            </ul>
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <label htmlFor="delete-reason" className="text-[11px] font-medium text-ink-soft">
                删除原因 <span className="text-[#b4453a]">*</span>
              </label>
              <span
                className={cn(
                  'text-[9.5px] tabular-nums',
                  reason.length > 500 ? 'text-[#b4453a]' : 'text-ink-muted',
                )}
              >
                {reason.length}/500
              </span>
            </div>
            <textarea
              id="delete-reason"
              value={reason}
              onChange={(event) => {
                setReason(event.target.value.slice(0, 500))
                setFormError(null)
              }}
              rows={3}
              maxLength={500}
              placeholder="例如：制度已更新为 v4.2，本版本不再执行"
              className="w-full resize-none rounded-xl border border-line bg-white px-3 py-2.5 text-[12px] leading-relaxed text-ink outline-none transition-colors placeholder:text-[#9aa59f] focus:border-brand-300"
              data-testid="delete-reason-input"
            />
          </div>

          <p className="flex items-start gap-1.5 text-[9.5px] leading-relaxed text-ink-muted">
            <KeyRound className="mt-[1px] size-3 shrink-0" />
            每次新的删除意图都会生成独立幂等键，网络重试复用同一键；确认令牌只在内存中保留。
          </p>

          {formError && (
            <div className="rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] px-3 py-2.5 text-[11px] leading-relaxed text-[#8e352b]">
              {formError}
            </div>
          )}
        </div>
      ) : null}

      {phase === 'preview' && operation ? (
        <div className="space-y-4">
          <ModeNotice mode={backend.mode} />

          <div className="rounded-xl border border-line bg-white p-1">
            <dl className="px-3">
              <DetailRow label="文件名" value={String(operation.preview.filename ?? document.filename)} />
              <DetailRow
                label="当前状态"
                value={documentStatusMeta(
                  String(operation.preview.status ?? document.status),
                ).label}
              />
              <DetailRow
                label="Chunk 数量"
                value={String(operation.preview.total_chunks ?? document.total_chunks)}
              />
              <DetailRow
                label="预计影响"
                value={String(
                  operation.preview.effect ?? '删除 Chunk、原始文件并软删除数据库记录',
                )}
              />
            </dl>
          </div>

          <div
            className={cn(
              'rounded-xl border px-3 py-2.5',
              expired
                ? 'border-[#f0d6d0] bg-[#fdf6f3]'
                : 'border-[#f0dfc5] bg-[#fdfaf3]',
            )}
          >
            <div className="flex items-center justify-between gap-3">
              <span className="flex items-center gap-1.5 text-[10.5px] font-medium text-[#8a622d]">
                <Clock3 className="size-3.5" />
                {expired ? '确认窗口已过期' : '确认窗口剩余'}
              </span>
              <span
                className={cn(
                  'font-mono text-[13px] font-semibold tabular-nums',
                  expired ? 'text-[#a33f34]' : 'text-[#8a622d]',
                )}
              >
                {expired ? '00:00' : formatCountdown(remainingMs)}
              </span>
            </div>
            <div className="mt-2 h-1 overflow-hidden rounded-full bg-[#efe4d2]">
              <div
                className={cn(
                  'h-full rounded-full transition-all duration-500',
                  expired ? 'bg-[#c06a5d]' : 'bg-apricot',
                )}
                style={{
                  width: `${Math.max(0, Math.min(100, (remainingMs / totalWindowMs) * 100))}%`,
                }}
              />
            </div>
            <p className="mt-1.5 text-[9px] text-[#9a7c50]">
              {expired
                ? '不会自动提交确认。请重新发起一次新的删除申请。'
                : '超过窗口后确认接口会返回 410，需要重新发起申请。'}
            </p>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div className="rounded-xl border border-line bg-[#fbfcf9] px-3 py-2">
              <p className="text-[9px] text-ink-muted">操作 ID</p>
              <p className="mt-0.5 break-all font-mono text-[10px] text-ink-soft">
                {operation.operation_id}
              </p>
            </div>
            <div className="rounded-xl border border-line bg-[#fbfcf9] px-3 py-2">
              <p className="text-[9px] text-ink-muted">创建时间 / 过期时间</p>
              <p className="mt-0.5 text-[10px] text-ink-soft">
                {formatDateTime(operation.created_at)} → {formatDateTime(operation.expires_at)}
              </p>
            </div>
          </div>

          <div
            className={cn(
              'flex items-start gap-2 rounded-xl border px-3 py-2.5',
              tokenMissing
                ? 'border-[#f0d6d0] bg-[#fdf6f3]'
                : 'border-[#d7e7dc] bg-[#f4faf5]',
            )}
          >
            <KeyRound
              className={cn(
                'mt-0.5 size-3.5 shrink-0',
                tokenMissing ? 'text-[#b4453a]' : 'text-[#3d8a5f]',
              )}
            />
            <p
              className={cn(
                'text-[10px] leading-relaxed',
                tokenMissing ? 'text-[#8a5a52]' : 'text-[#4f715e]',
              )}
            >
              {tokenMissing
                ? '后端未返回新的确认令牌（该幂等键对应的申请可能已存在）。为避免误操作，请取消并重新发起新的删除申请。'
                : '一次性确认令牌已接收，只保存在当前页面内存，不会写入 localStorage 或日志。'}
            </p>
          </div>

          <div className="rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] px-3 py-2.5">
            <p className="flex items-start gap-1.5 text-[10.5px] font-medium leading-relaxed text-[#8e352b]">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
              点击“确认删除”后，后端将立即执行删除并写入审计。此操作不可撤销，前端不会自动提交。
            </p>
          </div>
        </div>
      ) : null}

      {phase === 'confirming' ? (
        <div className="flex flex-col items-center justify-center gap-3 py-10 text-center">
          <span className="relative flex size-12 items-center justify-center rounded-full bg-brand-50">
            <span className="absolute inset-0 animate-ping rounded-full bg-brand-100 opacity-50" />
            <Trash2 className="relative size-5 text-brand-600" />
          </span>
          <p className="text-[13px] font-medium text-ink">正在执行受控删除</p>
          <p className="max-w-[320px] text-[11px] leading-relaxed text-ink-muted">
            后端正在校验确认令牌并删除索引与文件，请勿关闭页面。
          </p>
        </div>
      ) : null}

      {phase === 'result' ? (
        <div className="space-y-4">
          {operation?.status === 'executed' && !resultError ? (
            <>
              <div className="flex flex-col items-center gap-2 py-4 text-center">
                <span className="flex size-12 items-center justify-center rounded-full bg-[#eaf5ee] text-[#3d8a5f]">
                  <CheckCircle2 className="size-6" />
                </span>
                <h3 className="text-[15px] font-semibold text-ink">删除已完成</h3>
                <p className="max-w-[360px] text-[11px] leading-relaxed text-ink-muted">
                  {backend.mode === 'mock'
                    ? '演示操作已在 Mock 知识库中生效，没有调用真实后端删除接口。'
                    : '后端已返回 executed 状态，审计记录中可查看确认与执行事件。'}
                </p>
              </div>
              <dl className="rounded-xl border border-line bg-[#fbfcf9] px-3 py-1">
                <DetailRow label="文件名" value={String(operation.result?.filename ?? document.filename)} />
                <DetailRow label="操作状态" value="executed · 已执行" />
                <DetailRow
                  label="移除 Chunk"
                  value={String(
                    operation.result?.deleted_chunks ??
                      operation.preview.total_chunks ??
                      document.total_chunks,
                  )}
                />
                <DetailRow label="操作 ID" value={shortId(operation.operation_id, 14)} />
              </dl>
              <p className="flex items-start gap-1.5 text-[9.5px] leading-relaxed text-ink-muted">
                <ShieldCheck className="mt-[1px] size-3 shrink-0 text-brand-500" />
                文档列表已刷新。删除结果来自{backend.mode === 'mock' ? ' Mock 演示后端' : '真实后端响应'}，
                未做本地伪造。
              </p>
            </>
          ) : (
            <>
              <div className="flex flex-col items-center gap-2 py-4 text-center">
                <span className="flex size-12 items-center justify-center rounded-full bg-[#fbebe8] text-[#b4453a]">
                  <AlertTriangle className="size-6" />
                </span>
                <h3 className="text-[15px] font-semibold text-ink">
                  {resultError?.title ?? '删除未完成'}
                </h3>
                <p className="max-w-[380px] text-[11px] leading-relaxed text-ink-muted">
                  {resultError?.message ?? '后端未返回可识别的成功状态。'}
                </p>
                {resultError?.status != null && (
                  <Badge tone="red">HTTP {resultError.status}</Badge>
                )}
              </div>

              {resultError?.canRetryConfirm && (
                <div className="rounded-xl border border-[#f0dfc5] bg-[#fdf8ee] px-3 py-2.5">
                  <p className="text-[10px] leading-relaxed text-[#87642f]">
                    响应可能因网络中断而未到达。确认接口是幂等的：重试会复用同一
                    operation_id 与内存中的令牌，如果后端已执行，会直接返回原结果。
                    仍需由你主动点击“重试确认”。
                  </p>
                </div>
              )}

              {resultError?.status === 410 && (
                <div className="rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] px-3 py-2.5">
                  <p className="text-[10px] leading-relaxed text-[#8a5a52]">
                    确认窗口已过期，旧令牌不可再用。请关闭后重新发起申请，生成新的
                    幂等键与确认令牌。
                  </p>
                </div>
              )}

              <p className="text-center text-[9px] text-ink-muted">
                未收到成功状态前，前端不会把本次操作标记为已删除。
              </p>
            </>
          )}
        </div>
      ) : null}
    </Modal>
  )
}
