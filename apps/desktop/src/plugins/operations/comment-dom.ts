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
      .filter(root => all('#detail-desc,.desc', root).length > 0)

    // Nested wrappers describe the same detail, but separate visible notes remain ambiguous.
    return roots.filter(root => !roots.some(other => other !== root && root.contains(other)))
  }

  const locate = () => {
    const roots = details()
    const root = roots[0]
    let reason = matchesNote() ? oneReason(roots, '目标笔记详情区域') : '当前笔记与目标不一致'

    if (reason) { return { reason, root } }

    const editors = all('textarea.comment-input,input.comment-input,[contenteditable="true"],textarea[placeholder*="评论"],textarea[placeholder*="说点什么"],input[placeholder*="评论"]', root)
      .filter(editor => !!editor.closest('.undertake-comment,.interactions,.interaction-container') && !editor.closest('.comment-item,[data-comment-id]'))

    const editor = editors[0]
    reason = oneReason(editors, '主动评论输入框')

    if (reason) { return { reason, root } }
    const area = editor.closest<HTMLElement>('.undertake-comment,.interactions,.interaction-container')!

    if (unavailable(editor)) { reason = '主动评论输入框暂不可编辑' }

    return { reason, root, editor, area }
  }

  const value = (editor: HTMLElement) => editor instanceof HTMLInputElement || editor instanceof HTMLTextAreaElement
    ? editor.value : editor.innerText

  const sendLabel = (label: string) => /^(发送|发布评论|发表评论)$/.test(label)

  const displayed = (element: HTMLElement) => {
    for (let node: HTMLElement | null = element; node; node = node.parentElement) {
      const style = getComputedStyle(node)

      if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {return false}
    }

    return true
  }

  const controlsIn = (area: HTMLElement) => {
    const selector = '.submit,button,[role="button"],a'

    const candidates = all(selector + ',span', area)
      .filter(element => sendLabel(text(element)) || sendLabel(element.getAttribute('aria-label')?.trim() || ''))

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

    if (!displayed(button) || !displayed(editor) || !button.matches('.submit,button,[role="button"]') || (role && role !== 'button') ||
      button.closest('a,form,[form],[formaction],.comment-item,[data-comment-id]') ||
      button.matches('[type]:not([type="button"])') ||
      button.querySelector('button,a,[role="button"],.submit') ||
      (!sendLabel(caption) && !sendLabel(label)) || (caption && !sendLabel(caption)) || (label && !sendLabel(label))) {
      return ''
    }

    return [editor.tagName, area.classList.contains('undertake-comment'), button.tagName,
      button.classList.contains('submit'), role, caption, label].join('|')
  }

  const submission = () => {
    const located = locate()

    if (located.reason) { return { ...located, submit: undefined, layout: '', drift: false } }

    const controls = controlsIn(located.area!)
    const submit = controls[0]
    const layout = controls.length === 1 ? controlShape(located.editor!, located.area!, submit) : ''
    const drift = controls.length > 0 && !layout

    const reason = value(located.editor!) !== payload.text ? '主动评论发送前文本核对不一致'
      : oneReason(controls, '主动评论发送控件') || (drift ? '主动评论发送控件已变化' :
        unavailable(submit) ? '主动评论发送控件暂不可用' : '')

    return { ...located, reason, submit, layout, drift }
  }

  const comments = (root: HTMLElement) => {
    const rows = all('.comment-item,[data-comment-id]', root)

    return rows.filter(row => !rows.some(other => other !== row && row.contains(other)) &&
      (rowId(row) || !row.querySelector('textarea,[contenteditable="true"]') || row.querySelector('.comment-content,.content')))
  }

  const rowId = (row: HTMLElement) => row.dataset.commentId || row.id

  const ownText = (row: HTMLElement) => {
    const contents = all('.comment-content,.content', row).filter(element =>
      !element.closest('[contenteditable="true"],.undertake-comment,.interactions'))

    const authors = all('a[href*="/user/profile/"]', row).filter(link => !link.closest('.content,.comment-content'))
      .map(link => new URL(link.getAttribute('href')!, location.href))

    return contents.length === 1 && text(contents[0]) === payload.text && authors.length === 1 &&
      authors[0].origin === location.origin && authors[0].pathname === `/user/profile/${payload.account_id}`
  }

  const identifiers = (rows: HTMLElement[]) => {
    const ids = rows.map(rowId)

    if (ids.length > 200 || new Set(ids).size !== ids.length || ids.some(id => !/^[A-Za-z0-9_-]{1,80}$/.test(id))) {
      return null
    }

    return ids
  }

  const ready = (submit = false) => {
    if (submit) {
      const result = submission()

      return { ready: !result.reason, reason: result.reason, comment_drift: result.drift, comment_layout: result.layout }
    }

    const result = locate()

    return { ready: !result.reason, reason: result.reason }
  }

  const prepare = (setText: (element: HTMLElement, value: string) => void) => {
    const found = locate()

    if (found.reason) { throw new Error(found.reason) }
    // Snapshot before filling, so the draft can never count as a newly posted comment.
    const before = identifiers(comments(found.root!))

    if (!before) {throw new Error('无法确认已有评论编号，请人工核对')}
    setText(found.editor!, payload.text)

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

    const rows = valid ? comments(roots[0]) : []
    const ids = identifiers(rows)
    const added = rows.filter(row => !baseline.ids.includes(rowId(row)) && ownText(row))

    if (!valid || !ids || added.length !== 1 || !baseline.ids.every((id: string) => ids.includes(id))) {
      return { state: 'unknown', evidence: '未核对到目标笔记下当前账号的唯一新评论' }
    }

    const note = payload.target.slice(5)
    const id = rowId(added[0])

    return { state: 'confirmed', evidence: `已核对目标笔记下当前账号的新评论：${id}`, comment_id: id,
      note_id: note, account_id: payload.account_id, url: location.origin + '/explore/' + note }
  }

  return { ready, prepare, commit, result }
}
