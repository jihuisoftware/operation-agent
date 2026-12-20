import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { xhsPage } from './page'
import { xhsReady } from './page-ready'

const payload = { title: '测试稿', body: '已核对正文', asset_ids: [] }

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(100)
  Object.defineProperty(HTMLElement.prototype, 'innerText', { configurable: true, get() { return this.textContent || '' } })
  document.body.innerHTML = '<input placeholder="标题"><textarea placeholder="正文"></textarea>'
  xhsPage({ operation: 'fill-post', payload })
})
afterEach(() => { document.body.innerHTML = ''; vi.restoreAllMocks() })

function control() {
  const element = document.createElement('xhs-publish-btn')
  element.attachShadow({ mode: 'closed' }).innerHTML = '<button>暂存离开</button><button>发布</button>'

  for (const [name, value] of Object.entries({ 'is-publish': 'true', 'submit-text': '发布', 'submit-disabled': 'false', 'submit-loading': 'false' })) {
    element.setAttribute(name, value)
  }

  document.body.append(element)

  if (!document.querySelector('.image-preview')) {
    document.body.insertAdjacentHTML('beforeend', `<div class="image-preview"><div class="scroll-container"><div class="title">${payload.title}</div></div></div>`)
  }

  return element
}

it.each([
  '<button disabled><span>发布</span></button>',
  '<button aria-disabled="true"><span>发布</span></button>',
  '<button aria-label="存为草稿">发布</button>',
  '<button><span>发布</span>并推广</button>',
  '<span>发布</span>',
  '<a href="/other">发布</a>',
  '<button formaction="/other">发布</button>',
  '<div style="opacity:0"><button>发布</button></div>',
  '<button><span role="button">发布</span></button>'
])('never submits through a nested label or an unverified publication control %s', html => {
  document.body.insertAdjacentHTML('beforeend', html)
  const click = vi.fn((event: Event) => event.preventDefault())
  document.body.lastElementChild!.addEventListener('click', click)
  expect(xhsReady({ phase: 'publish', payload }).ready).toBe(false)
  expect(() => xhsPage({ operation: 'commit-post', payload })).toThrow()
  expect(click).not.toHaveBeenCalled()
})

it('clicks a single enabled publication button through its nested caption', () => {
  document.body.insertAdjacentHTML('beforeend', '<button><span>发布</span></button>')
  const click = vi.fn()
  document.querySelector('button')!.addEventListener('click', click)
  expect(xhsPage({ operation: 'commit-post', payload })).toMatchObject({ state: 'submitted', target: { tag: 'button' } })
  expect(click).toHaveBeenCalledOnce()
})

it('uses the publish event of the closed-shadow control after validating the exact draft', () => {
  const element = control()
  const published = vi.fn()
  const saved = vi.fn()
  element.addEventListener('publish', published)
  element.addEventListener('save', saved)
  expect(element.shadowRoot).toBeNull()
  expect(xhsReady({ phase: 'publish', payload })).toMatchObject({ ready: true, publish_drift: false })
  expect(xhsPage({ operation: 'commit-post', payload })).toMatchObject({ state: 'submitted', target: { tag: 'xhs-publish-btn' } })
  expect(published).toHaveBeenCalledOnce()
  expect(saved).not.toHaveBeenCalled()
})

it('rejects a switch from the creator component to a button before consuming the permit', () => {
  const original = control()
  const checked = xhsReady({ phase: 'publish', payload })
  const button = document.createElement('button')

  button.textContent = '发布'
  original.replaceWith(button)
  const click = vi.fn()

  button.addEventListener('click', click)
  const data = { ...payload, ...checked }

  expect(xhsPage({ operation: 'validate-post', payload: data })).toMatchObject({ publish_drift: true })
  expect(xhsPage({ operation: 'commit-post', payload: data })).toMatchObject({ publish_drift: true })
  expect(click).not.toHaveBeenCalled()
})

it('waits for the form preview to reflect a debounced title before submitting', () => {
  const element = control()
  const published = vi.fn()
  element.addEventListener('publish', published)
  const preview = document.querySelector('.image-preview .title')!
  preview.textContent = ''
  expect(xhsReady({ phase: 'publish', payload })).toMatchObject({ ready: false, publish_drift: false })
  expect(() => xhsPage({ operation: 'commit-post', payload })).toThrow()
  expect(published).not.toHaveBeenCalled()
  preview.textContent = payload.title
  expect(xhsReady({ phase: 'publish', payload })).toMatchObject({ ready: true, publish_drift: false })
})

it.each(['disabled', 'loading', 'duplicate', 'changed'] as const)('refuses a custom submit when %s', condition => {
  const element = control()
  const published = vi.fn()
  element.addEventListener('publish', published)

  if (condition === 'disabled') { element.setAttribute('submit-disabled', 'true') }

  if (condition === 'loading') { element.setAttribute('submit-loading', 'true') }

  if (condition === 'duplicate') { control() }

  if (condition === 'changed') { document.querySelector('textarea')!.value = '被修改的正文' }

  if (condition !== 'changed') {
    expect(xhsReady({ phase: 'publish', payload })).toMatchObject({ ready: false, publish_drift: condition === 'duplicate' })
  }

  expect(() => xhsPage({ operation: 'commit-post', payload })).toThrow()
  expect(published).not.toHaveBeenCalled()
})

