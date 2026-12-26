"""Private continuation entry points; login alone never resumes side effects."""
from fastapi import APIRouter, HTTPException

from ..store import Store
from ..execution_pause import ExecutionPaused

router = APIRouter()


@router.get('/runs/{identity}/receipts')
def run_receipts(identity: str, business_id: str, topic_id: str):
    from ..run_receipts import read
    return _read_run(identity, business_id, topic_id, read)


@router.get('/runs/{identity}/comparison')
def run_comparison(identity: str, business_id: str, topic_id: str, baseline: str = "", before: str = ""):
    from ..run_comparison import compare
    return _read_run(identity, business_id, topic_id, compare, baseline=baseline, before=before)


def _read_run(identity, business_id, topic_id, read, **options):
    from .request_errors import checked_resource
    store = Store()
    if (store.scope["business_id"], store.scope["id"]) != (business_id, topic_id):
        raise HTTPException(404, "原始任务不存在或不属于当前主题")
    return checked_resource(lambda: read(store, identity, **options))


@router.get('/runs/{identity}/detail')
def run_detail(identity: str):
    from ..execution_pause import load
    from ..execution_pause_view import describe
    store = Store()
    with store.connection() as db:
        row = db.execute('SELECT id,stage,started,state,detail FROM runs WHERE id=?', (identity,)).fetchone()
    if not row:
        raise HTTPException(404, '原始任务不存在或不属于当前主题')
    return {**dict(row), 'pause': describe(store, load(store, identity))}


@router.get('/runs/paused')
def paused_runs():
    from ..execution_resume import paused_runs as read
    return {'runs': [row for row in read(Store()) if not row['id'].startswith('debug:')]}


@router.post('/runs/{identity}/resume')
def resume(identity: str, body: dict):
    from ..runtime_resume import resume as continue_run
    try:
        return continue_run(identity, body)
    except (ValueError, KeyError, ExecutionPaused) as exc:
        raise HTTPException(409, str(exc)) from exc
