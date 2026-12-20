/** Serialized with the page adapter; uses the creator component's public event contract. */
export function xhsPublishControl(submit = false, expectedTitle?: string, expectedLayout?: string, pointTarget?: HTMLElement) {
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

  const selector = 'button,[role="button"],a,xhs-publish-btn'

  const findControls = () => {
    const controls = new Set<HTMLElement>()

    for (const candidate of document.querySelectorAll<HTMLElement>(selector + ',span')) {
      if (!candidate.matches('xhs-publish-btn') && candidate.textContent?.trim() !== '发布') { continue }

      if (!visible(candidate)) { continue }
      // A caption never overrides its owner's disabled state or its complete accessible label.
      controls.add(candidate.closest<HTMLElement>(selector) ?? candidate)
    }

    return [...controls]
  }

  const displayed = (control: HTMLElement) => {
    for (let node: HTMLElement | null = control; node; node = node.parentElement) {
      const style = getComputedStyle(node)

      if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {return false}
    }

    return true
  }

  const shape = (control: HTMLElement) => {
    const custom = control.matches('xhs-publish-btn')
    const label = control.getAttribute('aria-label')?.trim() || ''
    const role = control.getAttribute('role') || ''
    const type = control.getAttribute('type') || ''

    if (!displayed(control) || control.closest('a,form,[form],[formaction]') || control.querySelector(selector) ||
      (role && role !== 'button') || (label && label !== '发布') || (type && type !== 'button')) {return ''}

    if (custom) {
      if (control.getAttribute('is-publish') !== 'true' || control.getAttribute('submit-text') !== '发布') {return ''}
    } else if (!control.matches('button,[role="button"]') || control.textContent?.trim() !== '发布') { return '' }

    return [control.tagName, role, type, label].join('|')
  }

  const controls = findControls()
  const element = controls[0]
  const custom = element?.matches('xhs-publish-btn')
  const layout = controls.length === 1 ? shape(element) : ''
  const drift = (controls.length > 0 && !layout) || (expectedLayout !== undefined && expectedLayout !== layout)

  if (expectedLayout !== undefined && drift) {return { ready: false, drift, layout }}

  let cover = element ? coverOf(element) : ''

  if (submit && element && cover === '视口外' && typeof element.scrollIntoView === 'function') {
    element.scrollIntoView({ block: 'center', inline: 'center' })
    cover = coverOf(element)
  }

  const previewMatches = () => {
    if (!custom || expectedTitle === undefined) { return true }
    const titles = document.querySelectorAll('.image-preview .scroll-container > .title')

    return titles.length === 1 && titles[0].textContent?.trim() === expectedTitle
  }

  const actionable = () => {
    if (!layout || cover || !previewMatches() || (pointTarget && pointTarget !== element)) {return false}

    if (element.closest('[inert],[aria-disabled="true"],[aria-busy="true"]') || element.matches(':disabled,[disabled]')) {
      return false
    }

    return !custom || (element.getAttribute('submit-disabled') === 'false' && element.getAttribute('submit-loading') === 'false')
  }

  const enabled = actionable()

  if (submit) {
    if (!enabled) {
      throw new Error(cover ? `发布控件被遮挡：${cover}` : '发布控件未就绪、不可用或不唯一')
    }

    if (custom) {
      element.dispatchEvent(new CustomEvent('publish', { bubbles: true, composed: true }))
    } else {
      element.click()
    }
  }

  return { ready: enabled, layout, drift, target: submit ? describe(element) : undefined }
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
