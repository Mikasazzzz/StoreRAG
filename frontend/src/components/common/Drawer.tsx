import { useEffect, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import { cn } from '@/lib/cn'
import { useDialogBehavior } from '@/hooks/useDialogBehavior'

const widthClasses = {
  sm: 'sm:max-w-[380px]',
  md: 'sm:max-w-[460px]',
  lg: 'sm:max-w-[660px]',
  xl: 'sm:max-w-[860px]',
  '2xl': 'sm:max-w-[1040px]',
} as const

export interface DrawerProps {
  open: boolean
  onClose: () => void
  title: string
  subtitle?: string
  icon?: ReactNode
  actions?: ReactNode
  side?: 'left' | 'right'
  width?: keyof typeof widthClasses
  children: ReactNode
  footer?: ReactNode
  bodyClassName?: string
}

export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  icon,
  actions,
  side = 'right',
  width = 'md',
  children,
  footer,
  bodyClassName,
}: DrawerProps) {
  const panelRef = useRef<HTMLDivElement>(null)
  useDialogBehavior(open, onClose, panelRef)

  useEffect(() => {
    if (!open) return
    const timer = window.setTimeout(() => panelRef.current?.focus(), 0)
    return () => window.clearTimeout(timer)
  }, [open])

  if (!open) return null

  return createPortal(
    <div
      className="fixed inset-0 z-[70] bg-brand-950/40 backdrop-blur-[2px]"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
      role="presentation"
    >
      <aside
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="drawer-title"
        tabIndex={-1}
        className={cn(
          'absolute top-0 bottom-0 flex w-full flex-col border-line/70 bg-cream shadow-float outline-none',
          side === 'right'
            ? 'right-0 border-l animate-slide-left'
            : 'left-0 border-r animate-slide-right',
          widthClasses[width],
        )}
      >
        <header className="flex items-start gap-3 border-b border-line/80 bg-paper/80 px-4 py-4 sm:px-5">
          {icon && (
            <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600">
              {icon}
            </div>
          )}
          <div className="min-w-0 flex-1">
            <h2 id="drawer-title" className="text-[15px] font-semibold text-ink">
              {title}
            </h2>
            {subtitle && <p className="mt-0.5 text-xs text-ink-muted">{subtitle}</p>}
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {actions}
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭侧边栏"
              className="flex size-8 items-center justify-center rounded-lg text-ink-muted transition-colors hover:bg-ink/5 hover:text-ink"
            >
              <X className="size-4" />
            </button>
          </div>
        </header>

        <div className={cn('scrollbar-thin flex-1 overflow-y-auto', bodyClassName)}>{children}</div>

        {footer && (
          <footer className="border-t border-line/80 bg-paper/80 px-4 py-3 sm:px-5">{footer}</footer>
        )}
      </aside>
    </div>,
    document.body,
  )
}
