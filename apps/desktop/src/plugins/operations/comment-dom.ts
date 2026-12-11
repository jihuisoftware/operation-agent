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

  const matchesNote = () => typeof payload.target === 'string' && payload.target.startsWith('note:') &&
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

  const submission = () => {
    const located = locate()

    if (located.reason) { return { ...located, submit: undefined } }

    const candidates = all('.submit,button,[role="button"],a,span', located.area)
      .filter(element => /^(发送|发布评论|发表评论)$/.test(text(element)) || element.getAttribute('aria-label') === '发送')

    // Prefer the actionable wrapper over its text span; never discard two separate controls.
    const actionable = candidates.filter(element => element.matches('.submit,button,[role="button"]'))
    const pool = actionable.length ? actionable : candidates
    const controls = pool.filter(element => !pool.some(other => other !== element && other.contains(element)))
    const submit = controls[0]

    const reason = value(located.editor!) !== payload.text ? '主动评论发送前文本核对不一致'
      : oneReason(controls, '主动评论发送控件') || (unavailable(submit) ? '主动评论发送控件暂不可用' : '')

    return { ...located, reason, submit }
  }

  const comments = (root: HTMLElement) => {
    const rows = all('.comment-item,[data-comment-id]', root)

    return rows.filter(row => !rows.some(other => other !== row && row.contains(other)))
  }

  const rowId = (row: HTMLElement) => row.dataset.commentId || row.id

  const ownText = (row: HTMLElement) => {
    const contents = all('.comment-content,.content', row).filter(element =>
      !element.closest('[contenteditable="true"],.undertake-comment,.interactions'))

    const authors = all('a[href*="/user/profile/"]', row).filter(link => !link.closest('.content,.comment-content'))
      .map(link => new URL(link.getAttribute('href')!, location.href))

    return contents.some(element => text(element) === payload.text) && authors.some(url =>
      url.origin === location.origin && url.pathname === `/user/profile/${payload.account_id}`)
  }

  const ready = (submit = false) => {
    const result = submit ? submission() : locate()

    return { ready: !result.reason, reason: result.reason }
  }

  const prepare = (setText: (element: HTMLElement, value: string) => void) => {
    const found = locate()

    if (found.reason) { throw new Error(found.reason) }
    // Snapshot before filling, so the draft can never count as a newly posted comment.
    const before = comments(found.root!).map(rowId).filter(Boolean)
    setText(found.editor!, payload.text)

    return { ready: true, comment_baseline: { target: payload.target, ids: before } }
  }

  const commit = () => {
    const found = submission()

    if (found.reason) { throw new Error(found.reason) }
    found.submit!.click()

    return { state: 'submitted' }
  }

  const result = () => {
    const baseline = payload.comment_baseline
    const roots = details()

    const valid = matchesNote() && roots.length === 1 && baseline?.target === payload.target &&
      Array.isArray(baseline.ids) && typeof payload.account_id === 'string' && !!payload.account_id

    const added = valid && comments(roots[0]).find(row => rowId(row) && !baseline.ids.includes(rowId(row)) && ownText(row))

    return added ? { state: 'confirmed', evidence: `已核对目标笔记下当前账号的新评论：${rowId(added)}`, url: location.href }
      : { state: 'unknown', evidence: '未核对到目标笔记下当前账号的新评论' }
  }

  return { ready, prepare, commit, result }
}
