import { Button, type PluginContext, Tip } from '@hermes/plugin-sdk'
import {
  IconArrowBackUp,
  IconArrowForwardUp,
  IconBold,
  IconCode,
  IconHighlight,
  IconItalic,
  IconLink,
  IconList,
  IconListNumbers,
  IconPhoto,
  IconQuote,
  IconTable,
  IconUnderline
} from '@tabler/icons-react'
import type { Editor } from '@tiptap/core'
import { useEditorState } from '@tiptap/react'
import { useState } from 'react'

import { uploadImages, validLink } from './media'

const icons: Record<string, typeof IconBold> = {
  bold: IconBold,
  italic: IconItalic,
  underline: IconUnderline,
  highlight: IconHighlight,
  bulletList: IconList,
  orderedList: IconListNumbers,
  blockquote: IconQuote,
  codeBlock: IconCode
}

interface Props {
  editor: Editor
  ctx: PluginContext
}

export function Toolbar({ editor, ctx }: Props) {
  const formatting = useEditorState({
    editor,
    selector: ({ editor: current }) => ({
      marks: Object.keys(icons).filter(name => current.isActive(name)),
      heading: [1, 2, 3].find(level => current.isActive('heading', {level})) ?? 0,
      table: current.isActive('table'),
      undo: current.can().undo(),
      redo: current.can().redo()
    })
  })

  const [link, setLink] = useState(''),
    [showLink, setShowLink] = useState(false)

  const actions: [string, string, () => void][] = [
    ['加粗', 'bold', () => editor.chain().focus().toggleBold().run()],
    ['斜体', 'italic', () => editor.chain().focus().toggleItalic().run()],
    ['下划线', 'underline', () => editor.chain().focus().toggleUnderline().run()],
    ['高亮', 'highlight', () => editor.chain().focus().toggleHighlight({ color: '#fff3a3' }).run()],
    ['无序列表', 'bulletList', () => editor.chain().focus().toggleBulletList().run()],
    ['有序列表', 'orderedList', () => editor.chain().focus().toggleOrderedList().run()],
    ['引用', 'blockquote', () => editor.chain().focus().toggleBlockquote().run()],
    ['代码块', 'codeBlock', () => editor.chain().focus().toggleCodeBlock().run()]
  ]

  return (
    <div
      aria-label="正文格式"
      className="sticky top-0 z-10 flex flex-wrap items-center gap-1 border-b border-(--ui-stroke-tertiary) bg-background px-4 py-2"
      onMouseDown={event => {
        if ((event.target as HTMLElement).closest('button')) {event.preventDefault()}
      }}
      role="toolbar"
    >
      <select
        aria-label="标题层级"
        className="bg-background p-1"
        onChange={event => {
          const level = Number(event.target.value) as 1 | 2 | 3

          if (level) {
            editor.chain().focus().setHeading({ level }).run()
          } else {
            editor.chain().focus().setParagraph().run()
          }
        }}
        value={formatting.heading}
      >
        <option value={0}>正文</option>
        {[1, 2, 3].map(n => (
          <option key={n} value={n}>
            标题 {n}
          </option>
        ))}
      </select>
      {actions.map(([title, name, action]) => {
        const Icon = icons[name]
        const active = formatting.marks.includes(name)
        return (
          <Tip key={name} label={title} placement="toolbar">
            <Button
              aria-label={title}
              aria-pressed={active}
              onClick={action}
              size="icon-sm"
              variant={active ? 'secondary' : 'ghost'}
            >
              <Icon aria-hidden size={16} />
            </Button>
          </Tip>
        )
      })}
      <Tip label="链接" placement="toolbar">
        <Button
          aria-expanded={showLink}
          aria-label="链接"
          onClick={() => setShowLink(!showLink)}
          size="icon-sm"
          variant="ghost"
        >
          <IconLink aria-hidden size={16} />
        </Button>
      </Tip>
      <Tip label="插入表格" placement="toolbar">
        <Button
          aria-label="表格"
          disabled={formatting.table}
          onClick={() => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}
          size="icon-sm"
          variant="ghost"
        >
          <IconTable aria-hidden size={16} />
        </Button>
      </Tip>
      {formatting.table && (
        <>
          <Button onClick={() => editor.chain().focus().addRowAfter().run()} size="sm" variant="ghost">
            加行
          </Button>
          <Button onClick={() => editor.chain().focus().addColumnAfter().run()} size="sm" variant="ghost">
            加列
          </Button>
          <Button onClick={() => editor.chain().focus().deleteTable().run()} size="sm" variant="ghost">
            删除表格
          </Button>
        </>
      )}
      <label className="flex cursor-pointer items-center gap-1 rounded p-1 text-xs hover:bg-muted focus-within:ring-2 focus-within:ring-primary">
        <IconPhoto aria-hidden size={16} />
        插图
        <input
          accept="image/png,image/jpeg,image/webp"
          aria-label="上传已授权图片"
          className="sr-only"
          multiple
          onChange={event => {
            void uploadImages(editor, ctx, Array.from(event.target.files || []))
            event.target.value = ''
          }}
          type="file"
        />
      </label>
      <Tip label="撤销" placement="toolbar">
        <Button
          aria-label="撤销"
          disabled={!formatting.undo}
          onClick={() => editor.chain().focus().undo().run()}
          size="icon-sm"
          variant="ghost"
        >
          <IconArrowBackUp aria-hidden size={16} />
        </Button>
      </Tip>
      <Tip label="重做" placement="toolbar">
        <Button
          aria-label="重做"
          disabled={!formatting.redo}
          onClick={() => editor.chain().focus().redo().run()}
          size="icon-sm"
          variant="ghost"
        >
          <IconArrowForwardUp aria-hidden size={16} />
        </Button>
      </Tip>
      {showLink && (
        <div className="flex w-full flex-wrap gap-2">
          <input
            aria-label="链接地址"
            className="min-w-0 flex-1 basis-40 border bg-background p-2"
            onChange={event => setLink(event.target.value)}
            placeholder="https://"
            value={link}
          />
          <Button
            disabled={!validLink(link)}
            onClick={() => {
              editor.chain().focus().setLink({ href: link }).run()
              setShowLink(false)
            }}
          >
            插入链接
          </Button>
          <Button
            onClick={() => {
              editor.chain().focus().unsetLink().run()
              setShowLink(false)
            }}
          >
            移除链接
          </Button>
        </div>
      )}
    </div>
  )
}
