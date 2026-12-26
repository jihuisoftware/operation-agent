import { afterEach, expect, it, vi } from 'vitest'

import type { Guest } from '../types'

import { operator } from './notification-account'
import { inspectLists, markList, readList } from './notification-list'

const origin = 'https://inbox.example'
const site = 'manual-' + 'a'.repeat(32)
const row = '<li data-comment-id="abc-23"><p>如何选茶？</p></li>'
const list = '<ol aria-label="收到的评论">' + row + '</ol>'

function setup(html = list, path = '/talk/updates') {
  vi.stubGlobal('location', new URL(origin + path))
  document.body.innerHTML =
    '<nav><a href="https://inbox.example/profile/reader">我的主页</a></nav><main>' + html + '</main>'
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 100, height: 30 }] as unknown as DOMRectList)
  const executeJavaScript = vi.fn(async (script: string) => (0, eval)(script))
  const guest = { getURL: () => location.href, executeJavaScript, isConnected: true } as unknown as Guest
  const scan = () => inspectLists(guest, origin, site)
  const inspect = async () => (await scan())[0]

  const read = (sample: Awaited<ReturnType<typeof inspect>>) =>
    readList(guest, origin, site, sample, Date.now() + 90000)

  return { scan, inspect, read, executeJavaScript, guest }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.replaceChildren()
})

it('只在核准后读取可见纯文字，示范不读取正文或传送账号、路径与评论标识', async () => {
  const { inspect, read } = setup()
  const text = vi.fn(() => '如何选茶？')
  Object.defineProperty(document.querySelector('p')!, 'innerText', { get: text })
  const sample = await inspect()
  expect(text).not.toHaveBeenCalled()
  expect(JSON.stringify(sample.binding)).not.toMatch(/reader|如何选茶|talk|abc-23/)
  expect(sample.binding.rule).toMatchObject({ list: 'ol', marker: 'comment', body: 'p' })
  expect(await read(sample)).toEqual([['abc-23', '如何选茶？']])
  expect(text).toHaveBeenCalledOnce()
  document.querySelector('a')!.setAttribute('href', origin + '/profile/other')
  await expect(read(sample)).rejects.toThrow()
  expect(text).toHaveBeenCalledOnce()
})

it('能识别有明确标签的无障碍列表和正文', async () => {
  const { inspect, read } = setup(
    '<div role="list" aria-label="评论与回复"><div role="listitem" id="comment-a">' +
      '<span data-comment-body>下一篇写什么？</span></div></div>'
  )

  const sample = await inspect()
  expect(sample.binding.rule).toMatchObject({ list: 'list', marker: 'id', body: 'marked' })
  expect(await read(sample)).toEqual([['comment-a', '下一篇写什么？']])
})

it.each(['', 'aria-labelledby="received"'])('按紧邻的可见标题识别本站评论列表 %s', async reference => {
  const { inspect, read } = setup(
    '<section><h2 id="received">评论通知</h2><ul ' + reference + '>' + row + '</ul></section>'
  )

  const sample = await inspect()
  expect(await read(sample)).toEqual([['abc-23', '如何选茶？']])
  document.querySelector('h2')!.textContent = '私信'
  await expect(read(sample)).rejects.toThrow()
})

it.each(['/dm/inbox', '/direct/messages', '/users/sam', '/talk?nav=private', '/talk#tab'])(
  '在读取网页前拒绝 %s',
  async path => {
    const { inspect, executeJavaScript } = setup(list, path)
    await expect(inspect()).rejects.toThrow()
    expect(executeJavaScript).not.toHaveBeenCalled()
  }
)

it('在首页核对管理身份无需旧列表，也不读取页面正文', async () => {
  const { guest } = setup('<section><p>无关内容</p></section>', '/')
  const read = vi.fn(() => '不可读取')
  Object.defineProperty(document.querySelector('p')!, 'textContent', { get: read })
  const result = await operator(guest, origin, site)
  expect(result.actor).toBe('reader')
  expect(read).not.toHaveBeenCalled()
  document.querySelector('nav')!.remove()
  await expect(operator(guest, origin, site)).rejects.toThrow('登录')
})

it.each(['<input type="password">', '<div data-private></div>', '<ol aria-label="私信"></ol>'])(
  '安全或私密页面不提供栏目管理凭据 %#',
  async html => {
    const { guest } = setup(html, '/')
    await expect(operator(guest, origin, site)).rejects.toThrow('登录')
  }
)

it('发出网页检查后再过期，网页也不能返回评论正文', async () => {
  const { guest, inspect } = setup()
  const sample = await inspect()
  const text = vi.fn(() => '不可读取')
  Object.defineProperty(document.querySelector('p')!, 'innerText', { get: text })
  await expect(readList(guest, origin, site, sample, Date.now() - 1)).rejects.toThrow()
  expect(text).not.toHaveBeenCalled()
})

it('同名列表使用关联的分区标题，不依赖 DOM 编号，分区标题变更需要重选', async () => {
  const section = '<section aria-labelledby="where"><h2 id="where">文章互动</h2>' + list + '</section>'
  const { inspect, read } = setup(section)
  const first = await inspect()
  expect(first.binding.rule.channel).toBe('articles:comments')
  const heading = document.querySelector('h2')!
  heading.id = 'different'
  document.querySelector('section')!.setAttribute('aria-labelledby', 'different')
  expect((await inspect()).binding.rule).toEqual(first.binding.rule)
  heading.textContent = '视频互动'
  await expect(read(first)).rejects.toThrow()
  expect((await inspect()).binding.rule.channel).toBe('videos:comments')
})

