"""Verify public material versions for platform research, including changes during a model call."""
from dataclasses import dataclass, field
import json

from .operator_memory import identity
from .outcomes import StageSkipped
from .policy import local_day, stored_policy
from .publication_sources import document

# A change followed by a restore can otherwise look like the same document.
# SQLite keeps this guard working when an older plugin edits a topic.
_FIELDS = ("title", "url", "text", "scope_topic", "published_at", "day", "author", "text_revision",
           "document_version", "truncated", "visibility", "revoked", "debug_id", "organization_protocol")
_PATHS = ",".join(f"'$.{key}'" for key in _FIELDS)
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS platform_source_changes(source_id TEXT PRIMARY KEY, revision INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS platform_source_update AFTER UPDATE OF kind,data ON objects
WHEN OLD.kind='source' AND (NEW.kind!='source' OR
    json_extract(OLD.data,{_PATHS}) IS NOT json_extract(NEW.data,{_PATHS}))
BEGIN
    INSERT INTO platform_source_changes VALUES(OLD.id,1)
    ON CONFLICT(source_id) DO UPDATE SET revision=revision+1;
    UPDATE plan_revision SET version=version+1 WHERE id=1;
END;
CREATE TRIGGER IF NOT EXISTS platform_source_delete AFTER DELETE ON objects WHEN OLD.kind='source'
BEGIN
    INSERT INTO platform_source_changes VALUES(OLD.id,1)
    ON CONFLICT(source_id) DO UPDATE SET revision=revision+1;
    UPDATE plan_revision SET version=version+1 WHERE id=1;
END;
"""
_BLOCKS = "('source_block','removed_material','recycled_organized_source')"
for verb, condition in (("INSERT", f"NEW.kind IN {_BLOCKS}"), ("DELETE", f"OLD.kind IN {_BLOCKS}"),
                        ("UPDATE", f"OLD.kind IN {_BLOCKS} OR NEW.kind IN {_BLOCKS}")):
    SCHEMA += f"""
    CREATE TRIGGER IF NOT EXISTS platform_block_{verb} AFTER {verb} ON objects WHEN {condition}
    BEGIN UPDATE plan_revision SET version=version+1 WHERE id=1; END;
    """
STALE = "平台研读资料已变化或撤回，请重新核对"
SUMMARY = ("summary", "summary_updated", "summary_reviewed", "summary_urls", "summary_source_ids", "summary_editions")


@dataclass(frozen=True)
class Edition:
    signature: str
    revision: int
    url: str

    @property
    def stamp(self):
        return identity(self.signature, self.revision)

    def matches(self, expected):
        # Pre-upgrade findings have only a source id and URL. Never reattach
        # them after a change observed since this topic was upgraded.
        return self.revision == 0 if expected is None else self.stamp == expected


def edition(db, policy, day, key):
    try:
        source, signature = document(db, policy, key)
    except ValueError:
        return None
    if (source.get("day") or "") > day:
        return None
    changed = db.execute("SELECT revision FROM platform_source_changes WHERE source_id=?", (key,)).fetchone()
    return Edition(signature, changed[0] if changed else 0, str(source.get("url") or "")[:600])


def _summary_current(row, versions):
    keys = row.get("summary_source_ids", [])
    urls = {url[:600] for url in row.get("summary_urls", [])}
    summary = row.get("summary_editions", {})
    return keys and all(versions.get(k) and versions[k].matches(summary.get(k))
                        and (not urls or versions[k].url in urls) for k in keys)


def _filter(row, versions):
    result = dict(row)
    findings = row.get("findings", [])
    refs = row.get("research_editions", {})
    if row.get("summary") and not _summary_current(row, versions):
        for name in SUMMARY:
            result.pop(name, None)
        result["research_stale"] = True
    if findings:
        valid = [item for item in findings if (v := versions.get(item["source_id"])) and v.url == item["url"]
                 and v.matches(refs.get(item["source_id"]))]
        result["findings"] = valid
        if len(valid) != len(findings):
            result["research_stale"] = True
    questions = row.get("question_editions", {})
    if any(not versions.get(k) or versions[k].stamp != expected for k, expected in questions.items()):
        result["research_stale"] = True
    if result.get("research_stale"):
        result.pop("unknowns", None)
        result.pop("question_editions", None)
    return result


def editions(db, policy, day, row, *, internal=False):
    keys = {f["source_id"] for f in row.get("findings", [])}
    keys.update(row.get("summary_source_ids", []))
    keys.update(row.get("question_editions", {}))
    origin = row.get("source_id")
    if not internal and origin:
        keys.add(origin)
    return {k: edition(db, policy, day, k) for k in keys} if db is not None else {}


def project(db, policy, day, row, *, internal=False):
    versions = editions(db, policy, day, row, internal=internal)
    return project_versions(row, versions, internal=internal)


def project_versions(row, versions, *, internal=False):
    result = _filter(row, versions)
    if internal:
        return result
    origin = row.get("source_id")
    if origin and (not versions.get(origin) or not versions[origin].matches(row.get("discovery_edition"))
                   or (row.get("source_url") and versions[origin].url != row["source_url"][:600])):
        result.update(reason="", source_url="", audience="", discovery_stale=True)
    for name in ("research_editions", "summary_editions", "question_editions", "discovery_edition"):
        result.pop(name, None)
    return result


def cards(directory, business, rows):
    groups = {}
    for i, row in enumerate(rows):
        groups.setdefault(row.get("topic_id"), []).append(i)
    for topic, positions in groups.items():
        try:
            store = directory.store(business, topic)
        except ValueError:
            for i in positions:
                rows[i] = project(None, None, None, rows[i])
            continue
        with store.connection() as db:
            db.execute("BEGIN")
            policy = stored_policy(json.loads(db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]))
            day = local_day(policy)
            for i in positions:
                rows[i] = project(db, policy, day, rows[i])
    return rows


@dataclass
class Review:
    policy: dict
    day: str
    versions: dict[str, Edition] = field(default_factory=dict)
    settings_version: int | None = None
    shown: set[str] = field(default_factory=set)

    def include(self, db, key):
        current = edition(db, self.policy, self.day, key)
        if current is None:
            raise StageSkipped(STALE)
        self.versions[key] = current

    def check(self, db):
        version, raw = db.execute("SELECT version,data FROM settings WHERE id=1").fetchone()
        if self.settings_version is None:
            saved = stored_policy(json.loads(raw))
            if any(saved[k] != self.policy[k] for k in ("topic", "goal")):
                raise StageSkipped("研读主题或目标已变化")
            self.settings_version = version
        if version != self.settings_version:
            raise StageSkipped("研读设置已变化")
        if any(edition(db, self.policy, self.day, k) != expected for k, expected in self.versions.items()):
            raise StageSkipped(STALE)

    def bind(self, row, summary, findings):
        if summary.get("summary"):
            row["summary_editions"] = {k: self.versions[k].stamp for k in summary["summary_source_ids"]}
        if findings is not None:
            row.pop("question_editions", None)
            if row.get("unknowns"):
                row["question_editions"] = {k: self.versions[k].stamp for k in self.shown}
            versions = dict(row.get("research_editions", {}))
            versions.update({f["source_id"]: self.versions[f["source_id"]].stamp for f in findings})
            row["research_editions"] = {f["source_id"]: versions[f["source_id"]] for f in row["findings"]
                                        if f["source_id"] in versions}
