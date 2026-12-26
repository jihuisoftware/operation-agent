"""Read one public note, decide on that note alone, then revalidate before writing."""

import base64
from io import BytesIO

import httpx
from PIL import Image

from . import comment_generation, interaction_intake, session_authority
from .action_admission import ActionDeferred
from .comment_candidates import duplicate, prior_notes
from .execution.principals import ReservedEffect
from .debug_authorization import action_limit
from .model_budget import remaining_calls
from .outcomes import StageSkipped
from .policy import interaction_copy


def _pictures(urls):
    from .image_comparison import decode
    from .publication_images import image_bytes

    parts = []
    for url in urls:
        try:
            picture = decode(image_bytes(url))
        except (ValueError, OSError, httpx.HTTPError, Image.DecompressionBombError):
            continue
        picture.thumbnail((768, 1024))
        output = BytesIO()
        picture.convert("RGB").save(output, format="JPEG", quality=85)
        uri = "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode()
        parts.append({"type": "image_url", "image_url": {"url": uri}})
    return parts


def _skip(reason):
    return {"state": "skipped", "reason": reason}


def _read(store, policy, item, account):
    from .workflow import browser

    result = browser(store, "inbox", {
        "kind": "comment", "read_comment": True, "target": item["id"], "account_id": account,
        "inventory_url": item.get("inventory_url"), "keywords": policy["keywords"],
    })
    if result.get("error"):
        return _skip("目标笔记未加载或已失效，未打开详情")
    if "items" in result:
        raise ValueError("执行窗口仅返回了搜索列表，请更新桌面端后重新读取笔记详情")
    if (result.get("target") != item["id"] or result.get("account_id") != account
            or result.get("ready") is not True):
        return _skip("未核对到当前账号下的目标笔记详情")
    if result.get("already_commented"):
        return _skip("已在原帖看到当前账号的评论")
    return result


def _proposal(output, target):
    actions = output.get("actions")
    if not actions:
        reason = output.get("skip_reason") or output.get("reason")
        if isinstance(reason, str) and reason.strip():
            return None, "模型未选中：" + " ".join(reason.split())[:160]
        return None, "模型未生成评论，未提供具体原因"
    if not isinstance(actions, list) or len(actions) != 1 or not isinstance(actions[0], dict):
        return None, "模型未返回唯一的评论提案"
    if actions[0].get("id") != target:
        return None, "候选编号与当前笔记不匹配"
    return actions[0], ""


def _decide(store, policy, day, account, item, detail):
    images = detail.get("images", [])
    comments = detail.get("comments", [])
    if not all(isinstance(rows, list) and all(isinstance(v, str) for v in rows) for rows in (images, comments)):
        return None, "笔记图片或评论列表格式无效"
    images = images[:3]
    parts = _pictures(images)
    body, title = detail.get("body", ""), detail.get("title", "")
    if not isinstance(body, str) or not isinstance(title, str) or not (body.strip() or parts):
        return None, "没有可读取的正文或图片"
    candidate = {"id": item["id"], "title": title[:300], "body": body[:8000],
                 "comments": [text[:300] for text in comments[:10]], "images_read": len(parts),
                 "images_unavailable": len(images) - len(parts)}
    store.progress("已读取笔记详情", {"target": item["id"], "body_chars": len(body),
                   "comments": len(candidate["comments"]), "images_read": len(parts),
                   "images_unavailable": len(images) - len(parts)})
    output = comment_generation.generate_proposals(
        store, policy, day, "comment", [candidate], account=account, image_parts=parts,
    )
    return _proposal(output, item["id"])


def _attempt(store, policy, day, version, account, item):
    from .workflow import browser

    authority = session_authority.capture(store, account)
    detail = _read(store, policy, item, account)
    if detail.get("state") == "skipped":
        return detail
    if session_authority.capture(store, account) != authority:
        raise ValueError(session_authority.STALE)
    proposal, reason = _decide(store, policy, day, account, item, detail)
    if not proposal:
        return _skip(reason)
    if session_authority.capture(store, account) != authority:
        raise ValueError(session_authority.STALE)
    try:
        text, knowledge = interaction_copy("comment", proposal, policy["knowledge"])
    except ValueError as exc:
        return _skip(str(exc))
    if text.strip() in {value.strip() for value in detail.get("comments", [])}:
        return _skip("与原帖已有评论重复")
    context = {"title": detail.get("title", ""), "body": detail.get("body", ""), "images": detail.get("images", [])[:3]}
    action = {"kind": "comment", "account_id": account, "target": item["id"], "item": item,
              "text": text, "knowledge_ids": knowledge, "reason": proposal.get("reason", ""),
              "inventory_url": item.get("inventory_url"), "keywords": policy["keywords"], "comment_context": context}
    try:
        identity = store.reserve_action(action, version, day)
    except ReservedEffect as exc:
        return duplicate(str(exc))
    except ActionDeferred as exc:
        blocker = exc.result["blocking_action"]
        if store.workspace and blocker.get("topic_id") != store.scope["id"]:
            return duplicate("共用账号的其他主题仍有评论在处理，请稍后核对")
        return duplicate(str(exc), blocker["id"])
    if not identity:
        return duplicate("该笔记已处理或由其他主题负责")
    result = browser(store, "interact", action, identity)
    return {**result, "action_id": identity}


def _record(store, item, account, day, outcome):
    skipped = outcome.get("state") == "skipped"
    reason = outcome.get("reason", "") if skipped else ""
    target = item["id"]
    if not outcome.get("duplicate_target"):
        store.put("inbox", {**item, "account_id": account, "day": day, "kind": "comment",
                           "state": "needs_review" if skipped else "proposed", "reason": reason},
                  f"{account}:comment:{target}")
    if skipped:
        event = {"day": day, "target": target, "reason": reason,
                 "title": " ".join(str(item.get("text", "")).split())[:64]}
        if outcome.get("prior_action_id"):
            event["prior_action_id"] = outcome["prior_action_id"]
        store.event("comment_skipped", event)
    return {**outcome, "target": target}


def run_comments(store, policy, day, version, account):
    store.progress("处理阶段：检查主动评论候选")
    inventory = interaction_intake.inventory(store, policy, day, "comment", account)
    candidates = [{**row, "inventory_url": inventory.get("url")} for row in inventory["items"][:30]
                  if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"].strip()]
    if not candidates:
        raise StageSkipped("没有可用的主动评论候选")
    prior = prior_notes(store, account, candidates)
    limit = action_limit(store, policy, "comment")
    # One decision per detail page. Bound exploration even if every note is declined.
    read_limit = max(3, limit * 2)
    results = []
    attempted = read = 0
    for item in candidates:
        if item["id"] in prior:
            outcome = prior[item["id"]]
        elif attempted >= limit:
            outcome = _skip("本轮评论尝试已达上限")
        elif read >= read_limit:
            outcome = _skip("本轮详情读取已达上限")
        elif remaining_calls(store, policy, day) <= 0:
            outcome = _skip("本轮模型调用额度已用完")
        else:
            read += 1
            store.progress("正在读取候选笔记详情", {"target": item["id"]})
            outcome = _attempt(store, policy, day, version, account, item)
            attempted += int(bool(outcome.get("action_id")))
        prior[item["id"]] = duplicate("本轮已检查或跳过相同笔记，不重复读取")
        results.append(_record(store, item, account, day, outcome))
    return results
