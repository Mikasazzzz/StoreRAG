import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '@/lib/cn'

export interface EmptyStateProps {
  icon: LucideIcon
  title: string
  description: string
  action?: ReactNode
  compact?: boolean
  className?: string
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  compact = false,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center text-center',
        compact ? 'gap-2 px-4 py-8' : 'gap-3 px-6 py-14',
        className,
      )}
    >
      <div
        className={cn(
          'relative flex items-center justify-center rounded-2xl border border-line bg-white text-brand-500 shadow-soft',
          compact ? 'size-11' : 'size-14',
        )}
      >
        <Icon className={compact ? 'size-5' : 'size-6'} strokeWidth={1.6} aria-hidden />
        <span className="absolute -right-1 -top-1 size-2.5 rounded-full border-2 border-white bg-apricot" />
      </div>
      <div className="space-y-1">
        <h3 className={cn('font-semibold text-ink', compact ? 'text-[13px]' : 'text-sm')}>
          {title}
        </h3>
        <p
          className={cn(
            'max-w-[260px] text-balance leading-relaxed text-ink-muted',
            compact ? 'text-[11.5px]' : 'text-xs',
          )}
        >
          {description}
        </p>
      </div>
      {action && <div className="mt-1">{action}</div>}
    </div>
  )
}
