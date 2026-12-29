import { Unzip, UnzipInflate } from 'fflate'

export interface ExampleDraft {
  title: string
  body: string
  scene: string
}

export const accept = '.txt,.md,.markdown,.docx'
export const maxBatch = 20
const maxXml = 4 * 1024 * 1024

function decode(bytes: Uint8Array) {
  const bom =
    bytes[0] === 255 && bytes[1] === 254 ? 'utf-16le' : bytes[0] === 254 && bytes[1] === 255 ? 'utf-16be' : 'utf-8'

  try {
    return new TextDecoder(bom, { fatal: true }).decode(bytes)
  } catch {
    return new TextDecoder('gb18030', { fatal: true }).decode(bytes)
  }
}

// Stream only the main document. Embedded media, document relationships and links are not opened.
function wordText(bytes: Uint8Array) {
  const parts: Uint8Array[] = []

  let size = 0,
    done = false,
    found = false

  const archive = new Unzip(file => {
    if (file.name !== 'word/document.xml') {return}

    if (found || (file.originalSize ?? 0) > maxXml) {throw Error('文档过大或结构异常')}
    found = true

    file.ondata = (error, chunk, final) => {
      if (error) {throw error}
      size += chunk.length

      if (size > maxXml) {throw Error('文档内容过大')}
      parts.push(chunk)
      done = final
    }

    file.start()
  })

  archive.register(UnzipInflate)

  for (let i = 0; i < bytes.length && !done; i += 4096) {
    archive.push(bytes.subarray(i, i + 4096), i + 4096 >= bytes.length)
  }

  if (!done) {throw Error('无法读取 Word 正文')}
  const xml = new Uint8Array(size)
  let offset = 0

  for (const chunk of parts) {
    xml.set(chunk, offset)
    offset += chunk.length
  }

  const raw = decode(xml)

  if (/<!DOCTYPE|<!ENTITY/i.test(raw)) {throw Error('文档包含不支持的内容')}
  const doc = new DOMParser().parseFromString(raw, 'application/xml')

  if (doc.querySelector('parsererror')) {throw Error('Word 正文格式错误')}

  const lines = [...doc.getElementsByTagNameNS('*', 'p')].map(p =>
    [...p.getElementsByTagNameNS('*', 't')].map(t => t.textContent).join('')
  )

  return lines.join('\n')
}

export function parseExample(filename: string, bytes: Uint8Array, scene: string): ExampleDraft {
  const ext = filename.split('.').pop()?.toLowerCase()

  if (!['txt', 'md', 'markdown', 'docx'].includes(ext || '')) {throw Error('请使用 TXT、Markdown 或 DOCX 文件')}
  let raw: string

  try {
    raw = ext === 'docx' ? wordText(bytes) : decode(bytes)
  } catch {
    throw Error('无法读取正文，请检查文件或直接粘贴文字')
  }

  const text = raw.replace(/\r\n?/g, '\n').trim()

  if (!text || text.includes('\0')) {throw Error('没有可用的正文')}
  const heading = ext === 'md' || ext === 'markdown' ? text.match(/^#\s+([^\n]+)\n+/) : null

  return {
    title: heading ? heading[1].trim() : filename.replace(/\.[^.]*$/, '').slice(0, 200),
    body: heading ? text.slice(heading[0].length).trim() : text,
    scene
  }
}

export async function readFiles(files: File[], scene: string) {
  const entries: ExampleDraft[] = []
  const errors: string[] = []

  if (files.length > maxBatch) {return { entries, errors: ['一次最多选择 20 个文件，请分批添加。'] }}

  for (const file of files) {
    try {
      if (file.size > 8 * 1024 * 1024) {throw Error('文件超过 8 MB')}
      entries.push(parseExample(file.name, new Uint8Array(await file.arrayBuffer()), scene))
    } catch (error) {
      errors.push(file.name + ' · ' + (error instanceof Error ? error.message : '文件读取失败'))
    }
  }

  return { entries, errors }
}

export function titleOf(entry: ExampleDraft) {
  return entry.title.trim() || Array.from(entry.body.trim().split(/\r?\n/, 1)[0]).slice(0, 40).join('')
}

export function invalidEntry(entry: ExampleDraft) {
  if (!entry.body.trim()) {return '请先粘贴或拖入范文正文'}

  if (/^https?:\/\/\S+$/i.test(entry.body.trim())) {return '这里只收到链接，请先识别正文'}

  if (Array.from(entry.body.trim()).length > 10000) {return '每篇最多 10,000 字，请精简后再加入'}

  if (Array.from(titleOf(entry)).length > 200) {return '标题最多 200 字'}

  return ''
}
