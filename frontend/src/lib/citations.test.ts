import { describe, expect, it } from 'vitest'
import { citationify, extractCitedIndices, parseCitationHref } from './citations'

describe('citation helpers', () => {
  it('converts [资料 N] into an internal citation link within range', () => {
    const markdown = '按要求退款。[资料 1] 另见【资料 2】 和 [资料 9]'
    const result = citationify(markdown, 2)
    expect(result).toContain('[资料 1](#cite-1)')
    expect(result).toContain('[资料 2](#cite-2)')
    expect(result).toContain('[资料 9]')
  })

  it('parses citation href and ignores ordinary anchors', () => {
    expect(parseCitationHref('#cite-3')).toBe(3)
    expect(parseCitationHref('#cite-0')).toBeNull()
    expect(parseCitationHref('https://example.com')).toBeNull()
    expect(parseCitationHref(undefined)).toBeNull()
  })

  it('extracts unique cited indices in order', () => {
    expect(extractCitedIndices('A[资料 2] B[资料 1] C[资料 2]')).toEqual([1, 2])
  })
})
