"""Apply reviewed SDK discrepancies to the initial import, including compact indexes."""
import json
import re
from pathlib import Path
from api106 import sha, SIG

FIXES = Path(__file__).resolve().parents[2]/'tests/api_calls/corrections.json'
QUARANTINE = (
    'std.unittest.class.testpackage.enableoptimizedmockforbench',
    'std.unittest.struct.keyoptimizemocksforbench',
    'std.unittest.struct.keyoptimizemocksforbench.prop-name',
    'std.unittest.struct.keyoptimizemocksforbench.prop-optimizemocksforbench',
    'stdx.unittest.data.class.serializableprovider.prop-isinfinite',
)


def short(sig):
    return re.sub(r'\b(?:public|func|prop) ', '', sig)


def apply(db):
    db.execute("ALTER TABLE documents ADD COLUMN availability TEXT NOT NULL DEFAULT 'documented'")
    fixes = json.loads(FIXES.read_text(encoding='utf-8'))
    for item in fixes:
        doc,i,old,new = (item[k] for k in ('doc_id','ordinal','old','new'))
        row = db.execute('SELECT * FROM documents WHERE id=?',(doc,)).fetchone()
        if SIG.findall(row['body'])[i].strip()!=old:
            raise ValueError(f'stale erratum: {doc}#{i}')
        brief, replacement = short(old), short(new)
        if brief not in [row['signature'],*json.loads(row['signatures'])]:
            raise ValueError(f'no short form: {doc}#{i}')
        body=row['body'].replace(old,new)
        body+='\n校勘：'+item['reason']+'\n'
        title=row['title']
        if new.startswith('static func ') and not old.startswith('static'):
            title=title.replace('.func ','.static func ')
            body=body.replace('# '+row['title']+'\n','# '+title+'\n')
        db.execute('UPDATE documents SET body=?,title=? WHERE id=?',(body,title,doc))
        # Match whole compact declarations only, preserving unrelated overloads.
        scope = doc.split('.arbitraryrange.')[0]+'.arbitraryrange' if '.arbitraryrange.' in doc else row['parent_id'].split('.extension.')[0]
        db.execute("""UPDATE documents SET body=replace(body,?,?),
                   signature=CASE WHEN signature=? THEN ? ELSE signature END,
                   signatures=replace(signatures,?,?) WHERE id=? OR id LIKE ?""",
                   ('`'+brief+'`','`'+replacement+'`',brief,replacement,
                    json.dumps(brief),json.dumps(replacement),scope,scope+'.%'))
        db.execute('UPDATE api_contracts SET signature_hash=? WHERE doc_id=? AND ordinal=?',
                   (sha(new),doc,i))

        current=db.execute('SELECT signature,signatures FROM documents WHERE id=?',(doc,)).fetchone()
        if replacement not in [current[0],*json.loads(current[1])]:
            raise ValueError('compact signature not updated '+doc)

    db.execute("""UPDATE documents SET title=replace(title,'where where ','where '),
               signature=replace(signature,'where where ','where '),
               body=replace(body,'where where ','where ') WHERE id LIKE 'std.unittest.prop_test.%'""")
    for doc in QUARANTINE:
        row=db.execute('SELECT * FROM documents WHERE id=?',(doc,)).fetchone()
        note='【暂不可用】官方文档收录，但 Linux x64 的仓颉 1.0.6 与 stdx 1.0.6.1 实测未能解析此声明。请勿据此生成调用。'
        body=row['body'].replace('# '+row['title']+'\n','# '+row['title']+'\n\n> '+note+'\n',1)
        db.execute("UPDATE documents SET availability='quarantined',body=?,summary=? WHERE id=?",
                   (body,note,doc))
        # Explicit parent browsing must not promote an unavailable member either.
        rel=Path(row['path']).relative_to(Path(db.execute('SELECT path FROM documents WHERE id=?',
                 (row['parent_id'],)).fetchone()[0]).parent).as_posix()
        db.execute("UPDATE documents SET body=replace(body,?,?) WHERE id=?",
                   (']('+rel+') | ',']('+rel+') | 【暂不可用】',row['parent_id']))
    db.execute("INSERT INTO meta VALUES('sdk_corrections',?)",(str(len(fixes)),))
