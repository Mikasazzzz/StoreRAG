import { createPortal } from 'react-dom'
import { useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { cn } from '@/lib/cn'
import { useDialogBehavior } from '@/hooks/useDialogBehavior'

const sizeClasses = {
  sm: 'sm:max-w-md',
  md: 'sm:max-w-lg',
  lg: 'sm:max-w-2xl',
  xl: 'sm:max-w-4xl',
} as const

export interface ModalProps {
  open: boolean
  onClose: () => void
  title: string
  description?: string
  eyebrow?: string
  icon?: ReactNode
  size?: keyof typeof sizeClasses
  footer?: ReactNode
  children: ReactNode
  hideClose?: boolean
  closeOnBackdrop?: boolean
  bodyClassName?: string
}

export function Modal({
  open,
  onClose,
  title,
  description,
  eyebrow,
  icon,
  size = 'md',
  footer,
  children,
  hideClose = false,
  closeOnBackdrop = true,
  bodyClassName,
}: ModalProps) {
  const panelRef = useRef<HTMLDivElement>(null)
  useDialogBehavior(open, onClose, panelRef)

  if (!open) return null

  return createPortal(
    <div
      className="fixed inset-0 z-[80] flex items-end justify-center bg-brand-950/45 p-0 backdrop-blur-[2px] sm:items-center sm:p-6"
      onMouseDown={(event) => {
        if (closeOnBackdrop && event.target === event.currentTarget) onClose()
      }}
      role="presentation"
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="modal-title"
        tabIndex={-1}
        className={cn(
          'flex max-h-[92dvh] w-full flex-col overflow-hidden rounded-t-[26px] border border-line/80 bg-paper shadow-float outline-none',
          'animate-scale-in sm:rounded-[26px]',
          sizeClasses[size],
        )}
      >
        <header className="flex items-start gap-3 border-b border-line/80 px-5 py-5 sm:px-6">
          {icon && (
            <div className="mt-0.5 flex size-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600">
              {icon}
            </div>
          )}
          <div className="min-w-0 flex-1">
            {eyebrow && (
              <p className="mb-0.5 text-[11px] font-semibold tracking-[0.14em] text-apricot-deep uppercase">
                {eyebrow}
              </p>
            )}
            <h2 id="modal-title" className="text-lg font-semibold tracking-tight text-ink">
              {title}
            </h2>
            {description && (
              <p className="mt-1 text-[13px] leading-relaxed text-ink-muted">{description}</p>
            )}
          </div>
          {!hideClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭弹窗"
              className="-mr-1 -mt-1 flex size-8 shrink-0 items-center justify-center rounded-lg text-ink-muted transition-colors hover:bg-ink/5 hover:text-ink"
            >
              <X className="size-4" />
            </button>
          )}
        </header>

        <div className={cn('scrollbar-thin flex-1 overflow-y-auto px-5 py-5 sm:px-6', bodyClassName)}>
          {children}
        </div>

        {footer && (
          <footer className="flex flex-wrap items-center justify-end gap-2 border-t border-line/80 bg-[#fbfcf9] px-5 py-4 sm:px-6">
            {footer}
          </footer>
        )}
      </div>
    </div>,
    document.body,
  )
}
