"""Read publication activity from the worker queue, including the account check before a retry."""
import json
import time
import uuid

from .browser_timing import ACK_GRACE_SECONDS, EXECUTION_SECONDS
from .policy import now_iso

# Pick one live command per card. The worker claims commands in insertion order.
QUEUE = """WITH candidates AS (
    SELECT CASE kind WHEN 'publish' THEN action_id WHEN 'account' THEN json_extract(payload,'$.retry_action_id')
                     ELSE json_extract(payload,'$.verification_action_id') END AS aid,
           kind||'_'||state AS phase, state='running' AS running, rowid AS seq, id AS cid
    FROM commands c WHERE kind IN ('publish','account','verify') AND state IN ('queued','running') AND expires>unixepoch()
    AND (kind!='verify' OR EXISTS (SELECT 1 FROM objects t WHERE t.id='tracking:'||json_extract(c.payload,'$.verification_action_id')
                                   AND json_extract(t.data,'$.command_id')=c.id
                                   AND json_extract(t.data,'$.state') IN ('queued','checking')))
    UNION ALL
    SELECT id, 'awaiting_worker', 0, 9223372036854775807, NULL FROM actions
    WHERE kind='publish' AND state IN ('queued','executing')
    UNION ALL
    SELECT json_extract(data,'$.action_id'), 'account_queued', 0, (SELECT coalesce(max(rowid),0)+1 FROM commands), NULL
    FROM objects WHERE kind='publish_retry' AND json_extract(data,'$.expires')>unixepoch()
), picked AS (
    SELECT *, row_number() OVER (PARTITION BY aid ORDER BY running DESC, seq, cid IS NULL) AS choice
    FROM candidates WHERE aid IS NOT NULL
), queue AS (
    SELECT tasks.*, row_number() OVER (ORDER BY running DESC, seq, a.rowid) AS position
    FROM actions a JOIN picked tasks ON tasks.aid=a.id AND tasks.choice=1 WHERE a.kind='publish'
) """
JOIN = " FROM actions a LEFT JOIN queue q ON q.aid=a.id LEFT JOIN objects retry ON retry.id='publish-retry:'||a.id "
FIELDS = """q.phase AS queue_phase,q.position AS queue_position,
    CASE WHEN q.phase='publish_running' THEN (
        SELECT json_object('name',json_extract(e.data,'$.name'),'phase',json_extract(e.data,'$.phase'),'at',e.at)
        FROM events e WHERE e.kind='browser_step' AND json_extract(e.data,'$.command_id')=q.cid
        ORDER BY e.id DESC LIMIT 1) END AS publish_step,
    CASE WHEN q.aid IS NULL AND json_extract(retry.data,'$.prior_state')=a.state THEN
        coalesce(json_extract(retry.data,'$.error'),'重试已中断，请重新发布') END AS retry_error"""


def begin(db, row):
    identity = row['id']
    if db.execute(QUEUE + "SELECT 1 FROM candidates WHERE aid=? AND phase IN ('account_queued','account_running')",
                  (identity,)).fetchone():
        raise ValueError('这篇稿件的重发已在进行中')
    token = uuid.uuid4().hex
    data = {'action_id': identity, 'token': token, 'prior_state': row['state'], 'expires': time.time() + 120 + EXECUTION_SECONDS + ACK_GRACE_SECONDS}
    db.execute("INSERT OR REPLACE INTO objects VALUES (?, 'publish_retry', ?, ?)",
               ('publish-retry:' + identity, json.dumps(data), now_iso()))
    return token


def finish(db, identity, token, error=None):
    args = ('publish-retry:' + identity, token)
    if error is not None:
        db.execute("UPDATE objects SET data=json_set(data,'$.expires',0,'$.error',?) "
                   "WHERE id=? AND json_extract(data,'$.token')=?", (str(error), *args))
    else:
        deleted = db.execute("DELETE FROM objects WHERE id=? AND json_extract(data,'$.token')=? AND json_extract(data,'$.expires')>unixepoch()", args)
        if not deleted.rowcount:
            raise ValueError('该重试已被更新，请刷新发布记录')
