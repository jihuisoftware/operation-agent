import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { ContentLibrary } from './content-library'
import { ContentEditor } from './management'

afterEach(() => { cleanup(); vi.useRealTimers() })
const counts = { drafts: 1, pending: 0, published: 0 }
const content = { id: 'one', title: '待审稿件', excerpt: '列表摘要', created: '2026-11-08T02:00:00Z', asset_ids: [] }

it('loads summaries first, fetches full evidence only when opened, and leaves idle lists unpolled', async () => {
  const rest = vi.fn(async (path: string) => path.startsWith('/library/')
    ? { compact: true, content: [content], actions: [], counts, has_active: false }
    : { content: { ...content, body: '完整正文只在展开后读取', source_ids: [], policy_version: 1, content_revision: 'fp' }, assets: [], sources: [] })

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="drafts" />)
  await screen.findByText('列表摘要')
  expect(rest.mock.calls.every(([path]) => path.startsWith('/library/'))).toBe(true)
  vi.useFakeTimers()
  await act(async () => { await vi.advanceTimersByTimeAsync(60000) })
  expect(rest).toHaveBeenCalledTimes(1)
  vi.useRealTimers()
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  fireEvent.click(screen.getByRole('button', { name: '编辑文章' }))
  expect(navigate).toHaveBeenCalledWith(expect.stringContaining('/create?from_content=one'))
  navigate.mockRestore()
  fireEvent.click(screen.getByRole('button', { name: '展开全文和图片' }))
  expect(await screen.findByText('完整正文只在展开后读取')).toBeTruthy()
  expect(screen.queryByText('引用来源')).toBeNull()
  expect(screen.queryByText('完整依据与版本记录')).toBeNull()
  expect(screen.getByText(/稿件时间/).querySelector('time')?.dateTime).toBe(content.created)
  expect(rest).toHaveBeenCalledWith('/content/one/details')
})

it('shows only cited sources and keeps day-only evidence at its recorded precision', async () => {
  const rest = vi.fn(async (path: string) => path.startsWith('/library/')
    ? { compact: true, content: [content], actions: [], counts, has_active: false }
    : { content: {id: content.id, day:'2026-12-02', source_ids:['used']}, assets:[],
        sources:[{id:'used', title:'引用文章'},{id:'unused',title:'其他文章'}] })

  render(<ContentLibrary ctx={{rest} as unknown as PluginContext} tab="drafts" />)
  fireEvent.click(await screen.findByRole('button', {name:'展开全文和图片'}))
  fireEvent.click(await screen.findByText('引用来源'))
  expect(screen.getByText('引用文章')).toBeTruthy()
  expect(screen.queryByText('其他文章')).toBeNull()
  expect(screen.getByText(/依据日期：2026-12-02/).querySelector('time')).toBeNull()
})

it('approves the version on the collapsed card without opening the article', async () => {
  const row = {...content, asset_ids:['cover'], asset_consent: { cover: 'renewed' }, content_revision:'displayed', policy_version:4, release:{revision:2,state:'cancelled'}}

  const rest = vi.fn(async (path:string) => path.startsWith('/library/')
    ? {compact:true, content:[row], actions:[], counts, has_active:false} : {})

  render(<ContentLibrary ctx={{rest} as unknown as PluginContext} tab="drafts" />)
  fireEvent.click(await screen.findByRole('button', {name:'审核通过'}))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/content/one/approve', {
    method:'POST', body:{expected_revision:2,version:4,content_revision:'displayed',confirmed_assets:{cover:'renewed'}}
  }))
  expect(rest.mock.calls.some(([path]) => path.endsWith('/details'))).toBe(false)
})

it('sends the publication-state filter to the server rather than hiding rows after paging', async () => {
  const rest = vi.fn(async () => ({ compact: true, content: [], actions: [], counts, has_active: false }))
  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="published" />)
  await screen.findByText('当前筛选下暂无发布记录。')
  expect(screen.queryByRole('button', { name: '生成待审图文' })).toBeNull()
  expect(screen.queryByRole('button', { name: '待核对 / 待处理' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '失败 / 取消' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith(expect.stringContaining('status=failed')))
})

it('opens unverified history using the server filter on the first read', async () => {
  const rest = vi.fn(async () => ({ compact: true, content: [], actions: [], counts, has_active: false }))
  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} initialStatus="unverified" tab="published" />)
  await screen.findByText('当前筛选下暂无发布记录。')
  expect(screen.getByRole('button', { name: '待核验' }).getAttribute('aria-pressed')).toBe('true')
  expect(rest.mock.calls[0]).toEqual([expect.stringContaining('status=unverified')])
})

