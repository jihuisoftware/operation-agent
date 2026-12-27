import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { DraftLesson } from './draft-lesson'

const home = 'https://studio.example/'
const site = 'manual-' + 'b'.repeat(32)
const href = home + 'posts/new'
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }))

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  window.document.body.replaceChildren()
  Reflect.deleteProperty(window.document, 'getAnimations')
  Reflect.deleteProperty(window.document, 'elementFromPoint')
})

function setup(supported = true, onLocate?: () => Promise<void>) {
  vi.stubGlobal('location', new URL(href))
  window.document.body.innerHTML = '<nav><a href="' + home + 'profile/author">我的主页</a></nav>' +
    '<main><form><label for="internal">文章标题</label><input id="internal" placeholder="标题">' +
    '<label>文章正文<textarea placeholder="正文"></textarea></label></form></main>'
  const title = window.document.querySelector('input')!
  const body = window.document.querySelector('textarea')!
  const form = window.document.querySelector('form')!
  const nav = window.document.querySelector('nav')!
  const touched = vi.fn()

  for (const key of ['input', 'change', 'focusin', 'submit', 'click', 'keydown']) {
    form.addEventListener(key, touched)
  }

  vi.spyOn(window.document, 'hasFocus').mockReturnValue(true)
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 100, height: 30 }] as unknown as DOMRectList)
  vi.spyOn(title, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 80, 30))
  vi.spyOn(body, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 100, 80, 80))

  const animate = vi.fn()
  const hit = vi.fn((_x: number, y: number) => y < 80 ? title : body)
  Object.assign(window.document, { elementFromPoint: hit, getAnimations: () => [] })
  Object.assign(title, { animate })
  Object.assign(body, { animate })
  const execute = vi.fn(async (code: string) => (0, eval)(code))
  const guest = Object.assign(nav, { getURL: () => href, executeJavaScript: execute }) as unknown as Guest
  const actions: string[] = []

  const api = vi.fn(async (path: string, payload: Record<string, unknown>) => {
    if (path === '/policy') {return { version: 3 }}

    if (path === '/worker/web-check') {
      return { generation: 7, draft_lesson: 1, draft_semantic: 1, draft_limits: 1, draft_training: 1,
        draft_locate: supported ? 1 : undefined }
    }

    expect(path).toBe('/worker/draft-lesson')
    actions.push(String(payload.action))
    expect(JSON.stringify(payload)).not.toMatch(/internal|文章标题|文章正文|selector|author/)

    if (payload.action === 'locate') {
      expect(payload.review).toBe('original-receipt')
      expect(payload.include_training).toBeUndefined()
      await onLocate?.()

      return { expires: Date.now() / 1000 + 5 }
    }

    return { review: 'original-receipt', issued: Math.floor(Date.now()/1000), state: null, seen: false }
  })

  render(<DraftLesson acquire={async () => true} api={api as unknown as Api} back={vi.fn()} guest={guest}
    home={home} release={vi.fn()} site={site} worker="desk" />)
  click('接管并识别空白草稿页')

  return { actions, animate, title, body, touched, hit, guest, execute }
}

it('逐框核对只使用原示范凭据，不写入内容、不聚焦、不增加验证或填写', async () => {
  const {actions, animate, title, body, touched} = setup()
  await screen.findByRole('button', {name:'确认字段示范'})
  const titleWrite = vi.spyOn(title, 'value', 'set')
  const bodyWrite = vi.spyOn(body, 'value', 'set')
  click('标出标题框')
  await screen.findByText(/已标出标题框/)
  expect(animate.mock.contexts).toEqual([title])
  click('标出正文框')
  await screen.findByText(/已标出正文框/)
  expect(animate.mock.contexts).toEqual([title, body])
  expect(actions).toEqual(['inspect','locate','locate'])
  expect(titleWrite).not.toHaveBeenCalled()
  expect(bodyWrite).not.toHaveBeenCalled()
  expect(touched).not.toHaveBeenCalled()
  expect(screen.getByRole('button', {name:'确认字段示范'})).toBeTruthy()
})

it('旧后台仍可示范但不会提供依赖新协议的标记操作', async () => {
  const { actions }=setup(false)
  await screen.findByRole('button', {name:'确认字段示范'})
  expect(screen.queryByText('标出标题框')).toBeNull()
  expect(actions).toEqual(['inspect'])
})

it.each(['遮挡','账号变化','登录验证','原文已输入','标签更新'])('后台核对期间发生%s时不在网页标记', async change => {
  const ctx = setup(true, async () => {
    if (change==='遮挡') {ctx.hit.mockReturnValue(ctx.body)}

    if (change==='账号变化') {window.document.querySelector('nav a')!.setAttribute('href', home+'profile/other')}

    if (change==='登录验证') {ctx.title.setAttribute('data-captcha','')}

    if (change==='原文已输入') {ctx.body.value='用户的私人草稿'}

    if (change==='标签更新') {window.document.querySelector('label')!.textContent='标题'}
  })

  await screen.findByRole('button', {name:'确认字段示范'})
  click('标出标题框')
  const error=await screen.findByRole('alert')
  expect(error.textContent).not.toMatch(/私人草稿|original-receipt/)
  expect(ctx.animate).not.toHaveBeenCalled()
  expect(ctx.actions).toEqual(['inspect','locate'])
  expect(screen.queryByRole('button', {name:'确认字段示范'})).toBeNull()
})

it('同址换页后不向新页面注入迟到的标记，也不恢复原确认', async () => {
  let release!: () => void
  let waiting!: () => void
  const pending=new Promise<void>(resolve => { release=resolve })
  const ready=new Promise<void>(resolve => { waiting=resolve })

  const {guest,animate,execute}=setup(true,async () => {
    waiting()
    await pending
  })

  await screen.findByRole('button', {name:'确认字段示范'})
  click('标出正文框')
  await ready
  const calls=execute.mock.calls.length
  fireEvent(guest, new Event('did-start-navigation'))
  await act(async () => {
    release()
    await pending
  })
  expect(execute).toHaveBeenCalledTimes(calls)
  expect(animate).not.toHaveBeenCalled()
  expect(screen.queryByRole('button',{name:'确认字段示范'})).toBeNull()
})