it.each(['<div class="uploading"></div>', '<div class="mask hover-mask prerender" hidden></div>', ''])('waits for image upload/processing even when the local thumbnail is already decoded: %s', spinner => {
  control()
  vi.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(100)
  const container = document.createElement('div')
  container.className = 'img-container'
  container.setAttribute('aria-busy', String(!spinner))
  container.innerHTML = `<img src="blob:preview">${spinner}`
  document.body.insertAdjacentHTML('beforeend', '<div class="img-preview-area image-list"></div>')
  document.querySelector('.img-preview-area')!.append(container)
  const content = { ...payload, asset_ids: ['cover'] }
  expect(xhsReady({ phase: 'post', payload: { content } })).toEqual({ ready: false })
  expect(() => xhsPage({ operation: 'commit-post', payload: content })).toThrow('图片尚未完成上传或处理')
  container.setAttribute('aria-busy', 'false')
  container.querySelector('.uploading,.prerender')?.remove()
  expect(xhsReady({ phase: 'post', payload: { content } })).toEqual({ ready: true })
})

it('requires exactly the approved image cards, independent of decorative thumbnails', () => {
  control()
  vi.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(100)
  const content = { ...payload, asset_ids: ['first', 'second'], report_upload_pending: true }
  document.body.insertAdjacentHTML('beforeend', '<div class="upload-help"><img></div><div class="img-preview-area"></div>')
  const area = document.querySelector('.img-preview-area')!

  for (const ready of [false, true, false]) {
    area.insertAdjacentHTML('beforeend', '<div class="img-container"><img></div>')
    expect(xhsReady({ phase: 'assets-settled', payload: content }).ready).toBe(ready)
    expect(xhsPage({ operation: 'validate-post', payload: content })).toMatchObject({ ready })
  }
})

it('reports a transient upload race before any click and submits once after processing completes', () => {
  const element = control()
  const clicked = vi.fn()
  element.addEventListener('publish', clicked)
  vi.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(100)
  document.body.insertAdjacentHTML('beforeend', '<div class="img-preview-area"><div class="img-container" aria-busy="true"><img></div></div>')
  const content = {...payload, asset_ids:['cover'], report_upload_pending:true}
  expect(xhsReady({phase:'publish',payload:content}).ready).toBe(false)
  expect(xhsPage({operation:'commit-post',payload:content})).toMatchObject({state:'upload_pending',submitted:false})
  expect(clicked).not.toHaveBeenCalled()
  document.querySelector('.img-container')!.setAttribute('aria-busy','false')
  expect(xhsPage({operation:'commit-post',payload:content})).toMatchObject({state:'submitted'})
  expect(clicked).toHaveBeenCalledTimes(1)
})

it('refuses a submit control the page covers and names the cover', () => {
  const element = control()
  const published = vi.fn()
  element.addEventListener('publish', published)
  const overlay = document.createElement('div')
  overlay.textContent = '图片可以编辑啦，快来试试吧'
  Object.defineProperty(document, 'elementFromPoint', { configurable: true, value: () => overlay })
  vi.spyOn(element, 'getBoundingClientRect').mockReturnValue({
    left: 100, top: 100, right: 180, bottom: 130, width: 80, height: 30, x: 100, y: 100, toJSON: () => ({})
  } as DOMRect)
  expect(xhsReady({ phase: 'publish', payload }).ready).toBe(false)
  expect(() => xhsPage({ operation: 'commit-post', payload })).toThrow('发布控件被遮挡：图片可以编辑啦，快来试试吧')
  expect(published).not.toHaveBeenCalled()
})

it('records which element it submitted so a no-op click is diagnosable', () => {
  control()
  const result = xhsPage({ operation: 'commit-post', payload }) as { state: string; target: { tag: string; rect: number[] } }
  expect(result.state).toBe('submitted')
  expect(result.target.tag).toBe('xhs-publish-btn')
  expect(result.target.rect).toHaveLength(4)
})

it('dismisses only the image-editing tip, leaving unrelated confirmations alone', () => {
  vi.stubGlobal('location',new URL('https://creator.xiaohongshu.com/publish/publish'))

  try {
    document.body.insertAdjacentHTML('beforeend','<div><strong>图片可以编辑啦，快来试试吧</strong><button>我知道了</button></div><button>我知道了</button>')
    const [tip,other] = document.querySelectorAll('button')
    const dismissed = vi.fn(), unrelated = vi.fn()
    tip.addEventListener('click',dismissed);other.addEventListener('click',unrelated)
    expect(xhsPage({operation:'dismiss-image-tip',payload:{}})).toEqual({dismissed:true})
    expect(dismissed).toHaveBeenCalledOnce()
    expect(unrelated).not.toHaveBeenCalled()
  } finally { vi.unstubAllGlobals() }
})