it('opens a source-bound writing copy for a failed publication', () => {
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  render(<ContentEditor assets={[]} ctx={{} as PluginContext} onError={vi.fn()} refresh={async () => {}} rows={[{ id: 'old', title: '原稿', publication_state: 'failed' }]} sources={[]} />)
  fireEvent.click(screen.getByRole('button', { name: '打开独立写稿页' }))
  expect(navigate).toHaveBeenCalledWith(expect.stringContaining('/create?from_content=old&new='))
  navigate.mockRestore()
})

it('keeps manual writing available when the review queue is empty', async () => {
  const rest = vi.fn(async (path: string) => path === '/content/editor-options' ? { sources: [], assets: [] }
    : { compact: true, content: [], actions: [], counts, has_active: false })

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="drafts" />)
  await screen.findByText('暂无待审核稿件，可以生成图文或选择其他分类。')
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  fireEvent.click(screen.getByRole('button', { name: '手动写稿' }))
  expect(navigate).toHaveBeenCalledWith(expect.stringContaining('/create?new='))
  expect(rest.mock.calls.every(([path]) => path.startsWith('/library/') || path === '/policy')).toBe(true)
  navigate.mockRestore()
})

it.each([false, true])('distinguishes platform publication from incomplete content checks, historical=%s', async historical => {
  const rest = vi.fn(async () => ({ compact: true, actions: [{ ...content, publication_state: 'submitted',
    publication: { platform: 'published' }, verification_stale: historical }], counts, has_active: false }))

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="published" />)
  expect(await screen.findByText(historical ? '此前确认发布 · 待复核' : '平台已发布 · 内容待核对')).toBeTruthy()
})

it('releases the deep-link record when filtering and can reload the same filter twice', async () => {
  const rest = vi.fn(async (path: string) => {
    if (!path.startsWith('/library/')) { return { content: { ...content, id: 'draft', publication_state: 'published' }, sources: [], assets: [] } }
    const linked = new URLSearchParams(path.split('?')[1]).get('record')

    return { compact: true, actions: [{ ...content, id: linked || 'failed', title: linked ? '指定稿件' : '失败稿件', publication_state: linked ? 'published' : 'failed' }], counts, has_active: false }
  })

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} record="specific" tab="published" />)
  await screen.findByRole('button', { name: '查看全部记录' })
  const filter = screen.getByRole('button', { name: '失败 / 取消' })
  fireEvent.click(filter)
  await screen.findByText('失败稿件')
  const queries = () => rest.mock.calls.filter(([path]) => path.startsWith('/library/'))
  const previous = queries().length
  expect(new URLSearchParams(queries().at(-1)![0].split('?')[1]).get('record')).toBe('')
  fireEvent.click(filter)
  await waitFor(() => expect(queries().length).toBeGreaterThan(previous))
  expect(await screen.findByText('失败稿件')).toBeTruthy()
})

it('shows an overdue executor wait and removes it after a refreshed heartbeat', async () => {
  const release = { state: 'scheduled', publish_at: '2026-11-10T09:30:00Z', waiting: {
    code: 'WORKER_OFFLINE', detail: '发布时间已到，正在等待桌面网页执行器连接；尚未提交。', last_seen: '2026-11-10T02:39:01Z'
  } }

  let online = false

  const rest = vi.fn(async () => ({ compact: true, content: [{ ...content, release: online ? { ...release, waiting: undefined } : release }],
    actions: [], counts: { ...counts, pending: 1 }, has_active: false }))

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="pending" />)
  expect(await screen.findByText('等待网页执行器')).toBeTruthy()
  expect(screen.getByText(release.waiting.detail)).toBeTruthy()
  expect(screen.getByText(/执行器最后连接/)).toBeTruthy()
  online = true
  expect(screen.queryByRole('button', { name: '刷新内容' })).toBeNull()
  fireEvent.focus(window)
  expect(await screen.findByText('已排期')).toBeTruthy()
  expect(screen.queryByText(release.waiting.detail)).toBeNull()
})

