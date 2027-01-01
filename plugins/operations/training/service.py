"""Durable, revision-bound training requests. Model work runs outside write transactions."""
import re
import time

from .. import model_errors
from ..operator_memory import identity
from ..writing_drafts import DraftConflict
from . import book, coach, creative, library, materials, proposals, submission


def replay(data, body):
    previous = data["requests"].get(body["request_id"])
    if not previous:
        return None
    if previous["digest"] != identity(body):
        raise DraftConflict("同一请求不能更换训练内容")
    return previous["selected"], previous["notice"]


def remember(data, body, result):
    data["requests"][body["request_id"]] = dict(digest=identity(body), selected=result[0], notice=result[1], at=time.time())
    if len(data["requests"]) > 120:
        del data["requests"][min(data["requests"], key=lambda k: data["requests"][k]["at"])]


def mutate(store, body):
    request = body.get("request_id")
    if not isinstance(request, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,90}", request):
        raise ValueError("缺少训练请求编号")
    platform = body["platform"]
    version, policy = store.policy()
    with store.connection() as db:
        data, current, _, _ = book.load(store, db, platform, version, policy)
        prior = replay(data, body)
    if prior:
        return book.catalog(store, platform, *prior)
    if "proposal" in body and body["action"] != "topic_trial":
        raise ValueError("请从选题试写入口重新选择")
    if body["action"] in coach.ACTIONS or body["action"] == "topic_trial":
        result = generate(store, body, version, policy)
    elif body["action"] in ("submit", "submit_images"):
        result = handoff(store, body, version, policy)
    else:
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            data, current, _, _ = book.load(store, db, platform, version, policy, body)
            if body["action"] in library.ACTIONS:
                result = library.change(db, data, current, policy, body)
            elif body["action"] == "creative_edit":
                from .. import creative_profile, writing_preferences
                creative_profile.update(db, policy, current, body)
                writing_preferences.persist(db, current)
                result = body.get("version_id", ""), "已更新创作偏好，请重新生成选题。已有稿件保持不变。"
            elif body["action"] in ("prepare_web", "withdraw_web"):
                from . import web_candidates
                result = web_candidates.change(store, db, data, current, policy, version, body)
            else:
                selected = book.manual(db, data, current, policy, body)
                result = selected, "已保存到训练室"
            remember(data, body, result)
            book.save(db, data, current)
    return book.catalog(store, platform, *result)


def handoff(store, body, version, policy):
    platform = body["platform"]
    with store.connection() as db:
        db.execute("BEGIN")
        data, current, _, _ = book.load(store, db, platform, version, policy, body)
        prepared = submission.prepare(store, db, data, current, policy, version, body)
    if "saved" in prepared:
        return body["version_id"], "此版本已提交，不会重复创建"
    content = submission.build(store, prepared, policy, version)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        data, current, _, _ = book.load(store, db, platform, version, policy, body)
        pending = submission.commit(store, db, data, current, policy, body, prepared, content)
        result = body["version_id"], "已提交到待审核，未排期、未发布"
        remember(data, body, result)
        book.save(db, data, current)
    if pending:
        from ..folder_files import flush
        flush(store, "content", book.locate(data, body["version_id"])[1]["handoff"])
    return result


def generate(store, body, version, policy):
    token = book.uid()
    if not store.lease(token):
        raise ValueError("当前主题有任务在运行，请稍后再试")
    try:
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            data, current, _, stamp = book.load(store, db, body["platform"], version, policy, body)
            topic = proposals.verify(store, db, policy, version, body)
            exercise = dict(body, action="generate") if body["action"] == "topic_trial" else body
            job, context = coach.inputs(db, store, data, current, exercise, policy, topic=topic)
            remember(data, body, (job["parent"], "上一请求已经受理，请刷新查看结果，避免重复调用"))
            book.save(db, data, current)
            next_stamp = identity(stamp, data["revision"])
        problem = ""
        try:
            answer = coach.run(store, policy, context)
        except (model_errors.ModelServiceUnavailable, model_errors.ModelOutputError, ValueError,
                TimeoutError, ConnectionError, RuntimeError) as error:
            answer = None
            problem = str(error)[:180] or "模型调用未完成"
        store.renew()
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            data, current, _, _ = book.load(store, db, body["platform"], version, policy, {**body, "stamp": next_stamp})
            if body["action"] == "topic_trial":
                proposals.verify(store, db, policy, version, body)
            else:
                creative.validate(store, db, policy, job.get("creative_topic"))
            if job["parent"]:
                materials.validate(db, policy, current, body["platform"], book.locate(data, job["parent"])[0])
            for key, signature in job["links"].items():
                materials.source(db, policy, key, signature)
            # A recycled source can invalidate an indirect example or vote
            # without changing this job's direct links or workbook revision.
            if identity(*coach.guidance(db, data, current, policy, body["platform"], job)) != job["guidance_stamp"]:
                raise DraftConflict("训练参考依据已变化，请核对学习记录后重新试写")
            result = complete(store, db, data, job, context, answer, problem)
            remember(data, body, result)
            book.save(db, data, current)
        return result
    finally:
        store.release(token)


def complete(store, db, data, job, context, answer, problem):
    tokens = coach.receipt(db, store)
    if tokens is not None:
        data["tokens"] = data.get("tokens", 0) + tokens
    elif getattr(store, "last_budget_id", None):
        data["unknown"] = data.get("unknown", 0) + 1
    try:
        if problem:
            raise ValueError(problem)
        return coach.finish(data, job, context, answer, tokens)
    except ValueError as error:
        if job["action"] in ("learn", "rewrite", "next"):
            return job["parent"], "批改已保留，学习未完成，请重试。" + str(error)
        return job["parent"], "试写未完成，请重试。" + str(error)
