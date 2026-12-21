/** Local test transport. Callers only forward their own fixed provider commands. */
import assert from 'node:assert/strict'
import { once } from 'node:events'
import { createServer } from 'node:net'
import path from 'node:path'

export async function deviceChecks(phone, active) {
  assert.ok(['org.operations.lessonlab', 'org.operations.inbox'].includes(active))
  const apk = (await phone.adb('exec-out', 'pm', 'path', active)).match(/^package:(\/data\/app\/[\w~=./-]+\/base\.apk)$/)
  assert.ok(apk)
  const fixed = new Set([
    'getprop ro.serialno', 'getprop ro.build.version.sdk', 'dumpsys power', 'dumpsys window policy',
    'dumpsys window displays', 'pm list packages -f -i --show-versioncode --user 0 ' + active, 'sha256sum ' + apk[1]
  ])
  return fixed
}

export async function servePhone(forward, events) {
  const server = createServer({ allowHalfOpen: true }, socket => {
    let body = ''
    socket.setEncoding('utf8')
    socket.on('error', () => { events.denied++ })
    socket.on('data', data => {
      if (body.length + data.length > 1024) { events.denied++; socket.destroy(); return }
      body += data
    })
    socket.on('end', async () => {
      try {
        socket.end(await forward(JSON.parse(body)))
      } catch {
        events.denied++
        socket.end()
      }
    })
  })
  server.listen(path.join(process.cwd(), 'phone.sock'))
  await once(server, 'listening')
  return { server, events }
}
