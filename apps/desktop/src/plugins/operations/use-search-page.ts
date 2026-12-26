import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

import type { SearchResults } from './article-reader'
import type { Guest } from './types'

// A guest can navigate between a probe and the render that shows its choices.
// The address alone cannot distinguish two visits to the same results page.
export function useSearchPage(guest: Guest, clear: () => void) {
  const version = useRef(0)
  useLayoutEffect(() => {
    const invalidate = () => {
      version.current++
      clear()
    }

    invalidate()
    guest.addEventListener('did-start-navigation', invalidate)
    guest.addEventListener('did-navigate-in-page', invalidate)

    return () => {
      guest.removeEventListener('did-start-navigation', invalidate)
      guest.removeEventListener('did-navigate-in-page', invalidate)
    }
  }, [clear, guest])

  return version
}

function withoutLinks(result: SearchResults | undefined) {
  return result?.options ? { search: result.search, ids: result.ids } : result
}

export function useSearchResults(guest: Guest) {
  const [recent, setRecent] = useState<SearchResults>()
  const clearLinks = useCallback(() => setRecent(withoutLinks), [])
  const page = useSearchPage(guest, clearLinks)

  useEffect(() => {
    if (!recent?.options) {return}

    const timeout = setTimeout(() => {
      setRecent(value => value === recent ? withoutLinks(value) : value)
    }, 300000)

    return () => clearTimeout(timeout)
  }, [recent])

  return { recent, setRecent, page }
}
