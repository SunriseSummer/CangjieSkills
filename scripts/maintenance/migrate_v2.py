"""One-time import from the historical release DB. No Markdown tree needed."""
import argparse
import json
import sqlite3
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import knowledge as kb

BASE = 'https://github.com/SunriseSummer/CangjieSkills/blob/fcbfba295bd49b7f3643d94d5c7b841f3411f05c/references/'


def migrate(original, output):
    if output.exists():
        raise ValueError('Choose a new destination, existing databases are never overwritten')
    src = sqlite3.connect(original.resolve().as_uri()+'?mode=ro', uri=True)
    if src.execute('PRAGMA user_version').fetchone()[0] != 2:
        raise ValueError('expected an original schema 2 release')
    dest = sqlite3.connect(output)
    dest.executescript(kb.SCHEMA)
    with dest:
        dest.executemany('INSERT INTO meta VALUES(?,?)', [
            ('schema_version', str(kb.VERSION)), ('cangjie_version','1.0.6'),
            ('stdx_version', '1.0.6.1'), ('base_version','1.0.5'),
            ('import_stage','migrated')])
        for row in src.execute('''SELECT rowid,id,parent_id,domain,declared_domain,kind,
                                   level,title,summary,path,package,signature,body_zlib
                                   FROM documents ORDER BY rowid'''):
            body = zlib.decompress(row[-1]).decode()
            signatures = [x[0] for x in src.execute(
                'SELECT signature FROM signatures WHERE document_rowid=? ORDER BY ordinal', row[:1])]
            body = body.replace('cjc-version = "1.0.5"', 'cjc-version = "1.0.6"')
            if row[1] == 'tools.stdx-setup.install-version-platform':
                body = body.replace('| `1.1.x`', '| `1.0.6` | `1.0.6.1` |\n| `1.1.x`').replace(
                    '仓颉 `1.0.5`、stdx `1.0.5.1`', '仓颉 `1.0.6`、stdx `1.0.6.1`')
            dest.execute('''INSERT INTO documents(rowid,id,parent_id,domain,declared_domain,
                kind,level,title,summary,path,package,signature,signatures,body,source)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (*row[:-1], json.dumps(signatures, ensure_ascii=False),body,BASE+row[9]))
        kb.rebuild(dest)
    print(kb.check(dest), 'migrated; import official sources before publishing')
    dest.close()
    src.close()


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('original',type=Path)
    p.add_argument('output',type=Path)
    args = p.parse_args()
    migrate(args.original,args.output)
