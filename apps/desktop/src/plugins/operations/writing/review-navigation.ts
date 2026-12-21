import type { Editor } from '@tiptap/core'
import type { Node } from '@tiptap/pm/model'

import { projectedRows } from './projection'

export interface PhoneFeedback {
  id: string
  revision: string
  title: string
  body: string
  items: { line: number; reason: string }[]
}

interface Block {
  node: Node
  pos: number
}

function blocks(editor: Editor) {
  const result: Block[] = []

  editor.state.doc.descendants((node, pos) => {
    if (node.isTextblock || node.type.name === 'horizontalRule') {
      result.push({ node, pos })

      return false
    }

    return true
  })

  return result
}

function findLine(editor: Editor, body: string, number: number) {
  const { lines } = projectedRows(editor.getJSON())
  const original = body.split('\n')
  const text = original[number - 1]

  if (!text?.trim()) {return}

  if (lines.map(line => line.text).join('\n') === body) {return lines[number - 1]}

  if (original.indexOf(text) !== original.lastIndexOf(text)) {return}
  const matches = lines.filter(line => line.text === text)

  return matches.length === 1 ? matches[0] : undefined
}

function selectText(editor: Editor, target: Block, part: number, table: boolean) {
  // ProseMirror uses UTF-16 offsets. A hard break occupies one position, just like a newline.
  const text = target.node.textBetween(0, target.node.content.size, '', '\n')
  const parts = text.split('\n')

  if (!parts[part]?.length) {return false}
  const offset = parts.slice(0, part).reduce((total, value) => total + value.length + 1, 0)
  const from = target.pos + 1 + offset

  // A table row spans multiple parents. Place a caret instead of selecting across cells.
  return editor.commands.setTextSelection({ from, to: table ? from : from + parts[part].length })
}

function locate(editor: Editor, body: string, number: number) {
  const line = findLine(editor, body, number)

  if (line?.block === undefined) {return false}
  const target = blocks(editor)[line.block]

  if (!target) {return false}

  const selected = target.node.type.name === 'horizontalRule'
    ? editor.commands.setNodeSelection(target.pos)
    : selectText(editor, target, line.part ?? 0, Boolean(line.table))

  if (!selected) {return false}
  editor.view.focus()
  editor.commands.scrollIntoView()

  return true
}

export function reviewNavigation() {
  let field: HTMLInputElement | null = null
  let editor: Editor | undefined

  return {
    title(element: HTMLInputElement | null) {field = element},
    bind(instance: Editor) {
      editor = instance

      return () => { if (editor === instance) {editor = undefined} }
    },
    go(feedback: PhoneFeedback, line: number) {
      if (!editor || editor.isDestroyed || !editor.isEditable || editor.view.composing) {return false}

      if (line) {return locate(editor, feedback.body, line)}

      if (!field || field.value !== feedback.title || field.matches(':disabled')) {return false}
      field.focus()
      field.select()

      return true
    }
  }
}
