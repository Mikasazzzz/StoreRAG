import type { HTMLAttributes } from 'react'
import { cn } from '@/lib/cn'

export function Skeleton({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn('animate-pulse rounded-lg bg-[#e9ede6]', className)}
      aria-hidden
      {...props}
    />
  )
}

export function Dot({ className }: { className?: string }) {
  return <span className={cn('size-1 rounded-full bg-current', className)} aria-hidden />
}
