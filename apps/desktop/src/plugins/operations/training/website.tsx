import { fieldCount, fieldLimit } from '../web-automation/draft-length'

import type { Version, Website } from './types'

interface Props {
  website: Website
  version?: Version
}

export function WebsiteGoal({ website, version }: Props) {
  const { limits, verified } = website

  return <section aria-label="网站试写目标" className="tr-banner space-y-1 break-words text-sm">
    <p>{website.origin} · {website.account_hint} · {website.purpose}</p>
    {verified ? <>
      <p>字段规则第 {website.version} 版 · {website.editor}</p>
      <p>
        <span>标题 {version ? fieldCount(version.title.length, limits.title) : fieldLimit(limits.title)}</span>
        {' · '}
        <span>正文 {version ? fieldCount(version.body.replaceAll('\r\n', '\n').length, limits.body) : fieldLimit(limits.body)}</span>
      </p>
      <p className="text-xs">上限来自两次一致的网页验证，仅供试写参考。部分表情占两位。以当前网页为准。</p>
    </> : <p>
      {website.blocked ? '字段规则已冻结，请重新示范。' : '字段已验证 ' + website.passes + '/2 次。'}
      在「运营画面 → 网页助手 → 学习草稿字段」核对编辑区，验证前按当前偏好试写。
    </p>}
    <p className="text-xs">训练不会向网页发送内容。网站账号或规则变化后，请刷新核对。</p>
  </section>
}
