"""One explicit, read-only observation after an operator has confirmed non-publication."""
import json

from .policy import now_iso
from .store import encoded


def finish(db, row, result, tracking):
    from .publication_observations import merge
    from .review_queue import save

    at = now_iso()
    previous = json.loads(row['result'])
    observed = result.get('publication') or {}
    identified = (not result.get('error') and result.get('note_id') and result.get('evidence')
                  and observed.get('execution') == 'verified' and observed.get('content') in ('matched', 'incomplete'))
    state = row['state']
    if identified and observed.get('platform') in ('published', 'reviewing'):
        # Only new evidence about this note may supersede the active manual conclusion.
        value = merge(previous, result, at)
        value.pop('manual_verification', None)
        state = ('published' if observed['platform'] == 'published' and observed.get('content') == 'matched'
                 else 'submitted')
        value.update(state=state, verified_by='page', verified_at=at)
    else:
        check = {k: result[k] for k in ('state', 'publication', 'evidence', 'error', 'error_code') if k in result}
        value = {**previous, 'last_check': {**check, 'at': at, 'after_manual_decision': True}}
    db.execute('UPDATE actions SET state=?,result=? WHERE id=?', (state, encoded(value), row['id']))
    save(db, row['id'], {**tracking, 'state': 'done' if state == 'published' else 'manual',
                         'attempts': tracking.get('attempts', 0) + 1, 'checked_at': at, 'next_check_at': None})
