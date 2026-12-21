import { Button, Input } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import type { SearchScan } from './search-discovery'
import { type SearchEntry, validKeyword } from './search-lesson-reader'
import type { Guest } from './types'

export interface DiscoveryProps {
  busy: boolean
  guest: Guest
  origin: string
  scan: (ready: (scan: SearchScan) => void) => void
  probe: (scan: SearchScan, entry: SearchEntry, word: string, checkHome: () => void) => void
}

interface Options {
  scan: SearchScan
  selected?: SearchEntry
  word: string
}

function preview(origin: string, entry: SearchEntry, keyword: string) {
  return origin + entry.path + '?' + entry.parameter + '=' + (validKeyword(keyword) ? keyword.trim() : '关键词')
}

interface KeywordProps {
  label: string
  value: string
  busy: boolean
  change: (value: string) => void
  placeholder?: string
}

export function LessonKeyword({ label, value, busy, change, placeholder = '输入公开关键词' }: KeywordProps) {
  const invalid = Boolean(value.trim()) && !validKeyword(value)

  return <div className="min-w-0 space-y-1">
    <Input aria-invalid={invalid} aria-label={label} autoComplete="off" autoCorrect="off" disabled={busy}
      maxLength={40} onChange={event => change(event.target.value)} placeholder={placeholder} spellCheck={false} value={value} />
    {invalid && <p className="text-sm text-destructive" role="alert">
      请换用公开词语。请勿输入验证码、密码、支付信息、私信或网址。
    </p>}
  </div>
}

export function SearchDiscoveryPanel({ busy, guest, origin, scan, probe }: DiscoveryProps) {
  const [options, setOptions] = useState<Options>()
  const generation = useRef(0)

  useEffect(() => {
    const clear = () => {
      generation.current++
      setOptions(undefined)
    }

    guest.addEventListener('did-start-navigation', clear)
    guest.addEventListener('did-navigate-in-page', clear)

    return () => {
      guest.removeEventListener('did-start-navigation', clear)
      guest.removeEventListener('did-navigate-in-page', clear)
    }
  }, [guest])

  function inspectHome() {
    const captured = generation.current
    scan(found => {
      if (generation.current !== captured) { throw new Error('首页已重新加载，请重新查找') }
      setOptions({ scan: found, word: '', selected: found.entries.length === 1 ? found.entries[0] : undefined })
    })
  }

  if (!options) {
    return <>
      <p>在网站首页或公开栏目中查找搜索框。只检查入口，不读取输入内容，不访问结果页。</p>
      <Button disabled={busy} onClick={inspectHome} size="sm" variant="outline">查找搜索入口</Button>
    </>
  }

  const { selected, word, scan: found } = options

  return <div aria-label="选择搜索入口" className="space-y-2" role="group">
    {found.entries.length > 1 && <>
      <p>发现多个搜索入口。请选择要学习的入口，无法判断时请改用手动示范。</p>
      <div className="flex flex-wrap gap-2">
        {found.entries.map(entry => <Button aria-pressed={selected === entry} disabled={busy}
          key={entry.path + '?' + entry.parameter} onClick={() => setOptions({ ...options, selected: entry })}
          size="sm" variant={selected === entry ? 'secondary' : 'outline'}>
          {entry.path} · 参数 {entry.parameter}
        </Button>)}
      </div>
    </>}
    {selected && <>
      <p className="break-all">{preview(origin, selected, word)}</p>
      <p>只访问上方结果页一次。关键词会发往该网站和运营后端。请使用公开词语。探索不计入验证次数。</p>
      <LessonKeyword busy={busy} change={value => setOptions({ ...options, word: value })} label="探索关键词" value={word} />
      <Button disabled={busy || !validKeyword(word)} onClick={() => {
        setOptions(undefined)
        const approved = generation.current
        probe(found, selected, word.trim(), () => {
          if (generation.current !== approved) { throw new Error('首页已变化，请重新确认入口') }
        })
      }} size="sm">允许本次探索</Button>
    </>}
    <Button disabled={busy} onClick={() => setOptions(undefined)} size="sm" variant="ghost">放弃探索</Button>
  </div>
}
