/** Transport for a single disposable Electron test process. No shell and no system ADB. */
const assert = require('node:assert/strict')
const fs = require('node:fs')
const net = require('node:net')
const path = require('node:path')
const home = fs.realpathSync(process.env.HOME)
const root = path.dirname(home)
assert.ok(path.basename(root).startsWith('operations-upgrade-'))
assert.equal(__dirname, path.join(home, 'Library/Android/sdk/platform-tools'))
const args = process.argv.slice(2)
let request = args
if (args[2] === 'shell') {
  assert.deepEqual(args.slice(0, -1), ['-t', '7', 'shell', '-T', 'content', 'write', '--user', '0', '--uri'])
  assert.match(args.at(-1), /^content:\/\/org\.operations\.inbox\.reference\/(trial|reply)\/[a-f0-9-]{36}$/)
  const input = fs.readFileSync(0)
  assert.ok(input.length <= 256)
  request = { args, payload: input.toString('base64') }
  input.fill(0)
}
const socket = net.connect(path.join(root, 'phone.sock'))
socket.on('connect', () => socket.end(JSON.stringify(request)))
socket.pipe(process.stdout)
socket.setTimeout(5000, () => socket.destroy(new Error('Local fixture timed out')))