it('fills missing draft covers across pages from the refresh toolbar', async () => {
  const drafts = [content, { ...content, id: 'two' }]

  const rest = vi.fn(async (path: string) => {
    if (path.startsWith('/library/')) {
      const older = new URL(path, 'https://example.org').searchParams.get('before') === '10'

      return { compact: true, content: older ? [drafts[1]] : [drafts[0], { ...content, id: 'covered', asset_ids: ['img'] }],
        next: older ? '' : '10', actions: [], counts, has_active: false }
    }

    if (path.endsWith('/details')) {
      return { content: { ...content, id: path.split('/')[2], content_revision: 'fp', policy_version: 2 } }
    }

    return {}
  })

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="drafts" />)
  const button = await screen.findByRole('button', { name: '一键生成封面' })
  expect(button.nextElementSibling?.textContent).toBe('刷新内容')
  fireEvent.click(button)
  expect(await screen.findByText('已为 2 篇待审核稿件生成封面。')).toBeTruthy()
  expect(rest.mock.calls.map(([path]) => path).filter(path => path.endsWith('/generate-cover'))).toEqual([
    '/content/one/generate-cover', '/content/two/generate-cover'
  ])
})

it('previews a replacement before applying it to the same scheduled manuscript', async () => {
  const row = { ...content, policy_version: 4, content_revision: 'original', release: {state: 'scheduled', revision: 3},
    asset_ids: ['old-cover', 'body-image'] }

  const rest = vi.fn(async (path: string) => {
    if (path.startsWith('/library/')) {return {compact:true, content:[row], actions:[], counts, has_active:false}}

    if (path.endsWith('/details')) {return {content:row}}

    if (path === '/assets') {return {id:'replacement'}}

    return {}
  })

  render(<ContentLibrary ctx={{rest} as unknown as PluginContext} tab="pending" />)
  fireEvent.click(await screen.findByRole('button', {name:'换封面'}))
  const file = new File(['image'], 'cover.png', {type:'image/png'})
  const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:preview')
  const revokeUrl = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

  try {
    fireEvent.change(screen.getByLabelText('选择封面图片'), {target:{files:[file]}})
    await screen.findByAltText('新封面预览')
    expect(rest.mock.calls.every(([path]) => path !== '/assets')).toBe(true)
    fireEvent.click(await screen.findByRole('button', {name:'更换并重新审核'}))
    await waitFor(() => expect(rest).toHaveBeenCalledWith('/content/one/versions', {
      method:'POST', body:expect.objectContaining({asset_ids:['replacement','body-image'], expected_release_revision:3, content_revision:'original'})
    }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  } finally { createUrl.mockRestore(); revokeUrl.mockRestore() }
})

it('opens cover design in the editor with the originating list page and card', async () => {
  const rest = vi.fn(async (path: string) => path.startsWith('/library/')
    ? {compact:true, content:[content], actions:[], counts, has_active:false} : {content})

  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  const previous = window.location.hash

  try {
    window.location.hash = '/content?tab=needs_work'
    render(<ContentLibrary ctx={{rest} as unknown as PluginContext} initialCursor="50" tab="needs_work" />)
    fireEvent.click(await screen.findByRole('button', {name:'添加封面'}))
    fireEvent.click(screen.getByRole('button', {name:'设计封面'}))
    const link = new URL(navigate.mock.calls[0][0], 'http://local')
    expect(link.pathname).toBe('/create')
    expect(link.searchParams.get('panel')).toBe('cover')
    expect(link.searchParams.get('from_content')).toBe(content.id)
    expect(Object.fromEntries(new URLSearchParams(link.searchParams.get('return')!))).toEqual({
      tab:'needs_work', before:'50', focus:content.id
    })
  } finally { window.location.hash = previous; navigate.mockRestore() }
})

it('previews distinct AI covers and applies only the chosen candidate', async () => {
  const row = {...content, content_revision:'original', policy_version:2}
  const requests: string[] = []
  const applied: string[] = []

  const rest = vi.fn(async (path:string, options?: {body?: {request_id:string}}) => {
    if (path.startsWith('/library/')) {return {compact:true, content:[row], actions:[], counts, has_active:false}}

    if (path.endsWith('/details')) {return {content:row}}

    if (path === '/cover-designer') {
      requests.push(options!.body!.request_id)

      return {id:'job-' + requests.length, state:'completed', asset_id:'image-' + requests.length}
    }

    if (path.startsWith('/assets/')) {return {name:path.split('?')[0], data:'AAAA', mime:'image/png'}}

    if (path.endsWith('/apply')) {applied.push(path)}

    return {}
  })

  render(<ContentLibrary ctx={{rest} as unknown as PluginContext} tab="drafts" />)
  fireEvent.click(await screen.findByRole('button', {name:'添加封面'}))
  fireEvent.click(await screen.findByRole('button', {name:'AI 生成封面'}))
  fireEvent.click(await screen.findByAltText('/assets/image-1'))
  const dialogs = await screen.findAllByRole('dialog', { hidden: true })
  expect(dialogs).toHaveLength(2)
  fireEvent.keyDown(dialogs[1], { key: 'Escape' })
  await waitFor(() => expect(screen.getAllByRole('dialog', { hidden: true })).toHaveLength(1))
  fireEvent.click(screen.getByRole('button', {name:'换一换'}))
  await screen.findByAltText('/assets/image-2')
  expect(new Set(requests).size).toBe(2)
  expect(applied).toEqual([])
  fireEvent.click(screen.getByRole('button', {name:'应用封面'}))
  await waitFor(() => expect(applied).toEqual(['/cover-designer/job-2/apply']))
})

it('publishes only the selected scheduled card on an explicit click', async () => {
  const row = {...content, content_revision:'abc', release:{state:'scheduled', revision:2, publish_at:'2028-01-02T02:00:00Z'}}
  const rest = vi.fn(async (path: string) => path.startsWith('/library/') ? {compact:true,content:[row],actions:[],counts,has_active:false} : {detail:'已提交'})
  render(<ContentLibrary ctx={{rest} as unknown as PluginContext} tab="pending" />)
  const publish = await screen.findByRole('button', {name:'立即发布'})
  expect(screen.getByRole('button',{name:'查看或调整排期'}).compareDocumentPosition(publish) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy()
  fireEvent.click(publish)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/content/one/publish-now', expect.objectContaining({
    method:'POST',body:{content_revision:'abc',expected_revision:2}
  })))
})

