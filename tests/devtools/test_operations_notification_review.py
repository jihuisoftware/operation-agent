"""Both debug modes draft from the account inbox without opening conversations or sending."""
import pytest

from devtools.operations_debug import invoke
from plugins.operations import messages, workflow
from plugins.operations.store import Store


@pytest.mark.parametrize("quick",[False,True])
def test_selected_notification_debug_only_proposes_for_comments_and_follows(tmp_path,monkeypatch,quick):
    store=Store(tmp_path/"notifications.db")
    version,policy=store.policy()
    policy.update(enabled=True,paused=False,topic="主题",goal="生成方案")
    policy["modules"]["dm"]=True
    version=store.configure(policy,version)
    for source in ("reply","follow","reaction","dm"):
        messages.read_items(store,source,"me",[{"id":source,"text":source,"inbound":True,"follows_me":True}],auto=False,day="2026-11-30")
    calls=[]
    def propose(*args):
        kind=args[-1]["kind"]
        calls.append(kind)
        return {"actions":["like"] if kind=="reply" else [],"reply":"","reason":"按通知决定"}
    monkeypatch.setattr(workflow,"generate",propose)
    monkeypatch.setattr(workflow,"browser",lambda *_:pytest.fail("方案调试不能访问私聊或发送互动"))
    outcome=invoke(store,"dm",policy,"2026-11-30",version,quick=quick)
    assert outcome["state"]=="completed" and "2 条通知" in outcome["detail"]
    assert sorted(calls)==["follow","reply"]
    assert messages.listing(store,account_view=True)["total"]==3
    assert messages.listing(store,state="flow_review",account_view=True)["total"]==2
    assert store.claim("worker") is None
