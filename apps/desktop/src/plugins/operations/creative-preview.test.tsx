import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { ContentPreview } from './content-preview'
import { CreativePreview, type PreviewOptions } from './creative-preview'

afterEach(cleanup)

const row = {
  id: 'post', content_revision: 'edition', policy_version: 3, title: '小手很规矩', body: '喝水也要并拢前爪。',
  asset_ids: ['mine', 'next'], asset_consent: { next: 'consent2' }, selected_topic: { creative_brief: { asset_id: 'mine' } }
}

const options: PreviewOptions = {
  work_name: '内部记录七', title_mode: 'explicit', allow_omission: true, advice: '看看是否需要标题。',
  rich: false, consent: { extra: 'consent3' },
  choices: [{ id: 'mine', name: '自有图片' }, { id: 'extra', name: '新增图片' }]
}

function setup() {
  const rest = vi.fn(async (path: string, request?: { body?: Record<string, unknown> }): Promise<unknown> => {
    if (path.startsWith('/assets/')) { return { name: '示例.png', data: 'AA==' } }

    if (path === '/content/post/details') { return { content: row, creative_preview: options, sources: [], assets: [] } }

    if (request?.body && path === '/content/post/versions') { return { id: row.id } }
    throw Error('不应请求 ' + path)
  })

  const ctx = { rest } as unknown as PluginContext
  const changed = vi.fn().mockResolvedValue(undefined)

  return { ctx, rest, changed }
}

const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }))

it('同一张图和配文切换两种标题，不发出写入、模型或平台请求', async () => {
  const { ctx, rest, changed } = setup()

  render(<CreativePreview changed={changed} ctx={ctx} options={options} row={row} />)
  click('标题对照预览')
  const titled = await screen.findByRole('article', { name: '有标题预览' })
  const plain = screen.getByRole('article', { name: '无标题预览' })
  expect(within(titled).getByText(row.title)).toBeTruthy()
  expect(within(titled).getByText(row.body)).toBeTruthy()
  expect(within(plain).getByText(row.body)).toBeTruthy()
  expect(within(plain).queryByText(row.title)).toBeNull()
  expect(within(plain).queryByText(options.work_name)).toBeNull()
  expect(within(plain).getByText(/暂未验证平台发布/)).toBeTruthy()
  const picture = await screen.findByAltText('预览图 1')
  click('无标题')
  expect(screen.queryByText(row.title)).toBeNull()
  expect(screen.queryByRole('button', { name: /发布|审核通过|保存修改/ })).toBeNull()
  click('有标题')
  expect(screen.getByAltText('预览图 1')).toBe(picture)
  click('查看第 2 张')
  await screen.findByAltText('预览图 2')
  click('无标题')
  click('结束预览')
  expect(rest.mock.calls.map(([path]) => path)).toEqual(['/assets/mine', '/assets/next'])
  expect(changed).not.toHaveBeenCalled()
})

it('局部改题先确认取消原排期，只发送当前版本的公开标题及授权', async () => {
  const { ctx, rest, changed } = setup()
  render(<CreativePreview changed={changed} ctx={ctx} options={options} row={{ ...row, release: { state: 'scheduled', revision: 4 } }} />)
  click('标题对照预览')
  click('无标题')
  click('只改标题')
  fireEvent.change(screen.getByLabelText('公开标题'), { target: { value: '喝水也认真' } })
  expect(screen.getByRole('button', { name: '保存修改' }).hasAttribute('disabled')).toBe(true)
  fireEvent.click(screen.getByRole('checkbox', { name: /取消原审核/ }))
  click('保存修改')
  await waitFor(() => expect(changed).toHaveBeenCalledTimes(1))
  expect(rest.mock.calls.filter(([, call]) => call?.body)).toEqual([['/content/post/versions', {
    method: 'POST', body: {
      version: 3, content_revision: 'edition', request_id: expect.any(String),
      cancel_original_schedule: true, expected_release_revision: 4,
      preview_edit: { part: 'title', value: '喝水也认真', confirmed_assets: { next: 'consent2' } }
    }
  }]])
})

it('换图保留本人实拍，按当前顺序保存并核对新增图片的授权版本', async () => {
  const { ctx, rest, changed } = setup()
  render(<CreativePreview changed={changed} ctx={ctx} options={options} row={row} />)
  click('标题对照预览')
  click('换图')
  expect(screen.getByRole('button', { name: '移除这张' }).hasAttribute('disabled')).toBe(true)
  fireEvent.change(screen.getByLabelText('添加已授权图片'), { target: { value: 'extra' } })
  click('前移')
  click('保存修改')
  await waitFor(() => expect(changed).toHaveBeenCalledTimes(1))
  const body = rest.mock.calls.find(([, call]) => call?.body)?.[1]?.body
  expect(body?.preview_edit).toEqual({
    part: 'asset_ids', value: ['mine', 'extra', 'next'], confirmed_assets: { next: 'consent2', extra: 'consent3' }
  })
})

it('只在支持该能力的作品详情展示对照，切换稿件会关闭旧预览', async () => {
  const { ctx, rest, changed } = setup()

  const view = (id: string) => <MemoryRouter>
    <ContentPreview ctx={ctx} identity={id} publication={false} refresh={changed} />
  </MemoryRouter>

  const { rerender } = render(view('post'))
  fireEvent.click(await screen.findByRole('button', { name: '标题对照预览' }))
  expect(screen.getByRole('dialog')).toBeTruthy()
  rest.mockImplementationOnce(async () => ({ content: { ...row, id: 'other', body: '另一篇稿件。' }, sources: [], assets: [] }))
  rerender(view('other'))
  expect(await screen.findByText('另一篇稿件。')).toBeTruthy()
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.queryByRole('button', { name: '标题对照预览' })).toBeNull()
})

it('撤回先预览上版，不把本地旧值作为服务端依据', async () => {
  const { ctx, rest, changed } = setup()
  const undo: PreviewOptions = { ...options, undo: 'body', undo_value: '上次的配文' }
  render(<CreativePreview changed={changed} ctx={ctx} options={undo} row={row} />)
  click('标题对照预览')
  click('撤回上次修改')
  expect(screen.getByText('上次的配文')).toBeTruthy()
  expect(rest.mock.calls.every(([, call]) => !call?.body)).toBe(true)
  click('保存修改')
  await waitFor(() => expect(changed).toHaveBeenCalledTimes(1))
  const body = rest.mock.calls.find(([, call]) => call?.body)?.[1]?.body
  expect(body?.preview_edit).toEqual({ part: 'undo', confirmed_assets: { next: 'consent2' } })
})
