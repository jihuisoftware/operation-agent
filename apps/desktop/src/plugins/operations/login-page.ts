/** Pure read-only DOM inspection, serialized into the isolated guest. No cookies or credentials leave it. */
export function inspectLoginPage(platform: string, diagnostics = false) {
  const visible = (e: Element) => {
    if (e.closest('[hidden],[aria-hidden="true"]')) { return false }
    const appearance = getComputedStyle(e)

    if (['hidden', 'collapse'].includes(appearance.visibility)) { return false }

    for (let ancestor: Element | null = e; ancestor; ancestor = ancestor.parentElement) {
      const style = ancestor === e ? appearance : getComputedStyle(ancestor)

      if (style.display === 'none' || Number.parseFloat(style.opacity) === 0) { return false }
    }

    return Boolean((e as HTMLElement).offsetWidth || (e as HTMLElement).offsetHeight || e.getClientRects().length)
  }

  const all = (selector: string) => Array.from(document.querySelectorAll<HTMLElement>(selector)).filter(visible)
  const text = (e: Element) => (e.textContent || '').trim()

  const hosts: Record<string, string[]> = {
    xiaohongshu: ['www.xiaohongshu.com', 'creator.xiaohongshu.com'],
    zhihu: ['www.zhihu.com'],
    weibo: ['weibo.com', 'www.weibo.com'],
    bilibili: ['www.bilibili.com', 'passport.bilibili.com','message.bilibili.com'],
    wechat: ['mp.weixin.qq.com'],
    douyin: ['www.douyin.com']
  }

  const facts: Record<string, string | number | boolean> = {}

  const result = (state: 'logged_in' | 'logged_out' | 'verification' | 'unknown', rule: string, account_id = '') => {
    if (!diagnostics) { return { state, account_id } }

    return { state, account_id, diagnostic: {
      ...facts, rule, ready_state: document.readyState, visibility: document.visibilityState,
      blank: !(document.body?.innerText ?? document.body?.textContent ?? '').trim()
    } }
  }

  if (location.protocol !== 'https:' || !hosts[platform]?.includes(location.hostname)) {
    return result('unknown', 'unsupported_page')
  }

  if (document.readyState === 'loading') { return { ...result('unknown', 'loading'), loading: true } }

  const challenge = all('[class*="captcha"],[class*="verify"],[role="dialog"]').find(e =>
    /请.*验证|安全验证|安全检查|拖动滑块|验证码验证/.test(text(e))
  )

  const loginPattern = /扫码登录|手机登录|密码登录|登录注册|账号登录/
  const loginPanels = '[class*="login-container"],[class*="login-panel"],[class*="Login"],[class*="SignFlow"],.login__type__container'

  const login = all(loginPanels + ',[role="dialog"]').find(element => {
    const label = text(element)

    if (loginPattern.test(label)) { return true }

    if (platform === 'xiaohongshu' && /请先登录|请重新登录/.test(label)) { return true }

    return label.includes('登录后') && (platform !== 'xiaohongshu' || element.matches(loginPanels))
  })

  const button = all(
    'header button,header a,nav button,nav a,.side-bar button,.login__type__container button,.login__type__container a'
  ).find(e => /^(登录|登录\/注册|登录注册|立即登录)$/.test(text(e)))

  const expired = platform === 'xiaohongshu' && /^\/(404|login)(\/|$)/.test(location.pathname)
    ? /登录状态异常|登录已过期|请重新登录|登录失效/.exec(document.body?.innerText || document.body?.textContent || '')
    : null

  const selectors: Record<string, string> = {
    xiaohongshu:
      'nav a[href*="/user/profile/"],aside a[href*="/user/profile/"],[role="navigation"] a[href*="/user/profile/"],.side-bar a[href*="/user/profile/"],.channel-list a[href*="/user/profile/"],.user.side-bar-component a[href*="/user/profile/"],a.user.side-bar-component[href*="/user/profile/"]',
    weibo: 'header a[href],nav a[href],[role="navigation"] a[href],[class*="Nav_"] a[href],[class*="Frame_top"] a[href],a[title="我的主页"],a[aria-label="我的主页"]',
    zhihu: '.AppHeader-userInfo a[href*="/people/"],.AppHeader-profile a[href*="/people/"]',
    bilibili:
      '.bili-header__bar .header-avatar-wrap a[href*="space.bilibili.com/"],.bili-header__bar a.header-entry-mini[href*="space.bilibili.com/"]',
    douyin: 'header a[href*="/user/"],nav a[href*="/user/"], [data-e2e="navigation-my"] a[href*="/user/"]'
  }

  const paths: Record<string, RegExp> = {
    xiaohongshu: /^\/user\/profile\/([^/]+)\/?$/,
    weibo: /^\/u\/(\d{1,24})\/?$/,
    zhihu: /^\/people\/([^/]+)\/?$/,
    bilibili: /^\/(\d+)\/?$/,
    douyin: /^\/user\/([^/]+)\/?$/
  }

  const accountHosts: Record<string, string> = {
    xiaohongshu: 'www.xiaohongshu.com',
    zhihu: 'www.zhihu.com',
    weibo: location.hostname,
    bilibili: 'space.bilibili.com',
    douyin: 'www.douyin.com'
  }

  const links = selectors[platform] ? all(selectors[platform]) : []

  if (platform === 'xiaohongshu' && location.hostname === 'creator.xiaohongshu.com') {
    links.push(...all('header a[href*="/user/profile/"]'))
  }

  const selfLabel = (label: string) => /^(我|我的|我的主页|个人主页|个人中心)$/.test(label.replace(/\s+/g, ''))

  const xhsAccountEntry = (link: HTMLElement) => {
    if (/^(我|我的主页|个人中心)\s+\S/.test(text(link))) { return true }
    const avatar = link.querySelector('img')

    return Boolean(avatar && visible(avatar) && (selfLabel(avatar.alt) || link.closest('.user.side-bar-component')))
  }

  const ids = new Set(
    links.flatMap(e => {
      if (platform === 'weibo' && e.closest('article,[class*="Feed_"],[data-notification-id],[role="listitem"]')) { return [] }

      const labels = [
        text(e),
        e.getAttribute('aria-label') || '',
        e.getAttribute('title') || '',
        text(e.closest('.side-bar-component,.channel-list li') || e)
      ]

      if (platform === 'xiaohongshu') {
        if (e.closest('article,[class*="note-item"],[role="feed"]')) { return [] }

        if (!labels.some(selfLabel) && !xhsAccountEntry(e)) { return [] }
      }

      if (platform === 'douyin' && !labels.some(selfLabel)) { return [] }

      const href = e.getAttribute('href') || ''

      if (!URL.canParse(href, location.href)) { return [] }
      const url = new URL(href, location.href)

      const id =
        url.protocol === 'https:' && url.hostname === accountHosts[platform]
          ? url.pathname.match(paths[platform])?.[1]
          : ''

      return id ? [id] : []
    })
  )

  // Keep diagnostics inside the serialized probe and out of the identity decision.
  function describeEvidence() {
    facts.account_links = links.length
    facts.account_matches = ids.size
    facts.conflict = ids.size > 0 && Boolean(challenge || login || button || expired)
    const match = challenge || login || (!expired && button)

    if (match) {
      facts.visible = true
      facts.element = match.tagName

      if (button === match) {
        facts.selector = match.closest('header,nav')?.tagName.toLowerCase() ||
          (match.closest('.side-bar') ? 'side-bar' : 'login__type__container')
        facts.keyword = text(match)
      } else {
        facts.selector = match.getAttribute('role') === 'dialog' ? 'dialog' :
          ['captcha', 'verify', 'login-container', 'login-panel', 'Login', 'SignFlow', 'login__type__container']
            .find(name => match.classList.value.includes(name)) || 'dialog'
        facts.keyword = challenge ? /安全验证|安全检查|拖动滑块|验证码验证/.exec(text(match))?.[0] || '请…验证'
          : loginPattern.exec(text(match))?.[0] || /请先登录|请重新登录|登录后/.exec(text(match))?.[0] || ''
      }
    } else if (expired) {
      facts.selector = 'body'
      facts.keyword = expired[0]
    }
  }

  if (diagnostics) { describeEvidence() }

  // Keep the established precedence even when an old account link is still visible.
  if (challenge) { return result('verification', 'challenge') }

  if (login) { return { ...result('logged_out', 'login_panel'), signal: 'login_panel' as const } }

  if (expired) { return { ...result('logged_out', 'expired_page'), signal: 'expired' as const } }

  if (button) {
    const loggedOut = result('logged_out', 'login_button')

    return platform === 'xiaohongshu' ? { ...loggedOut, signal: 'login_button' as const } : loggedOut
  }

  if (ids.size === 1) {
    return result('logged_in', 'account_link', [...ids][0])
  }

  if (ids.size > 1) {
    return result('unknown', 'multiple_accounts')
  }

  const zhihuAccountMenuVisible = () => {
    // The closed account menu has an avatar button but no /people/ link.
    const avatars = all('header .AppHeader-profileMenu button.AppHeader-profileEntry[aria-haspopup="true"] img.AppHeader-profileAvatar')
    const header = avatars.length === 1 ? avatars[0].closest('header') : null

    return Boolean(header && all('header button[aria-label]').some(button =>
      header.contains(button) && /^(?:\d+\+?条)?私信$/.test((button.getAttribute('aria-label') || '').replace(/\s+/g, ''))
    ))
  }

  if (platform === 'zhihu' && zhihuAccountMenuVisible()) { return result('logged_in', 'account_menu') }

  function officialAccount() {
    const names = all('.weui-desktop-account__nickname,.account_nickname')
    const box = names.length === 1 ? names[0].closest('.weui-desktop-account,.account') : null

    if (!box || box.closest('article,[role=feed]') ||
        !all('.weui-desktop-account a,.account a').some(el => box.contains(el) && /^(退出|退出登录)$/.test(text(el)))) {
      return result('unknown', 'no_identity')
    }

    // Only the visible original ID in this same console widget can identify a public writer.
    const originals = all('.weui-desktop-account__original,.account_original_id,[data-original-id]')
      .filter(el => box.contains(el))
      .map(el => text(el).match(/^(?:原始ID[：:]?\s*)?(gh_[a-zA-Z0-9]{12})$/i)?.[1])

    const ids = new Set(originals)

    if (ids.size > 1) {return result('unknown', 'multiple_accounts')}

    return result('logged_in', 'account_menu', originals[0] || '')
  }

  if (platform === 'wechat') {return officialAccount()}

  if (platform === 'xiaohongshu' && location.pathname === '/explore' && document.readyState === 'complete' &&
      !document.title.trim() && !document.body?.innerText?.trim() &&
      !document.querySelector('img,video,canvas,iframe,input,button,[role="dialog"]')) {
    return { ...result('unknown', 'no_identity'), signal: 'blank' as const }
  }

  return result('unknown', 'no_identity')
}

export function loginPlatform(url: string): string | null {
  try {
    const parsed = new URL(url)

    if (parsed.protocol !== 'https:') {
      return null
    }

    const hosts: Record<string, string> = {
      'www.xiaohongshu.com': 'xiaohongshu',
      'creator.xiaohongshu.com': 'xiaohongshu',
      'weibo.com': 'weibo',
      'www.weibo.com': 'weibo',
      'www.zhihu.com': 'zhihu',
      'www.bilibili.com': 'bilibili',
      'passport.bilibili.com': 'bilibili',
      'message.bilibili.com': 'bilibili',
      'mp.weixin.qq.com': 'wechat',
      'www.douyin.com': 'douyin'
    }

    return hosts[parsed.hostname] || null
  } catch {
    return null
  }
}
