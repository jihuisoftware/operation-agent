import { host, type PluginContext, type PluginStorage } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { SectionPage } from './section-page'
import { $workspaces, loadWorkspaces } from './workspace-state'

afterEach(() => {
  cleanup()
  $workspaces.set({})
})

function messageContext(rest: unknown, saved = new Map<string, unknown>()) {
  const storage: PluginStorage = {
    get: <T,>(key: string, fallback: T) => saved.has(key) ? saved.get(key) as T : fallback,
    set: (key, value) => saved.set(key, value),
    remove: key => saved.delete(key)
  }

  return { rest, storage } as PluginContext
}

function Address() {
  return <output aria-label="地址">{useLocation().search}</output>
}
it.each([
  ['inbox', 'state', 'attention'],
  ['reply', 'source', 'reply'],
  ['dm', 'source', 'dm'],
  ['follow', 'source', 'follow']
])('opens legacy %s at the matching filter and scope', async (old, key, value) => {
  const ctx = messageContext(vi.fn(async () => ({ total: 0, items: [], next: null })))
  render(
    <MemoryRouter initialEntries={['/interactions?tab=' + old + '&business_id=b&topic_id=t']}>
      <SectionPage ctx={ctx} section="interactions" />
      <Address />
    </MemoryRouter>
  )
  await screen.findByText('当前没有符合条件的消息。')
  const query = new URLSearchParams(screen.getByLabelText('地址').textContent!)
  expect(Object.fromEntries(query)).toMatchObject({ tab: 'messages', [key]: value, business_id: 'b', topic_id: 't' })
})

it('redirects the former review tab to scoped task history and retains its selected action', async () => {
  const { Route, Routes } = await import('react-router')
  const ctx = messageContext(vi.fn())
  render(<MemoryRouter initialEntries={['/interactions?tab=unverified&business_id=b&topic_id=t&action=a']}>
    <Routes><Route path="/interactions" element={<SectionPage ctx={ctx} section="interactions" />} />
      <Route path="/cron" element={<Address />} /></Routes></MemoryRouter>)
  const search = new URLSearchParams((await screen.findByLabelText('地址')).textContent!)
  expect(Object.fromEntries(search)).toMatchObject({tab:'history',historyView:'operations.unverified',business_id:'b',topic_id:'t',record:'a'})
  expect(ctx.rest).not.toHaveBeenCalled()
})

it('shows a follow proposal for review and requires approval for a no-op', async () => {
  let stage = 'review'
  const msg = () => ({id:'fan',kind:'follow',target:'u',account:'me',state:'review_pending',flow_state:stage,
    proposal:{actions:[],reason:'无需回关',reply:''},revision:'2:',text:'简介',created:'2026-11-26T01:00:00Z'})
  const rest = vi.fn(async (path:string, options?: {method?: string}) => {
    if (options?.method === 'POST') { stage = 'done'; return {ok:true} }
    return path === '/messages/fan' ? msg() : {total:1,items:[msg()],next:null}
  })
  render(<MemoryRouter initialEntries={['/interactions?tab=messages&source=follow&record=fan']}>
    <SectionPage ctx={messageContext(rest)} section="interactions"/></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button',{name:'审核通过'}))
  await waitFor(()=>expect(rest).toHaveBeenCalledWith('/messages/fan',expect.objectContaining({body:{operation:'approve',revision:'2:'}})))
  expect(await screen.findByText(/新增关注 · 已处理/)).toBeTruthy()
})

it('shows a shared message with its handling topic and keeps handling in that topic', async () => {
  const row = { id: 'shared', kind: 'reply', account: 'acct', text: '开门时间', state: 'manual',
    revision: '1:', created: '2026-11-27T01:00:00Z', read_only: true, owner_topic: '主题甲' }
  const rest = vi.fn(async (path: string) => path === '/messages/shared' ? row : { total: 1, items: [row], next: null })
  render(<MemoryRouter initialEntries={['/interactions?tab=messages']}>
    <SectionPage ctx={messageContext(rest)} section="interactions" />
  </MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: /主题甲.*开门时间/ }))
  expect(await screen.findByText('此消息由「主题甲」处理，可切换到该主题办理。')).toBeTruthy()
  expect(screen.queryByRole('button', { name: '人工接手' })).toBeNull()
  expect(screen.queryByRole('button', { name: '标记已处理' })).toBeNull()
})

