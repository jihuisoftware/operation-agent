"""Check saved working copies before installing a portable business."""
from . import writing_drafts as drafts

INVALID = "备份中的写作草稿记录不完整或与保存版本不一致，请从原业务重新导出"


def _check_fields(data):
    # Validate the document as the editor does. A saved draft may have incomplete
    # references or images and need correction, so publication checks do not apply.
    fields = drafts.fields(data)
    if type(data["document_version"]) is not int or drafts.input_digest(data) != data["input_digest"]:
        raise ValueError(INVALID)
    origin = data["origin"]
    if not isinstance(origin, dict) or origin.get("kind") not in ("original", "derived"):
        raise ValueError(INVALID)
    if origin["kind"] == "derived" and fields["original"]:
        raise ValueError(INVALID)
    if "has_content" in data and data["has_content"] is not drafts.has_content(fields):
        raise ValueError(INVALID)


def verify(business, topic, row):
    data = row["data"]
    if not isinstance(data, dict):
        raise ValueError(INVALID)
    try:
        if (row["id"] != drafts.key(data["id"]) or data.get("business_id", business) != business
                or data.get("topic_id", topic) != topic or type(data["revision"]) is not int
                or data["revision"] < 1 or type(data["archived"]) is not bool):
            raise ValueError(INVALID)
        _check_fields(data)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(INVALID) from exc
