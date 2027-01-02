"""Reserve the topic and directory together before dependent object writes."""
from .folder_files import KINDS, image_record_key
from .outcomes import StageSkipped


def insert(store, db, kind, identity, data, trial_review):
    from .store import encoded, now_iso

    if trial_review is not None or (store.workspace and (kind == "metric" or (kind in KINDS and kind != "asset"))):
        db.execute("BEGIN IMMEDIATE")
    if trial_review is not None:
        trial_review.check(store, db)
    key = image_record_key(db, kind, identity, data) if kind in ("asset", "source_image") else identity
    changed = db.execute("INSERT OR IGNORE INTO objects VALUES (?,?,?,?)",
                         (key, kind, encoded(data), now_iso())).rowcount
    if trial_review is not None:
        from .trial_basis import record

        if not changed:
            raise StageSkipped("本次试运营已有记录，未覆盖原稿")
        record(store, db, key, data, trial_review.references)
    return key, changed