it('offers the three notification sources and filters likes separately from private messages', async () => {
  const rest = vi.fn(async () => ({ total: 0, items: [], next: null }))
  render(<MemoryRouter initialEntries={['/interactions?tab=messages']}>
    <SectionPage ctx={messageContext(rest)} section="interactions" />
  </MemoryRouter>)
  const source = await screen.findByLabelText('来源')
  expect([...source.querySelectorAll('option')].map(option => option.textContent)).toEqual(['全部', '评论和 @', '赞和收藏', '新增关注'])
  fireEvent.change(source, { target: { value: 'reaction' } })
  await waitFor(() => expect(rest.mock.calls.some(call => String(call).includes('source=reaction'))).toBe(true))
})

it('switches status from the top navigation and restores passive notifications under all', async () => {
  const review = { id: '1', kind: 'reply', state: 'review_pending', flow_state: 'review', text: '一条评论' }
  const like = { id: '2', kind: 'reaction', text: '一个赞' }
  const rest = vi.fn(async (path: string) => {
    const query = new URL(path, 'http://local').searchParams
    const items = query.get('state') === 'flow_review' ? [review] : [like, review]
    return { total: items.length, items, next: null }
  })
  render(<MemoryRouter initialEntries={['/interactions?platform=zhihu']}>
    <SectionPage ctx={messageContext(rest)} section="interactions" />
  </MemoryRouter>)
  await screen.findByRole('button', { name: /一个赞/ })
  fireEvent.click(screen.getByRole('button', { name: '待审核' }))
  await screen.findByRole('button', { name: /一条评论/ })
  expect(screen.queryByRole('button', { name: /一个赞/ })).toBeNull()
  expect(screen.getByRole('button', { name: '待审核', pressed: true })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '全部' }))
  await screen.findByRole('button', { name: /一个赞/ })
  expect(screen.getByRole('button', { name: '全部', pressed: true })).toBeTruthy()
  expect((screen.getByLabelText('平台') as HTMLSelectElement).value).toBe('zhihu')
})

it('filters the display independently of the checked sync platforms', async () => {
  const rest = vi.fn(async (path: string) => path.startsWith('/messages?')
    ? { total: 0, items: [], next: null } : { follow: 2, reaction: 1, reply: 0 })
  render(<MemoryRouter initialEntries={['/interactions?tab=messages']}>
    <SectionPage ctx={messageContext(rest)} section="interactions" />
  </MemoryRouter>)
  fireEvent.change(await screen.findByLabelText('平台'), { target: { value: 'xiaohongshu' } })
  await waitFor(() => expect(rest.mock.calls.some(([path]) => path.includes('platform=xiaohongshu'))).toBe(true))
  fireEvent.click(screen.getByLabelText('选择拉取平台'))
  fireEvent.click(screen.getByRole('checkbox', { name: '小红书' }))
  const receive = screen.getByRole('button', { name: '接收平台通知' }) as HTMLButtonElement
  expect(receive.disabled).toBe(true)
  fireEvent.click(screen.getByRole('checkbox', { name: '知乎' }))
  fireEvent.click(receive)
  await screen.findByText(/知乎 · 评论和 @ 0 条/)
  expect(rest.mock.calls.filter(([path]) => path === '/messages/sync-notifications')).toEqual([
    ['/messages/sync-notifications', expect.objectContaining({ body: { platform: 'zhihu' } })]
  ])
})

