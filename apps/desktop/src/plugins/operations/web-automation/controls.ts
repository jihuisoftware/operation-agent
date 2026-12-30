export type Probe = [number, number]

export interface Candidate {
  probe?: Probe
  name: string
  role: 'link' | 'tab' | 'button' | 'menuitem' | 'input'
  path: string
  x: number
  y: number
  w: number
  h: number
  selected: boolean
}

export interface Surface {
  documentTime?: number
  controls: Candidate[]
  privatePage: boolean
  loginPage?: boolean
  visualBlocked?: boolean
  viewport?: { width: number; height: number }
  login: 'logged_in' | 'logged_out' | 'unknown' | 'verification'
  identity: string
  landmarks?: string[]
  counts: { lists: number; search: number; fields: number }
}

export interface Inspection {
  probe?: Probe
  url: string
  kind: 'links' | 'tabs' | 'editor' | 'comment' | 'login' | 'inbox' | 'inbox-tab'
  action?: 'mark' | 'point' | 'open' | 'login'
  target?: Candidate
}

// Self-contained for webview.executeJavaScript. No selectors or executable code from a model.
export function inspectSurface(input: Inspection): Surface | { x: number; y: number } {
  if (location.href !== input.url || location.protocol !== 'https:' || !document.body) {
    throw Error('网页已变化，请重新观察')
  }

  const probe = input.probe ?? input.target?.probe

  const visible = (el: HTMLElement) => {
    const rect = el.getBoundingClientRect()

    return (
      rect.width > 0 &&
      rect.height > 0 &&
      !el.closest('[inert],[hidden],[aria-hidden=true]') &&
      (!el.checkVisibility || el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }))
    )
  }

  const all = (selector: string) => Array.from(document.querySelectorAll<HTMLElement>(selector)).filter(visible)

  const nav =
    'nav,header,aside,[role=navigation],[role=menu],[role=banner],.side-bar,[class*=nav-bar i],[class*=navbar i],[class*=sidebar i],[class*=topbar i],[class*=Frame_top]'

  const omit =
    'article,form,footer,[role=dialog],[role=form],[role=article],[role=feed],[data-notification-id],.note-item,.comment-item,[data-comment-id],[class*=Chat_],[class*=Recommend],a[download]'

  const label = (el: HTMLElement) =>
    (el.getAttribute('aria-label') || el.title || el.innerText || el.textContent || '')
      .replace(/[\s\u200b\uE000-\uF8FF]/g, '')
      .replace(/[（(]?\d+\+?[）)]?$/, '')
      .slice(0, 64)

  const login =
    /^(?:(?:立即|请|账号|去|点击|点此|快捷|用户|会员|免费|欢迎|请先)?登[录陆](?:[/／·|或与]?注册|账号|平台|入口|后查看)?|注册[/／·|或]?登录|login|signin)$/i

  function protection() {
    const challenge =
      all('[autocomplete=one-time-code],iframe[title*=captcha i],[class*=captcha i],[class*=verify-box i]').length >
        0 || all('dialog,[role=dialog]').some(n => /安全验证|验证身份|请完成验证/.test(label(n)))

    const loginPage =
      all('input[type=password],input[autocomplete=username],iframe[src*="/login"],iframe[title*=登录]').length > 0 ||
      /\/(?:login|signin|passport)(?:\/|$|\.)/i.test(location.pathname) ||
      all(
        'dialog,[role=dialog],form,.login-panel,[class*=login-modal i],[class*=login-form i],[class*=login-box i]'
      ).some(
        n =>
          /扫码登录|登录账号|密码登录|账号登录|手机登录|验证码|二维码|扫码|登录方式/.test(label(n)) ||
          Boolean(n.matches('dialog,[role=dialog],form') && /登录/.test(label(n)))
      )

    const form =
      loginPage ||
      all('input[autocomplete^=cc-]').length > 0 ||
      /\/(chat|direct|payment|checkout)(\/|$)/i.test(location.pathname) ||
      all('dialog,[role=dialog],form').some(n => /私信|验证码/.test(label(n)))

    const draft = all('input,textarea,[contenteditable=true],[contenteditable=plaintext-only]').some(
      n =>
        !n.matches('[type=checkbox],[type=radio],[type=button],[type=submit],[type=hidden]') &&
        Boolean(((n as HTMLInputElement).value ?? n.textContent ?? '').trim())
    )

    const privatePage = challenge || form || draft

    const visualBlocked =
      privatePage ||
      all(
        'iframe, [class*=qrcode i], [class*=qr-code i], [data-private],input[type=tel],input[type=email],.private-message,.conversation,.chat-list'
      ).length > 0

    return { challenge, form, privatePage, loginPage, visualBlocked }
  }

  const { challenge, form, privatePage, loginPage, visualBlocked } = protection()

  function identityEvidence() {
    const menus = all('a[href],button,[role=button],[role=link],[role=menuitem]').filter(
      n => n.closest(nav) && !n.closest(omit)
    )

    const visitor = menus.some(n => login.test(label(n)))
    const logout = menus.some(n => /^(退出登录|退出账号|安全退出|logout|signout)$/i.test(label(n)))

    const ids = new Set(
      menus.flatMap(n => {
        if (
          !(n instanceof HTMLAnchorElement) ||
          n.origin !== location.origin ||
          !(/^(我|我的|我的主页|个人主页|个人中心)$/.test(label(n)) || n.querySelector('img[alt*=头像]'))
        ) {
          return []
        }

        const id = n.pathname.match(/^\/(?:u|user|people|profile|user\/profile)\/([\w.-]{1,80})\/?$/)?.[1]

        return id ? [id] : []
      })
    )

    const positive = logout || ids.size === 1

    const state = challenge
      ? 'verification'
      : ids.size > 1 || (positive && (visitor || form))
        ? 'unknown'
        : positive
          ? 'logged_in'
          : visitor || form
            ? 'logged_out'
            : 'unknown'

    const landmarks = [
      ...new Set(
        menus
          .map(label)
          .filter(n =>
            /^(?:登录|登录注册|注册|登录\/注册|个人主页|未登录|我的|菜单|头像|个人中心|消息|通知|创作中心|首页|帮助中心|活动|搜索|更多)$/.test(
              n
            )
          )
      )
    ]

    return { state, ids, landmarks } as const
  }

  const { state, ids, landmarks } = identityEvidence()
  const entries: Array<{ node: HTMLElement; item: Candidate }> = []

  const selectors = {
    links: 'a[href],[role=tab]',
    inbox: 'a[href],button,[role=link],[role=button],[role=menuitem],[role=tab]',
    'inbox-tab': '[role=tab],[role=menuitem],a[href],button',
    tabs: '[role=tab],[role=menuitem],.reds-tab-item,.Notifications-MenuItem,[class*=Tab_item],[class*=NavItem],a[href],button',
    login:
      'a[href],button,[role=button],[role=link],[role=menuitem],[class*=login i],[id*=login i],[tabindex],[aria-label],[aria-labelledby],nav span,header span',
    editor: '.creator-tab,[role=tab],.tab-item,button',
    comment:
      '.undertake-comment .inner-when-not-active,.interactions .input-box .not-active,.interactions .input-placeholder,.interactions .chat-wrapper,textarea.comment-input,#content-textarea,.interactions [contenteditable=true]'
  }

  function safeEntry(node: HTMLElement) {
    if (
      node.closest(
        omit +
          ',:disabled,[aria-disabled=true],[readonly],.submit,.send,.reply,.collect-wrapper,.like-wrapper,.follow-btn'
      ) ||
      (node as HTMLButtonElement).form ||
      node.matches('[type=submit],[type=reset]')
    ) {
      return false
    }

    return true
  }

  function officialInbox(anchor: HTMLAnchorElement) {
    return (
      input.kind === 'inbox' &&
      location.origin === 'https://www.bilibili.com' &&
      anchor.origin === 'https://message.bilibili.com' &&
      anchor.pathname === '/' &&
      /^(?:#\/?(?:reply|at|love)?)?$/.test(anchor.hash)
    )
  }

  function safeAnchor(anchor: HTMLAnchorElement | null) {
    if (
      anchor &&
      (((anchor.origin !== location.origin || anchor.hash) && !officialInbox(anchor)) ||
        anchor.username ||
        anchor.password ||
        anchor.search ||
        !/^\/[\p{L}\p{N}/_-]*(?:\.html?)?$/u.test(anchor.pathname))
    ) {
      return false
    }

    return true
  }

  function controlPath(anchor: HTMLAnchorElement | null) {
    return anchor && officialInbox(anchor) ? anchor.href : anchor?.pathname || ''
  }

  function entryName(node: HTMLElement, anchor: HTMLAnchorElement | null) {
    const path = controlPath(anchor)
    const name = label(node)

    if (
      name.length > 32 ||
      /密码|验证码|私信|支付|删除|提交|发送|关注他|取消关注|转发|购买|点赞该|加入|报名|投稿|下载|绑定|授权|订阅|退出|注销|充值|注册账号|https?:|@[\w.-]+\.|\d{6}/i.test(
        name
      ) ||
      /delete|signout|logout|submit|send|purchase|checkout|unsubscribe|remove|postcomment|\/(?:join|apply|vote|pay|download|edit|add|create|bind|action|redirect)(\/|$)/i.test(
        path
      )
    ) {
      return null
    }

    return name
  }

  function inboxControl(node: HTMLElement, name: string, path: string) {
    if (!['inbox', 'inbox-tab'].includes(input.kind)) {
      return true
    }

    if (node.closest('a') && !(node instanceof HTMLAnchorElement)) {
      return false
    }

    if (
      node.closest('[data-notification-id],.notification-item,.notice-item,[role=listitem],.message-item,.chat-list') ||
      /私聊|私信|对话|客服|聊天|清除|已读|全部标记|忽略|设置|回关|去评论|立即|查看详情/.test(name) ||
      /chat|private|conversation|setting|clear|mark|unread|direct|followback|\/dm\b/i.test(path)
    ) {
      return false
    }

    if (input.kind === 'inbox') {
      return (
        Boolean(node.closest(nav)) &&
        (/(通知|提醒|互动消息|消息中心|^消息$|^互动管理$|^评论管理$|^互动$|^notifications?$)/i.test(name) ||
          (!name && /notification|notice/.test(path)))
      )
    }

    return (
      Boolean(
        node.closest(
          nav +
            ',[role=tablist],[data-notification-list],.notifications,.notification-center,.notice-list,.message-center'
        )
      ) &&
      /^(?:评论(?:与回复|和@|我的|通知|管理|提醒)?|收到的评论|回复我的|赞和收藏|获赞|收到的赞|赞我的|点赞通知|赞与收藏|新增关注|关注我的|新增粉丝|新粉丝|关注通知|新的关注)$/.test(
        name
      )
    )
  }

  function loginControl(node: HTMLElement, anchor: HTMLAnchorElement | null, name: string, path: string) {
    if (
      state === 'logged_in' ||
      state === 'verification' ||
      node.closest('.login-panel,[class*=login-form i],[class*=login-modal i]')
    ) {
      return false
    }

    if (anchor && !/\/(?:login|signin|passport|sign-in|log-in)(?:\.html?)?\/?$/i.test(path)) {
      return false
    }

    if (!anchor && node.parentElement?.closest('a,button,[role=button],[role=link]')) {
      return false
    }

    if (node.querySelector('input,textarea,button,a,[role=button],[type=submit]')) {
      return false
    }

    if (login.test(name)) {
      return true
    }

    if (!node.closest(nav)) {
      return false
    }

    if (!name) {
      return !!anchor || node.matches('button,[role=button],[aria-labelledby]')
    }

    return (
      /^(?:账号中心|个人中心|我的账号|我的|个人菜单|用户菜单|头像)$/.test(name) &&
      node.matches('[aria-haspopup],[aria-expanded],[role=button],button') &&
      !anchor
    )
  }

  function publicControl(node: HTMLElement, anchor: HTMLAnchorElement | null, name: string, path: string) {
    if (!inboxControl(node, name, path)) {
      return false
    }

    if (input.kind === 'login') {
      return loginControl(node, anchor, name, path)
    } else if (input.kind === 'links') {
      const tab = node.matches('[role=tab]') && node.closest('[role=tablist]')

      if (
        !anchor &&
        (!tab || !name || node.closest('a') || node.querySelector('a,button,input,textarea,[role=button]'))
      ) {
        return false
      }

      if (
        (!node.closest(nav) && !tab && !(probe && anchor && node.closest('main,[role=main]'))) ||
        /回复|评论|收藏|粉丝|关注|发布|上传|注册|登[录陆]|消息|通知|赞|修改|保存|申请|分享|签到|邀请|新建|打赏|举报|清空|取消|激活|同意|投票|立即|添加/.test(
          name
        ) ||
        /login|passport|auth|like|chat|message|notification|follow|reset|publish|upload|comment|collect|reply|signup|payment|account|recharge|invite|redeem|report/i.test(
          path
        )
      ) {
        return false
      }
    }

    return true
  }

  function tabControl(node: HTMLElement, anchor: HTMLAnchorElement | null, path: string) {
    if (input.kind === 'tabs') {
      if (
        !node.closest(
          nav +
            ',[role=tablist],.reds-tabs-list,.Notifications-Section,[class*=Tab_],[class*=Menu_],[class*=Frame_left]'
        ) ||
        (anchor && !/^\/(at|comment|like|message|notifications|notice|fans)(\/|$)/i.test(path)) ||
        (!anchor &&
          !node.matches(
            '[role=tab],[role=menuitem],.Notifications-MenuItem,.reds-tab-item,[class*=Tab_item],[class*=NavItem]'
          ))
      ) {
        return false
      }
    }

    return true
  }

  function editorName(node: HTMLElement, name: string) {
    if (input.kind === 'editor') {
      if (
        location.origin !== 'https://creator.xiaohongshu.com' ||
        location.pathname !== '/publish/publish' ||
        !/(图文|图片)/.test(name) ||
        /发布|提交|确定|下一步/.test(name) ||
        node.closest('a')
      ) {
        return null
      }
    } else {
      if (
        location.origin !== 'https://www.xiaohongshu.com' ||
        !/^\/(explore|search_result)\/[\w-]+\/?$/.test(location.pathname) ||
        !node.closest('#noteContainer,.note-container,.note-detail,.interaction-container') ||
        node.closest('a,button,[role=button],.comments-container,.comment-list,[data-comment-id],.reply') ||
        node.querySelector('a,button,.submit,.send') ||
        /回复|发布|发表|发送/.test(name + (node.getAttribute('placeholder') || ''))
      ) {
        return null
      }

      name = node.matches('textarea,[contenteditable=true]')
        ? '空评论输入框'
        : node.matches('.chat-wrapper')
          ? '评论图标'
          : '评论输入提示'
    }

    return name
  }

  function record(node: HTMLElement, anchor: HTMLAnchorElement | null, name: string, path: string) {
    const r = node.getBoundingClientRect()
    entries.push({
      node,
      item: {
        ...(probe ? { probe } : {}),
        name,
        path,
        role: anchor
          ? 'link'
          : input.kind === 'tabs' || node.matches('[role=tab]')
            ? 'tab'
            : input.kind === 'comment'
              ? 'input'
              : 'button',
        x: Math.round(r.x),
        y: Math.round(r.y),
        w: Math.round(r.width),
        h: Math.round(r.height),
        selected:
          (input.kind === 'links' && !anchor
            ? node.matches('[aria-selected=true],[aria-current=page],.active,.selected')
            : !!node.closest('[aria-selected=true],[aria-current=page],.active,.selected,[class*=Active_]')) ||
          (!!path && path === location.pathname)
      }
    })
  }

  function nodes() {
    if (!probe) {
      return all(selectors[input.kind])
    }

    const [x, y] = probe
    const hit = document.elementFromPoint((x * innerWidth) / 1000, (y * innerHeight) / 1000)

    if (!hit || hit.closest(omit + ',input,textarea,[contenteditable=true],[type=submit],.send,.submit')) {
      return []
    }

    const target =
      hit.closest<HTMLElement>(selectors[input.kind]) ??
      (input.kind === 'login' ? hit.closest<HTMLElement>('span,div') : null)

    if (!target || !visible(target) || target.closest('form,[role=form]')) {
      return []
    }

    if (input.kind === 'login' && !login.test(label(target))) {
      return []
    }

    return [target]
  }

  if (!privatePage) {
    for (const node of nodes()) {
      const anchor = node instanceof HTMLAnchorElement ? node : null

      if (!safeEntry(node) || !safeAnchor(anchor)) {
        continue
      }

      const path = controlPath(anchor)
      let name = entryName(node, anchor)

      if (name === null || !publicControl(node, anchor, name, path) || !tabControl(node, anchor, path)) {
        continue
      }

      if (input.kind === 'comment' || input.kind === 'editor') {
        name = editorName(node, name)
      }

      if (name === null) {
        continue
      }

      record(node, anchor, name, path)

      if (entries.length >= 80) {
        break
      }
    }
  }

  if (!input.action) {
    return {
      controls: entries.map(r => r.item),
      documentTime: performance.timeOrigin,
      privatePage,
      loginPage,
      visualBlocked,
      viewport: { width: innerWidth, height: innerHeight },
      landmarks,
      login: state,
      identity: state === 'logged_in' ? [...ids][0] || '' : '',
      counts: {
        lists: all('article,[role=listitem],.note-item,[data-notification-id]').length,
        search: all('input[type=search],[role=searchbox],input[placeholder*=搜索]').length,
        fields: all('input:not([type=hidden]),textarea,[contenteditable=true]').length
      }
    }
  }

  return activate()

  function activate() {
    const match = entries.filter(({ item }) =>
      Object.keys(item).every(k => item[k as keyof Candidate] === input.target?.[k as keyof Candidate])
    )

    if (match.length !== 1) {
      throw Error('目标已变化或无法唯一定位')
    }

    const { node } = match[0]
    const r = node.getBoundingClientRect()

    const points = [
      [0.5, 0.5],
      [0.25, 0.5],
      [0.75, 0.5],
      [0.5, 0.25],
      [0.5, 0.75]
    ]

    const point = points
      .map(([dx, dy]) => ({ x: r.left + r.width * dx, y: r.top + r.height * dy }))
      .find(({ x, y }) => {
        const hit = document.elementFromPoint(x, y)

        if (
          !hit ||
          !node.contains(hit) ||
          hit.closest('.submit,.send,[type=submit],.reply,.like-wrapper,.collect-wrapper,.follow-btn,[formaction]')
        ) {
          return false
        }

        const nested = hit.closest('a,button,[role=button],input,textarea')

        return !nested || nested === node || !node.contains(nested)
      })

    if (!point) {
      throw Error('目标被遮挡，已停止')
    }

    const { x, y } = point

    if (input.action === 'mark') {
      node.animate([{ outline: '3px solid #008576' }, { outline: '3px solid transparent' }], { duration: 2500 })
    }

    if (
      input.action === 'open' &&
      ['links', 'inbox', 'inbox-tab'].includes(input.kind) &&
      node instanceof HTMLAnchorElement
    ) {
      location.assign(node.href)
    }

    if (input.action === 'login' && input.kind === 'login') {
      if (node instanceof HTMLAnchorElement) {
        location.assign(node.href)
      } else {
        node.click()
      }
    }

    return { x, y }
  }
}
