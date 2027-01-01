"""Historical automatic revisions used separate manuscript IDs. Keep only their tips actionable."""

# An edit to a legacy child can replace its revision_index; its completed attempt
# still records the exact parent and child. Never infer lineage from the title.
SUPERSEDED_IDS = """SELECT json_extract(c.data,'$.parent_content_id') FROM objects c
    WHERE c.kind IN ('content','declined_content','recycled_content','removed_content') AND json_extract(c.data,'$.revision_index')>0
    AND json_extract(c.data,'$.parent_content_id')!=c.id
    UNION SELECT json_extract(t.data,'$.parent_content_id') FROM objects t
    JOIN objects child ON child.kind IN ('content','declined_content','recycled_content','removed_content') AND child.id=json_extract(t.data,'$.content_id')
    WHERE t.kind='content_revision_attempt' AND json_extract(t.data,'$.state')='completed'
    AND json_extract(t.data,'$.parent_content_id')!=child.id"""
CURRENT = 'c.id NOT IN (' + SUPERSEDED_IDS + ')'


def require_current(db, identity):
    if db.execute('SELECT ? IN (' + SUPERSEDED_IDS + ')', (identity,)).fetchone()[0]:
        raise ValueError('此稿件已有自动修订的新版，请刷新后打开最新版')
