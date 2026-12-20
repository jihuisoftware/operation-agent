/** Drop successful replies from the isolated service, after the transaction committed. */
import assert from 'node:assert/strict'

export function lostReceipts() {
  const enabled = process.argv.includes('--lose-receipts')
  const dropped = new Map()
  const checked = new Set()
  let writes = 0
  let reads = 0
  return {
    deliver(request, response) {
      if (!enabled) return response
      const { action, event } = request.body
      if (action === 'receive') {
        writes++
        if (!dropped.has(event)) {
          dropped.set(event, { request, state: response.state })
          throw new Error('Lost synthetic receipt')
        }
      }
      if (action === 'receipt') {
        reads++
        const original = dropped.get(event)
        assert.ok(original && !checked.has(event))
        assert.deepEqual(request, { ...original.request, body: { ...original.request.body, action: 'receipt' } })
        assert.deepEqual(response, { state: original.state })
        checked.add(event)
      }
      return response
    },
    verify(count) {
      if (!enabled) return
      assert.equal(writes, count)
      assert.equal(dropped.size, count)
      assert.equal(reads, count)
      assert.equal(checked.size, count)
      console.log(count, 'lost responses, one scoped lookup per share, no repeated registration')
    }
  }
}
