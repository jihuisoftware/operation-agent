"""Keep unsuccessful reads in the attempt journal and out of the source library."""

EMPTY_SOURCE = """kind='source' AND json_valid(data) AND json_extract(data,'$.state') IN ('unavailable','failed')
    AND trim(coalesce(json_extract(data,'$.text'),''),char(9,10,13,32))=''"""
FAILED_ATTEMPT = "kind='source_attempt' AND json_extract(data,'$.state')='unavailable'"
INDEXES = f"""
DROP INDEX IF EXISTS empty_failed_sources;
CREATE INDEX IF NOT EXISTS empty_failed_sources_valid ON objects(id) WHERE {EMPTY_SOURCE};
CREATE INDEX IF NOT EXISTS failed_source_attempts ON events(json_extract(data,'$.day'),
    json_extract(data,'$.source_id'),json_extract(data,'$.attempt')) WHERE {FAILED_ATTEMPT};
"""


def remove_failed_sources(db):
    if not db.execute(f'SELECT 1 FROM objects INDEXED BY empty_failed_sources_valid WHERE {EMPTY_SOURCE} LIMIT 1').fetchone():
        return
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    # A legacy collector could commit the source and stop before journaling its last attempt.
    db.execute(f"""INSERT INTO events(at,kind,data)
        SELECT coalesce(json_extract(s.data,'$.collected_at'),s.created), 'source_attempt',
            json_object('state','unavailable','source_id',s.id,'day',json_extract(s.data,'$.day'),
                'scope_topic',json_extract(s.data,'$.scope_topic'),'url',json_extract(s.data,'$.url'),
                'attempt',coalesce(json_extract(s.data,'$.attempts'),1),'error',json_extract(s.data,'$.error'),
                'run_id',json_extract(s.data,'$.run_id'),'debug_id',json_extract(s.data,'$.debug_id'),
                'manual_run_id',json_extract(s.data,'$.manual_run_id'))
        FROM objects s WHERE {EMPTY_SOURCE} AND NOT EXISTS (
            SELECT 1 FROM events WHERE {FAILED_ATTEMPT} AND json_extract(data,'$.day') IS json_extract(s.data,'$.day')
            AND json_extract(data,'$.source_id')=s.id
            AND coalesce(json_extract(data,'$.attempt'),1)=coalesce(json_extract(s.data,'$.attempts'),1))""")
    db.execute(f'DELETE FROM objects WHERE {EMPTY_SOURCE}')


def failure_counts(db, scope, topic, window):
    # Topic databases retain their ownership ID when the user renames the topic.
    return db.execute(f"""SELECT json_extract(data,'$.day')>=?, count(*) FROM events
        WHERE {FAILED_ATTEMPT} AND json_extract(data,'$.day') BETWEEN ? AND ?
        AND (json_extract(data,'$.topic_id')=? OR coalesce(json_extract(data,'$.scope_topic'),?) COLLATE ops_topic=?)
        GROUP BY 1""", (window['start'], window['previous_start'], window['end'],
                        scope['id'] if scope else None, topic, topic))
