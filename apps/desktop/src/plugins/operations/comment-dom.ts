/** Self-contained: injected into the guest alongside the page/readiness functions. */
export function xhsCommentDom(payload: Record<string, any>) {
  const text = (element: Element) => (element.textContent || '').trim()

  const visible = (element: HTMLElement) => {
    const rect = element.getBoundingClientRect()

    return !element.closest('[hidden],[aria-hidden="true"]') && rect.bottom >= 0 && rect.right >= 0 &&
      Boolean(element.offsetWidth || element.offsetHeight || element.getClientRects().length)
  }

  const all = (selector: string, root: ParentNode = document) => Array.from(root.querySelectorAll<HTMLElement>(selector)).filter(visible)

  const oneReason = (elements: Element[], label: string) => elements.length === 1 ? '' : elements.length === 0
    ? `${label}未出现，页面可能仍在加载` : `${label}匹配到多个（${elements.length}）元素，等待人工处理`

  const matchesNote = () => location.origin === 'https://www.xiaohongshu.com' &&
    typeof payload.target === 'string' && /^note:[A-Za-z0-9_-]{1,80}$/.test(payload.target) &&
    /^\/(explore|search_result)\/[^/]+\/?$/.test(location.pathname) && location.pathname.split('/').filter(Boolean).at(-1) === payload.target.slice(5)

  const unavailable = (element: HTMLElement) => element.matches(':disabled,[readonly],[aria-disabled="true"],[aria-readonly="true"],.disabled,.is-disabled') ||
    !!element.closest('[inert],[aria-disabled="true"]')

  const details = () => {
    const roots = all('#noteContainer,.note-container,.note-detail,.interaction-container')
      .filter(root => all('#detail-desc,.desc,#detail-title,.note-slider-img,.swiper-slide img', root)
        .some(node => !node.closest('.comment-item,[data-comment-id]')))

    // Nested wrappers describe the same detail, but separate visible notes remain ambiguous.
    return roots.filter(root => !roots.some(other => other !== root && root.contains(other)))
  }

  const entrySelector = '.undertake-comment .inner-when-not-active,.interactions .input-box .inner-when-not-active'
  const outsideReply = (node: HTMLElement) => !node.closest('.comment-item,[data-comment-id]')

  const locate = (opening = false) => {
    const roots = details()
    const root = roots[0]
    let reason = matchesNote() ? oneReason(roots, '目标笔记详情区域') : '当前笔记与目标不一致'

    if (reason) { return { reason, root } }

    if (payload.comment_context && !sameNote(root)) {
      return { reason: '目标笔记内容或评论状态已变化', root, changed: true }
    }

    const editors = all('textarea.comment-input,input.comment-input,[contenteditable="true"],textarea[placeholder*="评论"],textarea[placeholder*="说点什么"],input[placeholder*="评论"]', root)
      .filter(editor => !!editor.closest('.undertake-comment,.interactions,.interaction-container') && outsideReply(editor) && displayed(editor))

    if (opening && editors.length <= 1) {
      const placeholders = all(entrySelector, root).filter(node => outsideReply(node) && displayed(node))

      if (placeholders.length) {
        return { root, trigger: placeholders[0], reason: oneReason(placeholders, '主动评论入口') }
      }
    }

    const editor = editors[0]
    reason = oneReason(editors, '主动评论输入框')

    if (reason) { return { reason, root } }
    const area = editor.closest<HTMLElement>('.undertake-comment,.interactions,.interaction-container')!

    if (unavailable(editor)) { reason = '主动评论输入框暂不可编辑' }

    return { reason, root, editor, area }
  }

  const value = (editor: HTMLElement) => editor instanceof HTMLInputElement || editor instanceof HTMLTextAreaElement
    ? editor.value : editor.innerText ?? editor.textContent ?? ''

  const sendLabel = (label: string) => /^(发送|发布评论|发表评论)$/.test(label)

  const displayed = (element: HTMLElement) => {
    for (let node: HTMLElement | null = element; node; node = node.parentElement) {
      const style = getComputedStyle(node)

      if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {return false}
    }

    return true
  }

  const controlsIn = (area: HTMLElement, cancel = false) => {
    const selector = cancel ? '.cancel,button,[role="button"]' : '.submit,button,[role="button"],a'
    const matches = cancel ? (label: string) => label === '取消' : sendLabel

    const candidates = all(selector + ',span', area)
      .filter(element => outsideReply(element) && !element.closest('[contenteditable="true"]') &&
        (matches(text(element)) || matches(element.getAttribute('aria-label')?.trim() || '')))

    // A nested label and its button are one control. A second link or a bare
    // caption next to a button is not evidence of a single send action.
    return [...new Set(candidates.map(element => {
      const owner = element.closest<HTMLElement>(selector)

      if (owner && area.contains(owner)) {return owner}
      const children = all(selector, element)

      return children.length === 1 ? children[0] : element
    }))]
  }

  const controlShape = (editor: HTMLElement, area: HTMLElement, button: HTMLElement) => {
    const caption = text(button)
    const label = button.getAttribute('aria-label')?.trim() || ''
    const role = button.getAttribute('role') || ''

    if (!button.matches('.submit,button,[role="button"]') || (role && role !== 'button') ||
      button.closest('a,form,[form],[formaction],.comment-item,[data-comment-id]') ||
      button.matches('[type]:not([type="button"])') ||
      button.querySelector('button,a,[role="button"],.submit')) {
      return { reason: '主动评论发送控件的类型或层级无法确认' }
    }

    if ((!sendLabel(caption) && !sendLabel(label)) || (caption && !sendLabel(caption)) || (label && !sendLabel(label))) {
      return { reason: '主动评论发送控件的文字或标签不符合预期' }
    }

    const shape = [editor.tagName, area.classList.contains('undertake-comment'), button.tagName,
      button.classList.contains('submit'), role, caption, label].join('|')

    if (!displayed(button) || !displayed(editor)) {
      return { reason: '主动评论输入框或发送控件不可见', hiddenShape: shape }
    }

    return { layout: shape }
  }

  const entryPoint = () => {
    const found = locate(true)

    if (found.reason) { return { reason: found.reason, changed: found.changed } }

    if (!found.trigger && found.area && expanded(found.area)) {
      return { checkOnly: true }
    }

    const entry = found.trigger || found.editor!
    const rect = entry.getBoundingClientRect()
    const x = rect.left + rect.width / 2
    const y = rect.top + rect.height / 2
    const hit = document.elementFromPoint(x, y)

    if (!hit || !entry.contains(hit) || unavailable(entry) || !outsideReply(entry) ||
      hit.closest('a,button,.submit,.cancel,[role="button"],[role="link"],[formaction],input[type="submit"]')) {
      return { reason: '评论入口被遮挡或点击位置不安全' }
    }

    return { x, y }
  }

  const expanded = (area: HTMLElement) => {
    const cancels = controlsIn(area, true).filter(displayed)

    return cancels.length === 1 && !all('.inner-when-not-active', area).some(displayed)
  }

  const editable = () => {
    const found = locate()

    if (found.reason) { return found }
    const { area, editor } = found
    const buttons = controlsIn(area!)

    if (!expanded(area!) || buttons.length !== 1 || !displayed(buttons[0])) {
      return { ...found, reason: '评论框尚未展开，等待显示发送和取消' }
    }

    const shape = controlShape(editor!, area!, buttons[0])

    if (!shape.layout) { return { ...found, reason: shape.reason, drift: true } }

    if (value(editor!).trim() || editor!.querySelector('img,[contenteditable="false"]')) {
      return { ...found, reason: '评论框已有草稿，未覆盖', draft: true }
    }

    return found
  }

  const submission = () => {
    const located = locate()

    if (located.reason) { return { ...located, submit: undefined, layout: '', drift: false, hiddenShape: undefined } }

    const controls = controlsIn(located.area!)
    const submit = controls[0]
    const shape = controls.length === 1 ? controlShape(located.editor!, located.area!, submit) : undefined
    const layout = shape?.layout || ''
    const drift = controls.length > 0 && !layout

    const textMatches = value(located.editor!) === payload.text

    const reason = !expanded(located.area!) ? '评论框已收起'
      : !textMatches ? '主动评论发送前文本核对不一致'
      : oneReason(controls, '主动评论发送控件') || shape?.reason || (unavailable(submit) ? '主动评论发送控件暂不可用' : '')

    return { ...located, reason, submit, layout, drift, hiddenShape: textMatches ? shape?.hiddenShape : undefined }
  }

  const comments = (root: HTMLElement) => {
    const rows = all('.comment-item,[data-comment-id]', root)

    return rows.filter(row => !rows.some(other => other !== row && row.contains(other)) &&
      (rowId(row) || !row.querySelector('textarea,[contenteditable="true"]') || row.querySelector('.comment-content,.content')))
  }

  const rowId = (row: HTMLElement) => row.dataset.commentId || row.id

  const readNote = (root: HTMLElement) => {
    const note = root.closest<HTMLElement>('#noteContainer,.note-container,.note-detail') || root

    const field = (selector: string) => {
      const node = all(selector, note).find(element => !element.closest('.comment-item,[data-comment-id],.undertake-comment'))

      return node ? (node.innerText || text(node)).trim() : ''
    }

    const pictures = Array.from(note.querySelectorAll<HTMLImageElement>('.swiper-slide img,img.note-slider-img'))
      .filter(img => !img.closest('.comment-item,[data-comment-id],[hidden]'))
      .map(img => img.currentSrc || img.src).filter(src => {
        if (!src.startsWith('https://') || src.length > 4000) { return false }
        const url = new URL(src)

        return !url.username && !url.password && !url.port && url.hostname.endsWith('.xhscdn.com')
      })

    const rows = comments(root)

    const own = rows.some(row => ownAuthor(row, true))

    return { target: payload.target, account_id: payload.account_id, title: field('#detail-title,.title').slice(0, 300),
      body: field('#detail-desc,.desc').slice(0, 8000), images: [...new Set(pictures)].slice(0, 3), already_commented: own,
      comments: rows.map(row => all('.comment-content,.content', row)[0]).filter(Boolean).map(text).filter(Boolean) }
  }

  const sameNote = (root: HTMLElement) => {
    const expected = payload.comment_context
    const current = readNote(root)

    return !current.already_commented && !current.comments.includes(payload.text?.trim()) &&
      current.title === expected.title && current.body === expected.body &&
      JSON.stringify(current.images) === JSON.stringify(expected.images)
  }

  const read = () => {
    const roots = details()

    if (!matchesNote() || roots.length !== 1) { return { ready: false } }
    const result = readNote(roots[0])

    // The local pre-submit comparison needs every visible text. Only the
    // bounded sample may leave this page for the model.
    return { ...result, comments: result.comments.slice(0, 10).map(value => value.slice(0, 300)),
      ready: !!(result.title || result.body || result.images.length) }
  }

  const authorLinks = (row: HTMLElement) => all('a[href*="/user/profile/"]', row)
    .filter(link => !link.closest('.content,.comment-content'))

  const currentProfile = (link: HTMLElement) => {
    const url = new URL(link.getAttribute('href')!, location.href)

    return url.origin === location.origin && url.pathname.replace(/\/$/, '') === `/user/profile/${payload.account_id}`
  }

  const authorInfo = (root: HTMLElement, avatarSelector: string) => {
    const outsideBody = (node: HTMLElement) => !node.closest('.content,.comment-content')
    const image = all(avatarSelector, root).find(outsideBody) as HTMLImageElement | undefined
    const name = all('.nickname,.user-name,.username,.name', root).find(outsideBody)

    return { avatar: image?.currentSrc || image?.src, name: name && text(name) }
  }

  const ownAuthor = (row: HTMLElement, beforeSending = false) => {
    const links = authorLinks(row)

    // 发送前只要可能已评就跳过。发送后头像和昵称的主页链接必须指向同一账号。
    if (links.length) { return beforeSending ? links.some(currentProfile) : links.every(currentProfile) }

    const author = authorInfo(row, 'img.avatar,.avatar img,.author img')

    if (!author.avatar || !author.name || author.name === '我') { return false }

    return all('nav a[href*="/user/profile/"],aside a[href*="/user/profile/"],.side-bar a[href*="/user/profile/"],a.user.side-bar-component')
      .filter(currentProfile).some(link => {
        const self = authorInfo(link, 'img')

        return self.avatar === author.avatar && self.name === author.name
      })
  }

  const ownText = (row: HTMLElement) => {
    const bodies = all('.comment-content,.content', row).filter(element =>
      !element.closest('[contenteditable="true"],.undertake-comment,.interactions'))

    const contents = bodies.filter(node => !bodies.some(other => other !== node && other.contains(node)))

    return contents.length === 1 && text(contents[0]) === payload.text && ownAuthor(row)
  }

  const identifiers = (rows: HTMLElement[]) => {
    const ids = rows.map(rowId)

    if (ids.length > 200 || new Set(ids).size !== ids.length || ids.some(id => !/^[A-Za-z0-9_-]{1,80}$/.test(id))) {
      return null
    }

    return ids
  }

  const ready = (phase: string) => {
    if (phase === 'comment-submit') {
      const result = submission()

      return { ready: !result.reason, reason: result.reason, comment_drift: result.drift, comment_layout: result.layout,
        comment_hidden_shape: result.hiddenShape, comment_changed: !!result.changed }
    }

    const result = phase === 'comment-editor' ? editable() : locate(true)

    return { ready: !result.reason, reason: result.reason,
      comment_drift: 'drift' in result && result.drift, comment_draft: 'draft' in result && result.draft,
      comment_changed: !!payload.comment_context && (!matchesNote() || !result.root || !!result.changed) }
  }

  const prepare = (setText: (element: HTMLElement, value: string) => void) => {
    let found = editable()

    if (found.reason) { throw new Error(found.reason) }

    // Some pages mount a new, unfocused editor after the opening animation.
    if (document.activeElement !== found.editor) {
      found.editor!.focus()
      found = editable()

      if (found.reason) { throw new Error(found.reason) }
    }

    // Snapshot before filling, so the draft can never count as a newly posted comment.
    const before = identifiers(comments(found.root!))

    if (!before) {throw new Error('无法确认已有评论编号，请人工核对')}
    const editor = found.editor!

    if (editor instanceof HTMLInputElement || editor instanceof HTMLTextAreaElement) {
      setText(editor, payload.text)
    } else {
      // The comment editor can itself be a paragraph. Insert plain text, never post-body markup.
      editor.textContent = payload.text
      editor.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: payload.text }))
    }

    return { ready: true, comment_baseline: { target: payload.target, ids: before } }
  }

  const commit = () => {
    const found = submission()

    if (payload.comment_layout && payload.comment_layout !== found.layout) {
      return { comment_drift: true }
    }

    if (found.reason) { throw new Error(found.reason) }
    const current = identifiers(comments(found.root!))
    const before = payload.comment_baseline

    if (!current || before?.target !== payload.target || !Array.isArray(before.ids) ||
      current.length !== before.ids.length || current.some(id => !before.ids.includes(id))) {
      throw new Error('评论列表已变化，请人工核对')
    }

    found.submit!.click()

    return { state: 'submitted' }
  }

  const result = () => {
    const baseline = payload.comment_baseline
    const roots = details()

    const valid = matchesNote() && roots.length === 1 && baseline?.target === payload.target &&
      Array.isArray(baseline.ids) && typeof payload.account_id === 'string' && !!payload.account_id

    if (!valid) { return { state: 'unknown', evidence: '未定位到本次评论的原帖或账号' } }
    const matched = comments(roots[0]).filter(ownText)

    if (!matched.length) {
      return { state: 'unknown', evidence: '原帖下未找到当前账号发表的相同内容' }
    }

    const note = payload.target.slice(5)
    const numbers = matched.map(rowId).filter(id => /^[A-Za-z0-9_-]{1,80}$/.test(id))
    const ids = numbers.filter(id => !baseline.ids.includes(id))

    // Never remove a known old number to manufacture an ID-less success.
    if (!ids.length && numbers.length) {
      return { state: 'unknown', evidence: '只核对到发送前已有的同文评论，请人工核对，勿重复发送',
        preexisting_comment: { note_id: note, account_id: payload.account_id, comment_id: numbers[0] } }
    }

    if (ids.length !== 1 && baseline.preexisting_id) {
      return { state: 'unknown', evidence: '此前见过同文旧评论，尚未核对到唯一的新编号，请手动核对' }
    }

    return { state: 'confirmed', evidence: '原帖评论的账号和正文均一致', matched_text: payload.text,
      ...(ids.length === 1 ? { comment_id: ids[0] } : {}),
      note_id: note, account_id: payload.account_id, url: location.origin + '/explore/' + note }
  }

  return { read, ready, entryPoint, prepare, commit, result }
}
