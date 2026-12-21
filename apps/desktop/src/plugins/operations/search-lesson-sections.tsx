import { Button } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'

import { searchRoute } from './search-form'
import { demonstrateSearch, type LessonPage, recheckSearchSample, resultLayouts, type SearchRule, type SearchSections } from './search-lesson-reader'
import type { Guest } from './types'

type Sample = Awaited<ReturnType<typeof demonstrateSearch>>

// A probe holds the account until cancellation is acknowledged. Don't offer
// the manual follow-up on a page that replaced it while the reply was in flight.
export async function releaseBeforeChoice(guest: Guest, release: () => Promise<unknown>) {
  let changed = false

  const invalidate = () => { changed = true }
  guest.addEventListener('did-start-navigation', invalidate)
  guest.addEventListener('did-navigate-in-page', invalidate)

  try {
    await release()

    if (changed || guest.isLoadingMainFrame?.()) { throw new Error('结果页已切换，请重新识别') }
  } finally {
    guest.removeEventListener('did-start-navigation', invalidate)
    guest.removeEventListener('did-navigate-in-page', invalidate)
  }
}

export function useSearchSample(guest: Guest) {
  const [sample, updateSample] = useState<Sample>()
  const [offer, setOffer] = useState<SearchSections>()
  const pending = useRef<SearchSections | Sample | undefined>(undefined)
  const current = offer ?? (sample && searchRoute(sample.rule.path) === 'collection' ? sample : undefined)

  const discard = useCallback(() => {
    pending.current = undefined
    setOffer(undefined)
    updateSample(undefined)
  }, [])

  useEffect(() => {
    if (!current) { return }
    const timer = offer ? setTimeout(discard, offer.expires - performance.now()) : undefined
    guest.addEventListener('did-start-navigation', discard)
    guest.addEventListener('did-navigate-in-page', discard)

    return () => {
      clearTimeout(timer)
      guest.removeEventListener('did-start-navigation', discard)
      guest.removeEventListener('did-navigate-in-page', discard)
    }
  }, [current, discard, guest, offer])

  function setSample(result: Sample) {
    pending.current = result
    updateSample(result)
  }

  function request(options: SearchSections) {
    pending.current = options
    setOffer(options)
    updateSample(undefined)
  }

  function check() {
    if (!current || pending.current !== current || guest.isLoadingMainFrame?.() || (offer && performance.now() >= offer.expires)) {
      throw new Error('当前页面或分类已变，请重新识别')
    }

    return current
  }

  async function inspect(reader: LessonPage, layout: SearchRule['layout']) {
    const held = check()

    try {
      const result = 'choices' in held ? await demonstrateSearch(reader, { offer: held, layout })
        : await recheckSearchSample(reader, held.rule)

      reader.assertCurrent()
      check()

      if (sample && sample.count !== result.count) { throw new Error('结果数量已变化，请重新识别') }

      if (!sample) { updateSample(result) }
    } catch (error) {
      if (pending.current === held) { discard() }
      throw error
    }
  }

  return { sample, setSample, offer, discard, request, inspect, needsRecheck: Boolean(current) }
}

interface SectionProps {
  offer: SearchSections
  busy: boolean
  choose: (layout: SearchRule['layout']) => void
  discard: () => void
}

export function SectionChoices({ offer, busy, choose, discard }: SectionProps) {
  return <div aria-label="选择结果分类" className="space-y-2" role="group">
    <p>这次要学习搜索哪类内容？请选择下方网页中对应的分类。选定后只核对该分类中的公开链接。</p>
    <div className="flex flex-wrap gap-2">
      {offer.choices.map(layout => <Button disabled={busy} key={layout} onClick={() => choose(layout)}
        size="sm" variant="outline">{resultLayouts[layout]}</Button>)}
      <Button disabled={busy} onClick={discard} size="sm" variant="ghost">取消选择</Button>
    </div>
    <p>选择在一分钟后或页面切换时失效。确认步骤前会再次核对分类。</p>
  </div>
}
