import { Button, Codicon, RowButton } from '@hermes/plugin-sdk'

import { WORKSPACES_PATH } from './workspace-navigation'

interface StartProps {
  startWriting: () => void
  setup: () => void
  demo: () => void
  navigate: (path: string) => void
  write: () => void
}

export function GettingStarted({ startWriting, setup, demo, navigate, write }: StartProps) {
  const options = [
    { title: '先试写一篇', detail: '给 AI 一个主题，先看看草稿', icon: 'sparkle', action: startWriting },
    { title: '自己写稿', detail: '直接打开空白编辑器', icon: 'edit', action: write },
    { title: '设置每日计划', detail: '选择助手要做的事和工作时段', icon: 'calendar', action: setup }
  ]

  return (
    <main className="@container flex h-full overflow-auto p-6">
      <div className="m-auto w-full max-w-xl space-y-7">
        <header className="space-y-2">
          <h1 className="text-2xl font-semibold tracking-tight">先从哪件事开始？</h1>
          <p className="text-sm text-muted-foreground">试写和自己写稿都只保存草稿，不会发布。</p>
        </header>
        <div className="space-y-2">
          {options.map(({ title, detail, icon, action }) => (
            <RowButton
              aria-label={title}
              className="group flex w-full items-center gap-4 rounded-xl bg-muted/40 p-4 text-left transition-colors first:bg-primary/[0.08] hover:bg-primary/10 focus-visible:outline-2 focus-visible:outline-primary"
              key={title}
              onClick={action}
            >
              <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-background text-primary">
                <Codicon name={icon} size={21} />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-base font-semibold">{title}</span>
                <span className="mt-1 block text-sm text-(--ui-text-secondary)">{detail}</span>
              </span>
              <Codicon className="text-muted-foreground group-hover:text-primary" name="arrow-right" />
            </RowButton>
          ))}
        </div>
        <div className="flex flex-wrap justify-center gap-2">
          <Button onClick={demo} variant="ghost">
            体验咖啡店演示
          </Button>
          <Button onClick={() => navigate(WORKSPACES_PATH + '?view=new')} variant="ghost">
            介绍我的业务
          </Button>
          <Button onClick={() => navigate(WORKSPACES_PATH)} variant="ghost">
            管理业务
          </Button>
        </div>
      </div>
    </main>
  )
}
