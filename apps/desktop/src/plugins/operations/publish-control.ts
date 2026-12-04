/** Serialized with the page adapter; uses the creator component's public event contract. */
export function xhsPublishControl(submit = false, expectedTitle?: string) {
  const visible = (element: HTMLElement) => {
    const rect = element.getBoundingClientRect()

    return !element.closest('[aria-hidden="true"],[hidden]') && rect.bottom >= 0 && rect.right >= 0 &&
      Boolean(element.offsetWidth || element.offsetHeight || element.getClientRects().length)
  }

  // Laid out is not the same as reachable: the image-editing guide or the editor panel can cover
  // the submit control, and a click dispatched there never reaches the form's submit handler.
  // Name what is on top so the failure copy says which overlay to close.
  const coverOf = (element: HTMLElement): string => {
    if (typeof document.elementFromPoint !== 'function') { return '' }

    const rect = element.getBoundingClientRect()

    if (!rect.width || !rect.height) { return '' }

    if (rect.bottom <= 0 || rect.right <= 0 || rect.top >= window.innerHeight || rect.left >= window.innerWidth) { return '视口外' }

    const x = Math.min(Math.max(rect.left + rect.width / 2, 0), window.innerWidth - 1)
    const y = Math.min(Math.max(rect.top + rect.height / 2, 0), window.innerHeight - 1)
    const hit = document.elementFromPoint(x, y)

    if (!hit || hit === element || element.contains(hit)) { return '' }

    return ((hit.textContent || '').trim() || hit.tagName).slice(0, 30)
  }

  const describe = (element: HTMLElement) => {
    const rect = element.getBoundingClientRect()

    return { tag: element.tagName.toLowerCase(), text: (element.textContent || '').trim().slice(0, 20),
             cls: String(element.className || '').slice(0, 60),
             rect: [Math.round(rect.left), Math.round(rect.top), Math.round(rect.width), Math.round(rect.height)] }
  }

  const selector = 'button,[role="button"],a,span'

  const ordinary = Array.from(document.querySelectorAll<HTMLElement>(selector)).filter(element =>
    visible(element) && element.textContent?.trim() === '发布' &&
    !Array.from(element.querySelectorAll<HTMLElement>(selector)).some(child => visible(child) && child.textContent?.trim() === '发布')
  )

  const custom = Array.from(document.querySelectorAll<HTMLElement>('xhs-publish-btn')).filter(visible)
  const controls = [...ordinary, ...custom]
  const element = controls[0]

  let cover = element ? coverOf(element) : ''

  if (submit && element && cover === '视口外' && typeof element.scrollIntoView === 'function') {
    element.scrollIntoView({ block: 'center', inline: 'center' })
    cover = coverOf(element)
  }

  const previewMatches = () => {
    if (!custom.length || expectedTitle === undefined) { return true }
    const titles = document.querySelectorAll('.image-preview .scroll-container > .title')

    return titles.length === 1 && titles[0].textContent?.trim() === expectedTitle
  }

  const enabled = previewMatches() && controls.length === 1 && !cover && (custom.length === 1
    ? element.getAttribute('is-publish') === 'true' && element.getAttribute('submit-text') === '发布' &&
      element.getAttribute('submit-disabled') === 'false' && element.getAttribute('submit-loading') === 'false'
    : !element.matches(':disabled,[disabled],[aria-disabled="true"]'))

  if (submit) {
    if (!enabled) {
      throw new Error(cover ? `发布控件被遮挡：${cover}` : '发布控件未就绪、不可用或不唯一')
    }

    if (custom.length) {
      element.dispatchEvent(new CustomEvent('publish', { bubbles: true, composed: true }))
    } else {
      element.click()
    }
  }

  return submit ? { ready: enabled, target: describe(element) } : { ready: enabled }
}

/** Serialized into the guest for both readiness polling and the final pre-submit check. */
export function xhsImagesReady(expected: number) {
  const cards = Array.from(document.querySelectorAll<HTMLElement>(
    '.img-preview-area .img-container,.publish-page-content-media .img-container'
  )).filter(card => !card.closest('[hidden],[aria-hidden="true"]') && getComputedStyle(card).visibility === 'visible' &&
    Boolean(card.offsetWidth || card.offsetHeight || card.getClientRects().length))

  return cards.length === expected && cards.every(card =>
    (card.querySelector('img')?.naturalWidth ?? 0) > 0 && card.getAttribute('aria-busy') !== 'true' &&
    !card.querySelector('.mask.failed,.uploading,.prerender')
  )
}
