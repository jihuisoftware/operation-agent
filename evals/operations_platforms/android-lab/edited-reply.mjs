/** Test phone input and the actual desktop verifier against a local notification fixture. */
import assert from 'node:assert/strict'
import path from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { chromium } from '@playwright/test'
import { build } from 'esbuild'

export async function compareActual(root,scope,request,message,actual) {
  const desktop = path.join(root,'apps/desktop')
  const bundle = await build({
    stdin:{contents:"export * from './src/plugins/operations/browser-execution';export * from './src/plugins/operations/reviewed-notification'",resolveDir:desktop},
    alias:{'@hermes/plugin-sdk':path.join(desktop,'electron/login-diagnostic-data.ts')},
    bundle:true,format:'esm',platform:'node',target:'node22',write:false
  })
  const {BrowserExecution,executeReviewed} = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))
  const browser = await chromium.launch({channel:'chrome',headless:true})
  const params = new URLSearchParams({business_id:scope.business,topic_id:scope.topic})
  const api = (endpoint,body,status = 200) => request({path:'/api/plugins/operations'+endpoint+'?'+params,body}, status)
  const url = 'https://www.xiaohongshu.com/notification'
  // Do not change the protocol of the independent legacy writer in inbox.mjs.
  let worker = 'reply-check'
  const lose = process.argv.includes('--lost-web-check')
  try {
    const context = await browser.newContext({serviceWorkers:'block',offline:true})
    let shown
    await context.route('**/*',route => {
      if (route.request().method() !== 'GET' || route.request().url() !== url) return route.abort()
      return route.fulfill({contentType:'text/html;charset=utf-8',body:`
        <nav><a href="/user/profile/fixture">我</a></nav>
        <div class="reds-tabs-list"><div class="reds-tab-item active"><span>评论和@</span></div></div>
        <div class="tabs-content-container"><div class="container" note-id="post1" data-comment-id="comment1">
        <div class="user-info"><a href="/user/profile/user">访客</a></div>
        <div class="interaction-hint"><span>评论了你的笔记</span></div>
        <div class="interaction-content">可以介绍一下吗</div>
        <div class="my-reply" data-author-id="fixture">${shown}</div></div></div>`})
    })
    await context.addInitScript(() => {
      window.changes = 0
      for (const event of ['input','click','submit']) document.addEventListener(event,()=>window.changes++)
    })
    let page = await context.newPage()
    const events = new EventTarget()
    const guest = {
      getURL:()=>page.url(),isLoadingMainFrame:()=>false,
      addEventListener:events.addEventListener.bind(events),removeEventListener:events.removeEventListener.bind(events),
      loadURL:async href=>{await page.goto(href); events.dispatchEvent(new Event('did-stop-loading'))},
      executeJavaScript:source=>page.evaluate(source)
    }
    const poll = () => api('/workspaces/worker/poll',{worker,account_id:scope.account,read_protocol:2,write_protocol:1})
    let lost
    for (shown of ['演示答复', actual, ...(lose ? [actual] : [])]) {
      const {command} = await poll()
      assert.equal(command.payload.verify_only,true)
      assert.equal(command.write_attempt,undefined)
      assert.equal(command.payload.proposal.reply,'')
      assert.ok(!JSON.stringify(command).includes(actual))
      if (lost) {
        assert.notEqual(command.id, lost.id)
        await api('/worker/ack', lost, 400)
        const pending = await request({original:message})
        assert.equal(pending.state, 'phone_assigned')
        assert.equal(pending.phone_reply.assigned.web_check.state, 'checking')
      }
      const execution = new BrowserExecution(command,guest)
      const result = await executeReviewed(command,guest,api,worker,execution,delay)
      execution.finish()
      assert.equal(await page.evaluate(()=>window.changes),0)
      assert.ok(!JSON.stringify(result).includes(actual))
      if (lose && shown === actual && !lost) {
        assert.equal(result.edited_match, command.id)
        lost = {id:command.id,worker,result}
        await page.close()
        worker = 'replacement'
        assert.equal((await poll()).command, null)
        assert.equal((await request({original:message})).phone_reply.assigned.web_check.state, 'checking')
        await delay(16000)
        assert.equal((await poll()).command, null)
        const pending = await request({original:message})
        assert.equal(pending.state, 'phone_assigned')
        const check = pending.phone_reply.assigned.web_check
        assert.equal(check.disconnected, true)
        assert.equal(check.edited, true)
        assert.equal(check.state, 'unknown')
        assert.ok(!JSON.stringify(pending).includes(actual))
        page = await context.newPage()
        await api('/messages/phone-observations',{action:'verify_reply',message,review:check.review})
        continue
      }
      await api('/worker/ack',{id:command.id,worker,result})
      const current = await request({original:message})
      assert.ok(!JSON.stringify(current).includes(actual))
      if (shown !== actual) {
        assert.equal(current.state,'phone_assigned')
        const check = current.phone_reply.assigned.web_check
        assert.equal(check.edited,true)
        await api('/messages/phone-observations',{action:'verify_reply',message,review:check.review})
      } else assert.equal(current.state,'handled')
    }
    if (lose) {
      assert.ok(lost && page && !page.isClosed())
      console.log('Lost verified comparison: new window waited, no automatic retry, stale receipt rejected, fresh read confirmed')
    }
    console.log('Edited reply: proposal rejected, actual digest matched offline; no plaintext on the bridge, no page writes')
  } finally { await browser.close() }
}