it('restores the linked card once without scrolling again on a refresh', async () => {
  const previous = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView')
  const scroll = vi.fn()
  const rest = vi.fn(async () => ({ compact: true, counts, actions: [], content: [content] }))

  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: scroll })

  try {
    const { container } = render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} focusId="one" tab="drafts" />)

    await waitFor(() => expect(scroll).toHaveBeenCalledOnce())
    expect(scroll.mock.contexts[0]).toBe(container.querySelector('[data-content="one"]'))
    fireEvent.click(screen.getByRole('button', { name: '刷新内容' }))
    await waitFor(() => expect(rest).toHaveBeenCalledTimes(2))
    expect(scroll).toHaveBeenCalledOnce()
  } finally {
    if (previous) {Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', previous)}
    else {Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')}
  }
})

it.each(['pending', 'published'])('links to the held publication independently of the %s list', async tab => {
  const rest = vi.fn(async (path: string) => ({
    compact: true, actions: [], counts, layout_review: { action_id: 'held', day: '2026-12-13', pending: true },
    content: path.includes('filter=pending') ? [{ ...content, release: { state: 'scheduled', revision: 1, publish_at: '2026-12-14T10:30:00Z' } }] : []
  }))

  const router = createMemoryRouter([{
    path: '/content',
    element: <ContentLibrary ctx={{ rest } as unknown as PluginContext} initialStatus="published" tab={tab} />
  }], { initialEntries: [`/content?business_id=b&topic_id=t&tab=${tab}&before=22&status=published&focus=old`] })

  render(<RouterProvider router={router} />)
  const open = await screen.findByRole('button', { name: '查看原发布记录' })
  expect(screen.getByText(/2026-12-13.*结果待核对/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '立即发布' })).toBeNull()
  expect(router.state.location.search).toContain('before=22')
  fireEvent.click(open)
  expect(Object.fromEntries(new URLSearchParams(router.state.location.search))).toEqual({
    business_id: 'b', topic_id: 't', tab: 'published', record: 'held'
  })
  expect(rest.mock.calls.every(([path]) => path.startsWith('/library/'))).toBe(true)
})

it('opens a targeted publication again after collapse and only sends the separate review', async () => {
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  const action = { ...content, kind: 'publish', state: 'blocked', publication_state: 'blocked', result: {} }
  const layout = { day: '2026-12-13', pending: false, action_id: action.id }
  let held = true

  const rest = vi.fn(async (path: string, options?: { method?: string; body?: unknown }) => {
    if (path.startsWith('/library/')) {
      return { compact: true, counts, actions: [action], layout_review: held ? layout : null }
    }

    if (path.includes('/publications/')) {return { content, action, sources: [], assets: [] }}

    if (path === '/actions/one/resume-publishing' && options?.method === 'POST') {
      held = false

      return { result: true }
    }

    return { issue: {}, tracking: {}, manual_history: [], steps: [], state: 'blocked',
      publish_hold: held ? { pending: false, review: 'reviewed' } : null }
  })

  try {
    render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} record="one" tab="published" />)
    await screen.findByRole('button', { name: '恢复后续图文发布' })
    fireEvent.click(screen.getAllByRole('button', { name: '收起详情' })[0])
    fireEvent.click(screen.getByRole('button', { name: '查看原发布记录' }))
    expect(navigate).not.toHaveBeenCalled()
    fireEvent.click(await screen.findByRole('checkbox', { name: /已核对图文编辑页/ }))
    fireEvent.click(screen.getByRole('button', { name: '恢复后续图文发布' }))
    await screen.findByRole('button', { name: '重新发布' })
    expect(rest.mock.calls.filter(([, options]) => options?.method === 'POST').map(([path, options]) =>
      [path, options?.body])).toEqual([['/actions/one/resume-publishing', { review: 'reviewed' }]])
  } finally {
    navigate.mockRestore()
  }
})

