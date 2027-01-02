SCHEMA = """
CREATE TABLE IF NOT EXISTS operator_tasks(id TEXT PRIMARY KEY,epoch INTEGER NOT NULL,day TEXT NOT NULL,
 stage TEXT NOT NULL,slot TEXT NOT NULL,policy_version INTEGER NOT NULL,state TEXT NOT NULL,
 reason TEXT NOT NULL,instruction TEXT NOT NULL DEFAULT '',revision INTEGER NOT NULL DEFAULT 1,
 updated TEXT NOT NULL,UNIQUE(epoch,day,stage,slot));
CREATE TABLE IF NOT EXISTS operator_targets(task_id TEXT PRIMARY KEY REFERENCES operator_tasks(id),data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS inbox_draft_attempts(
 run_id TEXT REFERENCES runs(id) ON DELETE CASCADE,
 reservation TEXT NOT NULL, site TEXT NOT NULL,
 outcome TEXT NOT NULL CHECK(outcome IN ('pending','suggested','question')),
 UNIQUE(run_id,reservation));
-- Standalone reads without a run share only the currently held account lease.
CREATE TRIGGER IF NOT EXISTS reset_inbox_draft_attempts AFTER INSERT ON leases WHEN NEW.id='account'
BEGIN DELETE FROM inbox_draft_attempts WHERE run_id IS NULL; END;
CREATE INDEX IF NOT EXISTS operator_evidence_runs ON events(json_extract(data,'$.run_id'), id)
 WHERE kind IN ('operator_evidence','content_reused');
CREATE INDEX IF NOT EXISTS operator_manuscript_runs ON objects(json_extract(data,'$.run_id'))
 WHERE kind='content';
CREATE INDEX IF NOT EXISTS operator_trial_runs ON objects(json_extract(data,'$.run_id'))
 WHERE kind='platform_draft';
CREATE INDEX IF NOT EXISTS trial_application_events ON events(json_extract(data,'$.content_id'),
 json_extract(data,'$.experience_id'),id) WHERE kind='trial_application';
CREATE INDEX IF NOT EXISTS public_draft_rows ON objects(kind)
 WHERE kind='content' AND coalesce(json_extract(data,'$.visibility'),'public')='public';
CREATE INDEX IF NOT EXISTS phone_feedback_by_content ON objects(json_extract(data,'$.content_id'))
 WHERE kind='phone_feedback';
CREATE INDEX IF NOT EXISTS operator_changes_by_day ON events(json_extract(data,'$.day'),id)
 WHERE kind='operator_plan_change';
CREATE INDEX IF NOT EXISTS verified_reports ON events(json_extract(data,'$.run_id'))
 WHERE kind='report_reconciled';
"""
