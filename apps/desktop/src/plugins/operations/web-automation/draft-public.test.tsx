import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { DraftLesson } from './draft-lesson'
import { digest } from './surface'

const home = 'https://journal.example/'
const title = '手冲茶'
const text = '先用温水冲泡茶叶，记录每天的水温、用水比例和冲泡时间。'
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
const inspect = () => click('接管并识别公开作品页')
const confirm = () => click('只核对这篇作品')
const ticket = 'f'.repeat(32)

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  window.document.body.replaceChildren()
})

function setup(supported = true, lost = false) {
  vi.stubGlobal('location', new URL(home + 'post/fresh-27'))
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 30 }] as unknown as DOMRectList)
  window.document.body.innerHTML =
    '<nav><a href="https://journal.example/profile/teacher">我的主页</a></nav>' +
    '<main><article><h1>' +
    title +
    '</h1><p>' +
    text +
    '</p><a href="https://journal.example/profile/teacher" rel="author">作者</a>' +
    '<time itemprop="datePublished" datetime="2026-11-27T07:00:00Z">今天</time></article></main>'
  const read = vi.fn((node: Element) => node.textContent)

  for (const node of window.document.querySelectorAll('h1,p')) {
    Object.defineProperty(node, 'innerText', { get: () => read(node) })
  }

  const outputs: unknown[] = []

  const executeJavaScript = vi.fn(async (code: string) => {
    const result = await (0, eval)(code)
    outputs.push(result)

    return result
  })

  const guest = Object.assign(render(<div />).container, {
    getURL: () => location.href,
    executeJavaScript
  }) as unknown as Guest

  const calls: Record<string, unknown>[] = []

  let drift = () => {}

  const api = (async (path: string, body: Record<string, unknown>) => {
    if (path === '/policy') {
      return { version: 4 }
    }

    if (path === '/worker/web-check') {
      return { draft_lesson: 1, draft_public: supported ? 1 : undefined, generation: 6 }
    }

    expect(path).toBe('/worker/draft-lesson')
    calls.push(body)

    if (body.action === 'public_inspect') {
      return { review: 'a'.repeat(32), expires: Date.now() / 1000 + 90 }
    }

    if (body.action === 'public_read') {
      drift()

      return { challenge: 'c'.repeat(32), ticket, expires: Date.now() / 1000 + 5 }
    }

    if (lost) {
      throw Error('response lost')
    }

    return { state: 'matched', observed_at: '2026-11-27T07:00:00Z' }
  }) as Api

  render(
    <DraftLesson
      acquire={async () => true}
      api={api}
      back={() => {}}
      guest={guest}
      home={home}
      release={async () => {}}
      site={'manual-' + 'a'.repeat(32)}
      worker="desk"
    />
  )

  return {
    calls,
    outputs,
    read,
    guest,
    executeJavaScript,
    onPermit: (fn: () => void) => {
      drift = fn
    }
  }
}

it('当前作品在确认前不读文字，确认后仅对照摘要，凭据留在桌面', async () => {
  const { read, calls, outputs, executeJavaScript } = setup()
  await inspect()
  await screen.findByText(/\/post\/fresh-27/)
  expect(read).not.toHaveBeenCalled()
  await click('取消核对')
  expect(calls.map(x => x.action)).toEqual(['public_inspect'])
  await inspect()
  await confirm()
  await screen.findByText(/公开页的标题、正文、署名均一致/)
  expect(calls.map(x => x.action)).toEqual(['public_inspect', 'public_inspect', 'public_read', 'public_finish'])
  expect(calls.at(-1)).toMatchObject({ words: await digest(['', title, text]), ticket })
  expect(JSON.stringify([calls, outputs])).not.toMatch(/手冲茶|先用温水/)
  expect(JSON.stringify(calls)).not.toContain('teacher')
  expect(JSON.stringify(executeJavaScript.mock.calls)).not.toContain(ticket)
})

it.each(['author', 'login', 'private', 'layout'])('领取后 %s 变化时不读文字，不发送核对结果', async reason => {
  const { read, calls, onPermit } = setup()
  await inspect()
  onPermit(() => {
    if (reason === 'login') {
      window.document.querySelector('nav a')!.setAttribute('href', '/profile/other')
    }

    if (reason === 'author') {
      window.document.querySelector('article a')!.setAttribute('href', '/profile/other')
    }

    if (reason === 'private') {
      window.document.querySelector('main')!.setAttribute('data-private', 'true')
    }

    if (reason === 'layout') {
      window.document.querySelector('p')!.remove()
    }
  })
  await confirm()
  await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy())
  expect(read).not.toHaveBeenCalled()
  expect(calls.at(-1)?.action).toBe('public_read')
})

it('离开作品页立即撤掉旧确认', async () => {
  const { read, guest, calls } = setup()
  await inspect()
  await screen.findByRole('button', { name: '只核对这篇作品' })
  act(() => {
    guest.dispatchEvent(new Event('did-start-navigation'))
  })
  expect(screen.queryByRole('button', { name: '只核对这篇作品' })).toBeNull()
  expect(read).not.toHaveBeenCalled()
  expect(calls).toHaveLength(1)
})

it('旧后台没有核对能力时不进入网页', async () => {
  const { executeJavaScript, calls } = setup(false)
  await inspect()
  await screen.findByRole('alert')
  expect(executeJavaScript).not.toHaveBeenCalled()
  expect(calls).toEqual([])
})

it('核对请求失去回执时引导查看原记录，不重读或重复投递', async () => {
  const { read, calls } = setup(true, true)
  await inspect()
  await confirm()
  expect((await screen.findByRole('alert')).textContent).toContain('请到本站首页查看填写记录')
  expect(read).toHaveBeenCalledTimes(2)
  expect(calls.map(x => x.action)).toEqual(['public_inspect', 'public_read', 'public_finish'])
  expect(screen.queryByRole('button', { name: '只核对这篇作品' })).toBeNull()
})
