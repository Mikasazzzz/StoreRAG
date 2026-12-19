const CITATION_PATTERN = /[\[【]\s*资料\s*(\d{1,2})\s*[\]】]/g
const CITATION_HREF_PATTERN = /^#cite-(\d+)$/

/**
 * 把回答中的 [资料 1] / 【资料 1】 转成内部锚点链接，
 * 由 Markdown 渲染器替换为可点击引用按钮。
 */
export function citationify(markdown: string, sourceCount: number): string {
  if (sourceCount <= 0) return markdown
  return markdown.replace(CITATION_PATTERN, (match, raw: string) => {
    const index = Number(raw)
    if (!Number.isInteger(index) || index < 1 || index > sourceCount) return match
    return `[资料 ${index}](#cite-${index})`
  })
}

export function parseCitationHref(href: string | undefined): number | null {
  if (!href) return null
  const match = CITATION_HREF_PATTERN.exec(href)
  if (!match) return null
  const index = Number(match[1])
  return Number.isInteger(index) && index > 0 ? index : null
}

export function extractCitedIndices(markdown: string): number[] {
  const found = new Set<number>()
  for (const match of markdown.matchAll(CITATION_PATTERN)) {
    const index = Number(match[1])
    if (Number.isInteger(index) && index > 0) found.add(index)
  }
  return [...found].sort((a, b) => a - b)
}
