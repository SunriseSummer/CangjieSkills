"""Extract official API declarations and prose with source anchors, never execute examples."""
import collections
import json
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from lxml import html

STD = "https://cj-docs.gitcode.com/zh/1.0.6/"
STDX = "https://raw.gitcode.com/Cangjie/cangjie_stdx/raw/v1.0.6.1/doc/libs_stdx/"
SIG = re.compile(r'^```cangjie role=signature\n(.*?)^```', re.S|re.M)


def sha(value):
    return hashlib.sha256(value.encode() if isinstance(value,str) else value).hexdigest()


def normalize(value):
    return re.sub(r'\s+', '', value.replace('\\<','<').replace('\u200b',''))


def tree(path):
    return html.fromstring(path.read_bytes(),parser=html.HTMLParser(encoding='utf-8')).xpath('//main//h1')[0]


def txt(element):
    return element.text_content().replace('\u200b','').strip()


def html_sections(path):
    section = None
    for tag in tree(path).itersiblings():
        if not isinstance(tag.tag, str): continue
        if tag.tag in ('h2','h3','h4','h5'):
            if section:
                yield section
            section = (int(tag.tag[1]), txt(tag), tag.get('id'), [])
        elif section:
            if tag.find('pre') is not None:
                section[3].append(('code',txt(tag)))
            elif tag.tag in ('ul','ol'):
                section[3].extend(('text','- '+txt(item)) for item in tag if item.tag=='li')
            elif tag.tag=='table':
                for tr in tag.xpath('.//tr'):
                    section[3].append(('text',' | '.join(txt(x) for x in tr)))
            elif txt(tag):
                section[3].append(('text',txt(tag)))
    if section:
        yield section


def md_sections(path):
    section = None
    code = None
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if line.startswith('```'):
            if code is not None:
                if section:
                    section[3].append(('code','\n'.join(code).strip()))
                code = None
            else:
                code = []
        elif code is not None:
            code.append(line)
        elif m := re.match(r'^(#{2,5})\s+(.+)',line):
            if section:
                yield section
            title = re.sub('<[^>]*sup>|</sup>', '',m[2]).replace('\\<','<').strip()
            anchor = re.sub(r'[^\w\u4e00-\u9fff -]', '', title.lower()).replace(' ','-')
            section = (len(m[1]), title, anchor, [])
        elif line.strip() and section:
            section[3].append(('text',re.sub(r'\[([^\]]+)\]\([^)]+\)',r'\1',line.strip())))
    if section:
        yield section


@dataclass
class Declaration:
    package: str
    url: str
    anchor: str
    level: int
    owner: str
    heading: str
    signature: str
    prose: list
    deprecated: bool
    extension: str


def read_sources(docs, extension):
    sources, declarations = {}, []
    for root, mask, prefix, version in [(docs / 'libs/std','*.html',STD,'1.0.6'),
                                         (extension,'*.md',STDX,'1.0.6.1')]:
        packages = {}
        for path in sorted(root.rglob('*package_overview.*')):
            pkg = (txt(tree(path)) if prefix==STD else path.read_text(encoding='utf-8-sig').splitlines()[0].lstrip('# ')).strip()
            packages[path.parent] = pkg
        for path in sorted(root.rglob(mask)):
            url = prefix + path.relative_to(docs if prefix==STD else root).as_posix()
            title = txt(tree(path)) if prefix==STD else path.read_text(encoding='utf-8-sig').splitlines()[0].lstrip('# ')
            sources[url] = sha(path.read_bytes()),version,title
            if not path.parent.name.endswith('_api'):
                continue
            package = packages[path.parent.parent]
            stack = {}
            for level, heading, anchor, blocks in (html_sections(path) if prefix==STD else md_sections(path)):
                stack = {k:v for k,v in stack.items() if k < level}
                stack[level] = heading
                deprecated = 'deprecated' in (' '.join(stack.values())+package).lower()
                sig = blocks[0][1] if blocks and blocks[0][0]=='code' else ''
                prose = []
                for kind,line in blocks[bool(sig):]:
                    if kind=='code' or line.startswith(('示例：','示例代码：','使用示例：','代码示例：')):
                        break
                    prose.append(line)
                owner = re.sub(r'^(?:class|enum|struct|interface|type)\s+','',stack.get(2,''))
                owner = re.split(r'[< (]',owner)[0] if level>2 else ''
                declarations.append(Declaration(package,url,anchor,level,owner,heading,sig,prose,deprecated,stack.get(3,'') if level==4 else ''))
    return sources,declarations


