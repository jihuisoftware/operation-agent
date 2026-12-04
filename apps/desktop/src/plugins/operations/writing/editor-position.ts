import { useLayoutEffect, useRef } from 'react'

interface Position {
  top: number
  panels: boolean[]
}
const positions = new Map<string, Position>()
export const selections = new Map<string, {from: number; to: number}>()

export function useEditorPosition(key: string) {
  const container = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const root = container.current
    if (!root) return
    const scroll = root.closest<HTMLElement>('[data-writing-scroll]')
    const panels = () => Array.from(root.querySelectorAll<HTMLDetailsElement>('aside > details'))
    const previous = positions.get(key)
    if (previous) {
      panels().forEach((panel, index) => { panel.open = previous.panels[index] ?? panel.open })
      if (scroll) scroll.scrollTop = previous.top
    }
    return () => {
      positions.set(key, {top: scroll?.scrollTop ?? 0, panels: panels().map(panel => panel.open)})
    }
  }, [key])
  return container
}
