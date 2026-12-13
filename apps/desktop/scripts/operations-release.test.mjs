import assert from 'node:assert/strict'
import { test } from 'vitest'
import feeds from '../update-feed.cjs'

test('local and upstream builds cannot silently opt into upstream updates', () => {
  assert.equal(feeds.publishSources('latest', undefined, undefined), null)
  assert.equal(feeds.publishSources('latest', undefined, 'NousResearch/hermes-agent'), null)
  assert.equal(feeds.publishSources(null, 'https://updates.example.com', undefined), null)
  assert.throws(() => feeds.publishSources('latest', 'https://example.nousresearch.com', undefined))
  assert.throws(() => feeds.publishSources('latest', 'http://updates.example.com', undefined))
  assert.equal(feeds.publishSources('latest', undefined, 'example/operations')[0].owner, 'example')
  assert.equal(feeds.publishSources('canary', 'https://updates.example.com/', undefined)[0].channel, 'canary')
  assert.notEqual(feeds.darwinFeed('canary').directory, feeds.darwinFeed('stable').directory)
})
