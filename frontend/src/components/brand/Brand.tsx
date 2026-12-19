import { cn } from '@/lib/cn'

export function BrandMark({
  size = 36,
  className,
  variant = 'light',
}: {
  size?: number
  className?: string
  variant?: 'light' | 'dark'
}) {
  return (
    <span
      className={cn(
        'inline-flex shrink-0 items-center justify-center overflow-hidden rounded-[11px]',
        variant === 'light'
          ? 'bg-brand-600 text-cream shadow-[inset_0_1px_0_rgb(255_255_255_/_0.14)]'
          : 'bg-[#f4f0e4] text-brand-700',
        className,
      )}
      style={{ width: size, height: size }}
      aria-hidden
    >
      <svg viewBox="0 0 32 32" width={size * 0.72} height={size * 0.72} fill="none">
        <path
          d="M8.5 12.6h12v6.6a5.4 5.4 0 0 1-5.4 5.4h-1.2a5.4 5.4 0 0 1-5.4-5.4v-6.6Z"
          stroke="currentColor"
          strokeWidth="1.9"
          strokeLinejoin="round"
        />
        <path
          d="M20.5 14.6h2.1a3.1 3.1 0 0 1 0 6.2h-2.1"
          stroke="#E9A45C"
          strokeWidth="1.9"
          strokeLinecap="round"
        />
        <path
          d="M12.4 9.1c0-1.4 1.5-1.4 1.5-2.8M17.1 9.1c0-1.4 1.5-1.4 1.5-2.8"
          stroke="#E9A45C"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
      </svg>
    </span>
  )
}

export function BrandLockup({
  tone = 'dark',
  compact = false,
}: {
  tone?: 'dark' | 'light'
  compact?: boolean
}) {
  return (
    <div className="flex items-center gap-2.5">
      <BrandMark size={compact ? 32 : 38} variant={tone === 'dark' ? 'light' : 'light'} />
      <div className="min-w-0">
        <div
          className={cn(
            'flex items-baseline gap-1.5 leading-none',
            tone === 'dark' ? 'text-[#f7f4ea]' : 'text-ink',
          )}
        >
          <span className={cn('font-semibold tracking-[0.02em]', compact ? 'text-[17px]' : 'text-[19px]')}>
            门店知行
          </span>
          <span
            className={cn(
              'text-[9px] font-medium tracking-[0.16em] uppercase',
              tone === 'dark' ? 'text-[#e9a45c]' : 'text-apricot-deep',
            )}
          >
            BranchWise
          </span>
        </div>
        {!compact && (
          <p
            className={cn(
              'mt-1 text-[10.5px] tracking-[0.08em]',
              tone === 'dark' ? 'text-[#a9c4bc]' : 'text-ink-muted',
            )}
          >
            门店运营知识助手
          </p>
        )}
      </div>
    </div>
  )
}
