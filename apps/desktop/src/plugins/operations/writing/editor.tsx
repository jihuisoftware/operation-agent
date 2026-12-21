import './writing.css'

import type { PluginContext } from '@hermes/plugin-sdk'
import { Extension, type JSONContent } from '@tiptap/core'
import Highlight from '@tiptap/extension-highlight'
import Placeholder from '@tiptap/extension-placeholder'
import { TableKit } from '@tiptap/extension-table'
import TextAlign from '@tiptap/extension-text-align'
import { EditorContent, useEditor } from '@tiptap/react'
import StarterKit from '@tiptap/starter-kit'
import { useEffect } from 'react'

import type { Writer } from './controller'
import { selections } from './editor-position'
import { ImageDrag } from './image-drag'
import { cleanPaste, mediaNodes, uploadImages } from './media'
import { Toolbar } from './toolbar'

// StarterKit can append a paragraph after a final image even on selection or focus.
// Allow that editing aid only on a transaction that actually changed the document.
const preserveDocument = Extension.create({
  name: 'preserveDocumentOnSelection',
  dispatchTransaction({ transaction, next }) {
    if (!transaction.docChanged) {transaction.setMeta('skipTrailingNode', true)}
    next(transaction)
  }
})

interface Props {
  viewKey?: string
  controller: Writer
  ctx: PluginContext
  disabled: boolean
}

export function WritingEditor({ controller, ctx, disabled, viewKey }: Props) {
  return <DocumentEditor bindImages={controller.bindImages} compose={controller.composition} ctx={ctx}
    disabled={disabled} document={controller.state.get().draft.document} onChange={document => controller.edit({ document })}
    session={controller} viewKey={viewKey} />
}

interface DocumentProps {
  viewKey?: string
  document: JSONContent
  session: Writer | string
  onChange: (document: JSONContent) => void
  compose?: Writer['composition']
  bindImages?: Writer['bindImages']
  ctx: PluginContext
  disabled: boolean
}

export function DocumentEditor({ document, session, onChange, compose, bindImages, ctx, disabled, viewKey }: DocumentProps) {
  const editor = useEditor(
    {
      extensions: [
        StarterKit.configure({
          heading: { levels: [1, 2, 3] },
          link: { openOnClick: false, autolink: false, linkOnPaste: false, protocols: ['http', 'https'] }
        }),
        Highlight.configure({ multicolor: true }),
        TableKit,
        TextAlign.configure({ types: ['heading', 'paragraph'] }),
        Placeholder.configure({ placeholder: '从这里开始写作…' }),
        ImageDrag,
        preserveDocument,
        ...mediaNodes(ctx)
      ],
      content: document,
      onCreate: ({editor}) => {
        const range = viewKey && selections.get(viewKey)

        if (range && range.to <= editor.state.doc.content.size) {editor.commands.setTextSelection(range)}
      },
      onSelectionUpdate: ({editor}) => {
        const {from, to} = editor.state.selection

        if (viewKey) {selections.set(viewKey, {from, to})}
      },
      onUpdate: ({ editor: current }) => onChange(current.getJSON()),
      editorProps: {
        attributes: { 'aria-label': '正文编辑器', class: 'writing-document' },
        transformPastedHTML: cleanPaste,
        handleDOMEvents: {
          compositionstart: () => {
            compose?.(true)

            return false
          },
          compositionend: () => {
            compose?.(false)

            return false
          }
        },
        handlePaste: (_view, event) => {
          const files = Array.from(event.clipboardData?.files || [])

          if (!files.length || !editor) {
            return false
          }

          void uploadImages(editor, ctx, files)

          return true
        },
        handleDrop: (view, event, _slice, moved) => {
          const files = Array.from(event.dataTransfer?.files || [])

          if (moved || !files.length || !editor) {
            return false
          }

          const point = view.posAtCoords({ left: event.clientX, top: event.clientY })

          if (point) {
            editor.commands.setTextSelection(point.pos)
          }

          void uploadImages(editor, ctx, files)

          return true
        }
      }
    },
    [session, ctx]
  )

  useEffect(() => {
    editor?.setEditable(!disabled, false)
  }, [editor, disabled])

  useEffect(() => {
    if (editor && typeof session !== 'string') {return session.navigation.bind(editor)}
  }, [editor, session])

  useEffect(() => {
    if (!editor || !bindImages) {
      return
    }

    return bindImages(ids => {
      const transaction = editor.state.tr
      const ranges: [number, number][] = []
      editor.state.doc.descendants((node, pos) => {
        if (['image', 'uploadPlaceholder'].includes(node.type.name)) {
          ranges.push([pos, pos + node.nodeSize])
        }
      })

      for (const [from, to] of ranges.reverse()) {
        transaction.delete(from, to)
      }

      transaction.insert(
        transaction.doc.content.size,
        ids.map(assetId => editor.schema.nodes.image.create({ assetId, alt: '图文页面' }))
      )
      editor.view.dispatch(transaction)
    })
  }, [editor, bindImages])

  return (
    <div className="min-w-0 flex-1">
      {editor && <Toolbar ctx={ctx} editor={editor} />}
      <EditorContent editor={editor} />
    </div>
  )
}