it.each([
  '<section aria-labelledby="absent">' + list + '</section>',
  '<section aria-label="视频互动"><h2>文章互动</h2>' + list + '</section>',
  list + '<ol aria-label="我的私信"><li>内容</li></ol>',
  list + '<section aria-label="验证码"><ol></ol></section>'
])('栏目标题缺失、相互矛盾或同一画面包含私密列表时暂停 %#', async html => {
  await expect(setup(html).scan()).rejects.toThrow()
})

const video =
  '<section aria-label="视频互动">' + list.replace('abc-23', 'v-9').replace('如何选茶？', '视频问题') + '</section>'

const article = '<section aria-label="文章互动">' + list + '</section>'
const replies = list.replace('abc-23', 'r-6').replace('收到的评论', '收到的回复')

it('多列表按用途分别学习，只读取操作者选定的栏位，换序需重新识别', async () => {
  const { scan, read } = setup(video + article + replies)
  const secrets = vi.fn(() => '其他栏目正文')
  Object.defineProperty(document.querySelector('p')!, 'innerText', { get: secrets })
  const samples = await scan()
  expect(samples.map(s => s.binding.rule.channel)).toEqual(['videos:comments', 'articles:comments', 'main:replies'])
  expect(JSON.stringify(samples.map(s => s.binding))).not.toMatch(/文章|视频|互动|abc-23|v-9|r-6|reader|talk/)
  expect(await read(samples[1])).toEqual([['abc-23', '如何选茶？']])
  expect(secrets).not.toHaveBeenCalled()
  document.querySelector('main')!.prepend(document.querySelectorAll('section')[1])
  await expect(read(samples[1])).rejects.toThrow()
  const fresh = await scan()
  expect(fresh[0].binding.rule).toEqual(samples[1].binding.rule)
  expect(await read(fresh[0])).toEqual([['abc-23', '如何选茶？']])
  expect(secrets).not.toHaveBeenCalled()
})

it.each([
  video + article.replace('文章互动', '视频互动'),
  video + article.replace('abc-23', 'v-9'),
  video + article.replace('文章互动', '用户私信'),
  video + article.replace('<p>', '<p hidden>'),
  article + video + replies + list.replace('abc-23', 'extra'),
  replies + list.replace('收到的评论', '收到的回复')
])('无法区分用途、重复编号或混入敏感区域时拒绝整个示范 %#', async html => {
  await expect(setup(html).scan()).rejects.toThrow()
})

it('被遮挡、换账号或更换页面时不标记区域', async () => {
  const { guest, scan } = setup(video + article)
  const [sample] = await scan()
  const field = document.querySelector('p')!
  vi.spyOn(field, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 200, 40))
  const overlay = vi.fn<() => Element | null>(() => document.body)
  Object.defineProperty(document, 'elementFromPoint', { configurable: true, value: overlay })
  const mark = () => markList(guest, origin, site, sample, 'local', Date.now() + 90000)

  try {
    await expect(mark()).rejects.toThrow('遮挡')
    expect(overlay).toHaveBeenCalled()
    overlay.mockClear()
    document.querySelector('a')!.setAttribute('href', origin + '/profile/different')
    await expect(mark()).rejects.toThrow()
    expect(overlay).not.toHaveBeenCalled()
    vi.stubGlobal('location', new URL(origin + '/different'))
    await expect(mark()).rejects.toThrow('网址')
  } finally {
    Reflect.deleteProperty(document, 'elementFromPoint')
  }
})

it('同一页相同版式从评论变成回复时，旧选择不能读取新栏目的正文', async () => {
  const { inspect, read } = setup()
  const original = await inspect()
  document.querySelector('ol')!.setAttribute('aria-label', '收到的回复')
  const text = vi.fn(() => '新内容')
  Object.defineProperty(document.querySelector('p')!, 'innerText', { get: text })
  await expect(read(original)).rejects.toThrow()
  expect(text).not.toHaveBeenCalled()
})

it('列表和相邻标题的场景冲突时不生成候选', async () => {
  await expect(setup('<h2>收到的回复</h2>' + list).inspect()).rejects.toThrow()
})

it.each([
  '<h2>私信</h2>' + list,
  '<section data-type="chat">' + list + '</section>',
  '<h2 id="a">收到的评论</h2><ol aria-labelledby="b">' + row + '</ol>',
  '<h2 hidden>评论通知</h2><ul>' + row + '</ul>',
  '<h2>评论通知</h2><ul aria-label="私信">' + row + '</ul>',
  list.replace('<p>', '<p data-type="dm">'),
  list + list,
  list.replace('收到的评论', '聊天记录'),
  list.replace(row, row + row),
  list.replace('<p>', '<p hidden>'),
  list.replace('如何', '<span hidden>私下</span>如何'),
  list.replace('data-comment-id', 'data-message-id'),
  list.replace('<li', '<li data-type="dm"'),
  list.replace('<li', '<li data-notification-id="other"'),
  list.replace('</p>', '</p><p>更多</p>'),
  list + '<input type="password">',
  list + '<input autocomplete="one-time-code">',
  list.replace(row, Array.from({ length: 31 }, (_, i) => row.replace('abc-23', String(i))).join(''))
])('多义、隐藏或敏感内容不参与教学 %#', async html => {
  await expect(setup(html).inspect()).rejects.toThrow()
})

it.each(['验证码 123456', '私信内容', '请联系 13612345678', 'www.example.org', '   '])(
  '不向桌面暴露敏感或空白正文 %#',
  async text => {
    const { inspect, read } = setup(list.replace('如何选茶？', text))
    const sample = await inspect()
    await expect(read(sample)).rejects.toThrow()
  }
)