it('routes a transferred hold to business review without inventing a local action', async () => {
  const rest = vi.fn(async () => ({ compact: true, actions: [], counts,
    layout_review: { action_id: null, day: null, pending: true, transferred: true } }))

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} tab="published" />)
  expect(await screen.findByText(/业务与主题.*查看迁移记录/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '查看原发布记录' })).toBeNull()
  expect(screen.queryByText(/找不到原动作/)).toBeNull()
})

it('does not prompt for a new publication while the editor needs a separate review', async () => {
  const rest = vi.fn(async () => ({
    compact: true, actions: [{ ...content, publication_state: 'blocked', can_retry: false,
      publish_pause: '图文发布入口已变化，请核对原记录' }], counts
  }))

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} initialStatus="failed" tab="published" />)
  expect(await screen.findByText(/图文发布入口已变化/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '重新发布' })).toBeNull()
})

it('retries a manually confirmed failure directly from its collapsed publication card', async () => {
  const rest = vi.fn(async (path: string) => path.startsWith('/library/')
    ? { compact: true, actions: [{ ...content, publication_state: 'confirmed_not_published', can_retry: true }], counts }
    : {})

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} initialStatus="failed" tab="published" />)
  fireEvent.click(await screen.findByRole('button', { name: '重新发布' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/one/retry', { method: 'POST', body: {}, timeoutMs: expect.any(Number) }))
  expect(rest.mock.calls.some(([path]) => path.endsWith('/details'))).toBe(false)
})

it('offers direct retry for an unlocated post without a manual resolution request', async () => {
  const rest = vi.fn(async () => ({ compact: true, content: [], counts, actions: [{...content,
    publication_state: 'unknown', check_failed: true, can_retry: true }] }))

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} initialStatus="failed" tab="published" />)
  expect(await screen.findByText('未发布：未找到目标笔记')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', {name: '重新发布'}))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/one/retry', expect.objectContaining({method: 'POST'})))
})

it('reloads publication records after a rejected retry and lets the operator try again', async () => {
  let attempts = 0

  const rest = vi.fn(async (path: string) => {
    if (path.endsWith('/retry')) {
      attempts++

      if (attempts === 1) {throw new Error('当前登录账号与稿件不一致')}

      return {}
    }

    return { compact: true, counts, has_active: false, actions: attempts === 2 ? [] : [{
      ...content, publication_state: 'blocked', can_retry: true
    }] }
  })

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} initialStatus="failed" tab="published" />)
  fireEvent.click(await screen.findByRole('button', { name: '重新发布' }))
  await screen.findByText(/当前登录账号与稿件不一致/)
  await waitFor(() => expect(rest.mock.calls.filter(([path]) => path.startsWith('/library/'))).toHaveLength(2))
  fireEvent.click(screen.getByRole('button', { name: '重新发布' }))
  await screen.findByText('当前筛选下暂无发布记录。')
  expect(attempts).toBe(2)
})

it('keeps one retry button on an expanded failed card even when the receipt needs manual confirmation', async () => {
  const action = { ...content, kind:'publish', publication_state:'cancelled', state:'cancelled', can_retry:false, result:{} }

  const rest = vi.fn(async (path: string) => {
    if (path.startsWith('/library/')) {return { compact: true, actions:[action], counts }}

    if (path.includes('/publications/')) {return {content, action, sources:[], assets:[]}}

    return { issue:{}, tracking:{}, manual_history:[], steps:[] }
  })

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} initialStatus="failed" tab="published" />)
  const retry = await screen.findByRole('button', {name:'重新发布'})
  fireEvent.click(screen.getByRole('button', {name:'查看发布结果'}))
  await screen.findByText('原始执行回执')
  expect(screen.getAllByRole('button', {name:'重新发布'})).toEqual([retry])
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)

  try {
    fireEvent.click(retry)
    expect(confirm).toHaveBeenCalledOnce()
    expect(rest.mock.calls.some(([path]) => path.endsWith('/retry') || path.endsWith('/resolve'))).toBe(false)
  } finally { confirm.mockRestore() }
})
