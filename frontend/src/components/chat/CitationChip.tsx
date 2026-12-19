import { ArrowUpRight } from 'lucide-react'
import { cn } from '@/lib/cn'

interface CitationChipProps {
  index: number
  title: string
  active?: boolean
  onClick: () => void
  className?: string
}

export function CitationChip({
  index,
  title,
  active = false,
  onClick,
  className,
}: CitationChipProps) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'group inline-flex max-w-full items-center gap-1.5 rounded-lg border py-1 pl-1 pr-2 text-left transition-all',
        active
          ? 'border-apricot/70 bg-apricot-soft text-apricot-deep'
          : 'border-line bg-white text-ink-soft hover:border-brand-200 hover:bg-brand-50/40 hover:text-ink',
        className,
      )}
      title={title}
    >
      <span
        className={cn(
          'flex size-[18px] shrink-0 items-center justify-center rounded-[5px] text-[9.5px] font-semibold tabular-nums',
          active ? 'bg-apricot text-white' : 'bg-[#eef2ec] text-brand-600',
        )}
      >
        {index + 1}
      </span>
      <span className="min-w-0 max-w-[168px] truncate text-[11px] font-medium">{title}</span>
      <ArrowUpRight className="size-3 shrink-0 text-ink-muted opacity-0 transition-opacity group-hover:opacity-100" />
    </button>
  )
}