it('keeps the local selection when the connected backend predates saved platform choices', async () => {
  const saved = new Map<string, unknown>()

  const rest = vi.fn(async (path: string, options?: { body: { platform: string } }) => {
    if (path.startsWith('/messages?')) { return { total: 0, items: [], next: null } }

    if (options?.body.platform === 'weibo') { throw new Error('网页暂不可用') }

    return { reply: 1 }
  })

  const open = async () => {
    const view = render(<MemoryRouter initialEntries={['/interactions?tab=messages&platform=xiaohongshu']}>
      <SectionPage ctx={messageContext(rest, saved)} section="interactions" />
    </MemoryRouter>)

    fireEvent.click(await screen.findByLabelText('选择拉取平台'))

    return view
  }

  const box = (name: string) => screen.getByRole<HTMLInputElement>('checkbox', { name })
  const first = await open()
  expect(box('小红书').checked).toBe(true)
  fireEvent.click(box('小红书'))
  fireEvent.click(box('微博'))
  fireEvent.click(box('知乎'))
  first.unmount()

  const second = await open()
  expect(box('小红书').checked).toBe(false)
  expect(box('微博').checked).toBe(true)
  expect(box('知乎').checked).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '接收平台通知' }))
  await screen.findByText(/微博接收失败.*知乎 · 评论和 @ 1 条/)
  expect(rest.mock.calls.filter(([path]) => path === '/messages/sync-notifications')
    .map(([, options]) => options?.body.platform)).toEqual(['weibo', 'zhihu'])
  second.unmount()

  const third = await open()
  expect(box('微博').checked).toBe(true)
  fireEvent.click(box('微博'))
  fireEvent.click(box('知乎'))
  third.unmount()

  await open()
  expect(screen.queryAllByRole('checkbox', { checked: true })).toHaveLength(0)
  expect(screen.getByRole<HTMLButtonElement>('button', { name: '接收平台通知' }).disabled).toBe(true)
})

it('restores confirmed choices with a fresh renderer store and serializes rapid changes', async () => {
  let platforms: string[] | null = ['weibo']
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  const writes: string[][] = []

  const rest = vi.fn(async (path: string, options?: { body: { platforms: string[] } }) => {
    if (path === '/workspaces') {
      return { businesses: [], accounts: [], topics: [], pull_platforms: platforms }
    }

    if (path === '/workspaces/pull-platforms') {
      const next = options!.body.platforms
      writes.push(next)

      if (writes.length === 1) { await pending }
      platforms = next

      return { pull_platforms: next }
    }

    return { total: 0, items: [] }
  })

  const open = async () => {
    const ctx = messageContext(rest)
    await loadWorkspaces(ctx, host.state.requestOwner.get())

    const view = render(<MemoryRouter initialEntries={['/interactions?tab=messages']}>
      <SectionPage ctx={ctx} section="interactions" />
    </MemoryRouter>)

    fireEvent.click(await screen.findByLabelText('选择拉取平台'))

    return view
  }

  const box = (name: string) => screen.getByRole<HTMLInputElement>('checkbox', { name })
  const first = await open()
  expect(box('微博').checked).toBe(true)
  expect(box('小红书').checked).toBe(false)
  fireEvent.click(box('知乎'))
  await waitFor(() => expect(writes).toEqual([['weibo', 'zhihu']]))
  fireEvent.click(box('微博'))
  expect(box('微博').checked).toBe(false)
  expect(writes).toHaveLength(1)
  first.unmount()
  release()
  await waitFor(() => expect(platforms).toEqual(['zhihu']))
  $workspaces.set({})
  const second = await open()
  expect(box('知乎').checked).toBe(true)
  fireEvent.click(box('知乎'))
  await waitFor(() => expect(platforms).toEqual([]))
  second.unmount()
  $workspaces.set({})
  await open()
  expect(screen.queryAllByRole('checkbox', { checked: true })).toHaveLength(0)
  expect(writes).toEqual([['weibo', 'zhihu'], ['zhihu'], []])
})

it('restores the last confirmed choice if the server cannot save a change', async () => {
  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces') {
      return { businesses: [], accounts: [], topics: [], pull_platforms: [] }
    }

    if (path === '/workspaces/pull-platforms') { throw new Error('暂时离线') }

    return { total: 0, items: [] }
  })

  const ctx = messageContext(rest)
  await loadWorkspaces(ctx, host.state.requestOwner.get())
  render(<MemoryRouter initialEntries={['/interactions?tab=messages']}>
    <SectionPage ctx={ctx} section="interactions" />
  </MemoryRouter>)
  fireEvent.click(await screen.findByLabelText('选择拉取平台'))
  fireEvent.click(screen.getByRole('checkbox', { name: '微博' }))
  await screen.findByText(/接收平台保存失败/)
  expect(screen.queryAllByRole('checkbox', { checked: true })).toHaveLength(0)
  expect(screen.getByRole<HTMLButtonElement>('button', { name: '接收平台通知' }).disabled).toBe(true)
})

