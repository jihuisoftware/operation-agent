"""Detach imported rows from analysis, preserving exact batch membership until expiry."""

import json
from .store import encoded


def inspect(db, kind, keys):
    datasets = {}
    batches = []
    for key in keys:
        if kind == "batch":
            batch = db.execute(
                "SELECT * FROM business_batches WHERE id=?", (key,)
            ).fetchone()
            if not batch:
                raise ValueError("导入记录已变化，请刷新")
            batches.append(dict(batch))
            key = batch["dataset_id"]
        row = db.execute(
            "SELECT * FROM business_datasets WHERE id=?", (key,)
        ).fetchone()
        if not row:
            raise ValueError("数据集已变化，请刷新")
        datasets[key] = dict(row)
    if kind == "dataset":
        for key in keys:
            batches.extend(
                dict(b)
                for b in db.execute(
                    "SELECT * FROM business_batches WHERE dataset_id=? ORDER BY id",
                    (key,),
                )
            )
    first = next(iter(datasets.values()))
    return dict(
        name=json.loads(first["data"])["name"], datasets=datasets, batches=batches
    )


def remove(db, info):
    batch_ids = {row["id"] for row in info["batches"]}
    for key, row in info["datasets"].items():
        if info["material"] == "dataset":
            db.execute("DELETE FROM business_datasets WHERE id=?", (key,))
        else:
            data = json.loads(row["data"])
            data["batches"] = [b for b in data["batches"] if b not in batch_ids]
            if not data["batches"]:
                data["active"] = False
            db.execute(
                "UPDATE business_datasets SET version=version+1,data=? WHERE id=?",
                (encoded(data), key),
            )
    db.executemany(
        "DELETE FROM business_batches WHERE id=?", [(key,) for key in batch_ids]
    )


def finish(db, info, restore):
    if not restore:
        db.executemany(
            "DELETE FROM child.business_rows WHERE batch_id=?",
            [(b["id"],) for b in info["batches"]],
        )
        return
    for key, item in info["datasets"].items():
        current = db.execute(
            "SELECT * FROM child.business_datasets WHERE id=?", (key,)
        ).fetchone()
        if info["material"] == "dataset":
            if current:
                raise ValueError("已有同名标识的数据集，无法覆盖")
            data = json.loads(item["data"])
            data["active"] = False
            db.execute(
                "INSERT INTO child.business_datasets VALUES (?,?,?)",
                (key, item["version"] + 1, encoded(data)),
            )
        else:
            if not current:
                raise ValueError("请先恢复所属数据集")
            data = json.loads(current["data"])
            old = json.loads(item["data"])["batches"]
            restored = {b["id"] for b in info["batches"] if b["dataset_id"] == key}
            active = set(data["batches"])
            # Preserve newer imports and earlier independent restores. A replacement
            # with no common batches restores history only, never changes active totals.
            if active.issubset(old) or active.intersection(old):
                data["batches"] = [b for b in old if b in active | restored] + [
                    b for b in data["batches"] if b not in old
                ]
            db.execute(
                "UPDATE child.business_datasets SET version=version+1,data=? WHERE id=?",
                (encoded(data), key),
            )
    for batch in info["batches"]:
        db.execute(
            "INSERT INTO child.business_batches VALUES (?,?,?,?)",
            tuple(batch[k] for k in ("id", "dataset_id", "digest", "data")),
        )


def check_import(db, identity, batch):
    if db.execute(
        """SELECT 1 FROM objects WHERE kind='pending_import_removal' AND
       (json_extract(data,'$.dataset')=? OR json_extract(data,'$.batch')=?)""",
        (identity, batch),
    ).fetchone():
        raise ValueError("该数据集或批次已在回收站，请先恢复或彻底删除")
