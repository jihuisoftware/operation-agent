"""One current manuscript per count, before pagination. The review label grants no authority."""
OUTCOMES = ('approved', 'revise', 'incomplete', 'pending')
# Retain conservative labels for older decisions with no structured failure stage.
OUTCOME = """CASE
    WHEN json_extract(r.data,'$.state') NOT IN ('cancelled','invalidated') AND
         json_extract(r.data,'$.reviewer')='human' THEN 'approved'
    WHEN json_extract(c.data,'$.require_operator_release')=1 OR json_extract(c.data,'$.automatic_review.outcome')='manual' THEN 'pending'
    WHEN json_extract(c.data,'$.automatic_review.approved')=1 THEN 'approved'
    WHEN json_extract(c.data,'$.automatic_review.outcome') IN ('incomplete','revise')
        THEN json_extract(c.data,'$.automatic_review.outcome')
    WHEN json_extract(c.data,'$.cover_technical')=1 AND length(json_extract(c.data,'$.cover_error'))>0 THEN 'incomplete'
    WHEN json_extract(c.data,'$.automatic_review.retry_pending')=1
        OR json_extract(c.data,'$.automatic_review.check_interrupted')=1
        OR json_extract(c.data,'$.automatic_review.reason') LIKE '%JSON%'
        OR json_extract(c.data,'$.automatic_review.visual_feedback.reason') LIKE '%JSON%'
        THEN 'incomplete'
    WHEN length(json_extract(c.data,'$.cover_error'))>0
        OR json_extract(c.data,'$.automatic_review.visual_feedback.pass')=0
        OR (json_extract(c.data,'$.quality.pass')=0 AND coalesce(json_extract(c.data,'$.review_pending'),0)=0)
        THEN 'revise'
    ELSE 'pending' END"""


def counts(db, join, condition):
    query = f"SELECT ({OUTCOME}) AS outcome, count(*) {join} AND {condition} GROUP BY outcome"
    return {**dict.fromkeys(OUTCOMES, 0), **dict(db.execute(query).fetchall())}