def key(pkg,owner,sig):
    return (pkg,owner.lower(),normalize(sig))


def candidates(items,db):
    pool = collections.defaultdict(list)
    for d in items:
        if not d.deprecated:
            pool[key(d.package,d.owner,d.signature or d.heading.removesuffix(" 宏"))].append(d)
    parents = {row['id']:re.split(r'[< (]',row['title'])[0] for row in db.execute("SELECT * FROM documents WHERE kind='api-type'")}
    for row in db.execute("SELECT * FROM documents WHERE kind='api-member'"):
        if not parents.get(row["parent_id"]) and row["level"]>5:
            ancestor=db.execute("SELECT parent_id FROM documents WHERE id=?", (row["parent_id"],)).fetchone()[0]
            parents[row["parent_id"]]=parents.get(ancestor,"")
        owner = parents.get(row['parent_id'],'')
        for sig in SIG.findall(row['body']):
            yield row,sig.strip(),pool.get(key(row['package'],owner,sig.replace("colum: Int32","column: Int32")),[])


def match(db, items):
    """Require one-to-one accounting, including identical signatures on different extensions."""
    hits = collections.defaultdict(list)
    used = set()
    for row, sig, options in candidates(items, db):
        available = [d for d in options if id(d) not in used]
        if len(available)>1:
            matching = [d for d in available if normalize(d.extension) in normalize(row['body'])]
            if matching:
                available=matching
        if not available:
            raise ValueError(f"missing API match: {row['id']} {sig}")
        picked = available[0]
        used.add(id(picked))
        hits[row['id']].append(picked)
    types = {(r['package'], re.split(r'[< (]',r['title'])[0].lower()): r['id']
             for r in db.execute("SELECT * FROM documents WHERE kind='api-type'")}
    extensions = collections.defaultdict(list)
    for row in db.execute("SELECT * FROM documents WHERE kind='api-extension' ORDER BY rowid"):
        extensions[row['parent_id'],normalize(row['title'])].append(row['id'])
    for d in items:
        if d.deprecated or id(d) in used:
            continue
        name = re.split(r'[< (]',re.sub(r'^(class|enum|struct|interface|type) ','',d.heading))[0]
        if d.level==2:
            doc = types[d.package,name.lower()]
        elif d.owner.startswith('@') and not d.signature:
            doc = d.package+'.macro.'+d.owner[1:].lower()
        else:
            parent = types[d.package,d.owner.lower()]
            doc = extensions[parent,normalize(d.heading)].pop(0)
        hits[doc].append(d)
    return hits

PROCESS = 'https://raw.gitcode.com/Cangjie/cangjie_runtime/raw/v1.0.6/std/libs/std/process/process.cj'
INDEX_NOTE = '运行期下标越界返回 None。若编译器能静态判定常量下标越界，1.0.6 可直接报 array index is out of bounds。'
SAFE_GET = '''```cangjie cjtest=run id=syntax-418ecb4979-2 form=unit
func safe(a: Array<Int64>, i: Int64): Int64 {
    a.get(i) ?? -1
}

main(): Unit {
    let a = [10, 20, 30]
    println(safe(a, 1))
    println(safe(a, 10))
}
```

```text cjtest=expect for=syntax-418ecb4979-2
20
-1
```
'''
CORRECTIONS = {
    'colum: Int32': 'column: Int32',
    '克隆数组，将对数组数据进行深拷贝。': '复制到独立的数组存储。元素是对象引用时，两个数组仍指向同一对象。',
    '重载不等号操作符，用于比较两个 TokenKind 是否相等。': '比较两个 TokenKind 是否不相等。',
    '范围在 0, `upper`) 的 [': '范围在 `[0, upper)` 的 ',
    '@CustomAssertions`': '@CustomAssertion`',
    'Cangjie Compiler: 1.0.5': 'Cangjie Compiler: 1.0.6',
}


