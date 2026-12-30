import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { inspectLoginPage, loginPlatform } from './login-page'

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(100)
})
afterEach(() => {
  document.body.innerHTML = ''
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function page(hostname: string, html: string) {
  vi.stubGlobal('location', { hostname, protocol: 'https:', href: `https://${hostname}/` })
  document.body.innerHTML = html
}

it('only trusts a labelled personal profile in the creator header, and rejects conflicting accounts', () => {
  page('creator.xiaohongshu.com', '<header><a href="https://www.xiaohongshu.com/user/profile/author">作者</a></header>')
  expect(inspectLoginPage('xiaohongshu').state).toBe('unknown')
  document.querySelector('header')!.insertAdjacentHTML('beforeend', '<a href="https://www.xiaohongshu.com/user/profile/me">我的主页</a>')
  expect(inspectLoginPage('xiaohongshu')).toEqual({ state: 'logged_in', account_id: 'me' })
  document.body.insertAdjacentHTML('beforeend', '<nav><a href="https://www.xiaohongshu.com/user/profile/other">我</a></nav>')
  expect(inspectLoginPage('xiaohongshu', true).diagnostic?.rule).toBe('multiple_accounts')
})

it('recognizes the collapsed Zhihu account menu only with a visible private inbox control', () => {
  const menu = '<div class="AppHeader-profileMenu"><button class="AppHeader-profileEntry" aria-haspopup="true"><img class="AppHeader-profileAvatar"></button></div>'
  const inbox = '<button aria-label="7条私信"></button>'
  page('www.zhihu.com', `<header>${menu}</header><article>${inbox}</article>`)
  expect(inspectLoginPage('zhihu').state).toBe('unknown')
  document.querySelector('header')!.insertAdjacentHTML('beforeend', inbox)
  expect(inspectLoginPage('zhihu')).toEqual({ state: 'logged_in', account_id: '' })
  document.querySelector('header')!.insertAdjacentHTML('beforeend', '<button>登录</button>')
  expect(inspectLoginPage('zhihu').state).toBe('logged_out')
})

it('requires an account entry in navigation, never a public note author or text mentioning login', () => {
  page(
    'www.xiaohongshu.com',
    '<article><a href="https://www.xiaohongshu.com/user/profile/author">我</a><p>登录教程</p></article>'
  )
  expect(inspectLoginPage('xiaohongshu').state).toBe('unknown')
  document.body.innerHTML += '<nav><a href="https://www.xiaohongshu.com/user/profile/mine">我</a></nav>'
  expect(inspectLoginPage('xiaohongshu')).toEqual({ state: 'logged_in', account_id: 'mine' })
  document.body.innerHTML += '<div role="dialog">请进行安全验证</div>'
  expect(inspectLoginPage('xiaohongshu').state).toBe('verification')
  page('www.xiaohongshu.com', '<nav><button>登录</button></nav>')
  expect(inspectLoginPage('xiaohongshu').state).toBe('logged_out')
})

it.each([
  [
    'zhihu',
    'www.zhihu.com',
    '<div class="AppHeader-userInfo"><a href="https://www.zhihu.com/people/mine">账号</a></div>',
    'mine'
  ],
  [
    'bilibili',
    'www.bilibili.com',
    '<div class="bili-header__bar"><div class="header-avatar-wrap"><a href="https://space.bilibili.com/123">头像</a></div></div>',
    '123'
  ],
  ['douyin', 'www.douyin.com', '<nav><a href="https://www.douyin.com/user/mine">我</a></nav>', 'mine'],
  [
    'wechat',
    'mp.weixin.qq.com',
    '<div class="weui-desktop-account"><span class="weui-desktop-account__nickname">账号</span><a>退出</a></div>',
    ''
  ]
])('reads an explicit %s account signal without taking cookies or query tokens', (platform, host, html, account) => {
  page(host, html)
  expect(inspectLoginPage(platform)).toEqual({ state: 'logged_in', account_id: account })
})

it('rejects lookalike hosts, ambiguous accounts and public WeChat articles', () => {
  expect(loginPlatform('https://www.xiaohongshu.com.evil.test')).toBeNull()
  expect(loginPlatform('http://www.zhihu.com')).toBeNull()
  page('mp.weixin.qq.com', '<article>欢迎关注，账号登录教程</article>')
  expect(inspectLoginPage('wechat').state).toBe('unknown')
  page(
    'www.xiaohongshu.com',
    '<nav><a href="https://www.xiaohongshu.com/user/profile/a">我</a><a href="https://www.xiaohongshu.com/user/profile/b">我</a></nav>'
  )
  expect(inspectLoginPage('xiaohongshu').state).toBe('unknown')
  page('www.xiaohongshu.com.evil.test', document.body.innerHTML)
  expect(inspectLoginPage('xiaohongshu').state).toBe('unknown')
})

it('recognizes the channel-list account entry after QR login, including a sibling label', () => {
  page(
    'www.xiaohongshu.com',
    '<ul class="channel-list"><li class="user side-bar-component"><a aria-label="头像" href="https://www.xiaohongshu.com/user/profile/mine"><img alt="头像"></a><span>我</span></li></ul>'
  )
  expect(inspectLoginPage('xiaohongshu')).toEqual({ state: 'logged_in', account_id: 'mine' })
})

it('recognizes a labelled icon-only navigation entry with a relative account link', () => {
  page(
    'www.xiaohongshu.com',
    '<nav><a title="个人中心" href="/user/profile/mine"><svg></svg></a></nav>'
  )
  expect(inspectLoginPage('xiaohongshu')).toEqual({ state: 'logged_in', account_id: 'mine' })
})

it.each([
  '<nav><a href="/user/profile/mine">我 小明</a></nav>',
  '<nav><a href="/user/profile/mine"><img alt="我的主页"></a></nav>',
  '<a class="user side-bar-component" href="/user/profile/mine"><img></a>'
])('recognizes account navigation despite unrelated help copy: %s', entry => {
  page('www.xiaohongshu.com', entry + '<div role="dialog">帮助：登录后可以查看消息</div>')
  expect(inspectLoginPage('xiaohongshu')).toEqual({ state: 'logged_in', account_id: 'mine' })
})

it('does not infer identity from arbitrary avatars or a nickname starting with 我', () => {
  page('www.xiaohongshu.com', '<nav><a href="/user/profile/a"><img></a><a href="/user/profile/b">我爱旅行</a></nav>')
  expect(inspectLoginPage('xiaohongshu').state).toBe('unknown')
})

it('can execute the serialized probe in a guest without access to module helpers', () => {
  page('www.xiaohongshu.com', '<nav><a href="https://www.xiaohongshu.com/user/profile/mine">我</a></nav>')
  const probe = new Function(`return (${inspectLoginPage.toString()})`)()
  expect(probe('xiaohongshu')).toEqual({ state: 'logged_in', account_id: 'mine' })
  document.body.insertAdjacentHTML('beforeend', '<div role="dialog">安全验证 736421</div>')
  const conflict = probe('xiaohongshu', true)
  expect(conflict).toMatchObject({ state: 'verification', account_id: '',
    diagnostic: { conflict: true, keyword: '安全验证', rule: 'challenge' } })
  expect(JSON.stringify(conflict)).not.toMatch(/736421|mine/)
})


it('prioritizes explicit logout over a stale account link and recognizes the login-expired error page', () => {
  page('www.xiaohongshu.com', '<nav><a href="/user/profile/mine">我</a><button>登录</button></nav>')
  expect(inspectLoginPage('xiaohongshu').state).toBe('logged_out')
  vi.stubGlobal('location', new URL('https://www.xiaohongshu.com/404'))
  document.body.innerHTML = '<main>登录状态异常，请重新登录后再试</main>'
  expect(inspectLoginPage('xiaohongshu').state).toBe('logged_out')
})


it('explains a visible login prompt alongside the account link without changing the verdict', () => {
  page('www.xiaohongshu.com', '<nav><a href="/user/profile/secret">我</a></nav><div role="dialog">扫码登录 12345</div>')
  const observation = inspectLoginPage('xiaohongshu', true)
  expect(observation).toMatchObject({
    state: 'logged_out', signal: 'login_panel',
    diagnostic: { selector: 'dialog', keyword: '扫码登录', conflict: true, account_matches: 1, rule: 'login_panel' }
  })
  expect(JSON.stringify(observation)).not.toMatch(/secret|12345/)
})

it('does not treat a login button in a still-loading document as logout evidence', () => {
  page('www.xiaohongshu.com', '<nav><button>登录</button></nav>')
  vi.spyOn(document, 'readyState', 'get').mockReturnValue('loading')
  expect(inspectLoginPage('xiaohongshu')).toMatchObject({ state: 'unknown', loading: true })
})

it.each([
  'hidden',
  'aria-hidden="true"',
  'style="display:none"',
  'style="visibility:hidden"',
  'style="opacity:0"'
])('ignores a login dialog hidden by its ancestor (%s) while preserving visible login requirements', hidden => {
  page('www.xiaohongshu.com', `<nav><a href="/user/profile/mine">我</a></nav><div ${hidden}><div role="dialog">扫码登录</div></div>`)
  expect(inspectLoginPage('xiaohongshu')).toEqual({ state: 'logged_in', account_id: 'mine' })
  document.body.innerHTML = '<nav><a href="/user/profile/mine">我</a></nav><div role="dialog">扫码登录</div>'
  expect(inspectLoginPage('xiaohongshu').state).toBe('logged_out')
})

it('公众号只用同一账号菜单可见的原始 ID 核实发件账号，其他区域和冲突信号无效', () => {
  const box = '<div class="weui-desktop-account"><span class="weui-desktop-account__nickname">账号</span><a>退出</a></div>'
  const marker = '<span class="weui-desktop-account__original">原始ID：gh_a123456789ab</span>'
  page('mp.weixin.qq.com', box + marker)
  expect(inspectLoginPage('wechat').account_id).toBe('')
  document.querySelector('div')!.insertAdjacentHTML('beforeend', marker)
  expect(inspectLoginPage('wechat').account_id).toBe('gh_a123456789ab')
  document.querySelector('div')!.insertAdjacentHTML('beforeend', marker.replace('789ab','789ac'))
  expect(inspectLoginPage('wechat').state).toBe('unknown')
})
