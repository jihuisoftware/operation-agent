"""Topic membership is plugin-owned; the profile session store owns transcripts and lineage."""
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from state.store import SessionDB
from ..workspaces import Workspaces

router = APIRouter()


class FirstMessage(BaseModel):
    session_id: str = Field(min_length=1, max_length=256)
    submission_id: str = Field(min_length=1, max_length=256)


def _context(scope, version, policy):
    lines = [f"业务：{scope['business_name']}", f"主题：{scope['name']}"]
    if version:
        for key, label in [('goal', '运营目标'), ('audience', '目标受众'), ('style', '内容风格')]:
            if policy.get(key):
                lines.append(f'{label}：{policy[key][:400]}')
    return '\n'.join(lines)


def _accepted(history, session_id, submission_id):
    with history._read_ctx() as db:
        return db.execute('SELECT 1 FROM session_admissions WHERE target_session_id=? AND request_id=?',
                          (session_id, submission_id)).fetchone() is not None


@router.post('/topic-chats/prepare')
def prepare(body: FirstMessage, business_id: str, topic_id: str):
    directory = Workspaces()
    store = directory.store(business_id, topic_id)
    version, policy = store.policy()
    with directory.connection() as links, SessionDB(read_only=True) as history:
        links.execute('BEGIN IMMEDIATE')
        scope = directory.resolve(business_id, topic_id)
        if scope['archived'] or scope['business_archived']:
            raise HTTPException(409, '已归档主题只能查看历史对话')
        if links.execute('SELECT 1 FROM assistant_chats WHERE session_id=?',(body.session_id,)).fetchone():
            raise HTTPException(409, '此会话已绑定业务或管理范围')
        existing = links.execute('SELECT * FROM topic_chats WHERE session_id=?', (body.session_id,)).fetchone()
        if existing and existing['topic_id'] != topic_id:
            raise HTTPException(409, '会话已属于其他主题')
        session = history.get_session_list_row(body.session_id)
        if not session:
            raise HTTPException(404, '当前配置空间未找到此会话')
        if existing and existing['submission_id'] == body.submission_id:
            return {'context': existing['context']}
        if session['message_count'] or existing and _accepted(history, body.session_id, existing['submission_id']):
            if existing:
                return {'context': None}
            raise HTTPException(409, '已有对话不能作为新的主题对话')
        if existing:
            # Only an unaccepted input may acquire a fresh submission id on an edited retry.
            links.execute('UPDATE topic_chats SET submission_id=? WHERE session_id=?',
                          (body.submission_id, body.session_id))
            return {'context': existing['context']}
        context = _context(scope, version, policy)
        links.execute('INSERT INTO topic_chats VALUES (?,?,?,?)',
                      (body.session_id, topic_id, body.submission_id, context))
        return {'context': context}


def _chat(history, root, first_submission):
    chain = history.get_compression_chain(root)
    tip = chain[-1] if chain else root
    row = history.get_session_list_row(tip)
    if not row:
        return None
    ids = chain or [root]
    placeholders = ','.join('?' for _ in ids)
    with history._read_ctx() as db:
        activity = db.execute(f"""SELECT max(timestamp) FROM messages WHERE session_id IN ({placeholders})
            AND role IN ('user','assistant') AND coalesce(display_kind,'')!='hidden'""", ids).fetchone()[0]
    if activity is None:
        # A queued input can be acknowledged before its transcript row exists.
        if not _accepted(history, root, first_submission):
            return None
        activity = row['started_at']
    title = row['title'] or (history.get_session_list_row(root) or {}).get('title')
    return {'id': root, 'session_id': tip, 'title': title or '主题对话', 'updated_at': activity}


@router.get('/topic-chats')
def chats(business_id: str, topic_id: str):
    directory = Workspaces()
    scope = directory.resolve(business_id, topic_id)
    with directory.connection() as db:
        roots = db.execute('SELECT session_id,submission_id FROM topic_chats WHERE topic_id=?', (topic_id,)).fetchall()
    items = []
    if roots:
        with SessionDB(read_only=True) as history:
            items = [chat for root, submission in roots if (chat := _chat(history, root, submission))]
    return {'items': sorted(items, key=lambda c: (c['updated_at'], c['id']), reverse=True),
            'archived': bool(scope['archived'] or scope['business_archived'])}


def _owned_chat(directory, history, root, business_id, topic_id):
    scope = directory.resolve(business_id, topic_id)
    with directory.connection() as db:
        link = db.execute('SELECT submission_id FROM topic_chats WHERE session_id=? AND topic_id=?', (root, topic_id)).fetchone()
        if not link:
            raise HTTPException(404, '找不到所属主题的对话')
    chat = _chat(history, root, link[0])
    if not chat:
        raise HTTPException(404, '对话已删除')
    return {**chat, 'archived': bool(scope['archived'] or scope['business_archived'])}


@router.get('/topic-chats/{root}')
def current_chat(root: str, business_id: str, topic_id: str):
    with SessionDB(read_only=True) as history:
        return _owned_chat(Workspaces(), history, root, business_id, topic_id)


@router.get('/topic-chats/{root}/history')
def transcript(root: str, business_id: str, topic_id: str, offset: int = Query(0, ge=0)):
    with SessionDB(read_only=True) as history:
        chat = _owned_chat(Workspaces(), history, root, business_id, topic_id)
        rows = history.get_messages(chat['session_id'], include_ancestors=True, include_compacted=True,
                                    limit=101, offset=offset, latest=True)
    return {'items': [{'role': r['role'], 'content': r['content']} for r in rows[-100:]
                      if r['role'] in ('user', 'assistant') and r.get('display_kind') != 'hidden'],
            'more': len(rows) > 100}
