import { useEffect, useState } from 'react'
import { Copy, LockKeyhole, Share2, ShieldCheck, UserPlus, X } from 'lucide-react'
import { Button } from '@/components/common/Button'
import { EmptyState } from '@/components/common/EmptyState'
import { Modal } from '@/components/common/Modal'
import { Skeleton } from '@/components/common/Skeleton'
import { describeError } from '@/lib/http'
import { cn } from '@/lib/cn'
import type { DocumentItem } from '@/types/api'
import type { WorkspaceBackend } from '@/types/workspace'

interface DocumentShareDialogProps {
  open: boolean
  document: DocumentItem | null
  backend: WorkspaceBackend
  onClose: () => void
}

export function DocumentShareDialog({
  open,
  document,
  backend,
  onClose,
}: DocumentShareDialogProps) {
  const [readers, setReaders] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [readerId, setReaderId] = useState('')
  const [adding, setAdding] = useState(false)
  const [removingId, setRemovingId] = useState<string | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)

  useEffect(() => {
    if (!open || !document) return
    let alive = true
    setReaders([])
    setError(null)
    setReaderId('')
    setLoading(true)

    backend.documents
      .readers(document.document_id)
      .then((response) => {
        if (alive) setReaders(response.reader_ids)
      })
      .catch((loadError: unknown) => {
        if (alive) {
          setError(
            `${describeError(loadError)}。只有文档创建者或管理员可以管理共享。`,
          )
        }
      })
      .finally(() => {
        if (alive) setLoading(false)
      })

    return () => {
      alive = false
    }
  }, [backend, document?.document_id, open])

  if (!document) return null

  const refresh = async () => {
    setLoading(true)
    try {
      const response = await backend.documents.readers(document.document_id)
      setReaders(response.reader_ids)
      setError(null)
    } catch (loadError) {
      setError(describeError(loadError))
    } finally {
      setLoading(false)
    }
  }

  const addReader = async () => {
    const value = readerId.trim()
    if (!value || adding) {
      if (!value) setError('请输入组织内用户的用户 ID')
      return
    }
    setAdding(true)
    setError(null)
    try {
      await backend.documents.grantReader(document.document_id, value)
      setReaderId('')
      await refresh()
    } catch (addError) {
      setError(describeError(addError))
    } finally {
      setAdding(false)
    }
  }

  const removeReader = async (value: string) => {
    if (removingId) return
    setRemovingId(value)
    setError(null)
    try {
      await backend.documents.revokeReader(document.document_id, value)
      setReaders((current) => current.filter((item) => item !== value))
    } catch (removeError) {
      setError(describeError(removeError))
    } finally {
      setRemovingId(null)
    }
  }

  const copyReader = async (value: string) => {
    try {
      await navigator.clipboard.writeText(value)
      setCopiedId(value)
      window.setTimeout(() => setCopiedId(null), 1500)
    } catch {
      setCopiedId(null)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="文档共享"
      eyebrow="文档级 ACL"
      description={
        document
          ? `${document.filename} · 只有被授权的成员才能读取和检索这份文档`
          : undefined
      }
      icon={<Share2 className="size-5" />}
      size="md"
      footer={
        <Button variant="ghost" onClick={onClose}>
          完成
        </Button>
      }
    >
      <div className="space-y-4">
        <div className="flex items-start gap-2 rounded-xl border border-[#d7e7dc] bg-[#f4faf5] px-3 py-2.5">
          <ShieldCheck className="mt-0.5 size-3.5 shrink-0 text-[#3d8a5f]" />
          <p className="text-[10px] leading-relaxed text-[#4f715e]">
            授权后，读者会在自己的知识库列表中看到该文档，检索时也只会召回被授权的内容。
            撤销共享会立即影响其后续检索。
          </p>
        </div>

        <div>
          <div className="mb-2 flex items-center justify-between">
            <h3 className="text-[11px] font-semibold text-ink">已授权读者</h3>
            <span className="text-[9.5px] text-ink-muted">{readers.length} 人</span>
          </div>

          {loading ? (
            <div className="space-y-1.5">
              <Skeleton className="h-9 w-full rounded-lg" />
              <Skeleton className="h-9 w-3/4 rounded-lg" />
            </div>
          ) : error && readers.length === 0 ? (
            <div className="rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] px-3 py-2.5 text-[10.5px] leading-relaxed text-[#8e352b]">
              {error}
            </div>
          ) : readers.length === 0 ? (
            <EmptyState
              compact
              icon={LockKeyhole}
              title="还没有额外共享"
              description="文档创建者和管理员始终可以访问；添加读者 ID 后即可共享。"
            />
          ) : (
            <div className="space-y-1.5">
              {readers.map((value) => (
                <div
                  key={value}
                  className="flex items-center gap-2 rounded-lg border border-line bg-paper px-2.5 py-2"
                >
                  <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-brand-50 text-brand-600">
                    <UserPlus className="size-3" />
                  </span>
                  <span className="min-w-0 flex-1 truncate font-mono text-[10px] text-ink-soft">
                    {value}
                  </span>
                  <button
                    type="button"
                    onClick={() => void copyReader(value)}
                    aria-label={`复制用户 ${value} 的 ID`}
                    className="flex size-6 items-center justify-center rounded-md text-ink-muted hover:bg-ink/5"
                  >
                    {copiedId === value ? (
                      <span className="text-[8px] text-[#3d8a5f]">已复制</span>
                    ) : (
                      <Copy className="size-3" />
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => void removeReader(value)}
                    disabled={removingId === value}
                    aria-label={`撤销用户 ${value} 的读取权限`}
                    className={cn(
                      'flex size-6 items-center justify-center rounded-md text-ink-muted',
                      'hover:bg-[#fbebe8] hover:text-[#a33f34] disabled:opacity-40',
                    )}
                  >
                    <X className="size-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <div>
          <label htmlFor="share-reader-id" className="mb-1.5 block text-[10.5px] font-medium text-ink-soft">
            添加组织内读者
          </label>
          <div className="flex gap-2">
            <input
              id="share-reader-id"
              value={readerId}
              onChange={(event) => {
                setReaderId(event.target.value)
                setError(null)
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  void addReader()
                }
              }}
              placeholder="输入用户的 user_id"
              spellCheck={false}
              className="h-9 min-w-0 flex-1 rounded-xl border border-line bg-cream/50 px-3 font-mono text-[11px] text-ink outline-none placeholder:font-sans placeholder:text-[#9aa59f] focus:border-brand-300 focus:bg-white"
            />
            <Button
              size="sm"
              onClick={() => void addReader()}
              loading={adding}
              disabled={adding || !readerId.trim()}
              leftIcon={!adding ? <UserPlus className="size-3.5" /> : undefined}
            >
              添加
            </Button>
          </div>
          <p className="mt-1.5 text-[9px] leading-relaxed text-ink-muted">
            当前后端没有组织成员列表接口。可在「用户管理」创建成员后复制其用户 ID，再在这里授权。
            只有文档创建者或管理员拥有共享管理权限。
          </p>
        </div>

        {error && readers.length > 0 && (
          <div className="rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] px-3 py-2.5 text-[10.5px] leading-relaxed text-[#8e352b]">
            {error}
          </div>
        )}
      </div>
    </Modal>
  )
}
