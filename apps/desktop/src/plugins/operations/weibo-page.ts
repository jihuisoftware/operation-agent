import type { LoginObservation } from './login-state'

export const inboxPaths: Record<string, string> = {
  评论: '/comment/inbox',
  提到我的: '/at/weibo',
  赞: '/like/inbox'
}

// Serialized into the guest. Only fixed notification menu controls may be clicked.
export function weiboPage(
  login: LoginObservation,
  label: string,
  select: boolean,
  expected: string,
  routes: Record<string, string>,
  learned = ''
) {
  if (!['https://weibo.com', 'https://www.weibo.com'].includes(location.origin)) {
    return null
  }

  const visible = (node: HTMLElement) =>
    node.getClientRects().length &&
    !node.closest('[hidden],[inert],[aria-hidden="true"]') &&
    getComputedStyle(node).visibility !== 'hidden'

  const all = (selector: string, root: ParentNode = document) =>
    Array.from(root.querySelectorAll<HTMLElement>(selector)).filter(visible)

  const text = (node: HTMLElement | null) => (node?.innerText || node?.textContent || '').trim()

  if (
    login.state !== 'logged_in' ||
    all('input[type="password"],[class*="captcha"],[class*="verify-box"]').length ||
    all('[role="dialog"],.woo-modal-main').some(node => /登录|安全验证|验证码/.test(text(node)))
  ) {
    return null
  }

  const uid = login.account_id

  if (!label || uid !== expected) {
    return { uid }
  }

  const clean = (node: HTMLElement) =>
    (node.getAttribute('title') || node.getAttribute('aria-label') || text(node))
      .replace(/[\s\uE000-\uF8FF]+/g, '')
      .replace(/[（(]?\d+\+?[）)]?$/, '')

  const notificationPath =
    /^\/(at|comment|like|likebox|message|messages|remind|mentions|notice|notifications?|fans|follow)(\/|$)/i

  if (!notificationPath.test(location.pathname)) {
    return { uid }
  }

  const labels: Record<string, string[]> = {
    评论: ['评论', '评论我的', '收到的评论', '我的评论与回复', '评论与回复'],
    提到我的: ['@我的', '提到我的', '@我', '提及我的', '提到我的微博'],
    赞: ['赞', '赞我的', '收到的赞', '赞和收藏', '赞与收藏', '赞和转发', '点赞'],
    新增关注: ['新增关注', '新增粉丝', '新粉丝', '关注我的', '关注通知', '新的关注']
  }

  const match = (n: HTMLElement) => labels[label].includes(clean(n)) || Boolean(learned && clean(n) === learned)

  const navigation =
    'nav,aside,[role="navigation"],[role="tablist"],[class*="Side_"],[class*="Nav_"],[class*="Menu_"],[class*="Tab_"],[class*="Frame_left"],[class*="LeftNav"]'

  const safe = (n: HTMLElement) => {
    if (
      n.closest(
        'form,article,[data-notification-id],[data-message-id],[class*="Feed_"],[class*="Item_content"],[class*="CommentItem"],[class*="Chat_"],[class*="Toolbar"]'
      )
    ) {
      return false
    }

    const link = n.closest<HTMLAnchorElement>('a[href]')

    if (!link) {
      return (
        !!n.closest(navigation) &&
        !!n.closest('[role="tab"],[role="menuitem"],[class*="NavItem"],[class*="Menu_item"],[class*="Tab_item"]')
      )
    }

    return link.origin === location.origin && notificationPath.test(link.pathname)
  }

  const controls = all(
    'a[href],[role="tab"],[role="menuitem"],[class*="NavItem"],[class*="Menu_item"],[class*="Tab_item"],[class*="woo-box-item-flex"]'
  ).filter(n => safe(n) && match(n))

  const targets = controls.filter(n => !controls.some(m => m !== n && m.contains(n)))

  // The desktop inbox uses icon-font links, no selected attribute and no semantic main.
  // Require the message menu, not a link in the feed or the site-wide “消息” shortcut.
  const menu = all('a[href]').filter(
    (node): node is HTMLAnchorElement =>
      node instanceof HTMLAnchorElement &&
      node.origin === location.origin &&
      !node.closest('header,article,form,[data-notification-id],[class*="Feed_"]')
  )

  const verifiedMenu = Object.entries(routes).every(([tab, path]) =>
    menu.some(
      link =>
        link.pathname === path &&
        (labels[tab].includes(clean(link)) || labels[tab].some(name => text(link).endsWith(name)))
    )
  )

  const path = routes[label]

  if (verifiedMenu && path && location.pathname !== path) {
    return { uid, navigate: true }
  }

  if (verifiedMenu && !path && !targets.length) {
    return { uid, unavailable: true }
  }

  const routed = verifiedMenu && path === location.pathname

  const selected =
    routed ||
    targets.some(
      n =>
        n.closest(
          '[aria-selected="true"],[aria-current="page"],[class*="active"],[class*="Active"],[class*="selected"]'
        ) ||
        (n instanceof HTMLAnchorElement && n.pathname === location.pathname && n.search === location.search)
    )

  const main = routed
    ? document.body
    : all('main,[role="main"],[class*="Frame_content"],[class*="Frame_main"],[class*="Main_main"],.WB_main_c')[0]

  const heading =
    main &&
    all('h1,h2,[role="heading"],[class*="Header_title"],[class*="Title_text"]', main).some(
      n => !n.closest('article,[role="listitem"]') && match(n)
    )

  if (!selected && !heading) {
    if (select && targets.length === 1) {
      targets[0].click()

      return { uid, switched: true }
    }

    return { uid }
  }

  if (!main || all('[aria-busy="true"],[role="progressbar"],[class*="Loading_loading"]', main).length) {
    return { uid }
  }

  if (routed) {
    const empty = all('div,p,span,section', main).some(
      node =>
        !node.closest('header,nav,aside,article,[role="listitem"],[class*="Recommend"],[class*="Chat_"]') &&
        !node.querySelector('a,button') &&
        /^暂无(内容|数据|消息|评论|通知)$/.test(text(node))
    )

    if (empty) {
      return { uid, items: [] }
    }
  }

  const candidates = all(
    'article,[role="listitem"],[data-notification-id],[data-comment-id],[data-message-id],[class*="CommentItem_wrap"],[class*="Comment_wrap"],[class*="MentionItem"],[class*="LikeItem"],[class*="NoticeItem"],[class*="MessageItem"],[class*="woo-panel-main"],.WB_feed_type',
    main
  ).filter(n => !n.closest('nav,aside,[role="navigation"],[class*="Recommend"],[class*="Chat_"]'))

  const rows = candidates.filter(
    n =>
      !candidates.some(m => m !== n && n.contains(m)) &&
      (!routed ||
        n.matches('article,[data-notification-id],[data-comment-id],[data-message-id]') ||
        n.querySelector('a[href*="/u/"]'))
  )

  const clocks = new Map<HTMLElement, HTMLElement>()

  // Some inbox cards are plain nested divs. Stop at a single dated event with a
  // sender, never at a list wrapper that would combine several notifications.
  if (routed) {
    const dated = all('a,time,[role="link"]', main).filter(
      node =>
        /^(?:\d{4}-)?\d{1,2}[-月]\d{1,2}日?(?: +\d{1,2}:\d{2})?$|^(?:今天|昨天|前天) *\d{1,2}:\d{2}$|^刚刚$|^\d+分钟前$/.test(
          text(node)
        ) && !node.closest('header,nav,aside,[class*="Recommend"],[class*="Chat_"]')
    )

    for (const clock of dated) {
      for (let row = clock.parentElement; row && row !== main; row = row.parentElement) {
        const current = row

        if (dated.some(other => other !== clock && current.contains(other))) {
          break
        }

        const sender = row.querySelector('a[href*="/u/"]')
        const event = label === '赞' ? /赞了/ : /评论了|回复了|提到你|提到了我|@了你|@了我/

        if (!sender || !event.test(text(row))) {
          continue
        }

        clocks.set(row, clock)

        break
      }
    }

    if (clocks.size) {
      rows.splice(0, rows.length, ...clocks.keys())
    }
  }

  if (!rows.length) {
    const empty = all('[class*="Empty"],[class*="empty"],[role="status"],.woo-tip-main', main).some(n =>
      /没有|暂无|还没|空空如也/.test(text(n))
    )

    return empty ? { uid, items: [] } : { uid }
  }

  function replyTarget(row: HTMLElement, id: string | null | undefined) {
    const parts = all('[data-comment-text],.comment-content,.CommentItem_text', row)

    return label === '评论' && id && parts.length === 1 ? { native: id, tab: label, comment: text(parts[0]) } : {}
  }

  const items = []

  for (const row of rows.slice(0, 100)) {
    const clock =
      clocks.get(row) ??
      row.querySelector<HTMLElement>(
        'time,[class*="_time_"],[class*="_date_"],[class*="_from_"],[class*="Time_"],a[date]'
      )

    const time = text(clock)
    const date = time.match(/^(\d{4})-(\d{1,2})-(\d{1,2})(.*)$/)

    const absolute =
      clock?.getAttribute('datetime') ||
      clock?.getAttribute('title') ||
      (date ? date[1] + '-' + date[2].padStart(2, '0') + '-' + date[3].padStart(2, '0') + date[4] : '')

    const paths = [...row.querySelectorAll<HTMLAnchorElement>('a[href]')]
      .filter(a => a.origin === location.origin)
      .map(a => a.pathname)

    const body = text(row)

    const id =
      row.dataset.notificationId ||
      row.dataset.commentId ||
      row.dataset.messageId ||
      row.dataset.id ||
      row.getAttribute('mid')

    if (!body || (!id && !paths.length)) {
      continue
    }

    const stable = id || JSON.stringify([paths, absolute, body.replace(time, '').trim().slice(0, 2000)])
    items.push({
      ...replyTarget(row, id),
      id: JSON.stringify([label, stable]),
      text: body.slice(0, 2000),
      time_label: time,
      time_absolute: absolute
    })
  }

  return items.length ? { uid, items } : { uid }
}
