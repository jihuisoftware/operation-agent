import { xhsInteractionDom } from './interaction-dom'
import { xhsImagesReady, xhsPublishControl } from './publish-control'
import type { visualPublishAction } from './visual-publish-page'

/** Runs in the isolated guest. Unknown DOM shapes fail closed and return evidence, never success. */
export function xhsPage(command: { operation: string; payload: Record<string, any> }, publishControl = xhsPublishControl, interactionDom = xhsInteractionDom, imagesReady = xhsImagesReady, visualAction?: typeof visualPublishAction) {
  const { operation, payload } = command

  const visible = (element: Element) => {
    if (element.closest('[aria-hidden="true"],[hidden]')) { return false }
    const rect = element.getBoundingClientRect()

    return rect.bottom >= 0 && rect.right >= 0 && Boolean(
      (element as HTMLElement).offsetWidth || (element as HTMLElement).offsetHeight || element.getClientRects().length
    )
  }

  const all = (selector: string, root: ParentNode = document) =>
    Array.from(root.querySelectorAll<HTMLElement>(selector)).filter(visible)

  const text = (element: Element) => (element.textContent || '').trim()

  const unique = (items: HTMLElement[], label: string) => {
    if (items.length !== 1) {
      throw new Error(`${label}匹配到 ${items.length} 个元素，等待人工处理`)
    }

    return items[0]
  }

  const button = (label: string, root: ParentNode = document) =>
    unique(
      all('button,[role="button"],a,span', root).filter(
        e => text(e) === label && !all('button,[role="button"],a,span', e).some(child => text(child) === label)
      ),
      label
    )

  const blocked = all('[class*="captcha"],[class*="verify"],[class*="login-container"]').some(e =>
    text(e).match(/验证|登录|安全检查/)
  )

  if (blocked) {
    throw new Error('页面要求登录或验证，请人工接管')
  }

  const setText = (element: HTMLElement, value: string) => {
    if (element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement) {
      const prototype = element instanceof HTMLInputElement ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype
      Object.getOwnPropertyDescriptor(prototype, 'value')!.set!.call(element, value)
    } else {
      element.replaceChildren(...value.split('\n').map(line => {
        const paragraph = document.createElement('p')
        paragraph.textContent = line

        return paragraph
      }))
    }

    element.dispatchEvent(new Event('input', { bubbles: true }))
    element.dispatchEvent(new Event('change', { bubbles: true }))
  }

  const inventory = () => interactionDom(payload.kind)

  const checkFollow = (root: Element) => {
    const relation = inventory()

    if (!relation.followsMe(root)) {throw new Error('对方关注状态发生变化')}

    if (relation.alreadyFollowing(root)) {return true}
    const terms: unknown = payload.follow_terms

    if (!Array.isArray(terms) || !terms.some(t => typeof t === 'string' && t.trim() && text(root).toLowerCase().includes(t.trim().toLowerCase()))) {
      throw new Error('当前目标资料不再匹配回关条件')
    }

    return false
  }

  const items = () => inventory().rows
  const identifier = (element: HTMLElement) => inventory().identifier(element)
  const noteLink = (element: HTMLElement) => inventory().noteLink(element)

  const findItem = () =>
    unique(
      items().filter(e => identifier(e) === payload.target),
      '互动对象'
    )

  const conversation = (root:HTMLElement) => {
    const panel = root.closest<HTMLElement>('[data-conversation-id]')

    if (!panel || !payload.item?.thread_id || panel.dataset.conversationId !== payload.item.thread_id ||
        root.dataset.direction !== 'incoming' || text(root) !== payload.item.text) {
      throw new Error('无法核对私信会话和原消息，请人工处理')
    }

    if (all('[data-message-id]',panel).filter(row=>row.dataset.messageId===payload.target).length!==1) {
      throw new Error('私信标识不唯一')
    }

    return panel
  }

  const outgoingCount = (root:HTMLElement) =>
    all('[data-message-id][data-direction="outgoing"]',conversation(root)).filter(row=>text(row)===payload.text).length

  const validatePost = () => {
    const title = unique(all('input[placeholder*="标题"],textarea[placeholder*="标题"]'), '标题') as HTMLInputElement
    const body = unique(all('[contenteditable="true"],textarea[placeholder*="正文"]'), '正文')
    const actualBody = body instanceof HTMLTextAreaElement ? body.value : body.innerText
    const normalize = (value: string) => value.replace(/\s+/g, ' ').trim()

    if (title.value !== payload.title || normalize(actualBody) !== normalize(payload.body)) {
      throw new Error('发布前内容核对不一致')
    }

    if (/上传中|上传失败|正在上传/.test(document.body.innerText)) { throw new Error('图片尚未完成上传') }

    if (!imagesReady(payload.asset_ids.length)) { throw new Error('图片尚未完成上传或处理') }

    return { ready: true }
  }

  function checkedPost() {
    try { return validatePost() }
    catch (error) {
      if (payload.report_upload_pending && error instanceof Error &&
        ['图片尚未完成上传', '图片尚未完成上传或处理', '尚未核对全部图片缩略图'].includes(error.message)) {
        return {ready:false, state:'upload_pending', submitted:false}
      }

      throw error
    }
  }

  const attachImages = (input: HTMLInputElement) => {
    const transfer = new DataTransfer()

    for (const asset of payload.assets) {
      const bytes = Uint8Array.from(atob(asset.data), c => c.charCodeAt(0))

      const mime = asset.name.toLowerCase().endsWith('.png')
        ? 'image/png'
        : asset.name.toLowerCase().endsWith('.webp')
          ? 'image/webp'
          : 'image/jpeg'

      transfer.items.add(new File([bytes], asset.name, { type: mime }))
    }

    input.files = transfer.files
    input.dispatchEvent(new Event('change', { bubbles: true }))

    return { count: input.files.length }
  }

  if (operation === 'visual-viewport') {
    if (location.origin !== 'https://creator.xiaohongshu.com' || location.pathname !== '/publish/publish') {
      throw new Error('请在国内图文发布页执行视觉操作')
    }

    return { width: innerWidth, height: innerHeight, url: location.href }
  }

  if (['visual-act', 'visual-check-submit', 'visual-submit'].includes(operation)) {
    if (!visualAction || (operation === 'visual-act') === (payload.action === 'submit')) { throw new Error('发布动作类型不匹配') }

    return visualAction(payload, setText, attachImages, target => {
      validatePost()
      const control = publishControl(false, payload.title, payload.publish_layout, target)

      if (control.drift) {return false}

      if (!control.ready) { throw new Error('发布控件或稿件预览尚未就绪') }

      return true
    }, operation === 'visual-check-submit')
  }

  const handlers: Record<string, () => unknown> = {
    'comment-detail': () => inventory().comment(payload).read(),
    'comment-entry': () => inventory().comment(payload).entryPoint(),
    'open-note': () => {
      const matches = items().filter(element => identifier(element) === payload.target)

      if (matches.length !== 1) { return { opened: false, reason: '目标笔记已不在当前候选页，请重新读取候选' } }
      const link = noteLink(matches[0])

      if (!link) { return { opened: false, reason: '目标笔记入口不可用，请重新读取候选' } }
      link.click()

      return { opened: payload.target }
    },
    'open-messages': () => {
      const controls = 'a,button,[role="button"],[role="link"],[role="menuitem"]'
      const navRows = ':is(nav,[role="navigation"],.side-bar,.channel-list) li'

      const candidates = all(`${controls},${navRows}`).filter(element => {
        // A navigation wrapper must not give an excluded child link a second chance.
        if (element.querySelector(controls)) { return false }
        const href = element.closest('a[href]')?.getAttribute('href')
        const url = href ? new URL(href, location.href) : null

        if (url && (url.origin !== location.origin || /^\/notification(?:\/|$)/.test(url.pathname))) { return false }

        if (url?.pathname === '/im') { return true }
        const label = element.getAttribute('aria-label') || element.getAttribute('title') || text(element)

        return /^(?:\d+\+?\s*)?(?:私信|消息|聊天)(?:\s*\d+\+?)?$/.test(label.trim())
      })

      const entries = candidates.filter(element => !candidates.some(other => other !== element && element.contains(other)))

      if (entries.length !== 1) {
        return { opened: false, reason: `当前网页匹配到 ${entries.length} 个私信入口，请在网页检查消息功能` }
      }

      entries[0].click()

      return { opened: true }
    },
    inventory: () => {
      const list = items()
        .map(element => ({
          id: identifier(element),
          text: payload.kind === 'dm' && text(element).length > 2000 ? '' : text(element).slice(0, 2000),
          url:
            payload.kind === 'comment'
              ? noteLink(element)?.href
              : element.querySelector<HTMLAnchorElement>('a[href*="/user/profile/"]')?.href,
          thread_id: payload.kind === 'dm' ? element.closest<HTMLElement>('[data-conversation-id]')?.dataset.conversationId : undefined,
          direction: payload.kind === 'dm' ? element.getAttribute('data-direction') : undefined,
          inbound: payload.kind === 'dm' && element.getAttribute('data-direction') === 'incoming',
          follows_me: payload.kind === 'follow' && inventory().followsMe(element),
          already_following: payload.kind === 'follow' && inventory().alreadyFollowing(element)
        }))
        .filter(item => item.id && (payload.kind !== 'dm' || (item.inbound && item.thread_id?.trim() && item.text)))

      if (!list.length && !inventory().empty) {
        const reason = '未识别到稳定条目或明确空列表，页面结构需要人工核对'
        if (payload.report_unreadable) {return { unreadable: true, reason }}
        throw new Error(reason)
      }

      return { items: list, unidentified: inventory().unidentified,
        unknownDirection: list.filter(item => payload.kind === 'dm' && !item.direction).length, url: location.href, evidence: list.length ? '页面可见条目' : '页面明确显示暂无条目' }
    },
    'click-label': () => {
      button(payload.label).click()

      return { ok: true }
    },
    'dismiss-image-tip': () => {
      if (location.hostname !== 'creator.xiaohongshu.com' || location.pathname !== '/publish/publish') {return {dismissed:false}}
      const title = '图片可以编辑啦，快来试试吧'
      const heading = all('p,span,div,strong,h3,h4').find(e => text(e) === title && !e.children.length)

      if (!heading) {return {dismissed:false}}

      for (let panel = heading.parentElement; panel && panel !== document.body; panel = panel.parentElement) {
        if (panel.querySelector('input,textarea,[contenteditable="true"],xhs-publish-btn') || text(panel).length > 200) {break}
        const buttons = all('button,[role="button"],span,div', panel).filter(e => text(e) === '我知道了' && !e.children.length)

        if (buttons.length === 1) {
          buttons[0].click()

          return {dismissed:true}
        }
      }

      return {dismissed:false}
    },
    upload: () => {
      const inputs = Array.from(document.querySelectorAll<HTMLInputElement>('input[type="file"]')).filter(input =>
        /image|\.(png|jpe?g|webp)/i.test(input.accept || '')
      )

      const input = unique(inputs, '图片上传框') as HTMLInputElement

      return attachImages(input)
    },
    'fill-post': () => {
      const title = unique(all('input[placeholder*="标题"],textarea[placeholder*="标题"]'), '标题')
      const body = unique(all('[contenteditable="true"],textarea[placeholder*="正文"]'), '正文')
      setText(title, payload.title)
      setText(body, payload.body)

      return { ok: true }
    },
    'validate-post': () => {
      if (payload.publish_layout && publishControl(false, payload.title, payload.publish_layout).drift) {
        return { publish_drift: true }
      }

      return checkedPost()
    },
    'commit-post': () => {
      const check = checkedPost()

      if (!check.ready) {return check}
      const control = publishControl(true, payload.title, payload.publish_layout)

      if (control.drift) {return { publish_drift: true }}

      return { state: 'submitted', target: control?.target }
    },
    'post-result': () => {
      const body = document.body.innerText || ''

      const published = all('a[href*="/explore/"]', document).filter(e =>
        /查看笔记|查看作品/.test(text(e))
      ) as HTMLAnchorElement[]

      if (/发布成功/.test(body) && published.length === 1) {
        return { state: 'published', evidence: '平台发布成功并提供笔记链接', url: published[0].href }
      }

      if (/发布成功|提交成功|审核中/.test(body)) {
        return { state: 'submitted', evidence: body.slice(0, 1500), url: location.href }
      }

      return { state: 'unknown', evidence: '未获得平台提交确认', url: location.href }
    },
    'verify-post': () => {
      const title = all('#detail-title,.note-detail .title').map(text)
      const body = all('#detail-desc,.note-detail .desc').map(text)

      const author = all('.author a[href*="/user/profile/"],a.username[href*="/user/profile/"]').some(e =>
        new URL((e as HTMLAnchorElement).href).pathname.endsWith(`/user/profile/${payload.account_id}`)
      )

      const normalize = (value: string) => value.replace(/\s+/g, '')

      if (
        /\/explore\/[^/]+/.test(location.pathname) &&
        author &&
        title.includes(payload.content.title) &&
        body.some(value => normalize(value) === normalize(payload.content.body))
      ) {
        return { state: 'published', evidence: '公开笔记链接、作者及全文与执行记录一致', url: location.href }
      }

      return { state: 'unknown', evidence: '没有取得与账号及内容一致的公开笔记证据', url: location.href }
    },
    'verify-direct-reply': () => {
      const panel = conversation(findItem())

      const matches = all('[data-message-id][data-direction="outgoing"]', panel).filter(row =>
        row.closest('[data-conversation-id]') === panel && row.dataset.messageId && row.dataset.replyTo === payload.target &&
        text(row) === payload.text)

      return matches.length === 1
        ? { state: 'confirmed', evidence: '原会话中发现唯一引用此来信且答复一致的发出记录' }
        : { state: 'unknown', evidence: '未找到唯一对应的答复，请人工核对原会话' }
    },
    'prepare-interaction': () => {
      if (payload.kind === 'comment') { return inventory().comment(payload).prepare(setText) }
      const root = findItem()

      if (payload.kind === 'follow') {
        return { ready: true, already_following: checkFollow(root) }
      }

      if (payload.kind === 'reply') {
        button('回复', root).click()
      }

      const editor = unique(
        all('textarea,input[placeholder*="评论"],[contenteditable="true"]', payload.kind === 'dm' ? conversation(root) : root),
        '回复输入框'
      )

      setText(editor, payload.text)

      const before_count = payload.kind === 'dm' ? outgoingCount(root) : all('[data-message-id],.comment-content,.content', root).filter(
        e => text(e) === payload.text
      ).length

      return { ready: true, before_count }
    },
    'commit-interaction': () => {
      if (payload.kind === 'comment') { return inventory().comment(payload).commit() }
      const root = findItem()

      if (payload.kind === 'follow') {
        if (checkFollow(root)) {return { state: 'confirmed', evidence: '已在目标用户处确认关注关系' }}
        button('回关', root).click()
      } else {
        const editor = unique(
          all('textarea,input[placeholder*="评论"],[contenteditable="true"]', payload.kind === 'dm' ? conversation(root) : root),
          '回复输入框'
        ) as HTMLInputElement

        if ((editor.value ?? text(editor)) !== payload.text) {
          throw new Error('发送前文本核对不一致')
        }

        button('发送', payload.kind === 'dm' ? conversation(root) : root).click()
      }

      return { state: 'submitted' }
    },
    'interaction-result': () => {
      if (payload.kind === 'comment') { return inventory().comment(payload).result() }
      const root = findItem()

      if (payload.kind === 'dm') {
        return outgoingCount(root)>payload.before_count ? {state:'confirmed',evidence:'原会话已出现对应的发出消息'} :
          {state:'unknown',evidence:'尚未核对到原会话发送回执'}
      }

      const sent =
        payload.kind === 'follow'
          ? inventory().alreadyFollowing(root)
          : typeof payload.before_count === 'number' &&
            all('[data-message-id],.comment-content,.content', root).filter(e => text(e) === payload.text).length >
              payload.before_count

      return sent
        ? { state: 'confirmed', evidence: text(root).slice(0, 2000), url: location.href }
        : { state: 'unknown', evidence: '未核对到动作后的状态' }
    }
  }

  const handler = handlers[operation]

  if (!handler) {
    throw new Error('不支持的网页动作')
  }

  return handler()
}
