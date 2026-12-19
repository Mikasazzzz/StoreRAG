import {
  ArrowUpRight,
  BookOpenCheck,
  Coffee,
  FlaskConical,
  GraduationCap,
  LockKeyhole,
  ReceiptText,
  Sparkles,
} from 'lucide-react'
import { SUGGESTED_QUESTIONS } from '@/config/suggestions'
import { greetingByHour } from '@/lib/format'
import type { DataMode } from '@/types/api'
import { cn } from '@/lib/cn'

const iconMap = {
  receipt: ReceiptText,
  coffee: Coffee,
  graduation: GraduationCap,
} as const

interface WelcomeProps {
  userName: string
  mode: DataMode
  onAsk: (question: string) => void
}

export function Welcome({ userName, mode, onAsk }: WelcomeProps) {
  const greeting = greetingByHour()

  return (
    <section className="mx-auto flex w-full max-w-[700px] flex-col justify-center px-1 py-8 sm:py-12">
      <div className="animate-fade-up">
        <div className="inline-flex items-center gap-2 rounded-full border border-line bg-paper/80 py-1 pl-2 pr-3 text-[10.5px] text-ink-soft shadow-[0_1px_2px_rgb(16_42_36_/_0.03)]">
          <span className="flex size-5 items-center justify-center rounded-full bg-brand-50 text-brand-600">
            <Sparkles className="size-3" strokeWidth={1.9} />
          </span>
          <span className="font-medium">BranchWise Assistant</span>
          <span className="h-3 w-px bg-line" />
          <span className="text-ink-muted">
            {mode === 'mock' ? '演示知识库 · 6 份 SOP' : '已连接运营知识库'}
          </span>
        </div>

        <h1 className="mt-5 text-[28px] font-semibold leading-[1.28] tracking-[-0.025em] text-ink sm:text-[34px]">
          {greeting}，{userName}
          <span className="mt-0.5 block text-brand-600">今天想查哪一项门店规范？</span>
        </h1>
        <p className="mt-3 max-w-[520px] text-[13px] leading-relaxed text-ink-soft sm:text-[13.5px]">
          从退款售后、闭店清洁到新人培训，直接问就好。回答来自总部运营知识库，
          并标注可核查的引用来源。
        </p>
        {mode === 'mock' && (
          <div className="mt-3 inline-flex items-start gap-2 rounded-xl border border-[#f2dfc2] bg-[#fdf8ee] px-3 py-2 text-left">
            <FlaskConical className="mt-0.5 size-3.5 shrink-0 text-apricot-deep" />
            <p className="text-[10.5px] leading-relaxed text-[#87642f]">
              当前为演示模式：回答由内置示例生成，
              <strong className="font-semibold">不会请求后端或调用大模型</strong>。
              如需真实问答，请把 <code className="font-mono">VITE_DATA_MODE</code> 设为{' '}
              <code className="font-mono">api</code> 并重启前端。
            </p>
          </div>
        )}
      </div>

      <div className="mt-7 animate-fade-up" style={{ animationDelay: '90ms' }}>
        <div className="mb-2.5 flex items-center justify-between px-0.5">
          <h2 className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-ink-soft">
            <BookOpenCheck className="size-3.5 text-brand-500" strokeWidth={1.8} />
            可以这样问
          </h2>
          <span className="text-[10px] text-ink-muted">3 个常用场景</span>
        </div>

        <div className="space-y-2">
          {SUGGESTED_QUESTIONS.map((item, index) => {
            const Icon = iconMap[item.icon]
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onAsk(item.question)}
                className={cn(
                  'group flex w-full items-center gap-3 rounded-2xl border border-line bg-paper px-3.5 py-3 text-left shadow-[0_1px_2px_rgb(16_42_36_/_0.025)] transition-all duration-200',
                  'hover:-translate-y-[1px] hover:border-brand-200 hover:shadow-soft',
                )}
                style={{ animationDelay: `${120 + index * 50}ms` }}
              >
                <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-[#f1f5ef] text-brand-600 transition-colors group-hover:bg-brand-50">
                  <Icon className="size-[17px]" strokeWidth={1.7} />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-1.5 text-[9.5px] font-medium tracking-wide text-apricot-deep">
                    {item.category}
                  </span>
                  <span className="mt-0.5 block text-[13px] font-medium leading-snug text-ink transition-colors group-hover:text-brand-700 sm:text-[13.5px]">
                    {item.question}
                  </span>
                  <span className="mt-0.5 hidden text-[10.5px] text-ink-muted sm:block">
                    {item.hint}
                  </span>
                </span>
                <span className="flex size-7 shrink-0 items-center justify-center rounded-full border border-line text-ink-muted transition-all group-hover:border-brand-600 group-hover:bg-brand-600 group-hover:text-white">
                  <ArrowUpRight className="size-3.5" strokeWidth={1.8} />
                </span>
              </button>
            )
          })}
        </div>
      </div>

      <div
        className="mt-4 flex items-start gap-1.5 px-0.5 text-[10.5px] leading-relaxed text-ink-muted animate-fade-up"
        style={{ animationDelay: '260ms' }}
      >
        <LockKeyhole className="mt-[1px] size-3 shrink-0" strokeWidth={1.8} />
        <span>
          每个回答都会标注引用。桌面端可在右侧证据面板查看原文与 Chunk，移动端点击引用即可打开。
        </span>
      </div>
    </section>
  )
}
