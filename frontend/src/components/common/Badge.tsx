import type { ReactNode } from 'react'
import { cn } from '@/lib/cn'

export type BadgeTone = 'green' | 'amber' | 'blue' | 'red' | 'gray' | 'brand' | 'apricot'

const tones: Record<BadgeTone, string> = {
  green: 'bg-[#e9f3ec] text-[#2f6b4f] border-[#d3e6d8]',
  amber: 'bg-[#fdf3e4] text-[#9a6326] border-[#f2dfc2]',
  blue: 'bg-[#eaf1f7] text-[#35617f] border-[#d4e3ee]',
  red: 'bg-[#fbebe8] text-[#a33f34] border-[#f1d3ce]',
  gray: 'bg-[#f1f3ef] text-[#69746f] border-[#e2e7e0]',
  brand: 'bg-brand-50 text-brand-700 border-brand-100',
  apricot: 'bg-apricot-soft text-apricot-deep border-[#f3ddc3]',
}

export interface BadgeProps {
  tone?: BadgeTone
  children: ReactNode
  className?: string
  dot?: boolean
  title?: string
}

export function Badge({ tone = 'gray', children, className, dot = false, title }: BadgeProps) {
  return (
    <span
      title={title}
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium leading-5',
        tones[tone],
        className,
      )}
    >
      {dot && <span className="size-1.5 rounded-full bg-current opacity-70" aria-hidden />}
      {children}
    </span>
  )
}
