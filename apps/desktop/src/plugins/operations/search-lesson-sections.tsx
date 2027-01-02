import { Button } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'

import { demonstrateSearch, type LessonPage, recheckSearchSample, resultLayouts, type SearchRule, type SearchSections } from './search-lesson-reader'
import type { Guest } from './types'
import { useSearchPage } from './use-search-page'

type Sample = Awaited<ReturnType<typeof demonstrateSearch>>

// An observation may return a candidate or throw a category choice. Both
// belong only to the visit that requested them, including same-URL reloads.
export async function releaseBeforeChoice<T>(guest: Guest, release: (check: () => void) => Promise<T>) {
  let changed = false

  const invalidate = () => { changed = true }
  guest.addEventListener('did-start-navigation', invalidate)
  guest.addEventListener('did-navigate-in-page', invalidate)

  const check = () => {
    if (changed || guest.isLoadingMainFrame?.()) { throw new Error('结果页已切换，请重新识别') }
  }

  try {
    const result = await release(check).catch(error => {
      check()
      throw error
    })

    check()

    return result
  } finally {
    guest.removeEventListener('did-start-navigation', invalidate)
    guest.removeEventListener('did-navigate-in-page', invalidate)
  }
}

export function useSearchSample(guest: Guest) {
  const [sample, updateSample] = useState<Sample>()
  const [offer, setOffer] = useState<SearchSections>()
  const pending = useRef<SearchSections | Sample | undefined>(undefined)
  const current = offer ?? sample

  const discard = useCallback(() => {
    pending.current = undefined
    setOffer(undefined)
    updateSample(undefined)
  }, [])

  const clearPending = useCallback(() => {
    if (pending.current) { discard() }
  }, [discard])

  useSearchPage(guest, clearPending)

  useEffect(() => {
    if (!offer) { return }

    const timer = setTimeout(() => {
      if (pending.current === offer) { discard() }
    }, offer.expires - performance.now())

    return () => clearTimeout(timer)
  }, [discard, offer])

  function setSample(result: Sample) {
    pending.current = result
    setOffer(undefined)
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
    const page = { ...reader, assertCurrent: () => { reader.assertCurrent(); check() } }

    try {
      if (sample) {
        await recheckSearchSample(page, sample.rule, offer)
        page.assertCurrent()
      } else if ('choices' in held) {
        const result = await demonstrateSearch(page, { offer: held, layout })
        page.assertCurrent()
        updateSample(result)
      }
    } catch (error) {
      if (pending.current === held) { discard() }
      throw error
    }
  }

  return { sample, setSample, offer, discard, request, inspect }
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
