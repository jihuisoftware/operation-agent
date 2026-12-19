import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { writeClipboardText } from '@/components/ui/copy-button'
import { Textarea } from '@/components/ui/textarea'

const issues = 'https://github.com/jihuisoftware/operation-agent/issues/new'

export function OperationsFeedback({ version }: { version?: string }) {
  const [expanded, setExpanded] = useState(false)
  const [area, setArea] = useState('首次使用')
  const [detail, setDetail] = useState('')
  const [result, setResult] = useState('')
  const feedback = [`营运智能体 ${version || '版本未知'} · ${area}`, detail.trim()].join('\n\n')

  const copy = async () => {
    try {
      await writeClipboardText(feedback)
      setResult('已复制，尚未发送。请在 GitHub 粘贴并确认提交。')
    } catch {
      setResult('无法访问剪贴板，请选中反馈内容手动复制。')
    }
  }

  return (
    <details className="my-5 border-t pt-4" onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary className="cursor-pointer font-medium">反馈问题或建议</summary>
      {expanded && <div className="mt-3 grid gap-3 text-sm">
        <label>反馈环节
          <select className="ml-3 rounded border bg-background p-1" onChange={event => { setArea(event.target.value); setResult('') }}
            value={area}>
            {['首次使用', '安装与升级', '模型连接', '写稿与封面', '发布与互动', '运营复盘', '其他'].map(item =>
              <option key={item}>{item}</option>)}
          </select>
        </label>
        <Textarea aria-label="反馈内容" maxLength={2000} onChange={event => { setDetail(event.target.value); setResult('') }} placeholder="做了什么？希望看到什么？实际结果如何？"
          rows={4}
          value={detail} />
        <p className="text-muted-foreground">只复制版本号、反馈环节和你填写的内容。GitHub 问题公开可见，请删去密钥、账号和客户信息。</p>
        <div className="flex flex-wrap gap-2">
          <Button disabled={!detail.trim()} onClick={() => void copy()}>复制反馈</Button>
          <Button asChild variant="outline">
            <a href={issues} onClick={event => {
                if (window.hermesDesktop?.openExternal) {
                  event.preventDefault()
                  void window.hermesDesktop.openExternal(issues)
                }
              }} rel="noreferrer"
              target="_blank">打开 GitHub 反馈页</a>
          </Button>
        </div>
        {result && <p role="status">{result}</p>}
      </div>}
    </details>
  )
}
