import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { DeleteDocumentDialog } from './DeleteDocumentDialog'
import { MockBackend } from '@/services/mock/MockBackend'
import type { DocumentItem } from '@/types/api'

const TARGET_ID = '8c5b1a6f9f9d4e85a245c7880f7a48b2'

async function setup() {
  const backend = new MockBackend({
    role: 'editor',
    latencyMs: 0,
    chatLatencyMs: 0,
    simulateProcessing: false,
  })
  const document = await backend.documents.get(TARGET_ID)
  const onExecuted = vi.fn()
  const onClose = vi.fn()
  const view = render(
    <DeleteDocumentDialog
      open
      document={document}
      backend={backend}
      onClose={onClose}
      onExecuted={onExecuted}
    />,
  )
  return { backend, document, onExecuted, onClose, view, user: userEvent.setup() }
}

describe('DeleteDocumentDialog', () => {
  it('never deletes before the explicit preview and confirm clicks', async () => {
    const { backend, onExecuted, user } = await setup()

    expect(screen.getByText('申请删除文档')).toBeInTheDocument()
    expect(
      screen.getByText(/下一步只生成预览，不会删除数据/),
    ).toBeInTheDocument()

    await user.click(screen.getByTestId('delete-request-button'))

    // 预览阶段：接口返回了预览，但文档仍是 indexed，且确认回调未触发。
    expect(await screen.findByText('确认删除预览')).toBeInTheDocument()
    expect(screen.getByText('确认删除（不可撤销）')).toBeInTheDocument()
    expect((await backend.documents.get(TARGET_ID)).status).toBe('indexed')
    expect(onExecuted).not.toHaveBeenCalled()

    // 确认令牌不能进入任何持久化存储。
    expect(JSON.stringify(window.localStorage)).not.toContain('confirmation')
  })

  it('executes only after the user clicks confirm and shows the backend result', async () => {
    const { backend, onExecuted, user } = await setup()

    await user.click(screen.getByTestId('delete-request-button'))
    await screen.findByText('确认删除预览')
    await user.click(screen.getByTestId('delete-confirm-button'))

    expect(await screen.findByText('删除已完成')).toBeInTheDocument()
    expect(onExecuted).toHaveBeenCalledTimes(1)
    expect((await backend.documents.get(TARGET_ID)).status).toBe('deleted')
    expect(screen.getByText(/没有调用真实后端删除接口/)).toBeInTheDocument()
  })

  it('blocks preview creation for documents in a non-deletable status', async () => {
    const backend = new MockBackend({
      role: 'editor',
      latencyMs: 0,
      simulateProcessing: false,
    })
    const document: DocumentItem = {
      ...(await backend.documents.list()).find(
        (item) => item.status === 'processing',
      )!,
    }
    const onExecuted = vi.fn()
    render(
      <DeleteDocumentDialog
        open
        document={document}
        backend={backend}
        onClose={() => undefined}
        onExecuted={onExecuted}
      />,
    )

    const user = userEvent.setup()
    await user.click(screen.getByTestId('delete-request-button'))

    expect(await screen.findByText(/当前文档状态不允许申请删除/)).toBeInTheDocument()
    expect(screen.queryByText('确认删除预览')).not.toBeInTheDocument()
    expect(onExecuted).not.toHaveBeenCalled()
  })
})