def curate(doc, text):
    # The source declaration differs from the type name in its own heading.
    # Check the corrected instantiations against cjc in tests/extensions.
    if doc.startswith('std.unittest.prop_test.interface.arbitrary'):
        text = text.replace('option<T>', 'Option<T>')
    for n in (4, 5):
        if doc.startswith(f'std.unittest.prop_test.struct.tuplewrapper{n}'):
            params = ', '.join(f'T{i}' for i in range(n))
            typ = f'TupleWrapper{n}<{params}>'
            text = text.replace('extend<T0, T1, T2> TupleWrapper3<T0, T1, T2> <: Equatable<TupleWrapper3<T0, T1, T2>>',
                                f'extend<{params}> {typ} <: Equatable<{typ}>')
    if doc in {f'std.collection.class.tree{typ}.{direction}'
               for typ in ('map', 'set') for direction in ('forward', 'backward')}:
        text = re.sub(r'当 `mark` 是迭代器的首个元素[^，]*，指定是否包含 mark 作为起始点，默认为 `true`。',
                      '若边界值 `mark` 存在，指定是否包含它，默认为 `true`。边界值不存在时两种取值等效。', text)
    for old, new in CORRECTIONS.items():
        text = text.replace(old,new)
    if doc.startswith('std.process.class.process'):
        for field, label in [('systemTime','系统态'),('userTime','用户态')]:
            text = '\n'.join(
                line.replace('获取进程启动时间，获取失败时返回 -1ms。',f'进程的{label} CPU 耗时，获取失败时返回 -1 ms。')
                if field in line or doc.endswith('prop-'+field.lower()) else line
                for line in text.split('\n'))
    if doc.startswith('std.unittest.mock.class.mockframework'):
        text = '\n'.join(
            line.replace('打开一个新会话。','关闭当前会话，按打开时的逆序退出。')
            if 'closeSession' in line or doc.endswith('.closesession') else line
            for line in text.split('\n')).replace('会议结束','会话结束')
    if doc.startswith('stdx.encoding.json.') or doc.startswith('examples.json.'):
        text = '\n'.join(line if 'Windows' in line or '1.0.5 +' in line else line.replace(
            '1.0.5.1','1.0.6.1') for line in text.split('\n'))
    return text


