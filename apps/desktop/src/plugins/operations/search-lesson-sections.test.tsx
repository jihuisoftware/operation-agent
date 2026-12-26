import { act, cleanup, renderHook } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'

import { SearchSections } from './search-lesson-reader'
import { useSearchSample } from './search-lesson-sections'
import type { Guest } from './types'

afterEach(cleanup)

it.each(['did-navigate-in-page', 'did-start-navigation'])(
  'drops section choices and form samples if %s arrives before the next render',
  event => {
    const guest = new EventTarget() as Guest
    const { result } = renderHook(() => useSearchSample(guest))
    const offer = new SearchSections({ path: '/search', parameter: 'q' }, ['articles-article', 'posts-list'])

    act(() => {
      result.current.request(offer)
      guest.dispatchEvent(new Event(event))
    })
    expect(result.current.offer).toBeUndefined()

    act(() => {
      result.current.setSample({ rule: { path: '/', parameter: 'q', layout: 'region-list' }, count: 2 })
      guest.dispatchEvent(new Event(event))
    })
    expect(result.current.sample).toBeUndefined()

    act(() => result.current.request(offer))
    expect(result.current.offer).toBe(offer)
    act(() => guest.dispatchEvent(new Event(event)))
    expect(result.current.offer).toBeUndefined()
  }
)

it('discards the old page choices when a new guest replaces it', () => {
  const initialProps = { guest: new EventTarget() as Guest }
  const { result, rerender } = renderHook(({ guest }) => useSearchSample(guest), { initialProps })
  const offer = new SearchSections({ path: '/search', parameter: 'q' }, ['articles-article', 'posts-list'])
  act(() => result.current.request(offer))
  rerender({ guest: new EventTarget() as Guest })
  expect(result.current.offer).toBeUndefined()
  act(() => result.current.request(offer))
  act(() => initialProps.guest.dispatchEvent(new Event('did-navigate-in-page')))
  expect(result.current.offer).toBe(offer)
})
