/** Disposable AVD only. Real package metadata, activity, provider and plugin DB. No physical device route. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { emulator } from './emulator.mjs'

const root = fileURLToPath(new URL('../../../', import.meta.url))
const [sdk, localApk, mode = 'title'] = process.argv.slice(2)
const plan = {
  title: { fill: ['填标题'], allow: '搜索并填标题', expected: '书店一日' },
  summary: { fill: ['填摘要'], allow: '搜索并填摘要', expected: '在窗边读一本书' },
  search: { fill: [], allow: '只搜索', expected: '空' }
}[mode]
assert.ok(plan)
const active = 'org.operations.lessonlab'
const temp = await mkdtemp(path.join(tmpdir(), 'lesson-lab-'))
const { session, usbRequest, sha, adb, controls, tap, serial, trialCount } = await emulator(sdk, localApk, active, temp, mode === 'summary')
const python = spawn(process.env.HERMES_PYTHON, ['-u', '-c', `
import json, sys
from fastapi import FastAPI, Depends
from starlette.testclient import TestClient
from plugins.operations.dashboard.workspace_api import router, scope_dependency
from plugins.operations.workspaces import Workspaces
from plugins.operations.manual_platforms import change
app = FastAPI()
app.include_router(router, prefix='/api/plugins/operations', dependencies=[Depends(scope_dependency)])
directory = Workspaces()
scope = directory.store().scope
page = change(directory, dict(action="add_platform", business_id=scope["business_id"], account_id=scope["account"],
                              name="教学场",url="https://lesson.example.org/"))["manual_platforms"][0]
print(json.dumps(dict(site=page["id"],scope=dict(business=scope["business_id"],topic=scope["id"],
                                                account=scope["account"],epoch=scope["run_epoch"]))))
with TestClient(app) as client:
    for line in sys.stdin:
        req=json.loads(line)
        reply=client.post(req["path"],json=req["body"])
        print(json.dumps([reply.status_code,reply.json()]))
`], { cwd: root, env: { PATH: process.env.PATH, HOME: temp, HERMES_HOME: temp, HERMES_RUNTIME_DIR: temp, PYTHONDONTWRITEBYTECODE: '1' },
  stdio: ['pipe', 'pipe', 'inherit'] })
const lines = createInterface({ input: python.stdout })[Symbol.asyncIterator]()
const receive = async () => JSON.parse((await lines.next()).value)
try {
  const { scope, site } = await receive()
  const caller = {
    id: 42, current: () => true, confirm: async () => true,
    confirmLesson: async review => review.app.digest === sha && review.origin === 'https://lesson.example.org',
    dispatch: async (req, connection) => {
      assert.equal(connection, 'local')
      assert.ok(!JSON.stringify(req).includes(serial))
      python.stdin.write(JSON.stringify(req) + '\n')
      const [status, data] = await receive()
      assert.equal(status, 200, JSON.stringify(data))
      return data
    }
  }
  const invoke = async (action, fields = {}) => {
    const request = usbRequest({ connectionId: 'local', profile: 'lab', action, ...fields })
    assert.ok(request)
    const result = await session.invoke(caller, request)
    assert.notEqual(result.kind, 'error', JSON.stringify(result))
    return result
  }
  await adb('shell', 'wm', 'density', '160')
  await adb('shell', 'am', 'start', '-W', '-S', '-n', active + '/.LessonActivity')
  await controls()
  const ticket = (await invoke('list')).devices[0].ticket
  assert.equal((await invoke('open', { ticket })).kind, 'connected')
  const lesson = async (operation, revision, stage) => {
    const result = await invoke('lesson', { ticket, scope, lesson: { site, revision, operation } })
    assert.equal(result.state?.stage, stage, JSON.stringify(result))
    console.log(operation, stage, result.state.mode || '')
  }
  await lesson('status', 0, 'none')
  await tap('山野', '搜索', ...plan.fill, '向电脑展示这次示范')
  await lesson('bind', 0, 'one')
  await tap('海岸', '搜索', ...plan.fill, '向电脑展示这次示范')
  await lesson('sample', 1, 'candidate')
  await tap('书店', plan.allow)
  if (mode === 'summary') {
    await lesson('begin', 2, 'pending')
    await lesson('finish', 3, 'verified')
  } else {
    await lesson('begin', 2, 'verified')
  }
  assert.equal(trialCount(), 1)
  const visible = await controls()
  assert.match(visible, /搜索结果\s+书店一日/)
  assert.match(visible, new RegExp('本地草稿\\s+' + plan.expected))
  assert.equal((await invoke('close', { ticket })).kind, 'closed')
  console.log('Offline Android exercise passed with one trial and no publish action:', mode)
} finally {
  python.stdin.end()
  await new Promise(resolve => python.exitCode === null ? python.once('exit', resolve) : resolve())
  await adb('shell', 'wm', 'density', 'reset')
  await rm(temp, { recursive: true, force: true })
}
