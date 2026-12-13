import { createElement as h, useEffect, useRef, useState } from 'react'

const dimensions = { readability: '可读性', layout: '布局', relevance: '主题贴合', consistency: '风格一致' }

function ReviewRound({round, number, selected, image, select}) {
  const { review } = round
  const scored = typeof review.score === 'number'
  const grade = scored ? ' · ' + review.score + ' 分' : ''
  const label = review.blocked ? '已拦截' : selected ? '已选用' : review.pass ? '合格' : review.pass === null ? '未评完' : '未通过'
  return h('article', {className:'space-y-2 border-t py-3'},
    h('h4',{className:'font-medium'},'第 ' + number + ' 轮' + grade + ' · ' + label),
    image(round.asset_id),
    scored && review.scores && h('p', null, Object.entries(dimensions).map(([key,title])=>{
      const value = review.scores[key]
      return title + ' ' + (value?.score ?? value)
    }).join(' · ')),
    h('p',null, [round.design?.template, round.reason].filter(Boolean).join(' · ')),
    h('p',null, review.reason),
    ...(review.issues || []).map((issue,i)=>h('p',{key:'issue'+i},'问题 · ' + issue)),
    ...(review.suggestions || []).map((note,i)=>h('p',{key:'note'+i},'审美建议 · ' + note)),
    !review.blocked && !selected && select)
}

function Designer({ title: originalTitle, latest, detail, start, apply, image }) {
  const [title, setTitle] = useState(originalTitle)
  const [subtitle, setSubtitle] = useState('')
  const [mode, setMode] = useState('ai')
  const [file, setFile] = useState(null)
  const [authorized, authorize] = useState(false)
  const [x, setX] = useState(0.5)
  const [y, setY] = useState(0.5)
  const [job, setJob] = useState(null)
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const sequence = useRef(0)
  const unresolved = useRef(null)
  const read = useRef(latest)
  const poll = useRef(detail)
  read.current = latest
  poll.current = detail
  useEffect(() => {
    let active = true
    const turn = sequence.current
    read.current().then(current => {
      if (active && turn === sequence.current) setJob(current)
    }).catch(error => { if (active) setNotice(String(error)) })
    return () => { active = false }
  }, [])
  const pending = job && ['queued', 'running'].includes(job.state)
  useEffect(() => {
    if (!pending) return
    let active = true
    let timer
    async function observe() {
      try {
        const current = await poll.current(job.id)
        if (active) setJob(current)
      } catch (error) {
        if (active) setNotice(String(error))
      }
      if (active) timer = setTimeout(observe, 2000)
    }
    timer = setTimeout(observe, 600)
    return () => { active = false; clearTimeout(timer) }
  }, [pending, job?.id])
  async function perform(fn) {
    if (lock.current) return
    lock.current = true
    sequence.current++
    setBusy(true)
    setNotice('')
    try { await fn() } catch (error) { setNotice(String(error)) }
    finally { lock.current = false; setBusy(false) }
  }
  function generate(type) {
    return perform(async () => {
      const payload = { mode: type, title, subtitle, x, y,
        ...(type === 'reuse' ? { previous: job.id } : {}),
        ...(type === 'upload' || type === 'background' ? { file, authorized } : {})
      }
      const key = JSON.stringify([type, title, subtitle, x, y, payload.previous, file?.name, file?.size, file?.lastModified])
      if (unresolved.current?.key !== key) unresolved.current = { key, id: crypto.randomUUID() }
      const next = await start({ ...payload, request_id: unresolved.current.id })
      unresolved.current = null
      setJob(next)
    })
  }
  const field = (label, element) => h('label', { className: 'grid gap-1 text-sm' }, label, element)
  const text = (value, change, maxLength, list) => h('input', { className: 'rounded border bg-background p-2', value, maxLength, list,
    onChange: e => change(e.target.value) })
  const button = (label, action, disabled) => h('button', { type: 'button', className: 'rounded border px-3 py-2',
    disabled: !!(busy || pending || disabled), onClick: action }, label)
  const slider = (value, change) => h('input', { type: 'range', min: 0, max: 1, step: 0.01, value,
    onChange: e => change(Number(e.target.value)) })
  return h('section', { className: 'grid gap-3 rounded border p-3' },
    h('h3', null, '封面设计'),
    field('图片来源', h('select', { value: mode, onChange: e => setMode(e.target.value) },
      ...[['upload','上传成品封面'], ['background','上传底图并排版'], ['ai','Agent 自动设计']].map(([value,label]) => h('option',{key:value,value},label)))),
    mode !== 'ai' && field('选择 PNG、JPEG 或 WebP', h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp',
      onChange: e => { setFile(e.target.files[0]); authorize(false) } })),
    mode !== 'ai' && field('我有权使用这张图片', h('input',{type:'checkbox',checked:authorized,onChange:e=>authorize(e.target.checked)})),
    mode !== 'upload' && field('标题', text(title, setTitle, 80)),
    mode !== 'upload' && field('副标题', text(subtitle, setSubtitle, 120)),
    mode !== 'upload' && field('横向裁切位置',slider(x,setX)),
    mode !== 'upload' && field('纵向裁切位置',slider(y,setY)),
    button(mode === 'ai' ? '生成封面' : '预览上传图片',
      () => generate(mode), mode !== 'ai' && (!file || !authorized)),
    mode !== 'upload' && job?.background && button('复用上张底图重新排版', () => generate('reuse')),
    pending && h('p',{role:'status'},'正在生成，稍后可回到本稿查看'),
    job?.selection_reason && h('p', {role:'status'}, '已选第 ' + job.selected_round + ' 轮 · ' + job.selection_reason),
    job?.rounds?.length > 0 && h('details', null, h('summary', null, '查看评审详情'),
      h('p', {className:'text-xs text-muted-foreground'}, '四项等权平均。90 分起直接采用，80 至不足 90 分可优化一次，低于 80 分重新设计。严重问题直接拦截。'),
      ...job.rounds.map((round,i)=>h(ReviewRound,{key:round.asset_id, round, number:i+1,
        selected:job.selected_round===i+1, image,
        select:pending ? null : button('人工选用这一版',()=>perform(async()=>{
          await apply(job.id,round.asset_id)
          setNotice('已选用，待人工审核')
        }))}))),
    job?.error && h('p',{role:'alert'}, job.error),
    job?.state === 'completed' && h('div', null, h('p',null,'候选封面'), image(job.asset_id),
      button('应用这张候选封面',()=>perform(async()=>{await apply(job.id);setNotice('封面已应用')}))),
    notice && h('p',{role:'status'},notice))
}

export default {
  id: 'cover-designer', name: 'cover-designer', packageName: 'cover-designer',
  description: '小红书封面设计工具，支持上传图片、生成候选和预览排版。',
  register(ctx) {
    ctx.register({ id: 'panel', area: 'operations.coverDesigner', data: { render: props => h(Designer, props) } })
  }
}
