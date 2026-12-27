/** A synthetic website supplies a visible reply independently of the manual attempt record. */
import assert from 'node:assert/strict'
import {expect} from '@playwright/test'

export async function checkSelfReply({guest,panel,target,calls,click,api}) {
  await guest.evaluate(()=>{
    const original=document.querySelector('[data-comment-id="c-104"]')
    const container=document.createElement('blockquote')
    container.setAttribute('aria-label','我的回复')
    container.dataset.replyTo='c-104'
    container.dataset.replyId='candidate-reply'
    container.innerHTML='<a rel="author" href="/profile/other">另一个人</a>'+
      '<time itemprop="datePublished" datetime="'+new Date().toISOString()+'">刚刚</time>'+
      '<p itemprop="text">可以，周末整理一份春茶笔记。</p>'
    const body=container.querySelector('p')
    window.responseReads=0
    for(const property of ['innerText','textContent']){
      const original=Object.getOwnPropertyDescriptor(property==='innerText'?HTMLElement.prototype:Node.prototype,property)
      Object.defineProperty(body,property,{get(){window.responseReads++;return original.get.call(this)}})
    }
    original.append(container)
    window.readIds=[]
  })
  await panel.evaluate(ref=>{window.returned=null;window.focusOriginal(ref)},target)
  const inspect=async()=>{
    await click('接管并标出原评论')
    await expect(panel.getByRole('status')).toContainText('编号和原文一致')
    await expect(panel.getByRole('button',{name:'重新核对并复制回复'})).toHaveCount(0)
  }
  const verify=()=>click('只读核对本人回复')
  const reads=()=>guest.evaluate(()=>window.responseReads)
  await inspect()
  assert.equal(await reads(),0)
  await verify()
  await expect(panel.getByRole('alert')).toContainText('本人回复')
  assert.equal(await reads(),0)
  assert.equal(calls.includes('reply_finish'),false)
  await guest.evaluate(()=>{
    const link=document.querySelector('blockquote a')
    link.href='/profile/demo-author'
    link.textContent='我'
  })
  await inspect()
  assert.equal(await reads(),0)
  await verify()
  await expect(panel.getByRole('status')).toContainText('网页回复与已复核文字一致')
  assert.ok((await reads())>0)
  assert.equal(calls.filter(x=>x==='reply_finish').length,1)
  assert.deepEqual(await panel.evaluate(()=>[window.copies.length,window.refreshes]),[1,1])
  assert.deepEqual(await guest.evaluate(()=>[[...new Set(window.readIds)],scrollY,window.clicks]),[['c-104'],0,0])
  await click('结束接管并返回原评论')
  await expect.poll(()=>panel.evaluate(()=>window.returned)).toBe(target.message)
  assert.deepEqual((await api('checkedInbox')).sort(),['秋天采的呢？','请介绍春茶 🍃'])
  console.log('Original and author checked before reply text, evidence retained pending human judgement. No additional copies or sends.')
}
