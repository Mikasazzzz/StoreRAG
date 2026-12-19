import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { App } from './App'

describe('BranchWise workspace', () => {
  it('renders the welcome state, answers a suggestion and resets with a new chat', async () => {
    render(<App />)

    expect(
      screen.getByRole('heading', { name: /今天想查哪一项门店规范/ }),
    ).toBeInTheDocument()
    expect(screen.getByText('顾客没有小票，可以申请退款吗？')).toBeInTheDocument()

    const user = userEvent.setup()
    await user.click(
      screen.getByRole('button', { name: /顾客没有小票，可以申请退款吗？/ }),
    )

    expect(
      await screen.findByText(/没有小票并不等于不能退款/, undefined, {
        timeout: 8_000,
      }),
    ).toBeInTheDocument()

    // 流式输出结束后才展示证据，等待 sources 事件落地。
    expect(
      await screen.findByText('引用来源', undefined, { timeout: 10_000 }),
    ).toBeInTheDocument()

    // 右侧证据面板仍会渲染在桌面布局中，并展示引用。
    expect(screen.getByText('证据来源')).toBeInTheDocument()
    expect(
      screen.getAllByText(/顾客退款与售后处理规范/).length,
    ).toBeGreaterThan(0)

    await user.click(screen.getByRole('button', { name: /新对话/ }))
    expect(
      await screen.findByRole('heading', { name: /今天想查哪一项门店规范/ }),
    ).toBeInTheDocument()
  })

  it('opens the knowledge drawer and shows indexed SOP documents', async () => {
    render(<App />)
    const user = userEvent.setup()

    const knowledgeButtons = screen.getAllByRole('button', { name: /运营知识库/ })
    await user.click(knowledgeButtons[0])

    expect((await screen.findAllByText('运营知识库')).length).toBeGreaterThan(0)
    expect(
      (await screen.findAllByText('咖啡机闭店清洁与保养SOP_v2.4.pdf')).length,
    ).toBeGreaterThan(0)
    expect(screen.getByText(/写操作遵循后端角色与确认流程/)).toBeInTheDocument()
  })
})
