import { Button, Input } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import type { Room } from './types'

function linksIn(text: string) {
  const matches = text.match(/https?:\/\/[^\s<>"“”‘’《》【】。，、；！？（）]+/gi) ?? []

  return [
    ...new Set(
      matches.map(link => link.replace(/[.,;!'"»\]}]+$/, '').replace(/\)$/, end => (link.includes('(') ? end : '')))
    )
  ]
}

// Only a standalone link or a recognizable share message should replace pasted article text.
export function isShare(text: string) {
  const [url] = linksIn(text)

  if (!url) {
    return false
  }

  const rest = text.replace(url, '').trim()

  if (/^[。！？)）\]】》.,，!]*$/.test(rest)) {
    return true
  }

  return rest.length <= 250 && /复制.*(?:打开|查看)|打开.*(?:小红书|微博|抖音)|分享自|分享笔记|分享给你/.test(rest)
}

export function useExampleLink(room: Room, visible: boolean, ready: (title: string, body: string) => void) {
  const [value, setValue] = useState('')
  const [site, setSite] = useState('')
  const [error, setError] = useState('')
  const [offer, setOffer] = useState('')
  const [pending, setPending] = useState('')
  const sequence = useRef(0)

  useEffect(() => {
    setPending('')
    setOffer('')

    const guard = sequence

    return () => {
      guard.current++
    }
  }, [visible, room.data.stamp])

  function change(next: string) {
    sequence.current++
    setPending('')
    setError('')
    setOffer('')
    setSite('')
    setValue(next)
  }

  async function read(raw: string, embedded?: string) {
    const links = linksIn(raw)
    const url = links[0]
    change(links.length === 1 ? url : raw.trim())

    if (links.length !== 1) {
      setError(links.length ? '请一次粘贴一篇文章的链接。' : '请粘贴以 http:// 或 https:// 开头的文章链接。')

      return
    }

    const id = sequence.current
    setPending(embedded ? '正在通过运营平台读取笔记…' : '正在识别文章…')

    try {
      const result = await room.previewLink(url, embedded)

      if (id !== sequence.current) {
        return
      }

      if ('embedded' in result) {
        setOffer(result.embedded)

        return
      }

      setSite(result.site)
      setValue('')
      ready(result.title, result.body)
    } catch (e) {
      if (id === sequence.current) {
        setError(String(e).match(/"detail"\s*:\s*"([^"]+)"/)?.[1] ?? '未能读取网页，请检查链接或直接粘贴文章。')
      }
    } finally {
      if (id === sequence.current) {
        setPending('')
      }
    }
  }

  return { value, site, error, offer, pending, change, read }
}

interface LinkProps {
  link: ReturnType<typeof useExampleLink>
  disabled: boolean
  editing: boolean
}

export function LinkInput({ link, disabled, editing }: LinkProps) {
  const { value, error, offer, pending, change, read, site } = link

  if (editing && !pending && !offer && !error) {
    return site ? (
      <p className="tr-hint" role="status">
        已从 {site} 识别文章，请核对标题和正文后再加入。
      </p>
    ) : null
  }

  return (
    <div className="tr-link-input">
      <div className="tr-library-row">
        <Input
          aria-label="帖子或文章链接"
          autoComplete="off"
          className="min-w-0 flex-1"
          disabled={disabled || !!pending}
          onChange={e => change(e.target.value)}
          onKeyDown={e => {
            if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
              e.preventDefault()
              void read(value)
            }
          }}
          onPaste={e => {
            const text = e.clipboardData.getData('text/plain')

            if (/https?:\/\//i.test(text)) {
              e.preventDefault()
              void read(text)
            }
          }}
          placeholder="粘贴帖子或文章链接，自动识别正文"
          value={value}
        />
        {pending ? (
          <Button onClick={() => change('')} size="sm" variant="ghost">
            关闭预览
          </Button>
        ) : (
          value.trim() && (
            <Button disabled={disabled} onClick={() => void read(value)} variant="outline">
              识别
            </Button>
          )
        )}
      </div>
      {pending && (
        <p className="tr-hint" role="status">
          {pending}
        </p>
      )}
      {error && (
        <p className="text-destructive" role="alert">
          {error}
        </p>
      )}
      {offer && (
        <div className="tr-banner">
          <p>公开网页未提供完整正文。可直接粘贴文章，或使用当前业务的小红书账号只读打开笔记，会占用一次采集额度。</p>
          <Button disabled={disabled} onClick={() => void read(value, offer)} size="sm" variant="outline">
            用内嵌小红书读取
          </Button>
        </div>
      )}
    </div>
  )
}