def apply(db, docs, extension):
    sources, items = read_sources(docs, extension)
    source_code = (docs.parent/'process.cj').read_bytes()
    sources[PROCESS] = sha(source_code),'1.0.6','std.process 实现'
    db.executemany('INSERT INTO sources VALUES(?,?,?,?)', ((k,*v) for k,v in sources.items()))
    db.execute('''CREATE TABLE api_contracts(
        doc_id TEXT REFERENCES documents(id), ordinal INTEGER, signature_hash TEXT NOT NULL,
        exceptions TEXT NOT NULL, PRIMARY KEY(doc_id,ordinal)) WITHOUT ROWID''')
    counts = collections.Counter()
    for d in items:
        idx = counts[d.url,d.anchor]
        counts[d.url,d.anchor] += 1
        if idx:
            d.anchor += '-'+str(idx)
    hits = match(db,items)
    if sum(len(ds) for ds in hits.values()) != sum(not d.deprecated for d in items):
        raise ValueError('source declaration coverage mismatch')
    changes = collections.defaultdict(list)
    for row in db.execute('SELECT * FROM documents ORDER BY rowid'):
        doc = row['id']
        body,summary,signature,signatures = [curate(doc,row[k]) for k in ('body','summary','signature','signatures')]
        source = row['source']
        ds = hits.get(doc,[])
        if ds:
            source = ds[0].url+('#'+ds[0].anchor if ds[0].url.startswith(STD) else '')
            for d in ds:
                relation = 'declaration' if d.signature else 'heading'
                db.execute('INSERT INTO evidence VALUES(?,?,?,?,?)',
                           (doc,d.url,d.anchor,relation,sha('\n'.join([d.heading,d.signature,*d.prose]))))
        elif row['kind']=='api-package':
            source = next(k for k,v in sources.items() if v[2]==doc and 'package_overview' in k)
            db.execute('INSERT INTO evidence VALUES(?,?,?,?,?)',(doc,source,'','package',sources[source][0]))
        if row['kind']=='api-member':
            # Extract real declarations again, retaining local examples and verified errata.
            members = iter(ds)
            def replace(m):
                d = next(members)
                real = d.signature or d.heading.removesuffix(' 宏')
                if normalize(real) != normalize(m[1]):
                    raise ValueError(f'API drift: {doc}, {real} vs {m[1]}')
                return '```cangjie role=signature\n'+real+'\n```'
            body = SIG.sub(replace,body)
            if not signature and not json.loads(signatures):
                signatures = json.dumps([s.strip() for s in SIG.findall(body)],ensure_ascii=False)
            for i,sig in enumerate(SIG.findall(body)):
                d=ds[i]
                errors = sorted(set(re.findall(r'\b[A-Za-z]+Exception\b','\n'.join(d.prose))))
                if any(error not in body for error in errors):
                    raise ValueError(f'exception review: {doc}, {errors}')
                db.execute('INSERT INTO api_contracts VALUES(?,?,?,?)',
                           (doc,i,sha(sig.strip()),' '.join(errors)))
        if doc.startswith('std.collection.') and doc.endswith(('.forward','.backward')) and len(ds)==1:
            fresh = next(line[3:] for line in ds[0].prose if line.startswith('功能：'))
            body = re.sub(r'(?m)^功能：获取从第一个[^\n]+\n\n','',body)
            body = body.replace(summary,fresh)
            changes[row['parent_id']].append((summary,fresh))
            summary = fresh
        if doc.endswith(('process.prop-usertime','process.prop-systemtime')):
            name = doc.rsplit('-',1)[1]
            if ('prop '+name).encode() not in source_code.lower():
                raise ValueError('process implementation changed')
            db.execute('INSERT INTO evidence VALUES(?,?,?,?,?)',(doc,PROCESS,name,'erratum',sha(source_code)))
            body+='\n说明：官方说明误写为启动时间，已根据 1.0.6 运行库实现校正。启动时刻请查 `startTime: DateTime`。\n'
            source = PROCESS
        if doc=='std.core.struct.array.get':
            body = body.replace('该函数结果将用 Option 封装，如果 index 越界，将返回 None。',INDEX_NOTE)
            summary = INDEX_NOTE
        if doc.endswith('4-2-安全访问-get') and doc.startswith('language.collections.array.'):
            summary=INDEX_NOTE
            body=body.split('```cangjie cjtest=syntax id=syntax-418ecb4979-2')[0]+INDEX_NOTE+'\n\n'+SAFE_GET
        if doc=='std.unittest.testmacro.macro.tag':
            body=body.split('## 契约')[0]+'''## 契约

标签列表不能为空。每个标签都是合法标识符，多个名称用逗号分隔，也可重复写 `@Tag`。
类上的标签传播给其中的 `@TestCase`。运行时用 `--include-tags` 和 `--exclude-tags` 过滤。
'''
        if doc=='std.unittest.testmacro.macro.customassertion':
            body+='\n支持嵌套断言。若自定义断言函数有返回值，调用它的 `@Assert` 会返回该值。\n'
        db.execute('UPDATE documents SET source=?,summary=?,body=?,signature=?,signatures=? WHERE id=?',
                   (source,summary,body,signature,signatures,doc))
    for doc, pairs in changes.items():
        for old,new in pairs:
            db.execute('UPDATE documents SET body=replace(body,?,?) WHERE id=?',(old,new,doc))
    db.execute("""UPDATE documents AS p SET source=(SELECT c.source FROM documents c
               WHERE c.parent_id=p.id ORDER BY rowid LIMIT 1) WHERE kind='api-member-index'""")
    return dict(sections=len(items), deprecated=sum(d.deprecated for d in items),
                linked=sum(map(len,hits.values())), documents=len(hits),
                signatures=db.execute('SELECT count(*) FROM api_contracts').fetchone()[0])