it('receives Weibo on explicit selection and keeps its notifications out of bulk actions', async () => {
  const row = { id: 'wb', platform: 'weibo', kind: 'reply', state: 'manual', text: '微博评论', account: '123', revision: '1:' }
  const rest = vi.fn(async (path: string) => {
    if (path === '/messages/sync-notifications') return { reply: 1, warning: '未能核对赞' }
    if (path === '/messages/wb') return row
    return { total: 1, items: [row], next: null }
  })
  render(<MemoryRouter initialEntries={['/interactions?tab=messages']}>
    <SectionPage ctx={messageContext(rest)} section="interactions" />
  </MemoryRouter>)
  fireEvent.change(await screen.findByLabelText('平台'), { target: { value: 'weibo' } })
  fireEvent.click(screen.getByLabelText('选择拉取平台'))
  fireEvent.click(screen.getByRole('checkbox', { name: '小红书' }))
  fireEvent.click(screen.getByRole('checkbox', { name: '微博' }))
  fireEvent.click(screen.getByRole('button', { name: '接收平台通知' }))
  await screen.findByText(/微博 · 评论和 @ 1 条.*未能核对赞/)
  expect(rest.mock.calls.filter(([path]) => path === '/messages/sync-notifications')).toEqual([
    ['/messages/sync-notifications', expect.objectContaining({ body: { platform: 'weibo' } })]
  ])
  expect(rest.mock.calls.some(([path]) => path.includes('platform=weibo'))).toBe(true)
  expect(screen.queryByRole('button', { name: '一键互动生成' })).toBeNull()
  fireEvent.click(await screen.findByRole('button', { name: /微博评论/ }))
  await screen.findByText(/平台账号 · 123/)
  expect(screen.queryByRole('button', { name: '人工接手对话' })).toBeNull()
})

it('receives both checked platforms even when the first reports an error', async () => {
  const rest = vi.fn(async (path: string, options?: { body: { platform: string } }) => {
    if (path.startsWith('/messages?')) return { total: 0, items: [], next: null }
    if (options?.body.platform === 'xiaohongshu') throw new Error(`Error invoking remote method 'hermes:api': Error: 400: {"detail":"网页暂不可用"}`)
    return { follow: 0, reaction: 1, reply: 2 }
  })
  render(<MemoryRouter initialEntries={['/interactions?tab=messages']}>
    <SectionPage ctx={messageContext(rest)} section="interactions" />
  </MemoryRouter>)
  fireEvent.click(await screen.findByLabelText('选择拉取平台'))
  fireEvent.click(screen.getByRole('checkbox', { name: '知乎' }))
  fireEvent.click(screen.getByRole('button', { name: '接收平台通知' }))
  await screen.findByText(/小红书接收失败 · 网页暂不可用；知乎 · 评论和 @ 2 条/)
  expect(rest.mock.calls.filter(([path]) => path === '/messages/sync-notifications')
    .map(([, options]) => options?.body.platform)).toEqual(['xiaohongshu', 'zhihu'])
})

it('generates pending notifications across pages for the chosen platform and opens review', async () => {
  const calls: string[] = []
  const message = (id: string, kind = 'reply', read_only = false) => ({
    id, revision: '1:', flow_state: 'generate', platform: 'zhihu', kind, read_only
  })
  const rest = vi.fn(async (path: string, options?: { body?: {operation: string; revision: string} }) => {
    if (options?.body) {
      expect(options.body).toEqual({operation: 'generate', revision: '1:'})
      calls.push(path)
      return {ok:true}
    }
    const q = new URL(path, 'http://local').searchParams
    if (q.get('state') !== 'flow_generate') return {items:[], total:0, next:null}
    expect(q.get('platform')).toBe('zhihu')
    return q.get('before') === '0'
      ? {items:[message('one'), message('peer','reply',true), message('passive','reaction')], total:4, next:'10:2'}
      : {items:[message('two','follow')], total:4, next:null}
  })
  render(<MemoryRouter initialEntries={['/interactions?tab=messages&platform=zhihu']}>
    <SectionPage ctx={messageContext(rest)} section="interactions"/><Address/>
  </MemoryRouter>)
  fireEvent.click(await screen.findByRole('button',{name:'一键互动生成'}))
  await screen.findByText('已生成 2 条互动方案，请审核。')
  expect(calls).toEqual(['/messages/one','/messages/two'])
  await waitFor(() => expect(screen.getByLabelText('地址').textContent).toContain('state=flow_review'))
})

