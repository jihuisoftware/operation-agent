/** Exercise the generated phone-side file commands in a disposable local POSIX directory.
 * No network, SDK, phone, user input or real Downloads directory. */
import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import { mkdir, mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { build } from 'esbuild'

const execute = promisify(execFile)
const bundle = await build({
  entryPoints: [fileURLToPath(new URL('../../apps/desktop/electron/android-export.ts', import.meta.url))],
  bundle: true, write: false, format: 'esm', platform: 'node', target: 'node22'
})
const { phoneFiles, locationOf } = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))
const temp = await mkdtemp(path.join(tmpdir(), 'android-files-'))
const signal = new AbortController().signal
const device = { transport: '7' }
const data = Buffer.from(Array.from({ length: 256 }, (_, i) => i))
const copy = { id: randomUUID(), suffix: 'png', digest: createHash('sha256').update(data).digest('hex') }
const run = async (args, signal, maxBuffer, bytes) => {
  assert.deepEqual(args.slice(0, -1), bytes ? ['-t', '7', 'shell', '-T'] : ['-t', '7', 'exec-out', 'sh', '-c'])
  const command = args.at(-1)
  assert.ok(command.startsWith('cd /sdcard/Download && '))
  const local = command.replace('cd /sdcard/Download && ', 'cd Download && ')
  const task = execute('/bin/sh', ['-c', local], { cwd: temp, maxBuffer, signal, encoding: 'buffer', timeout: 5000 })
  task.child.stdin.end(bytes)
  return (await task).stdout
}

try {
  await mkdir(path.join(temp, 'Download'))
  const files = phoneFiles(run)
  const target = path.join(temp, locationOf(copy))
  assert.equal(await files.probe(device, signal, copy), 'missing')
  await files.write(device, signal, copy, data)
  assert.deepEqual(await readFile(target), data)
  assert.equal(await files.probe(device, signal, copy), 'saved')
  await writeFile(target, 'changed')
  await assert.rejects(files.probe(device, signal, copy))
  await assert.rejects(files.write(device, signal, copy, data))
  assert.equal(await readFile(target, 'utf8'), 'changed')
  const damaged = { ...copy, id: randomUUID() }
  await assert.rejects(files.write(device, signal, damaged, Buffer.alloc(data.length)))
  assert.deepEqual(await readdir(path.dirname(path.join(temp, locationOf(damaged)))), [])
  console.log('Local shell: binary data, digest check, collision, foreign changes and partial cleanup passed')
} finally {
  await rm(temp, { recursive: true, force: true })
}
