"""Use identical eligibility rules for ranking, model admission and actual reviews."""

import json

SCHEMA = """
CREATE INDEX IF NOT EXISTS resource_review_day ON resources(
 business_id,json_extract(data,'$.topic_id'),json_extract(data,'$.review_on'))
 WHERE kind IN ('candidate','experience');
"""
DUE = """ FROM directory.resources WHERE business_id=:business AND kind IN ('candidate','experience')
    AND json_extract(data,'$.topic_id')=:topic AND json_extract(data,'$.review_on')<=:day
    AND json_extract(data,'$.status') IN ('observing','adopted','trial')
    AND coalesce(json_extract(data,'$.awaiting_renewal'),0)=0 AND coalesce(json_extract(data,'$.question'),'')=''
    AND coalesce(json_extract(data,'$.last_review'),'')!=:day
    AND coalesce(nullif(json_extract(data,'$.valid_until'),''),:day)>=:day"""


def params(store, day):
    return {"business":store.scope["business_id"],"topic":store.scope["id"],"day":day}


def count(store, db, day):
    return db.execute("SELECT count(*)" + DUE, params(store, day)).fetchone()[0]


def items(store, db, day):
    return [
        json.loads(row[0])
        for row in db.execute(
            "SELECT data"
            + DUE
            + " ORDER BY json_extract(data,'$.review_on'),id LIMIT 12",
            params(store, day),
        )
    ]
