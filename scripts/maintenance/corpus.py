"""Read the canonical database for optional native/semantic experiments."""
import json
import sys
from contextlib import closing
from pathlib import Path
from functools import lru_cache

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from knowledge import DEFAULT_DB, connect


def load_records(path=DEFAULT_DB):
    with closing(connect(path)) as db:
        for row in db.execute('SELECT * FROM documents ORDER BY rowid'):
            record = {k:row[k] for k in ('id','path','title','kind','summary','level','domain','signature','package','body')}
            record['parent'] = row['parent_id']
            record['signatures'] = json.loads(row['signatures'])
            yield record


def record_domain(record):
    return record['domain']


@lru_cache(maxsize=1)
def known_paths():
    with closing(connect()) as db:
        return frozenset('references/'+r[0] for r in db.execute('SELECT path FROM documents'))
