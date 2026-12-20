"""Use an ordinary v0.3.0 working copy with a recycled citation, never a publishable article."""

TITLE = "引用复核演练"
BODY = "核对这份稿件的引用并保留正文。"
DRAFT = "upgrade-citations"


def seed(store, enforce):
    from plugins.operations import recycle, writing_drafts
    from plugins.operations.writing_document import from_plain

    store.put("source", {"title": "已回收的演练资料", "text": "已移除的引用内容"}, "removed-demo")
    fields = {"title": TITLE, "document": from_plain(BODY), "document_version": 1,
              "source_ids": ["original", "removed-demo"]}
    writing_drafts.create(store, {"request_id": "start-citations", "id": DRAFT, "first_save": fields})
    body = {"kind": "materials", "material": "source", "ids": ["removed-demo"],
            "business_id": store.scope["business_id"], "topic_id": store.scope["id"]}
    impact = recycle.change(store.workspace, dict(body, action="preview"))
    enforce(impact["counts"]["references"] == 1, "旧版未识别草稿引用")
    recycle.change(store.workspace, dict(body, action="delete", ticket=impact["ticket"]))


def exercise(stage, store, enforce, *, window):
    from plugins.operations import writing_drafts as drafts

    if stage == "seed":
        seed(store, enforce)
    if stage == "upgrade" and not window:
        draft = drafts.detail(store, DRAFT)
        choices = drafts.editor_choices(store, DRAFT, "", "")
        enforce(not draft["preview"]["can_submit"] and choices["missing_source_ids"] == ["removed-demo"],
                "新版未识别失效来源")
        fields = dict(drafts.fields(draft), source_ids=["original"])
        drafts.save(store, DRAFT, dict(fields, request_id="repair-citations", expected_revision=1))
    # In window mode only the actual renderer may edit the working copy.
    draft = drafts.detail(store, DRAFT)
    original = stage == "seed"
    enforce(draft["revision"] == (1 if original else 2), "草稿未保存或存在重复保存")
    enforce(draft["title"] == TITLE and draft["preview"]["body"] == BODY, "标题或正文被修改")
    enforce(draft["source_ids"] == (["original", "removed-demo"] if original else ["original"]),
            "有效来源丢失或失效引用重新出现")
    enforce(draft["preview"]["can_submit"] == (not original), "预览检查与实际引用不符")
    enforce(not draft.get("last_submission") and not store.objects("content") and not store.objects("content_release"),
            "清理引用不应交审、排期或发布")
    with store.connection() as db:
        enforce(db.execute("SELECT kind FROM objects WHERE id='removed-demo'").fetchone()[0] == "recycled_source",
                "清理草稿引用改变了回收站状态")
    if stage == "return":
        print("working draft repaired once, retained text and source, no submission")
