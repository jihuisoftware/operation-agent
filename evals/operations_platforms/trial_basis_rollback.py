"""Earlier plugins can record a manual publication without destroying local draft evidence."""
from unittest.mock import patch

from package_upgrade import enforce
from trial_generation_rollback import seed
from version_steps import replay

BASE = "47ad6c3286288eb718c45bd4223c5fdb6dd08173"
STAGES = dict(original="legacy", generate="active", register="legacy", measure="active", replace="legacy", reopen="active")
URL = "https://www.douyin.com/video/123456"


def generate(store, data):
    from plugins.operations import model, operator_research, platform_trials
    from tests.plugins.test_operations_advice_evidence import author
    from tests.plugins.test_operations_trial_generation import DRAFT

    choice = author(store)
    store.daily_slot = "operator:trial:" + data["key"]
    with patch.object(model, "generate", return_value=DRAFT) as transport:
        operator_research.trial(store, store.policy()[1], data["day"])
        transport.assert_called_once()
    draft, = platform_trials.drafts(store)
    basis = draft["basis"]
    enforce(basis["state"] == "unchanged" and basis["sources"]["total"] == 1
            and basis["experience"]["total"] == 1, "原始资料与经验未记录")
    data.update(draft=draft["id"], original=store.objects("platform_draft"), choice=choice)


def register(store, data):
    from plugins.operations import platform_trials
    from tests.plugins.test_operations_advice_evidence import decide

    draft, = platform_trials.drafts(store)
    enforce("basis" not in draft and "references" not in draft, "旧版读到了内部依据")
    decide(store, data["choice"], "observe")
    receipt = platform_trials.record(store, data["draft"], dict(epoch=store.scope["run_epoch"], revision=0,
                                     action="release", account_id="author", url=URL))
    enforce(receipt["url"] == URL and receipt["revision"] == 1, "旧版未能登记已有作品")


def measure(store, data):
    from plugins.operations import platform_trials

    draft, = platform_trials.drafts(store)
    basis = draft["basis"]
    enforce(basis["state"] == "changed" and basis["experience"]["changed"] == 1
            and basis["sources"]["changed"] == 0, "未按原经验单独复核")
    command = dict(epoch=store.scope["run_epoch"], action="measure", revision=1, day=data["day"], window_hours=24,
                   name="咨询", definition="按提问者去重", value=3, unit="人")
    receipt = platform_trials.record(store, data["draft"], command)
    enforce(receipt["revision"] == 2 and len(receipt["measurements"]) == 1, "原作品指标没有保留")


def replace(store, data):
    from plugins.operations import platform_trials
    from tests.plugins import test_operations_platform_editions as research

    draft, = platform_trials.drafts(store)
    enforce(draft["publication_url"] == URL and draft["revision"] == 2, "回退改变了登记状态")
    research.replace(store)
    research.replace(store, research.FIRST)


def reopen(store, data):
    from plugins.operations import platform_trials

    draft, = platform_trials.drafts(store)
    basis = draft["basis"]
    enforce(basis["experience"]["changed"] == basis["sources"]["changed"] == 1, "恢复同文后误用原依据")
    enforce(draft["publication_url"] == URL and draft["publication_account"] == "author"
            and draft["revision"] == 2 and draft["measurements"][0]["value"] == 3, "原作品与指标不一致")
    enforce(data["choice"]["id"] not in str(draft) and "references" not in draft, "泄露内部版本标识")


def stage(store, operation, data):
    handlers = dict(original=seed, generate=generate, register=register, measure=measure, replace=replace, reopen=reopen)
    handlers[operation](store, data)
    if "original" in data:
        enforce(store.objects("platform_draft") == data["original"], "回读修改了原始样稿")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL "
                               "SELECT 1 FROM write_permits UNION ALL SELECT 1 FROM directory.charges").fetchone(),
                "登记或核对产生了外部动作、写入许可或扣额")
    return data


if __name__ == "__main__":
    replay(__file__, "ops-trial-basis-", BASE, "platform_trials", STAGES, stage)
