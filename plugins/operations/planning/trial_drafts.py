"""Ordinary platform trials have one revocable input snapshot and one commit point."""
from dataclasses import dataclass
import json

from .. import execution_pause, platform_evidence, trial_basis, web_control, writing_preferences as prefs
from ..business_run import active
from ..operator_memory import identity
from ..operator_targets import account_identity
from ..outcomes import StageSkipped
from ..policy import local_day, stored_policy
from ..session_authority import revision
from ..writing_drafts import DraftConflict
from ..writing_style import DRAFT_RULES, WRITING_RULES
from . import trials

PROMPT = (
    WRITING_RULES + DRAFT_RULES + "按目标平台习惯和试运营任务生成可供人工审核的平台样稿，返回 title、body、metric。"
    "metric 写明复盘时要观察的指标。结合目标受众、近期平台研读和前次复盘，未核实的信息不要写入正文。"
)


def _account(store, db, row):
    slot, platform = store.scope["account"], row["platform"]
    if web_control.scope_account(store, db) != slot or web_control.block_reason(db):
        raise StageSkipped("试运营账号已变化或由用户接管")
    observation = db.execute("""SELECT json_extract(record,'$.state'),json_extract(record,'$.account_id')
                                FROM directory.account_logins WHERE account_id=? AND platform=?""",
                             (slot, platform)).fetchone()
    expected = row.get("account")
    if expected != "人工发布":
        if (not expected or not observation or tuple(observation) != ("logged_in", expected)
                or account_identity(db, slot, platform) != expected):
            raise StageSkipped("试运营账号未确认，请在运营平台核对登录状态")
    elif observation and observation[0] in ("unknown", "verification"):
        raise StageSkipped("试运营平台身份未确认，请先核对")
    return (slot, revision(db, "binding", store.scope["business_id"]),
            revision(db, "scheduled_login", slot + ":" + platform), web_control.revision(store, db))


def _owner(store, db, day, slot, version):
    execution_pause.guard(store, db=db)
    if store.daily_slot != slot or not active(store, db):
        raise StageSkipped("试运营业务或任务已切换")
    if store.current_run_id and not db.execute(
        """SELECT 1 FROM runs WHERE id=? AND stage='trial' AND slot=? AND day=? AND version=? AND state='running'""",
        (store.current_run_id, slot, day, version),
    ).fetchone():
        raise StageSkipped("试运营执行记录已结束或中断")
    if store.manual_run_id and db.execute(
        "SELECT 1 FROM objects WHERE id=? AND json_extract(data,'$.state')='cancelled'", (store.manual_run_id,)
    ).fetchone():
        raise StageSkipped("试运营任务已取消")
    task = db.execute("""SELECT id,revision,instruction,state,policy_version FROM operator_tasks
                         WHERE epoch=? AND day=? AND stage='trial' AND slot=?""",
                      (store.scope["run_epoch"], day, slot)).fetchone()
    if getattr(store, "plan_task_id", None) != (task["id"] if task else None):
        raise StageSkipped("试运营任务归属已变化")
    if task and (task["state"] != "ready" or task["policy_version"] != version
                 or task["instruction"] != (getattr(store, "plan_instruction", "") or "")):
        raise StageSkipped("试运营安排已变化，请重新核对任务")
    return (store.scope["run_epoch"], store.current_run_id, store.manual_run_id,
            (task["id"], task["revision"]) if task else None)


def _style(store, db, platform, version, policy, task):
    try:
        current, _, token, rows = prefs.editor(store, db, platform, version, policy)
        skill, _, _ = prefs.compose_inputs(db, current, policy, platform, task, rows=rows)
    except DraftConflict as exc:
        raise StageSkipped("试运营写作依据已变化") from exc
    return skill, token


@dataclass(frozen=True)
class Trial:
    key: str
    day: str
    stamp: str
    inputs: dict
    metadata: dict
    references: dict

    def check(self, store, db):
        row = trials.current(store, db, self.key)
        latest = prepare(store, db, self.day, row)
        if self.stamp != latest.stamp:
            raise StageSkipped("试运营安排、账号或创作依据已变化，本次样稿未保存")

    def generate(self, store, policy):
        from ..model import generate

        result = generate(store, policy, self.day, PROMPT, self.inputs)
        fields = ("title", "body", "metric")
        if not all(isinstance(result.get(k), str) and result[k].strip() for k in fields):
            raise ValueError("试运营样稿缺少标题、正文或复盘指标")
        draft = {**self.metadata, **{field: result[field].strip() for field in fields}}
        store.put("platform_draft", draft, "trial:" + self.key + ":" + self.day, trial_review=self)
        return "试运营样稿已保存，等待人工审核"


def prepare(store, db, day, candidate, expected_policy=None):
    from ..operator_research import memory_input
    from ..operator_experiments import account_trials

    version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
    policy = stored_policy(json.loads(raw))
    if (not policy["enabled"] or policy["paused"] or day != local_day(policy)
            or (expected_policy is not None and expected_policy != policy)):
        raise StageSkipped("试运营日期或主题设置已变化")
    key = candidate["id"]
    owner = _owner(store, db, day, "operator:trial:" + key, version)
    account = _account(store, db, candidate)
    if trials.content_reserved(db, day, store.scope["run_epoch"]):
        raise StageSkipped("已有人工安排的写稿任务，保留原任务和写稿额度")
    trials.capacity(db, day, candidate, policy["draft_goal"])
    versions = platform_evidence.editions(db, policy, day, candidate)
    row = platform_evidence.project_versions(candidate, versions)
    task = getattr(store, "plan_instruction", "") or row["trial_task"]
    skill, style = _style(store, db, row["platform"], version, policy, task)
    inputs = {
        "platform": row["platform"], "task": task, "style": policy["style"],
        "writing_skill": prefs.instructions(skill), "evidence": row["reason"],
        "findings": row.get("findings", [])[:8], "unknowns": row.get("unknowns", []),
        "prior_conclusion": row.get("conclusion", "") if row.get("metric_ids") else "",
        "audience": row.get("audience"),
        "metric": row.get("metric"), "goal": policy["goal"], "brand": policy["brand"],
    }
    history = []
    if getattr(store, "plan_task_id", None):
        principal = row["account"] if row["account"] != "人工发布" else ""
        history = account_trials(db, store.scope, day, row["platform"], principal)
        inputs["prior_trials"] = [trial for _, trial in history]
    # The model gateway recognizes business_experience and will not retrieve
    # a second, potentially different set after we leave this snapshot.
    inputs = memory_input(store, day, PROMPT, inputs, db=db)
    metadata = {
        "writing_skill": {k: v for k, v in skill.items() if k != "examples"},
        "trial_started": row["started"], "platform": row["platform"], "day": day,
        "account": row["account"], "review_on": row["review_on"], "candidate_id": key,
    }
    references = trial_basis.capture(candidate, versions, inputs, history, getattr(store, "plan_task_id", None))
    stamp = identity(version, owner, account, row["revision"], style, inputs, metadata, references,
                     getattr(store, "flow_inputs", None) or None)
    return Trial(key, day, stamp, inputs, metadata, references)
