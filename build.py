#!/usr/bin/env python3
"""Publish runtime scripts and validate the one canonical, editable SQLite database."""
import argparse
from contextlib import closing
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
SCRIPTS = ROOT/'scripts'
sys.path.insert(0, str(SCRIPTS))
import knowledge
from knowledge import DEFAULT_DB, SKILL


def publish(check):
    files = {ROOT/'SKILL': SKILL/'SKILL.md', ROOT/'NOTICE.md': SKILL/'NOTICE.md'}
    for p in [SCRIPTS/'search_docs.py', SCRIPTS/'setup_stdx.py', SCRIPTS/'knowledge.py', SCRIPTS/'edition.py',
              *sorted(SCRIPTS.glob('doc_search/*.py')), *sorted(SCRIPTS.glob('stdx_setup/*.py'))]:
        files[p] = SKILL/p.relative_to(ROOT)
    unexpected = set((SKILL/'scripts').rglob('*.py'))-set(files.values())
    if unexpected:
        raise ValueError(f'unexpected runtime modules: {sorted(unexpected)}')
    for source, target in files.items():
        data = source.read_bytes()
        if target.is_file() and target.read_bytes() == data:
            continue
        if check:
            raise ValueError(f'outdated runtime: {target}, run python build.py')
        target.parent.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(dir=target.parent)
        try:
            with os.fdopen(fd,'wb') as stream:
                stream.write(data)
            os.replace(name,target)
        finally:
            Path(name).unlink(missing_ok=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    flags=p.add_mutually_exclusive_group()
    flags.add_argument('--check',action='store_true',help='Read-only check of runtime and database')
    flags.add_argument('--reindex',action='store_true',help='Rebuild FTS tokens from SQLite after tokenizer changes')
    a=p.parse_args()
    with closing(knowledge.connect(DEFAULT_DB,writable=a.reindex)) as db:
        if dict(db.execute('SELECT * FROM meta')).get('import_stage') != 'official':
            raise ValueError('incomplete source import')
        with db:
            if a.reindex:
                db.execute('BEGIN IMMEDIATE')
                knowledge.rebuild(db)
            count=knowledge.check(db)
    publish(a.check)
    print(f'{count} documents; database_sha256={hashlib.sha256(DEFAULT_DB.read_bytes()).hexdigest()}')


if __name__=='__main__':
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as e:
        sys.exit(str(e))
