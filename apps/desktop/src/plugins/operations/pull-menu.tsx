import { Button, useValue } from '@hermes/plugin-sdk'
import { useRef } from 'react'

import { $loginNavigation, $loginRequest } from './login-state'
import { PlatformAppIcon } from './platform-app-icon'
import type { usePullPlatforms } from './pull-platforms'

interface Props {
  busy: boolean
  selection: ReturnType<typeof usePullPlatforms>
}

export function PullMenu({ busy, selection }: Props) {
  const { selected, available, loading, loginError, loginOwner, reload, toggle } = selection
  const menu = useRef<HTMLDetailsElement>(null)
  const navigating = useValue($loginNavigation)

  return (
    <details
      className="relative"
      onToggle={event => {
        if (event.currentTarget.open) {reload()}
      }}
      ref={menu}
    >
      <Button asChild className="rounded-l-none" size="icon-xs">
        <summary
          aria-label="选择拉取平台"
          className="list-none [&::-webkit-details-marker]:hidden"
          title="选择拉取平台"
        >
          <span aria-hidden="true" className="h-2 w-3 bg-white [clip-path:polygon(0_0,100%_0,50%_100%)]" />
        </summary>
      </Button>
      <fieldset
        aria-label="拉取平台"
        className="absolute right-0 z-10 max-h-80 w-72 space-y-1 overflow-auto rounded-lg border bg-background p-2 shadow-lg"
        disabled={busy}
      >
        <p className="px-2 py-1 text-xs text-muted-foreground">
          已登录平台 · 已选 {selected.length} / {available.length}
        </p>
        {available.map(({ id, name, url }) => (
          <div className="flex items-center gap-2 rounded px-2 hover:bg-muted" key={id}>
            <label className="flex flex-1 cursor-pointer items-center gap-2 py-2">
              <input
                checked={selected.includes(id)}
                onChange={event => toggle(id, event.currentTarget.checked)}
                type="checkbox"
              />
              <PlatformAppIcon compact platform={id} url={url} />
              <span className="break-all">{name}</span>
            </label>
            {loginOwner && (
              <Button
                aria-label={name + '网页任务'}
                disabled={Boolean(navigating)}
                onClick={() => {
                  if (menu.current) {menu.current.open = false}
                  $loginRequest.set({
                    id: crypto.randomUUID(),
                    owner: loginOwner,
                    platform: id,
                    url,
                    openOnly: true,
                    showAssistant: true
                  })
                }}
                size="sm"
                variant="link"
              >
                网页任务
              </Button>
            )}
          </div>
        ))}
        {!available.length && (
          <p className="p-2 text-sm" role="status">
            {loading ? '正在检查登录…' : loginError || '暂无可接收的平台，请到「运营平台」登录或完成验证。'}
          </p>
        )}
      </fieldset>
    </details>
  )
}
