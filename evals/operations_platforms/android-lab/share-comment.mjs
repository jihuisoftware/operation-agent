import assert from 'node:assert/strict'

const active = 'org.operations.inbox'

export async function shareComment(phone, post, comment, actual = '') {
  const { adb, tap, controls, focus } = phone
  const link = 'https://www.xiaohongshu.com/explore/' + post + '?xsec_token=SECRET'
  await adb('shell', 'am', 'start', '-W', '-S', '-n', active + '/.ShareActivity', '-a', 'android.intent.action.SEND',
    '-t', 'text/plain', '--es', 'android.intent.extra.TEXT', link)
  const screen = await controls()
  assert.ok(screen.includes(post))
  assert.ok(!screen.includes('SECRET'))
  for (const [name, value] of [['收件账号 ID', 'fixture'], ['评论编号（可选）', comment]]) {
    if (!value) continue
    await tap(name)
    await focus()
    await adb('shell', 'input', 'text', value)
    if ((await adb('shell', 'dumpsys', 'input_method')).includes('mInputShown=true')) await adb('shell', 'input', 'keyevent', 'BACK')
  }
  if (actual) {
    await controls()
    await tap('核对我已发出的回复')
    await controls()
    await tap('已发出的公开回复')
    await adb('shell','input','text',actual)
    if ((await adb('shell','dumpsys','input_method')).includes('mInputShown=true')) await adb('shell','input','keyevent','BACK')
    await controls()
    await tap('允许电脑核对回复摘要')
    const wire = await adb('exec-out','content','query','--user','0','--uri','content://org.operations.inbox.reference/current')
    assert.ok(!wire.includes(actual) && wire.includes('reference=v2.'))
  } else await tap('允许电脑读取本条线索')
}
