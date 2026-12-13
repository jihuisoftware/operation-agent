import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'
import { AssistantAvatar, recommendations, type presets } from './assistant-avatar'

export type Recommended = (typeof presets)[number]
interface Props {
  name: string
  selected?: Recommended
  change: (value?: Recommended) => void
}
export function RecommendedAssistant({ name, selected, change }: Props) {
  const [round, setRound] = useState(0)
  return (
    <div className="assistant-portrait-pane space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="mr-auto font-medium">认识你的助手</h3>
        <Button
          variant="link"
          onClick={() => {
            change()
            setRound((round + 1) % 8)
          }}
        >
          换一组
        </Button>
        <Button variant="ghost" onClick={() => change()}>
          跳过
        </Button>
      </div>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(8rem,1fr))] gap-3">
        {recommendations(name, round).map(person => (
          <button
            key={person.portrait}
            type="button"
            aria-pressed={selected?.portrait === person.portrait}
            onClick={() => change(person)}
            className="flex cursor-pointer flex-col items-center gap-1 rounded-md p-2 text-center hover:bg-muted aria-pressed:ring-2 aria-pressed:ring-primary"
          >
            <AssistantAvatar business="" size={72} kind="choice" profile={{ portrait: person.portrait, revision: 0 }} />
            <b>
              {selected?.portrait === person.portrait ? '✓ ' : ''}
              {person.name}
            </b>
            <span className="text-xs text-muted-foreground">{person.style}</span>
          </button>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">
        {selected
          ? '已选择 ' + selected.name + '，创建后可在助手个人资料中修改。'
          : '可跳过，使用默认形象。推荐无需联网或付费。'}
      </p>
    </div>
  )
}
