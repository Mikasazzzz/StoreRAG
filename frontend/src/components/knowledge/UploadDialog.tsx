import { useEffect, useRef, useState } from 'react'
import {
  CheckCircle2,
  CloudUpload,
  FileText,
  FlaskConical,
  Info,
  LoaderCircle,
  Upload,
  X,
} from 'lucide-react'
import { Button } from '@/components/common/Button'
import { Modal } from '@/components/common/Modal'
import { appConfig } from '@/config/env'
import { describeError } from '@/lib/http'
import { formatFileSize } from '@/lib/format'
import { cn } from '@/lib/cn'
import type { DataMode, UploadResult } from '@/types/api'
import type { WorkspaceBackend } from '@/types/workspace'

interface UploadDialogProps {
  open: boolean
  onClose: () => void
  backend: WorkspaceBackend
  mode: DataMode
  onUploaded: (result: UploadResult) => void
}

const ALLOWED_EXTENSIONS = ['pdf', 'txt', 'md', 'markdown']

function extensionOf(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : ''
}

export function UploadDialog({
  open,
  onClose,
  backend,
  mode,
  onUploaded,
}: UploadDialogProps) {
  const [file, setFile] = useState<File | null>(null)
  const [dragging, setDragging] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [result, setResult] = useState<UploadResult | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!open) return
    setFile(null)
    setDragging(false)
    setError(null)
    setUploading(false)
    setResult(null)
  }, [open])

  const selectFile = (next: File | null) => {
    setError(null)
    setResult(null)
    if (!next) {
      setFile(null)
      return
    }
    const extension = extensionOf(next.name)
    if (!ALLOWED_EXTENSIONS.includes(extension)) {
      setError('仅支持 PDF、TXT 或 Markdown 文档')
      return
    }
    if (next.size > appConfig.maxUploadMb * 1024 * 1024) {
      setError(`文件不能超过 ${appConfig.maxUploadMb} MB`)
      return
    }
    if (next.size === 0) {
      setError('文件内容为空，请重新选择')
      return
    }
    setFile(next)
  }

  const upload = async () => {
    if (!file || uploading) return
    setUploading(true)
    setError(null)
    try {
      const uploaded = await backend.documents.upload(file)
      setResult(uploaded)
      onUploaded(uploaded)
    } catch (uploadError) {
      setError(describeError(uploadError))
    } finally {
      setUploading(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={uploading ? () => undefined : onClose}
      title={result ? '上传结果' : '上传运营文档'}
      description={
        result
          ? undefined
          : '支持 PDF、TXT、Markdown；上传后由后端异步解析、切分并写入索引。'
      }
      eyebrow={result ? undefined : '知识库维护'}
      icon={result ? <CheckCircle2 className="size-5" /> : <Upload className="size-5" />}
      size="md"
      hideClose={uploading}
      footer={
        result ? (
          <Button onClick={onClose}>完成</Button>
        ) : (
          <>
            <Button variant="ghost" onClick={onClose} disabled={uploading}>
              取消
            </Button>
            <Button
              onClick={() => void upload()}
              loading={uploading}
              disabled={!file}
              leftIcon={!uploading ? <CloudUpload className="size-4" /> : undefined}
            >
              {uploading ? '正在上传…' : '上传文档'}
            </Button>
          </>
        )
      }
    >
      {mode === 'mock' && (
        <div className="mb-4 flex items-start gap-2 rounded-xl border border-[#f2dfc2] bg-[#fdf8ee] px-3 py-2.5">
          <FlaskConical className="mt-0.5 size-3.5 shrink-0 text-apricot-deep" />
          <p className="text-[11px] leading-relaxed text-[#87642f]">
            演示模式：文件只写入当前浏览器的 Mock 知识库，不会上传到服务器，也不会影响真实文档。
          </p>
        </div>
      )}

      {result ? (
        <div className="space-y-4">
          <div className="flex items-start gap-3 rounded-2xl border border-[#d7e7dc] bg-[#f4faf5] p-4">
            <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-white text-[#3d8a5f]">
              <CheckCircle2 className="size-5" />
            </span>
            <div className="min-w-0">
              <p className="text-[13px] font-semibold text-ink">
                {result.status === 'duplicate' ? '该文档已存在' : '已提交后台解析'}
              </p>
              <p className="mt-1 text-[11.5px] leading-relaxed text-ink-soft">
                {result.status === 'duplicate'
                  ? '后端检测到相同内容，本次不会重复入库。'
                  : '文档状态会从“待处理”变为“解析中”，完成后即可用于问答检索。'}
              </p>
            </div>
          </div>
          <dl className="space-y-2 rounded-xl border border-line bg-[#fbfcf9] p-3 text-[11px]">
            <div className="flex justify-between gap-3">
              <dt className="text-ink-muted">文件名</dt>
              <dd className="max-w-[70%] break-all text-right font-medium text-ink">
                {result.filename}
              </dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-ink-muted">状态</dt>
              <dd className="text-right font-medium text-ink">
                {result.status === 'duplicate' ? '已存在 / 已入库' : '待处理'}
              </dd>
            </div>
            {typeof result.total_chunks === 'number' && (
              <div className="flex justify-between gap-3">
                <dt className="text-ink-muted">Chunk 数量</dt>
                <dd className="text-right font-medium text-ink">{result.total_chunks}</dd>
              </div>
            )}
            <div className="flex justify-between gap-3">
              <dt className="text-ink-muted">文档 ID</dt>
              <dd className="max-w-[70%] break-all text-right font-mono text-[10px] text-ink-soft">
                {result.document_id}
              </dd>
            </div>
          </dl>
          <p className="flex items-start gap-1.5 text-[10px] leading-relaxed text-ink-muted">
            <Info className="mt-[1px] size-3 shrink-0" />
            可在文档列表中刷新状态；解析失败时文档详情会给出错误信息。
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <div
            onDragOver={(event) => {
              event.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault()
              setDragging(false)
              const dropped = event.dataTransfer.files?.[0]
              if (dropped) selectFile(dropped)
            }}
            className={cn(
              'relative flex min-h-[180px] flex-col items-center justify-center rounded-2xl border-2 border-dashed px-5 py-7 text-center transition-colors',
              dragging
                ? 'border-brand-400 bg-brand-50/70'
                : 'border-line-strong bg-[#fafbf8] hover:border-brand-200 hover:bg-brand-50/30',
            )}
          >
            <input
              ref={inputRef}
              type="file"
              accept=".pdf,.txt,.md,.markdown"
              className="sr-only"
              onChange={(event) => selectFile(event.target.files?.[0] ?? null)}
              aria-label="选择要上传的文档"
            />
            {file ? (
              <>
                <span className="flex size-12 items-center justify-center rounded-2xl border border-line bg-paper text-brand-600 shadow-soft">
                  <FileText className="size-5" />
                </span>
                <p className="mt-3 max-w-full break-all text-[13px] font-medium text-ink">
                  {file.name}
                </p>
                <p className="mt-1 text-[11px] text-ink-muted">
                  {formatFileSize(file.size)} · {extensionOf(file.name).toUpperCase()}
                </p>
                <div className="mt-3 flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => inputRef.current?.click()}
                    disabled={uploading}
                  >
                    重新选择
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => selectFile(null)}
                    disabled={uploading}
                    leftIcon={<X className="size-3.5" />}
                  >
                    移除
                  </Button>
                </div>
              </>
            ) : (
              <>
                <span className="flex size-12 items-center justify-center rounded-2xl border border-line bg-paper text-brand-500 shadow-soft">
                  <CloudUpload className="size-5" strokeWidth={1.7} />
                </span>
                <p className="mt-3 text-[13px] font-medium text-ink">
                  拖拽文件到这里，或点击选择
                </p>
                <p className="mt-1 text-[11px] text-ink-muted">
                  PDF / TXT / Markdown · 单个文件不超过 {appConfig.maxUploadMb} MB
                </p>
                <Button
                  size="sm"
                  variant="secondary"
                  className="mt-3"
                  onClick={() => inputRef.current?.click()}
                >
                  选择文件
                </Button>
              </>
            )}
          </div>

          {uploading && (
            <div className="flex items-center gap-2 rounded-xl border border-line bg-[#fbfcf9] px-3 py-2.5 text-[11px] text-ink-soft">
              <LoaderCircle className="size-3.5 animate-spin text-brand-600" />
              正在上传并提交解析任务，请稍候…
            </div>
          )}

          {error && (
            <div className="rounded-xl border border-[#f0d6d0] bg-[#fdf6f3] px-3 py-2.5 text-[11px] leading-relaxed text-[#8e352b]">
              {error}
            </div>
          )}

          <p className="flex items-start gap-1.5 text-[10px] leading-relaxed text-ink-muted">
            <Info className="mt-[1px] size-3 shrink-0" />
            上传接口为 POST /api/v1/documents/upload，返回 202 后由后端异步处理。
            {mode === 'api' && '当前为真实 API 模式。'}
          </p>
        </div>
      )}
    </Modal>
  )
}
