import { useEffect, useEffectEvent, useLayoutEffect, useRef } from 'react'

import type { Guest } from '../types'

const navigation = ['did-start-navigation', 'did-navigate-in-page', 'render-process-gone']

// A hidden window can return to the same URL before a pending guest or backend call resolves.
export function useLessonWindow(guest: Guest, clear: (interrupted: boolean) => void) {
  const sequence = useRef({ id: 0 })
  const reset = useEffectEvent(clear)

  useLayoutEffect(() => {
    const scope = sequence.current

    function invalidate(event: Event) {
      if (event.type === 'visibilitychange' && !document.hidden) { return }
      scope.id++
      reset(!event.type.startsWith('did-'))
    }

    for (const event of navigation) { guest.addEventListener(event, invalidate) }
    document.addEventListener('visibilitychange', invalidate)
    window.addEventListener('pagehide', invalidate)

    return () => {
      scope.id++

      for (const event of navigation) { guest.removeEventListener(event, invalidate) }
      document.removeEventListener('visibilitychange', invalidate)
      window.removeEventListener('pagehide', invalidate)
    }
  }, [guest])

  return sequence
}

export const expired = '确认已过期，请重新识别。'

export function lessonDeadline(issued: number) {
  const deadline = (issued + 90) * 1000

  if (!Number.isSafeInteger(issued) || Date.now() >= deadline) { throw Error(expired) }

  return deadline
}

export function useLessonExpiry(issued: number | undefined, clear: () => void) {
  const expire = useEffectEvent(clear)

  useEffect(() => {
    if (issued === undefined) { return }

    const timer = window.setTimeout(() => expire(), (issued + 90) * 1000 - Date.now())

    return () => window.clearTimeout(timer)
  }, [issued])
}
