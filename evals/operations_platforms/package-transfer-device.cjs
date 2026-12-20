/** Isolated test transport. Never execute an incoming command or contact ADB. */
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')

const home = fs.realpathSync(process.env.HOME)
const root = path.dirname(home)
assert.ok(path.basename(root).startsWith('operations-upgrade-'))
assert.equal(__dirname, path.join(home, 'Library/Android/sdk/platform-tools'))
const plan = JSON.parse(fs.readFileSync(path.join(root, 'transfer.json')))
const calls = path.join(root, 'observations')
const record = event => fs.appendFileSync(calls, JSON.stringify(event) + '\n')
const command = process.argv.slice(2).join(' ')
const prefix = '-t 7 exec-out '
const serial = 'OfflineFixture71'
const responses = new Map([
  ['devices -l', serial + ' device usb:1 model:TestPhone transport_id:7'],
  [prefix + 'getprop ro.serialno', serial],
  [prefix + 'getprop ro.build.version.sdk', '30'],
  [prefix + 'dumpsys power', 'mWakefulness=Awake'],
  [prefix + 'dumpsys window policy', 'KeyguardServiceDelegate\n showing=false\n inputRestricted=false'],
  [prefix + 'dumpsys window displays', 'mCurrentFocus=Window{af u0 org.demo/.A}\nmFocusedApp=ActivityRecord{aa u0 org.demo/.A t1}']
])

if (responses.has(command)) {
  console.log(responses.get(command))
} else if (command.startsWith('-t 7 shell -T cd /sdcard/Download && mkdir Operations-')) {
  const id = command.match(/mkdir Operations-([a-f0-9-]{36}) /)?.[1]
  assert.ok(id && command.includes(plan.digest))
  const bytes = fs.readFileSync(0)
  assert.equal(createHash('sha256').update(bytes).digest('hex'), plan.digest)
  record({ action: 'write', id })
  // Only one original write is expected. No response is delivered.
  assert.equal(plan.stage, 'seed')
  fs.writeFileSync(path.join(root, 'transfer-id'), id, { flag: 'wx' })
  process.exitCode = 1
} else if (command.startsWith(prefix + 'sh -c cd /sdcard/Download && ')) {
  const id = fs.readFileSync(path.join(root, 'transfer-id'), 'utf8')
  assert.ok(command.includes('Operations-' + id) && command.includes('sha256sum image.png'))
  const index = fs.readFileSync(calls, 'utf8').trim().split('\n').map(JSON.parse)
    .filter(event => event.action === 'probe' && event.stage === plan.stage).length
  const state = plan.probes[index]
  assert.ok(state)
  record({ action: 'probe', stage: plan.stage, id, state })
  console.log(state === 'saved' ? plan.digest : state === 'changed' ? '0'.repeat(64) : state)
} else {
  record({ action: 'denied' })
  process.exitCode = 1
}
