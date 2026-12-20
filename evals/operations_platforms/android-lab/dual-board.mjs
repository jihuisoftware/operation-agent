/** Two native foreground lessons, one local board. Simulated operator prompts, no third-party actions. */
import assert from 'node:assert/strict'

function rendezvous(send, webFirst, evidence) {
  const waiting = []
  const compete = async () => {
    try {
      const requests = waiting.map(item => item.request)
      assert.notEqual(requests[0].body.device, requests[1].body.device)
      const replies = await send({ race: requests, webFirst })
      assert.equal(replies[2][0], webFirst ? 200 : 400)
      assert.deepEqual(replies.map(([code]) => code).sort(), [200, 400, 400])
      for (const [code, data] of replies) {
        if (code === 400) assert.match(data.detail, /已领取/)
      }
      evidence.push(replies.map(([code]) => code))
      waiting.forEach(({ resolve }, index) => resolve(replies[index]))
    } catch (error) {
      waiting.forEach(({ reject }) => reject(error))
    }
  }

  return request => new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Second phone did not reach claim')), 15000)
    waiting.push({
      request,
      resolve(value) { clearTimeout(timer); resolve(value) },
      reject(error) { clearTimeout(timer); reject(error) }
    })
    if (waiting.length === 2) void compete()
    if (waiting.length > 2) {
      clearTimeout(timer)
      reject(new Error('Unexpected repeat claim'))
    }
  })
}

const start = async phone => {
  await phone.adb('shell', 'wm', 'density', '160')
  await phone.adb('shell', 'am', 'start', '-W', '-S', '-n', 'org.operations.lessonlab/.LessonActivity')
  return phone.controls()
}

function cardCount(view) {
  const found = view.match(/手机已存 (\d+) 张/)
  assert.ok(found)
  return Number(found[1])
}

export async function exercisePair({ first, peer, session, scope, site, webFirst, send, card = 'q2' }) {
  const items = { q0: '山野', q1: '海岸', q2: '书店' }
  assert.ok(Object.hasOwn(items, card))
  const examples = Object.values(items).filter(name => name !== items[card])
  const devices = [first, peer]
  const tickets = []
  let claims = 0
  let guards = 0
  const evidence = []
  const compete = rendezvous(send, webFirst, evidence)
  const caller = {
    id: 42, current: () => true, confirm: async () => true,
    confirmLesson: async review => review.app.digest === first.sha && review.origin === 'https://lesson.example.org',
    dispatch: async (request, connection) => {
      assert.equal(connection, 'local')
      assert.ok(devices.every(phone => !JSON.stringify(request).includes(phone.serial)))
      const { action } = request.body
      if (action === 'boardPhone') claims++
      if (action === 'boardGuard') guards++
      const [status, result] = await (action === 'boardPhone' ? compete(request) : send(request))
      if (status !== 200) throw new Error(result.detail)
      return result
    }
  }
  const invoke = async (action, fields = {}) => {
    const request = first.usbRequest({ connectionId: 'local', profile: 'lab', action, ...fields })
    assert.ok(request)
    let result = await session.invoke(caller, request)
    if (result.kind === 'error' && result.retryAfterMs && fields.lesson?.operation === 'boardPhone' && claims === 2) {
      // A busy window must retain the original connection. Only ask for status here.
      await new Promise(resolve => setTimeout(resolve, result.retryAfterMs + 100))
      result = await session.invoke(caller, { ...request, lesson: { ...request.lesson, operation: 'status' } })
    }
    assert.notEqual(result.kind, 'error', JSON.stringify(result))
    assert.doesNotMatch(JSON.stringify(result), /"permit"|"nonce"|"digest"|"attempt_id"|"claim"/)
    return result
  }
  const connect = async index => {
    const choices = (await invoke('list')).devices
    if (tickets[1 - index]) assert.equal(choices[1 - index].state, 'occupied')
    const ticket = choices[index].ticket
    assert.equal((await invoke('open', { ticket })).kind, 'connected')
    tickets[index] = ticket
  }
  const step = async (index, operation, revision, expected) => {
    const result = await invoke('lesson', { ticket: tickets[index], scope, lesson: { site, revision, operation } })
    assert.equal(result.state.stage, expected, JSON.stringify(result))
    return result.state.board
  }
  const both = (operation, revision = 4, stage = 'verified') =>
    Promise.all(devices.map((_, index) => step(index, operation, revision, stage)))
  const tap = (...buttons) => Promise.all(devices.map(device => device.tap(...buttons)))

  const before = (await Promise.all(devices.map(start))).map(cardCount)
  await connect(0)
  await connect(1)
  await tap(examples[0], '搜索', '填标题', '向电脑展示这次示范')
  await both('bind', 0, 'one')
  await tap(examples[1], '搜索', '填标题', '向电脑展示这次示范')
  await both('sample', 1, 'candidate')
  await tap(items[card], '搜索并填标题')
  const ready = await both('begin', 2)
  assert.ok(ready.every(row => row.state === 'ready' && row.card === card))
  for (const phone of devices) assert.equal(phone.trialCount(), 1)
  await tap('允许存卡一次或展示原回执')
  const receipts = await both('boardPhone')
  const surface = webFirst ? 'web' : 'phone'
  assert.ok(receipts.every(row => row.state === (webFirst ? 'saved' : 'pending') && row.surface === surface))
  assert.equal(receipts.filter(row => row.owner).length, 1)
  const winner = receipts.findIndex(row => row.owner)
  assert.equal(evidence.length, 1)
  assert.equal(evidence[0][webFirst ? 2 : winner], 200)
  assert.equal(guards, webFirst ? 0 : 1)
  const saves = () => devices.reduce((count, device) => count + device.trialCount() - 1, 0)
  assert.equal(saves(), webFirst ? 0 : 1)
  if (!webFirst) {
    assert.equal(devices[winner].trialCount(), 2)
    await invoke('close', { ticket: tickets[winner] })
    assert.equal(cardCount(await start(devices[winner])), before[winner] + 1)
    await connect(winner)
    const pending = await both('boardPhone')
    assert.deepEqual(pending, receipts)
    // The operator inspects the saved card before a new read-only confirmation.
    await Promise.all(tickets.map(ticket => invoke('check', { ticket })))
    await new Promise(resolve => setTimeout(resolve, 10100))
    await devices[winner].tap(items[card], '允许存卡一次或展示原回执')
    assert.equal((await step(winner, 'boardReceipt', 4, 'verified')).state, 'saved')
    assert.equal((await step(winner, 'boardReceipt', 4, 'verified')).state, 'saved')
  }
  const final = await both('boardPhone')
  assert.ok(final.every(row => row.state === 'saved' && row.surface === surface))
  assert.equal(claims, 2)
  assert.equal(saves(), webFirst ? 0 : 1)
  const views = await Promise.all(devices.map(device => device.controls()))
  views.forEach((view, index) => assert.equal(cardCount(view), before[index] + Number(!webFirst && index === winner)))
  assert.deepEqual(await send({ inspect: true }), [1, 1, 1, 0, 0, 0, 0])
  await Promise.all(tickets.map(ticket => invoke('close', { ticket })))
  console.log('Two native apps and one web board:', surface, 'winner,', saves(),
    'Android saves, one permit and one receipt, no live leases or external commands')
}
