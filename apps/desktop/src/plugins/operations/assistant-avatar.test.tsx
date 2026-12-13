import { type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, it, expect, vi } from 'vitest'
import { AssistantAvatar, recommendations } from './assistant-avatar'
import { ProfileForm } from './assistant-profile'
import { cropBox } from './portrait-picker'
import { RecommendedAssistant } from './recommended-assistant'
import { $workspaces, ownerKey } from './workspace-state'

const owner = { connectionId: 'remote', profile: 'shop' }
const business = {
  id: 'store',
  name: '街角咖啡店',
  account: 'account',
  archived: 0,
  paused: 0,
  category: '',
  assistant: { name: '小夏', revision: 2, avatar: '☕' }
}
afterEach(() => {
  cleanup()
  $workspaces.set({})
  vi.restoreAllMocks()
})

it('old emoji remains until a new portrait is explicitly saved', async () => {
  const rest = vi.fn(async (path: string) =>
    path === '/workspaces' ? { topics: [], businesses: [], accounts: [] } : {}
  )
  const close = vi.fn()
  const { container } = render(
    <ProfileForm ctx={{ rest } as unknown as PluginContext} owner={owner} business={business} epoch={4} close={close} />
  )
  expect(screen.getByText('☕')).toBeTruthy()
  fireEvent.click(screen.getByText('更换头像'))
  fireEvent.click(screen.getByLabelText('选择头像 林川'))
  expect(container.querySelector('[data-kind=profile] img')).toBeTruthy()
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('保存助手资料'))
  await waitFor(() => expect(close).toHaveBeenCalled())
  expect(rest).toHaveBeenCalledWith(
    '/assistant/business-profile',
    expect.objectContaining({
      owner,
      body: expect.objectContaining({
        business: 'store',
        name: '小夏',
        avatar: '',
        portrait: 'p02',
        epoch: 4,
        revision: 2
      })
    })
  )
})

it('coalesces thumbnail requests only within the same profile and business', async () => {
  const rest = vi.fn(async () => ({ data: 'sample' }))
  const profile = { revision: 1, portrait: 'b'.repeat(64) }
  const ctx = { rest } as unknown as PluginContext
  const view = render(
    <>
      {Array.from({ length: 500 }, (_, i) => (
        <AssistantAvatar key={i} profile={profile} ctx={ctx} owner={owner} size={28} business="shop" />
      ))}
    </>
  )
  await waitFor(() => expect(view.container.querySelectorAll('img')).toHaveLength(500))
  expect(rest).toHaveBeenCalledOnce()
  view.rerender(
    <AssistantAvatar profile={profile} ctx={ctx} owner={{ ...owner, profile: 'another' }} size={28} business="shop" />
  )
  await waitFor(() => expect(rest).toHaveBeenCalledTimes(2))
  view.rerender(<AssistantAvatar profile={profile} ctx={ctx} owner={owner} size={28} business="another" />)
  await waitFor(() => expect(rest).toHaveBeenCalledTimes(3))
})

it('supports skipping or replacing a local recommendation', () => {
  const change = vi.fn()
  render(<RecommendedAssistant name="咖啡店" change={change} />)
  fireEvent.click(screen.getByText('小夏'))
  expect(change.mock.lastCall?.[0].portrait).toBe('p01')
  fireEvent.click(screen.getByText('换一组'))
  expect(screen.queryByText('小夏')).toBeNull()
  fireEvent.click(screen.getByText('跳过'))
  expect(change.mock.lastCall).toEqual([])
  expect(
    new Set(
      Array.from({ length: 8 }, (_, i) => recommendations('店铺', i))
        .flat()
        .map(p => p.portrait)
    ).size
  ).toBe(24)
})

it('does not generate, upload or save until requested and cancels local edits', () => {
  const rest = vi.fn(),
    close = vi.fn()
  render(
    <ProfileForm ctx={{ rest } as unknown as PluginContext} owner={owner} business={business} epoch={4} close={close} />
  )
  fireEvent.click(screen.getByText('更换头像'))
  fireEvent.click(screen.getByText('上传图片'))
  fireEvent.change(screen.getByLabelText('上传头像'), {
    target: { files: [new File(['bad'], 'fake.svg', { type: 'image/svg+xml' })] }
  })
  expect(screen.getByRole('alert').textContent).toContain('10 MB')
  fireEvent.click(screen.getByText('AI 生成'))
  fireEvent.change(screen.getByLabelText('人物描述'), { target: { value: '短发' } })
  expect(screen.getByText('生成一张预览').hasAttribute('disabled')).toBe(true)
  fireEvent.click(screen.getByText('取消'))
  expect(close).toHaveBeenCalledOnce()
  expect(rest).not.toHaveBeenCalled()
  expect(cropBox(1000, 500, 2, 1, 0)).toEqual({ left: 750, top: 0, side: 250 })
})

it('keeps paid generation as a preview and sends no business copy', async () => {
  $workspaces.set({
    [ownerKey(owner)]: {
      catalog: {
        current_business_id: 'store',
        run_epoch: 4,
        businesses: [business],
        accounts: [],
        topics: [{ business_id: 'store', id: 'topic', name: '机密业务', archived: 0 }]
      }
    }
  })
  const rest = vi.fn().mockResolvedValue({ data: 'preview' })
  render(
    <ProfileForm
      ctx={{ rest } as unknown as PluginContext}
      owner={owner}
      business={business}
      epoch={4}
      close={vi.fn()}
    />
  )
  fireEvent.click(screen.getByText('更换头像'))
  fireEvent.click(screen.getByText('AI 生成'))
  fireEvent.change(screen.getByLabelText('人物描述'), { target: { value: '短发' } })
  fireEvent.click(screen.getByLabelText('我确认本次生成可能收费'))
  fireEvent.click(screen.getByText('生成一张预览'))
  expect(await screen.findByText('选用生成的头像')).toBeTruthy()
  expect(rest).toHaveBeenCalledOnce()
  expect(rest.mock.calls[0][1].body).toEqual({
    description: '短发',
    confirm: true,
    revision: 2,
    epoch: 4,
    request_id: expect.any(String)
  })
})

it('keeps unsaved text while blocking a stale profile save', () => {
  const rest = vi.fn()
  const props = { owner, business, ctx: { rest } as unknown as PluginContext, epoch: 4, close: vi.fn() }
  const view = render(<ProfileForm {...props} />)
  fireEvent.change(screen.getByLabelText('助手称呼'), { target: { value: '太阳' } })
  view.rerender(
    <ProfileForm {...props} business={{ ...business, assistant: { ...business.assistant, revision: 3 } }} />
  )
  expect(screen.getByDisplayValue('太阳')).toBeTruthy()
  expect(screen.getByRole('alert').textContent).toContain('其他窗口更新')
  expect(screen.getByText('保存助手资料').hasAttribute('disabled')).toBe(true)
  expect(rest).not.toHaveBeenCalled()
})
