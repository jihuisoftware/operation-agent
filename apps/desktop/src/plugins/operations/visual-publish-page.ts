// Serialized into the guest. The model supplies a point; DOM checks constrain what that point can operate.
export function visualPublishAction(
  payload: Record<string, any>,
  setText: (field: HTMLElement, value: string) => void,
  upload: (input: HTMLInputElement) => unknown,
  checkPost: (target: HTMLElement) => boolean,
  checkOnly: boolean
) {
  const { view, action, x, y } = payload
  const retry = (feedback: string) => ({ done: false, feedback, publish_drift: action === 'submit' && !checkOnly })

  if (location.origin !== 'https://creator.xiaohongshu.com' || location.pathname !== '/publish/publish') {
    throw new Error('视觉操作已离开国内图文发布页')
  }

  if (location.href !== view.url || innerWidth !== view.width || innerHeight !== view.height) {
    return retry('画面尺寸或地址已变化，请根据新截图重新选择')
  }

  if (![x, y].every(value => Number.isInteger(value) && value >= 0 && value < 1000)) {
    throw new Error('视觉模型返回的坐标无效')
  }

  const px = Math.floor(x * innerWidth / 1000), py = Math.floor(y * innerHeight / 1000)
  const hit = document.elementFromPoint(px, py)

  if (!(hit instanceof HTMLElement || hit instanceof SVGElement)) { return retry('该位置没有网页控件') }
  const done = { done: true, feedback: '动作已执行，请观察新截图' }

  const scroll = () => {
    let scroller: Element | null = hit

    while (scroller && !(scroller.scrollHeight > scroller.clientHeight && /auto|scroll/.test(getComputedStyle(scroller).overflowY))) {
      scroller = scroller.parentElement
    }

    const area = scroller ?? document.scrollingElement
    area?.scrollBy(0, (action === 'scroll_up' ? -1 : 1) * Math.round((area?.clientHeight || innerHeight) * 0.7))

    return done
  }

  const click = () => {
    const control = hit.closest<HTMLElement>('button,[role="tab"],[role="button"],.creator-tab') ?? hit.closest<HTMLElement>('span,div')

    if (!control) { return retry('请点击图文标签或图片编辑教程的关闭按钮') }
    const tab = control.textContent?.trim() === '上传图文'
    const guide = control.closest('.feature-guide')?.querySelector('.feature-guide__title')?.textContent?.trim() === '图片可以编辑啦，快来试试吧'

    if (!tab && !(guide && (control.textContent?.trim() === '我知道了' || control.matches('.feature-guide__close')))) {
      return retry('该位置不是图文标签或教程关闭按钮；上传、填稿和发布请分别使用对应动作')
    }

    control.click()

    return done
  }

  const attach = () => {
    const area = hit.closest('.upload-wrapper')

    const inputs = hit.matches('input[type="file"]') ? [hit as HTMLInputElement]
      : Array.from(area?.querySelectorAll<HTMLInputElement>('input[type="file"]') ?? [])

    const files = inputs.filter(input => !input.disabled && /image|\.(png|jpe?g|webp)/i.test(input.accept))

    if (files.length !== 1) { return retry('请指向图片上传区域') }

    if (files[0].files?.length || document.querySelector('.img-preview-area .img-container,.publish-page-content-media .img-container')) {
      throw new Error('图文编辑器已有图片，停止重复上传')
    }

    upload(files[0])

    return done
  }

  const fill = () => {
    const field = hit.closest<HTMLElement>(action === 'title' ? 'input[placeholder*="标题"],textarea[placeholder*="标题"]'
      : '[contenteditable="true"],textarea[placeholder*="正文"]')

    if (!field) { return retry('坐标没有命中指定的输入框') }
    const existing = field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement ? field.value : field.innerText

    if (existing.replace(/\u200b/g, '').trim() && existing !== payload[action]) { throw new Error('输入框已有其他内容，已停止') }
    field.focus()
    setText(field, payload[action])

    return done
  }

  const submit = () => {
    const host = hit.closest<HTMLElement & { _sr?: ShadowRoot }>('xhs-publish-btn')
    const root = host?.shadowRoot ?? host?._sr
    const target = host ? (root?.host === host ? root.elementFromPoint(px, py) : null) : hit
    const button = target?.closest<HTMLElement>('button,[role="button"]')

    if (!button || button.textContent?.trim() !== '发布' || button.matches(':disabled,[disabled],[aria-disabled="true"],[aria-busy="true"]')) {
      return retry('提交坐标没有命中可用的「发布」按钮，已停止')
    }

    if (!checkPost(host ?? button) || button.closest('a,form,[form],[formaction]') ||
        (button.hasAttribute('aria-label') && button.getAttribute('aria-label')?.trim() !== '发布')) {
      return { done: false, publish_drift: true }
    }

    if (checkOnly) { return done }
    button.click()

    return { ...done, state: 'submitted', target: { tag: button.tagName.toLowerCase(), text: '发布', x, y } }
  }

  switch (action) {
    case 'scroll_up':

    case 'scroll_down': return scroll()

    case 'click': return click()

    case 'upload': return attach()

    case 'title':

    case 'body': return fill()

    case 'submit': return submit()

    default: throw new Error('未知的视觉操作')
  }
}
