import type { inspectLoginPage } from './login-page'
import type { inspectSiteLogin } from './site-login'

export interface ApprovedMedia {
  name: string
  data: string
}
export interface Edition {
  origin: string
  platform: string
  account_id: string
  title: string
  body: string
  video: string
  media: string[]
  formats?: string[]
  url?: string
}
export interface DocumentMark {
  url: string
  started: number
}
export interface PublicPost {
  id: string
  url: string
  title: string
  body: string
  media: string[]
  account: string
  counts: Record<string, number>
}
export interface PublicationStep {
  phase: 'leave' | 'locate' | 'fill' | 'validate' | 'commit' | 'read'
  edition: Edition
  until: number
  mark?: DocumentMark
  lengths?: { title: number; body: number }
  files?: ApprovedMedia[]
}
export interface PageResult {
  mark?: DocumentMark
  link?: string
  ready?: boolean
  post?: PublicPost
}

// Self-contained guest code. The renderer never transmits a permit or agent-provided script.
export async function publicationPage(
  step: PublicationStep,
  builtin: typeof inspectLoginPage,
  custom: typeof inspectSiteLogin
): Promise<PageResult> {
  const { phase, edition: e, mark } = step
  const here = { url: location.href, started: performance.timeOrigin }

  function fail(reason: string): never {
    throw Error(reason)
  }

  function shown(n: HTMLElement) {
    return (
      n.getClientRects().length > 0 &&
      !n.closest('[hidden],[inert],[aria-hidden=true]') &&
      (!n.checkVisibility || n.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }))
    )
  }

  const all = (base: ParentNode, selector: string) => [...base.querySelectorAll<HTMLElement>(selector)].filter(shown)
  const clean = (node: HTMLElement) => (node.innerText || node.textContent || '').trim()

  function unique(base: ParentNode, selector: string) {
    const rows = all(base, selector)

    if (rows.length !== 1) {
      fail('没有找到唯一的网页控件')
    }

    return rows[0]
  }

  function current() {
    if (
      location.protocol !== 'https:' ||
      location.origin !== e.origin ||
      location.href !== here.url ||
      (mark && (here.url !== mark.url || here.started !== mark.started)) ||
      !Number.isFinite(step.until) ||
      Date.now() >= step.until
    ) {
      fail('网页地址、文档或许可已变化')
    }

    if (
      all(
        document,
        '[role=dialog],dialog,input[type=password],[autocomplete=one-time-code],[data-private],[data-captcha],iframe[title*=captcha i]'
      ).length ||
      /\/(?:chat|messages|inbox|login|payment|checkout)(?:\/|$)/i.test(location.pathname)
    ) {
      fail('请先处理敏感页面或弹窗')
    }
  }

  async function authorize() {
    current()
    const login = e.platform.startsWith('manual-') ? await custom(e.origin, e.platform) : builtin(e.platform)

    if (
      login.state !== 'logged_in' ||
      !e.account_id ||
      login.account_id !== e.account_id ||
      e.account_id.startsWith('web-')
    ) {
      fail('本人账号不符')
    }

    current()
  }

  function originalText(box: HTMLElement) {
    if (box instanceof HTMLTextAreaElement || box instanceof HTMLInputElement) {
      return box.value
    }

    if ([...box.childNodes].every(n => n.nodeType === Node.TEXT_NODE)) {
      return box.textContent || ''
    }

    const paragraphs = [...box.childNodes]

    if (!paragraphs.every(n => n instanceof HTMLParagraphElement && !n.querySelector(':not(br)'))) {
      fail('正文排版已变化')
    }

    return paragraphs.map(n => n.textContent).join('\n')
  }

  function matches(node: HTMLElement, pattern: RegExp) {
    const names = ['aria-label', 'placeholder', 'data-placeholder']
      .map(key => node.getAttribute(key)?.trim())
      .filter(Boolean)

    return names.length > 0 && names.every(v => pattern.test(v!))
  }

  function fields() {
    current()

    const root = unique(
      document,
      'main form,[role=main] form,main [data-post-editor]:not(form),[role=main] [data-post-editor]:not(form)'
    )

    if (
      root.matches('[target],[formaction]') ||
      root.querySelector('iframe,[data-private],input[type=password]') ||
      (root instanceof HTMLFormElement && new URL(root.action).origin !== e.origin)
    ) {
      fail('编辑器归属不明确')
    }

    const heading = unique(document, 'main h1,[role=main] h1')

    if (
      !/^(?:新建文章|写文章|发布文章|发布作品|发布图文|发布视频|写微博|新建图文|创建作品|创作中心)$/.test(
        clean(heading)
      )
    ) {
      fail('请打开新建作品页')
    }

    const { title, body } = textFields(root)
    const file = mediaField(root)
    const buttons = all(root, 'button').filter(n => /^(发布|确认发布|立即发布|发布作品|发表)$/.test(clean(n)))

    if (buttons.length !== 1 || buttons[0].matches('[form],[formaction],[formtarget]')) {
      fail('没有唯一发布按钮')
    }

    return { root, title, body, file, button: buttons[0] }
  }

  function textFields(root: HTMLElement) {
    const controls = all(
      root,
      'input:not([type=hidden],[type=file],[type=submit],[type=button]),textarea,[contenteditable]:not([contenteditable=false])'
    )

    if (controls.length !== 2 || controls.some(n => n.matches(':disabled,[readonly],[aria-readonly=true],[form]'))) {
      fail('存在额外输入或不可编辑项')
    }

    const title = controls.find(n => n instanceof HTMLInputElement && n.type === 'text')
    const body = controls.find(n => n !== title)

    if (
      !(title instanceof HTMLInputElement) ||
      !matches(title, /^(?:请输入)?(?:文章|作品|视频)?标题$|^title$/i) ||
      !body ||
      !(
        body instanceof HTMLTextAreaElement ||
        body.matches('div[contenteditable=true],div[contenteditable=plaintext-only]')
      ) ||
      !matches(body, /^(?:请输入)?(?:文章正文|正文|内容|作品描述|视频描述)$|^(?:body|content)$/i)
    ) {
      fail('标题或正文用途不明')
    }

    if (
      (title.maxLength >= 0 && title.maxLength < (step.lengths?.title ?? e.title.length)) ||
      (body instanceof HTMLTextAreaElement &&
        body.maxLength >= 0 &&
        body.maxLength < (step.lengths?.body ?? e.body.length))
    ) {
      fail('稿件超过网页长度上限')
    }

    return { title, body }
  }

  function acceptsMedia(input: HTMLInputElement) {
    const acceptable = new Set(
      input.accept
        .toLowerCase()
        .split(',')
        .map(v => v.trim())
    )

    const family = e.video ? 'video' : 'image'

    if (acceptable.has(family + '/*')) {return true}
    const suffixes = e.formats ?? []

    return (
      suffixes.length === e.media.length &&
      suffixes.every(ext => {
        const mime = ext === 'jpg' ? 'jpeg' : ext

        return acceptable.has('.' + ext) || acceptable.has(family + '/' + mime)
      })
    )
  }

  function mediaField(root: HTMLElement) {
    const files = [...root.querySelectorAll<HTMLInputElement>('input[type=file]')]

    if (files.length > 1 || (e.media.length && !files.length)) {
      fail('无法确认上传入口')
    }

    const file = files[0]

    if (
      file &&
      (file.disabled ||
        file.hasAttribute('form') ||
        file.hasAttribute('webkitdirectory') ||
        (e.media.length > 1 && !file.multiple) ||
        (e.media.length && !acceptsMedia(file)))
    ) {
      fail('上传类型或数量不匹配')
    }

    return file
  }

  function empty(f: ReturnType<typeof fields>) {
    if (
      f.title.value ||
      originalText(f.body) ||
      f.file?.files?.length ||
      f.root.querySelector('[data-media-id],img:not([role=presentation]),video,[data-media-sha256]')
    ) {
      fail('编辑器已有文字或素材')
    }
  }

  function unchanged(f: ReturnType<typeof fields>) {
    const next = fields()

    if (
      f.root !== next.root ||
      f.title !== next.title ||
      f.body !== next.body ||
      f.file !== next.file ||
      f.button !== next.button
    ) {
      fail('编辑器重绘，已停止填写')
    }
  }

  async function hash(file: Blob) {
    const bytes = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())

    return Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2, '0')).join('')
  }

  async function media() {
    const transfer = new DataTransfer()

    if (step.files?.length !== e.media.length) {
      fail('请核对素材数量')
    }

    for (const [i, item] of step.files.entries()) {
      const ext = item.name.split('.').at(-1)?.toLowerCase()

      const mime = (
        { jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', webp: 'image/webp', mp4: 'video/mp4' } as Record<
          string,
          string
        >
      )[ext || '']

      if (!mime || Boolean(e.video) !== (mime === 'video/mp4')) {
        fail('素材类型不匹配')
      }

      const binary = atob(item.data)
      const bytes = new Uint8Array(binary.length)

      for (let j = 0; j < bytes.length; j++) {
        bytes[j] = binary.charCodeAt(j)
      }

      const file = new File([bytes], 'media-' + (i + 1) + '.' + ext, { type: mime })

      if ((await hash(file)) !== e.media[i]) {
        fail('素材与批准版本不同')
      }

      transfer.items.add(file)
    }

    return transfer
  }

  function fillBody(box: HTMLElement) {
    if (box instanceof HTMLTextAreaElement) {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(box, e.body)
    } else if (box.contentEditable === 'plaintext-only') {
      box.textContent = e.body
    } else {
      box.replaceChildren(
        ...e.body.split('\n').map(line => {
          const p = document.createElement('p')

          if (line) {
            p.textContent = line
          } else {
            p.append(document.createElement('br'))
          }

          return p
        })
      )
    }

    box.dispatchEvent(new Event('input', { bubbles: true }))
  }

  async function fill(f: ReturnType<typeof fields>) {
    empty(f)
    const transfer = await media()
    await authorize()
    unchanged(f)
    empty(f)
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(f.title, e.title)
    f.title.dispatchEvent(new Event('input', { bubbles: true }))
    await authorize()
    unchanged(f)

    if (originalText(f.body) || f.title.value !== e.title || f.file?.files?.length) {
      fail('标题填写后网页已变化')
    }

    fillBody(f.body)
    await authorize()
    unchanged(f)

    if (f.title.value !== e.title || originalText(f.body) !== e.body || f.file?.files?.length) {
      fail('正文填写后网页已变化')
    }

    if (e.media.length) {
      f.file.files = transfer.files
      f.file.dispatchEvent(new Event('change', { bubbles: true }))
    }
  }

  async function ready(f: ReturnType<typeof fields>) {
    const files = [...(f.file?.files || [])]

    if (files.length !== e.media.length) {
      fail('上传文件数不匹配')
    }

    const ids = await Promise.all(files.map(hash))
    await authorize()
    unchanged(f)

    if (
      f.title.value !== e.title ||
      originalText(f.body) !== e.body ||
      ids.some((v, i) => v !== e.media[i] || files[i] !== f.file.files?.[i]) ||
      (f.file?.files?.length || 0) !== ids.length
    ) {
      fail('网页内容与批准版本不符')
    }

    return (
      !f.button.matches(':disabled,[aria-disabled=true]') &&
      !all(f.root, '[aria-busy=true],progress,[role=progressbar],.uploading,.upload-error').length
    )
  }

  function postAuthor(card: HTMLElement) {
    const authors = all(card, 'a[rel=author]') as HTMLAnchorElement[]

    if (authors.length > 1) {
      return ''
    }

    const author = authors[0]

    const path =
      author && author.origin === e.origin
        ? author.pathname.match(/^\/(?:u|user|users|profile|people|member|space)\/([\w.-]+)\/?$/)?.[1]
        : undefined

    if (path && card.dataset.authorId && card.dataset.authorId !== path) {
      return ''
    }

    return card.dataset.authorId || path
  }

  async function mediaProof(node: HTMLElement) {
    const advertised = node.dataset.mediaSha256 || ''
    const src = node instanceof HTMLImageElement || node instanceof HTMLVideoElement ? node.currentSrc || node.src : ''

    if (src.startsWith('blob:') && new URL(src).origin === e.origin) {
      const blob = await (await fetch(src)).blob()

      if (!blob.size || blob.size > 20 * 1024 * 1024) {
        return ''
      }

      const actual = await hash(blob)

      if (advertised && actual !== advertised) {
        return ''
      }

      return actual
    }

    return advertised
  }

  function postAddress(card: HTMLElement) {
    const links = all(card, 'a[rel=bookmark]') as HTMLAnchorElement[]

    if (links.length > 1) {
      return null
    }

    const url = links.length === 1 ? links[0].href : here.url

    const id =
      card.dataset.postId ||
      card.dataset.publicationId ||
      new URL(url).pathname.match(/^\/(?:p|article|post|posts|video|status)\/([\w-]+)\/?$/)?.[1]

    if (
      !id ||
      new URL(url).origin !== e.origin ||
      !new URL(url).pathname.split('/').includes(id) ||
      (e.url && url !== e.url)
    ) {
      return null
    }

    return { id, url }
  }

  function requireEmptyPage() {
    const editing = all(
      document,
      'textarea,[contenteditable=true],[contenteditable=plaintext-only],input:not([type=hidden],[type=button],[type=checkbox],[type=radio],[type=search],[type=submit])'
    )

    if (
      editing.some(node => originalText(node).trim()) ||
      [...document.querySelectorAll<HTMLInputElement>('input[type=file]')].some(node => node.files?.length)
    ) {
      fail('当前网页有未完成的输入，请先手动处理')
    }
  }

  function publicCounts(card: HTMLElement) {
    const counts: Record<string, number> = {}

    for (const key of ['views', 'likes', 'comments', 'shares', 'favorites']) {
      const values = all(card, '[data-metric="' + key + '"]')

      if (values.length === 1 && /^\d{1,12}$/.test(clean(values[0]))) {
        counts[key] = Number(clean(values[0]))
      }
    }

    return counts
  }

  async function read() {
    const cards = all(document, 'article').filter(
      n =>
        postAuthor(n) === e.account_id &&
        !n.closest('[data-draft],[data-private],[data-pending],form,[contenteditable=true]')
    )

    const posts: PublicPost[] = []

    for (const card of cards) {
      const address = postAddress(card)

      if (!address) {
        continue
      }

      const { id, url } = address
      const titles = all(card, 'h1,[data-post-title]')
      const bodies = all(card, '[data-post-body],.article-content,.post-content,[itemprop=articleBody]')

      if (titles.length !== 1 || bodies.length !== 1 || clean(titles[0]) !== e.title) {
        continue
      }

      const [title] = titles
      const [body] = bodies
      const files = all(card, 'img:not(.avatar),video,[data-media-sha256]')

      if (files.length !== e.media.length) {
        continue
      }

      const fingerprints = files.map(file => [file.getAttribute('src'), file.dataset.mediaSha256])
      const actual = await Promise.all(files.map(mediaProof))
      await authorize()

      if (
        !card.isConnected ||
        postAddress(card)?.url !== url ||
        postAddress(card)?.id !== id ||
        postAuthor(card) !== e.account_id ||
        !title.isConnected ||
        !body.isConnected ||
        files.some(
          (file, i) =>
            !card.contains(file) ||
            fingerprints[i][0] !== file.getAttribute('src') ||
            fingerprints[i][1] !== file.dataset.mediaSha256
        )
      ) {
        fail('公开作品核对期间网页已改变')
      }

      if (clean(title) !== e.title || clean(body) !== e.body || JSON.stringify(actual) !== JSON.stringify(e.media)) {
        continue
      }

      const counts = publicCounts(card)
      posts.push({ id, url, title: clean(title), body: clean(body), media: actual, account: e.account_id, counts })
    }

    if (posts.length > 1) {
      fail('发现多个相同作品，需人工核对')
    }

    return { post: posts[0] }
  }

  await authorize()

  if (phase === 'read') {
    return read()
  }

  if (phase === 'leave' || phase === 'locate') {
    requireEmptyPage()

    if (phase === 'leave') {
      return {}
    }
  }

  if (phase === 'locate' && !all(document, 'main form,[role=main] form,[data-post-editor]').length) {
    const entries = all(document, 'nav a[href],header a[href],main a[href]').filter(el =>
      /^(新建文章|写文章|新建图文|发布作品|发布视频|发布图文)$/.test(clean(el))
    ) as HTMLAnchorElement[]

    if (
      entries.length !== 1 ||
      entries[0].origin !== e.origin ||
      entries[0].search ||
      entries[0].hash ||
      entries[0].hasAttribute('download')
    ) {
      fail('请先打开本站的空白新建作品页')
    }

    return { link: entries[0].href }
  }

  const f = fields()

  if (phase === 'locate') {
    empty(f)

    return { mark: here }
  }

  if (!mark) {
    fail('缺少原编辑器凭据')
  }

  if (phase === 'fill') {
    await fill(f)

    return {}
  }

  const ok = await ready(f)

  if (phase === 'validate') {
    return { ready: ok }
  }

  if (!ok || phase !== 'commit') {
    fail('页面未就绪')
  }

  f.button.scrollIntoView({ block: 'nearest' })
  const rect = f.button.getBoundingClientRect()
  const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)

  if (!hit || !f.button.contains(hit)) {
    fail('发布按钮被遮挡')
  }

  current()
  f.button.click()

  return {}
}
