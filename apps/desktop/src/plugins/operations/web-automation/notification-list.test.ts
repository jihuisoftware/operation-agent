import { afterEach, expect, it, vi } from 'vitest'

import type { Guest } from '../types'

import { inspectList, readList } from './notification-list'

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
  const inspect = () => inspectList(guest, origin, site)
  const read = (sample: Awaited<ReturnType<typeof inspect>>) => readList(guest, origin, site, sample)

  return { inspect, read, executeJavaScript }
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
