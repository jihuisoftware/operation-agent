import type { JSONContent } from '@tiptap/core'

function inline(nodes: JSONContent[]) {
  let buffer = '',
    current = ''

  const parts: string[] = []

  const flush = () => {
    parts.push(buffer + (current && buffer !== current ? `（${current}）` : ''))
    buffer = ''
  }

  for (const node of nodes) {
    const href = String(node.marks?.find(mark => mark.type === 'link')?.attrs?.href || '')

    if (href !== current || node.type === 'hardBreak') {
      flush()
      current = href
    }

    if (node.type === 'hardBreak') {
      parts.push('\n')
    } else {
      buffer += node.text || ''
    }
  }

  flush()

  return parts.join('')
}

interface ProjectedLine {
  text: string
  block?: number
  part?: number
  table?: boolean
}

function join(groups: ProjectedLine[][], gap: boolean): ProjectedLine[] {
  const lines: ProjectedLine[] = []

  for (const group of groups) {
    if (!group.length || (group.length === 1 && !group[0].text)) {continue}

    if (gap && lines.length) {lines.push({ text: '' })}

    for (const line of group) {lines.push(line)}
  }

  return lines
}

// Keep line ownership through the same transformations used by the publication preview.
// Synthetic separators and list prefixes never count as editor characters.
export function projectedRows(document: JSONContent) {
  const assets: string[] = []
  const pending: string[] = []
  let ordinal = 0

  function block(node: JSONContent): ProjectedLine[] {
    const children = node.content || []
    const kind = node.type

    if (kind === 'paragraph' || kind === 'heading' || kind === 'codeBlock') {
      const index = ordinal++

      return inline(children).split('\n').map((text, part) => ({ text, block: index, part }))
    }

    if (kind === 'horizontalRule') {return [{ text: '——', block: ordinal++ }]}

    if (kind === 'image') {
      if (node.attrs?.assetId) {assets.push(node.attrs.assetId)}
      else {pending.push('未导入图片')}

      return []
    }

    if (kind === 'uploadPlaceholder') {
      pending.push(node.attrs?.name || '未上传图片')

      return []
    }

    const groups = children.map(block)

    if (kind === 'table') {return groups.flat()}

    if (kind === 'bulletList' || kind === 'orderedList') {
      return groups.flatMap((group, index) => {
        const prefix = kind === 'orderedList' ? `${(node.attrs?.start || 1) + index}. ` : '• '
        const lines = group.length ? group : [{ text: '' }]

        return lines.map((line, i) => ({ ...line, text: (i ? ' '.repeat(prefix.length) : prefix) + line.text }))
      })
    }

    if (kind === 'tableRow') {
      const first = groups.flat().find(line => line.text && line.block !== undefined)
      const text = groups.map(cell => cell.map(line => line.text).join(' / ')).join(' | ')

      return [{ ...first, text, table: true }]
    }

    return join(groups, !['listItem', 'tableCell', 'tableHeader'].includes(kind || ''))
  }

  return { lines: block(document), assets, pending }
}

export function projection(document: JSONContent, cover = '') {
  const { lines, assets, pending } = projectedRows(document)
  const body = lines.map(line => line.text).join('\n')

  return {
    body,
    body_characters: Array.from(body).length,
    asset_ids: [...new Set([...(cover ? [cover] : []), ...assets])],
    pending_images: pending
  }
}
