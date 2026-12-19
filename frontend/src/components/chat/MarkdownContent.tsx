import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { citationify, parseCitationHref } from '@/lib/citations'
import { cn } from '@/lib/cn'

interface MarkdownContentProps {
  content: string
  sourceCount: number
  onCitationClick: (sourceIndex: number) => void
  className?: string
}

export function MarkdownContent({
  content,
  sourceCount,
  onCitationClick,
  className,
}: MarkdownContentProps) {
  return (
    <div className={cn('markdown-body', className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => {
            const citation = parseCitationHref(href)
            if (citation !== null) {
              return (
                <button
                  type="button"
                  onClick={() => onCitationClick(citation - 1)}
                  className="mx-0.5 inline-flex translate-y-[-1px] items-center gap-0.5 rounded-[5px] border border-[#ecd2b2] bg-apricot-soft px-1 py-[1px] align-super text-[9.5px] font-medium leading-[1.35] text-apricot-deep transition-colors hover:border-apricot hover:bg-[#f8e5cd]"
                  title={`查看第 ${citation} 条引用来源`}
                >
                  {children}
                </button>
              )
            }
            return (
              <a href={href} target="_blank" rel="noreferrer noopener">
                {children}
              </a>
            )
          },
          table: ({ children }) => (
            <div className="my-3 overflow-x-auto">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {citationify(content, sourceCount)}
      </ReactMarkdown>
    </div>
  )
}
