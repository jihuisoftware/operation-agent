/** A private, temporary profile. Only the lesson API and the read-only worker are available. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

const fixture = [
  'import json, sys',
  'from fastapi import FastAPI, Depends',
  'from starlette.testclient import TestClient',
  'from plugins.operations.dashboard import workspace_api',
  'from plugins.operations.workspaces import Workspaces',
  'from plugins.operations.workspace_broker import poll',
  'from plugins.operations.manual_platforms import change',
  'app=FastAPI()',
  'app.include_router(workspace_api.router, dependencies=[Depends(workspace_api.scope_dependency)])',
  'if sys.argv[1]=="https://article-body.example":',
  '    from plugins.operations.dashboard import source_api, training_api',
  '    app.add_api_route("/sources",source_api.catalog,dependencies=[Depends(workspace_api.scope_dependency)])',
  '    app.add_api_route("/training-preview",training_api.prepare,methods=["POST"],dependencies=[Depends(workspace_api.scope_dependency)])',
  'if sys.argv[1]=="https://draft.invalid":',
  '    from plugins.operations.dashboard import browser_api',
  '    from plugins.operations import readiness, login_status',
  '    app.include_router(browser_api.router, dependencies=[Depends(workspace_api.scope_dependency)])',
  'directory=Workspaces()',
  'store=directory.store()',
  's=store.scope',
  'version,policy=store.policy()',
  'policy.update(enabled=True,topic="茶",goal="阅读公开文章")',
  'if sys.argv[1]=="https://timer.example":',
  '    from datetime import datetime, UTC',
  '    policy.update(work_start="00:00",work_end="23:59",timezone="UTC" if datetime.now(UTC).hour<22 else "Asia/Shanghai")',
  'policy["modules"]["research"]=True',
  'policy["modules"]["content"]=True',
  'if sys.argv[2]=="comments":',
  '    policy["modules"]["dm"]=True',
  'store.configure(policy,version)',
  'if sys.argv[1]=="https://draft.invalid" and sys.argv[2]=="training":',
  '    from plugins.operations.dashboard import training_api',
  '    app.include_router(training_api.router,dependencies=[Depends(workspace_api.scope_dependency)])',
  '    store.put("source",dict(title="泡茶记录",text="春季泡茶时先温杯，再核对水温和时间。",visibility="public"),"tea")',
  'elif sys.argv[1]=="https://draft.invalid" and sys.argv[2]=="ordinary":',
  '    store.put("content",dict(title="茶🍵",body="春天的茶，先温杯再冲泡。用同一把壶记录水温和冲泡时长。",source_ids=[],authorship=dict(kind="human_original",declared=True)))',
  '    store.put("content",dict(title="私有内容",body="仅供自己查看",visibility="private"))',
  'params=dict(business_id=s["business_id"], topic_id=s["id"])',
  'page=change(directory,dict(action="add_platform", business_id=s["business_id"],account_id=s["account"],name="演示站",url=sys.argv[1]+"/"))["manual_platforms"][0]',
  'binding=dict(site=page["id"],account=s["account"],epoch=s["run_epoch"])',
  'with TestClient(app) as client:',
  '    for line in sys.stdin:',
  '        data=json.loads(line)',
  '        if "prepareSources" in data and sys.argv[1]=="https://article-body.example":',
  '            key=data["prepareSources"]',
  '            cards=client.get("/sources",params=dict(params,training=True,page=1)).json()',
  '            choice=dict(id=key,ticket=cards["training"]["tickets"][key])',
  '            request=dict(platform="xiaohongshu",selection=[choice])',
  '            preview=client.post("/training-preview",params=params,json=request)',
  '            assert preview.status_code==200 and not store.objects("writing_training")',
  '            assert not store.objects("source_pin") and not store.objects("content_release")',
  '            with store.connection() as db:',
  '                assert not db.execute("SELECT 1 FROM events WHERE kind IN (?,?)",("model_call","image_call")).fetchone()',
  '                assert db.execute("SELECT count(*) FROM directory.charges WHERE kind=?",("source",)).fetchone()[0]==1',
  '            print(json.dumps([200,preview.json()["selection"]]))',
  '            continue',
  '        if "draftLesson" in data and sys.argv[1]=="https://draft.invalid":',
  '            store.claim("desktop",busy=True)',
  '            route=data["draftLesson"]',
  '            if route=="enableComments" and sys.argv[2]=="comments":',
  '                workspace_api.save_pull_platforms({"platforms":[page["id"]]})',
  '                print(json.dumps([200,True]))',
  '            elif route=="inbox" and sys.argv[2]=="comments":',
  '                from plugins.operations import messages',
  '                items=messages.listing(store,account_view=True,platform=page["id"])["items"]',
  '                assert all(r["kind"]=="reply" and r["state"]=="manual" and r["flow_state"] is None for r in items)',
  '                print(json.dumps([200,[r["text"] for r in items]]))',
  '            elif route=="chooseOrigin" and sys.argv[2]=="comments":',
  '                from plugins.operations.dashboard import message_api as inbox',
  '                items=inbox.listing(source="reply",platform=page["id"])["items"]',
  '                row=inbox.detail(next(item["id"] for item in items if item["text"]=="请介绍春茶 🍃"))',
  '                inbox.update(row["id"],dict(operation="site_author",revision=row["revision"],review=row["site_reply"]["review"],text="可以，周末整理一份春茶笔记。",confirmed=True))',
  '                checked=inbox.detail(row["id"])["site_reply"]',
  '                print(json.dumps([200,dict(message=row["id"],**checked["origin"])]))',
  '            elif route=="reportReply" and sys.argv[2]=="comments":',
  '                from plugins.operations.dashboard import message_api as inbox',
  '                row=inbox.detail(data["body"]["id"])',
  '                inbox.update(row["id"],dict(operation="site_attempt",revision=row["revision"],review=row["site_reply"]["review"],confirmed=True))',
  '                checked=inbox.detail(row["id"])["site_reply"]',
  '                assert checked["state"]=="checking" and checked["origin"]["check_reply"]',
  '                print(json.dumps([200,dict(message=row["id"],**checked["origin"])]))',
  '            elif route=="checkedInbox" and sys.argv[2]=="comments":',
  '                from plugins.operations.dashboard import message_api as inbox',
  '                items=inbox.listing(source="reply",platform=page["id"])["items"]',
  '                assert sorted(i["state"] for i in items)==["manual","site_checking"]',
  '                checked=inbox.detail(next(i["id"] for i in items if i["state"]=="site_checking"))',
  '                assert not checked["reply"] and not checked["action_id"]',
  '                assert checked["site_reply"]["observation"]["state"]=="matched"',
  '                print(json.dumps([200,[i["text"] for i in items]]))',
  '            elif route=="workbook" and sys.argv[2]=="training":',
  '                body=data.get("body")',
  '                if body:',
  '                    assert body["action"] in ("paste","prepare_web","withdraw_web") and body["platform"]==page["id"]',
  '                    response=client.post("/writing-training",params=params,json=body)',
  '                else:',
  '                    response=client.get("/writing-training",params=dict(params,platform=page["id"]))',
  '                assert not store.objects("content") and not store.objects("content_release")',
  '                print(json.dumps([response.status_code,response.json()]))',
  '            elif route=="trainingTarget":',
  '                from plugins.operations.training import book',
  '                target=book.catalog(store,page["id"])["website"]',
  '                print(json.dumps([200,target]))',
  '            elif route=="moreDrafts" and sys.argv[2]=="ordinary":',
  '                for i in range(10):',
  '                    store.put("content",dict(title=f"早茶随笔 🍵 {i}",body="另一篇内容"))',
  '                store.put("content",dict(title="私有内容 🍵",body="私有内容",visibility="private"))',
  '                store.put("content",dict(title="本地记录",body="正文包含 🍵"))',
  '                print(json.dumps([200,True]))',
  '            elif route=="acquire":',
  '                login_status.observe(store,dict(worker="desktop",platform=page["id"],state="logged_in",account_id="demo-author"))',
  '                readiness.takeover(store,"desktop",True,only_if_idle=True)',
  '                print(json.dumps([200,True]))',
  '            elif route=="release":',
  '                readiness.takeover(store,"desktop",False)',
  '                with store.connection() as db:',
  '                    assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()',
  '                    assert not db.execute("SELECT 1 FROM events WHERE kind IN (?,?,?)",("model_call","usage","image_call")).fetchone()',
  '                print(json.dumps([200,True]))',
  '            elif route=="/policy":',
  '                print(json.dumps([200,dict(version=store.policy()[0])]))',
  '            else:',
  '                assert route in ("/worker/web-check","/worker/notification-lesson" if sys.argv[2]=="comments" else "/worker/draft-lesson")',
  '                response=client.post(route,params=params,json=data["body"])',
  '                print(json.dumps([response.status_code,response.json()]))',
  '            continue',
  '        if "directory" in data and sys.argv[1]=="https://directory.invalid":',
  '            body=data["directory"]',
  '            if body is None:',
  '                result=client.get("/workspaces")',
  '            else:',
  '                assert body["action"]=="add_platform" and body["account_id"]==s["account"]',
  '                assert body["business_id"]==s["business_id"] and body["url"] in ("https://first.invalid/news","https://second.invalid/forum")',
  '                result=client.post("/workspaces",json=body)',
  '            print(json.dumps([result.status_code,result.json()]))',
  '            continue',
  '        if "dailySchedule" in data and sys.argv[1]=="https://timer.example":',
  '            from plugins.operations.operator_plan import snapshot',
  '            notes=snapshot(directory,s["business_id"])["planning_limits"]',
  '            if data["dailySchedule"]=="materials":',
  '                from plugins.operations.source_library import detail',
  '                source,=store.objects("source")',
  '                assert detail(store, source["id"])["web_observations"]["reads"]==1',
  '                with store.connection() as db:',
  '                    assert db.execute("SELECT count(*) FROM directory.charges WHERE kind=?",("source",)).fetchone()[0]==1',
  '                assert not store.objects("source_pin")',
  '            else:',
  '                assert not store.objects("source")',
  '            print(json.dumps([200,notes]))',
  '            continue',
  '        if "trialReport" in data:',
  '            from evals.operations_platforms.trial_web import seed',
  '            print(json.dumps([200,seed(store,sys.argv[1],data["trialReport"])]))',
  '            continue',
  '        if "lastSlot" in data:',
  '            from evals.operations_platforms.article_capacity import fill, compete',
  '            if data["lastSlot"] == "prepare":',
  '                fill(store,binding,99)',
  '                print(json.dumps([200,"prepared"]))',
  '            else:',
  '                print(json.dumps([200,compete(client,params,data["lastSlot"])]))',
  '            continue',
  '        if "handshake" in data:',
  '            print(json.dumps([200,dict(scope=dict(business=s["business_id"],topic=s["id"],account=s["account"],epoch=s["run_epoch"]), site=page["id"])]))',
  '            continue',
  '        if "phone" in data:',
  '            result=client.post("/workspaces/phone-articles",params=params,json=data["phone"])',
  '            print(json.dumps([result.status_code,result.json()]))',
  '            continue',
  '        if "linked" in data:',
  '            from plugins.operations.source_library import detail',
  '            info=detail(store,data["linked"])',
  '            print(json.dumps([200,info.get("phone_links")]))',
  '            continue',
  '        if "phoneMaterial" in data:',
  '            from datetime import date, timedelta',
  '            from plugins.operations import source_library',
  '            catalog=source_library.catalog(store)',
  '            source,=store.objects("source")',
  '            assert catalog["selected_count"] == int(data["phoneMaterial"])',
  '            tomorrow=(date.fromisoformat(source["day"])+timedelta(days=1)).isoformat()',
  '            rows=source_library.available_sources(store,store.policy()[1],tomorrow)',
  '            assert [r["id"] for r in rows]==([source["id"]] if data["phoneMaterial"] else [])',
  '            with store.connection() as db:',
  '                assert db.execute("SELECT count(*) FROM directory.charges WHERE kind=?",("source",)).fetchone()[0]==1',
  '                assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()',
  '            print(json.dumps([200,catalog["phone_articles"]]))',
  '            continue',
  '        action=data["action"]',
  '        if action != "article_save":',
  '            assert "title" not in data and "text" not in data',
  '        if action in ("status","begin","probe","article_begin"):',
  '            poll(directory,s["account"],"desktop",True,read_protocol=2)',
  '        if action in ("pause","resume"):',
  '            response=client.post("/workspaces/search-lessons",params=params,json={**binding,**data})',
  '        else:',
  '            response=client.post("/workspaces/search-lesson",params=params,json={**binding,"worker":"desktop",**data})',
  '        if action in ("article_compare","article_byline_finish") and response.status_code==200:',
  '            from evals.operations_platforms.trial_web import verify',
  '            verify(store,response.json()["web_check"]["state"])',
  '        print(json.dumps([response.status_code,response.json()]))',
  '        if action=="article_save" and response.status_code==200:',
  '            source,=store.objects("source")',
  '            assert source["id"]==response.json()["source_id"] and source["text"]==data["text"]',
  '            assert not store.objects("content")',
  'with directory.connection() as db:',
  '    assert not db.execute("SELECT 1 FROM account_leases").fetchone()'
].join('\n')

export async function lessonService(reader, page, { training = false, comments = false } = {}) {
  const home = await mkdtemp(path.join(tmpdir(), 'ops-lessons-'))
  const child = spawn(process.env.HERMES_PYTHON || process.env.__HERMES_TEST_PYTHON || 'python3',
    ['-u', '-c', fixture, page.origin, comments ? 'comments' : training ? 'training' : 'ordinary'], { cwd: fileURLToPath(new URL('../../', import.meta.url)),
      env: { PATH: process.env.PATH, HOME: home, HERMES_HOME: home, HERMES_RUNTIME_DIR: home, PYTHONDONTWRITEBYTECODE: '1' },
      stdio: ['pipe', 'pipe', 'inherit'], timeout: page.origin === 'https://timer.example' ? 330000 : 90000 })
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
  const exited = new Promise(resolve => child.once('close', resolve))
  let revision = 0
  let sessionKey
  let recent
  async function send(data) {
    child.stdin.write(JSON.stringify(data) + '\n')
    const response = await lines.next()
    assert.ok(!response.done, 'Lesson API stopped')
    const [code, result] = JSON.parse(response.value)
    if (code !== 200) throw new Error(result.detail)
    return result
  }
  async function api(action, fields = {}) {
    const binding = action.startsWith('article_') || ['begin', 'probe', 'save', 'replace'].includes(action) ? { session: sessionKey } : {}
    const result = await send({ action, ...(['status', 'history'].includes(action) ? {} : { revision }), ...binding, ...fields })
    if (result.origin) assert.equal(result.origin, page.origin)
    if (result.session) sessionKey = result.session
    revision = result.revision
    return result
  }
  async function attempt(keyword, entry, task, interrupt) {
    const state = await api('status')
    const repair = entry && state.blocked ? state.version : undefined
    const input = entry ? { entry, repair_version: repair } : { mode: state.passes === 2 ? 'search' : 'trial' }
    const permit = await api(entry ? 'probe' : 'begin', { ...input, keyword, guard_version: 1 })
    const token = { attempt: permit.attempt }
    const session = reader.authorizedPage(page, permit, async (action, fields) => {
      if (fields.phase === interrupt) {
        const paused = await api('pause', { version: state.version })
        assert.equal(paused.paused, true)
        assert.equal(paused.quality.search.running, 0)
        assert.equal(paused.passes, 2)
      }
      return api(action, fields)
    }, repair)
    try {
      const result = await task(session)
      await api(entry ? 'suggest' : 'finish', { ...token, ...(entry ? result : { ids: result.ids }) })
      if (input.mode === 'search') recent = { search: permit.attempt, ids: result.ids }
      return result
    } catch (error) {
      if (interrupt) {
        assert.equal((await api('status')).paused, true)
        const resumed = await api('resume', { version: state.version })
        assert.equal(resumed.passes, 2)
      } else if (error instanceof reader.SearchDrift) {
        await api('drift', { ...token, reason: error.reason })
      } else {
        await api('cancel', { ...token, reason: error instanceof reader.SearchInterrupted ? error.reason : 'blocked' })
      }
      throw error
    }
  }
  return {
    send,
    api,
    results: () => recent,
    save: rule => api('save', { rule }),
    replace: rule => api('replace', { rule }),
    probe: (scan, entry, word) => attempt(word, entry, host => reader.probeEntry(host, scan, entry, word)),
    search: (rule, word, stop) => attempt(word, null, host => reader.replaySearch(host, rule, word), stop),
    async close() {
      child.stdin.end()
      const status = await exited
      await rm(home, { recursive: true, force: true })
      assert.equal(status, 0)
    }
  }
}
