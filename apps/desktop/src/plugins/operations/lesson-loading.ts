import { boundedRead } from './browser-timeouts'
import type { Guest } from './types'

// Serialized into the guest. A busy region may still contain the previous query's links.
export function loadingResults() {
  const busy = '[aria-busy="true" i]'

  const main = document.querySelector('main,[role="main"]')

  return Boolean(document.documentElement.matches(busy) || document.body?.matches(busy) ||
    main?.closest(busy) || main?.querySelector(busy))
}

// A hydrated list can swap its links several times without ever marking itself busy.
// During the ready phase report activity only. Reading the links needs a separate permit.
function changingPage(busy: typeof loadingResults, waitForContent: boolean, article: boolean) {
  if (busy()) { return true }

  const main = () => document.querySelector('main,[role="main"]')
  const root = main()

  // Allow a client-rendered shell to mount, but still classify a persistent redesign.
  const content = article ? 'p' : 'article,li,[role="listitem"],[data-search-empty]'

  if (waitForContent && !root?.querySelector(content)) { return true }

  return new Promise<boolean>(resolve => {
    const observer = new MutationObserver(() => finish(true))

    const finish = (changed: boolean) => {
      clearTimeout(timer)
      observer.disconnect()
      resolve(changed)
    }

    const timer = setTimeout(() => finish(main() !== root || busy()), 400)

    observer.observe(root ?? document.documentElement, {
      childList: true, subtree: true, characterData: true,
      attributeFilter: ['href', 'role', 'aria-busy', 'aria-label', 'aria-labelledby', 'data-search-empty', 'hidden', 'aria-hidden',
        'id', 'inert', 'rel', 'data-promoted', 'data-sponsored', 'data-ad', 'data-recommended', 'data-recommendation',
        ...(article ? ['datetime', 'itemprop'] : [])]
    })
  })
}

export async function waitForPage(guest: Guest, kind: 'search' | 'article', valid: () => number,
  scriptFor: (changing: string) => string, timeout: () => Error): Promise<unknown> {
  const deadline = performance.now() + 2600

  for (let step = 0; step <= 10 && performance.now() < deadline; step++) {
    const changing = `(${changingPage.toString()})(${loadingResults.toString()},${step < 8},${kind === 'article'})`
    const script = scriptFor(changing)
    const remaining = Math.min(valid() - Date.now(), deadline - performance.now())
    const loading: unknown = await boundedRead(() => guest.executeJavaScript(script).catch(() => null), remaining, timeout)

    valid()

    if (loading !== true) { return loading }

    if (step < 10) { await new Promise(resolve => setTimeout(resolve, 200)) }
  }

  throw timeout()
}