it('expands details beneath the selected message and keeps the summaries in order', async () => {
  const items = ['第一条', '第二条', '第三条'].map((text, i) => ({
    id: String(i), kind: 'reaction', text, state: 'manual', created: '', account: 'me'
  }))
  const rest = vi.fn(async (path: string) =>
    path.startsWith('/messages?') ? {items, total:3, next:null} : items[Number(path.split('/').at(-1))])
  render(<MemoryRouter initialEntries={['/interactions?tab=messages']}>
    <SectionPage ctx={messageContext(rest)} section="interactions" />
  </MemoryRouter>)
  const first = await screen.findByRole('button', {name:/第一条/})
  const second = screen.getByRole('button', {name:/第二条/})
  const third = screen.getByRole('button', {name:/第三条/})
  fireEvent.click(second)
  const detail = await screen.findByRole('article')
  await screen.findByText('平台账号 · me')
  expect(second.parentElement?.contains(detail)).toBe(true)
  expect(screen.getAllByText('第二条')).toHaveLength(1)
  expect(second.compareDocumentPosition(detail) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(detail.compareDocumentPosition(third) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  fireEvent.click(second)
  await waitFor(() => expect(screen.queryByRole('article')).toBeNull())
  expect(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(second.compareDocumentPosition(third) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
})

it('approves the current topic’s pending proposals across pages without executing them', async () => {
  const row = (id: string, extra = {}) => ({
    id, kind: 'reply', revision: '2:', flow_state: 'review', state: 'review_pending', ...extra
  })
  const approve = vi.fn()
  const rest = vi.fn(async (path: string, options?: {body?: unknown}) => {
    if (options?.body) { approve(path, options.body); return {ok:true} }
    const q = new URL(path, 'http://local').searchParams
    if (q.get('state') !== 'flow_review') return {items:[], total:0, next:null}
    expect(q.get('platform')).toBe('zhihu')
    return q.get('before') === '0'
      ? {items:[row('first'), row('other', {read_only:true}), row('queued', {state:'review_queued'})], total:6, next:'2'}
      : {items:[row('like', {kind:'reaction'}), row('first'), row('last', {kind:'follow'})], total:6, next:null}
  })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  try {
    render(<MemoryRouter initialEntries={['/interactions?platform=zhihu&state=flow_review']}>
      <SectionPage ctx={messageContext(rest)} section="interactions" />
    </MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', {name:'一键通过'}))
    await waitFor(() => expect(confirm).toHaveBeenCalledWith(expect.stringContaining('2 条待审核方案')))
    expect(approve).not.toHaveBeenCalled()
    fireEvent.click(await screen.findByRole('button', {name:'一键通过'}))
    await screen.findByText(/已通过 2 条方案/)
    expect(approve.mock.calls).toEqual([
      ['/messages/first', {operation:'approve', revision:'2:'}],
      ['/messages/last', {operation:'approve', revision:'2:'}]
    ])
  } finally {
    confirm.mockRestore()
  }
})

it('executes only approved proposals from the pending execution tab', async () => {
  const row = {
    id: 'ready',
    kind: 'reply',
    revision: '3:',
    flow_state: 'execute',
    state: 'review_approved'
  }
  const execute = vi.fn()
  const rest = vi.fn(async (path: string, options?: { body?: unknown }) => {
    if (options?.body) {
      execute(path, options.body)
      return { ok: true }
    }
    const query = new URL(path, 'http://local').searchParams
    return query.get('state') === 'flow_execute'
      ? { items: [row], total: 1, next: null }
      : { items: [], total: 0, next: null }
  })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
  try {
    render(
      <MemoryRouter initialEntries={['/interactions?state=flow_execute']}>
        <SectionPage ctx={messageContext(rest)} section="interactions" />
        <Address />
      </MemoryRouter>
    )
    fireEvent.click(await screen.findByRole('button', { name: '一键执行' }))
    await screen.findByText(/已提交执行 1 条已通过方案/)
    expect(execute).toHaveBeenCalledWith('/messages/ready', {
      operation: 'execute',
      revision: '3:'
    })
    await waitFor(() =>
      expect(screen.getByLabelText('地址').textContent).toContain('state=flow_executing')
    )
  } finally {
    confirm.mockRestore()
  }
})

it('jumps to a numbered message page and resets to the first page after filtering', async () => {
  const rest = vi.fn(async (path: string) => {
    const q = new URL(path, 'http://local').searchParams
    const page = Number(q.get('page'))
    return {items: [{id: String(page), kind:'reaction', text:'当前消息页 ' + page}],
      total:21, page, total_pages:3, next:null}
  })
  render(<MemoryRouter initialEntries={['/interactions']}>
    <SectionPage ctx={messageContext(rest)} section="interactions" />
  </MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', {name:'末页'}))
  await screen.findByText('当前消息页 3')
  expect(screen.getByText('第 3 页 / 共 3 页')).toBeTruthy()
  fireEvent.change(screen.getByLabelText('跳转页码'), {target:{value:'2'}})
  fireEvent.click(screen.getByRole('button', {name:'跳转'}))
  await screen.findByText('当前消息页 2')
  fireEvent.change(screen.getByLabelText('来源'), {target:{value:'reaction'}})
  await screen.findByText('当前消息页 1')
})

it('only offers retry when verification has found an unfinished action', async () => {
  const { MessageReview } = await import('./message-review')
  const props = { stage: 'verify' as const, busy: false, proposal: { actions: ['like' as const], reason: '', reply: '' }, change: vi.fn() }
  const view = render(<MessageReview {...props} />)
  expect(screen.getByRole('button', { name: '重新核验' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: '重新执行' })).toBeNull()
  view.rerender(<MessageReview {...props} canRetry />)
  fireEvent.click(screen.getByRole('button', { name: '重新执行' }))
  expect(props.change).toHaveBeenCalledWith('retry_review')
})

it('separates proposal approval from execution', async () => {
  const { MessageReview } = await import('./message-review')
  const change = vi.fn()
  const proposal = {
    actions: ['reply' as const],
    reason: '已有依据',
    reply: '答复'
  }
  const view = render(
    <MessageReview busy={false} change={change} proposal={proposal} stage="review" />
  )
  expect(screen.getByRole('button', { name: '审核通过' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: '立刻执行' })).toBeNull()
  view.rerender(
    <MessageReview busy={false} change={change} proposal={proposal} stage="execute" />
  )
  fireEvent.click(screen.getByRole('button', { name: '立刻执行' }))
  expect(change).toHaveBeenCalledWith('execute')
  view.rerender(
    <MessageReview busy={false} change={change} proposal={proposal} stage="executing" />
  )
  expect(screen.getByText(/等待桌面执行器领取/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '立刻执行' })).toBeNull()
})

it('接收菜单同步运营平台目录，只显示本业务账号的自定义平台，保留勾选并合并旧微博入口', async () => {
  const manual = [
    { id: 'manual-events', name: '易次元', url: 'https://avg.163.com/home' },
    { id: 'manual-old', name: '旧微博', url: 'https://weibo.com/' }
  ]

  const rest = vi.fn(async (path: string) => path.startsWith('/platforms?') ? {
    platforms: ['bilibili','douyin','wechat','weibo','xiaohongshu'].map(id=>({id,state:'logged_in'})).concat([{id:'zhihu',state:'logged_out'}]),
    manual_platforms:manual.map(p=>({...p,state:'logged_in'}))
  } : path === '/workspaces' ? {
    businesses: [{ id: 'b', account: 'mine', archived: 0 }],
    topics: [{ id: 't', business_id: 'b', archived: 0 }],
    current_business_id: 'b',
    accounts: [
      { id: 'other', manual_platforms: [{ id: 'manual-private', name: '另一个账号', url: 'https://another.example/' }] },
      { id: 'mine', manual_platforms: manual }
    ],
    pull_platforms: ['weibo']
  } : { items: [], total: 0 })

  const ctx = messageContext(rest)
  await loadWorkspaces(ctx, host.state.requestOwner.get())
  render(<MemoryRouter initialEntries={['/interactions?tab=messages']}>
    <SectionPage ctx={ctx} section="interactions" />
  </MemoryRouter>)
  fireEvent.click(await screen.findByLabelText('选择拉取平台'))

  for (const name of ['B 站', '抖音', '微信公众号后台', '易次元']) {
    expect(await screen.findByRole('checkbox',{name})).toBeTruthy()
  }

  expect(screen.queryByRole('checkbox',{name:'知乎'})).toBeNull()
  expect(screen.queryByText('另一个账号')).toBeNull()
  expect(screen.queryByText('旧微博')).toBeNull()
  expect(screen.getByRole<HTMLInputElement>('checkbox', { name: '微博' }).checked).toBe(true)
  expect(screen.getByRole<HTMLInputElement>('checkbox', { name: '小红书' }).checked).toBe(false)
  expect(rest.mock.calls.some(([path]) => path.includes('/sync-notifications') || path.includes('/pull-platforms'))).toBe(false)
})

it('退出登录只隐藏勾选，重登后恢复，接收只请求当前已登录的平台',async()=>{
  const { $loginStatusRevision, $loginRequest } = await import('./login-state')
  const { act }=await import('@testing-library/react')
  const site='manual-'+'a'.repeat(32)
  let signed=false

  const rest=vi.fn(async(path:string,options?:{body?:{platform:string}})=>{
    if(path==='/workspaces'){return {
      businesses:[{id:'mine',account:'one',archived:0}],topics:[{id:'t',business_id:'mine',archived:0}],
      accounts:[{id:'one',manual_platforms:[{id:site,name:'测试站',url:'https://site.example/'}]}],
      current_business_id:'mine',pull_platforms:['douyin',site,'weibo']
    }}

    if(path.startsWith('/platforms?')){return {
      platforms:[{id:'douyin',state:'logged_in'},{id:'weibo',state:'logged_in',observed_state:'verification'}],
      manual_platforms:[{id:site,state:signed?'logged_in':'logged_out'}]
    }}

    if(path==='/messages/sync-notifications'){return {reply:options?.body?.platform==='douyin'?2:1}}

    return {items:[],total:0}
  })

  const ctx=messageContext(rest)
  await loadWorkspaces(ctx,host.state.requestOwner.get())
  render(<MemoryRouter initialEntries={['/interactions?tab=messages']}>
    <SectionPage ctx={ctx} section="interactions"/>
  </MemoryRouter>)
  fireEvent.click(await screen.findByLabelText('选择拉取平台'))
  expect((await screen.findByRole<HTMLInputElement>('checkbox',{name:'抖音'})).checked).toBe(true)
  expect(screen.queryByRole('checkbox',{name:'测试站'})).toBeNull()
  expect(screen.queryByRole('checkbox',{name:'微博'})).toBeNull()
  fireEvent.click(screen.getByRole('button',{name:'接收平台通知'}))
  await screen.findByText(/抖音 · 评论和 @ 2 条/)
  expect(rest.mock.calls.filter(([path])=>path.endsWith('sync-notifications')).map(([,opt])=>opt?.body?.platform)).toEqual(['douyin'])
  signed=true
  act(()=>$loginStatusRevision.set($loginStatusRevision.get()+1))
  expect((await screen.findByRole<HTMLInputElement>('checkbox',{name:'测试站'})).checked).toBe(true)
  fireEvent.click(screen.getByRole('button',{name:'测试站网页任务'}))
  expect($loginRequest.get()).toMatchObject({platform:site,showAssistant:true,owner:{account_id:'one'}})
  $loginRequest.set(null)
  expect(rest.mock.calls.some(([path])=>path.endsWith('pull-platforms'))).toBe(false)
})
