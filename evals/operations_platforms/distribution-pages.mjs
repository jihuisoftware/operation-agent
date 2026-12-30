/** Local editor pages served only from an intercepted browser session. */
import { execFileSync } from 'node:child_process'

export function clipBytes(ffmpeg) {
  return execFileSync(ffmpeg, [
    '-v',
    'error',
    '-f',
    'lavfi',
    '-i',
    'color=c=green:s=160x90:d=0.3',
    '-an',
    '-c:v',
    'libx264',
    '-movflags',
    'frag_keyframe+empty_moov',
    '-f',
    'mp4',
    'pipe:1'
  ])
}

export function sampleSites(custom) {
  return {
    [custom]: ['reader.example', 'reader', '<nav><a href="/u/reader">我</a></nav>'],
    weibo: ['weibo.com', '123', '<header><a href="/u/123">我的主页</a></header>'],
    bilibili: [
      'www.bilibili.com',
      '123',
      '<div class="bili-header__bar"><div class="header-avatar-wrap"><a href="https://space.bilibili.com/123">我</a></div></div>'
    ],
    wechat: [
      'mp.weixin.qq.com',
      'gh_a123456789ab',
      '<div class="weui-desktop-account"><span class="weui-desktop-account__nickname">茶园</span><span class="weui-desktop-account__original">gh_a123456789ab</span><a>退出登录</a></div>'
    ],
    douyin: ['www.douyin.com', 'author', '<header><a href="/user/author">我的主页</a></header>'],
    zhihu: ['www.zhihu.com', 'author', '<div class="AppHeader-userInfo"><a href="/people/author">账号</a></div>']
  }
}

export function editor(profile, actor, rich, video) {
  const body = rich
    ? '<div contenteditable="true" aria-label="文章正文" style="min-height:80px"></div>'
    : '<textarea placeholder="正文"></textarea>'
  return (
    '<meta charset="utf-8">' +
    profile +
    '<main><h1>新建文章</h1><form><input placeholder="标题">' +
    body +
    '<input type="file" accept="' +
    (video ? 'video/mp4' : 'image/*') +
    '"><button type="button">发布</button></form></main>' +
    `<script>
    window.events=[]
    const form=document.querySelector('form')
    form.oninput=()=>window.events.push('input')
    const uploader=form.querySelector('[type=file]')
    uploader.onchange=()=>window.events.push('change')
    form.querySelector('button').onclick=async()=>{
      window.events.push('publish')
      const file=uploader.files[0]
      const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer())),n=>n.toString(16).padStart(2,'0')).join('')
      const box=form.querySelector('textarea,div')
      const text=box.value||Array.from(box.children,n=>n.textContent).join('\\n')
      const title=form.querySelector('input').value
      const article=document.createElement('article')
      article.innerHTML='<h1></h1><p itemprop="articleBody" style="white-space:pre-wrap"></p><span data-metric="likes">8</span>'
      if (location.hostname === "reader.example") {
        article.insertAdjacentHTML('afterbegin', '<a rel="author" href="/u/reader">茶园</a>')
      } else {
        article.dataset.postId='p100'
        article.dataset.authorId='${actor}'
      }
      article.querySelector('h1').textContent=title
      article.querySelector('p').textContent=text
      const asset=document.createElement(file.type==='video/mp4'?'video':'img')
      asset.src=URL.createObjectURL(file)
      if (location.hostname!=="reader.example") asset.dataset.mediaSha256=hash
      asset.style='width:128px;height:72px'
      article.append(asset)
      history.pushState({},'','/article/p100')
      document.querySelector('main').replaceChildren(article)
    }
  </script>`
  )
}
