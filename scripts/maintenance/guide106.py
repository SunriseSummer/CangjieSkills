"""One-shot 1.0.6 guide extraction. Run on a clean migration in the import transaction.

Source addresses use VitePress' own heading IDs. A 'topic' links to context,
not a claim of equivalence. A 'rule' is text actually extracted into a card.
The digest covers the selected, whitespace-normalized text, before display markup.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup

BASE = 'https://cj-docs.gitcode.com/zh/1.0.6/'
RELEASE = 'cangjie-1.0.6-release-notes'
# A prefix/section number uniquely identifies an original 1.0.5 guide subtree.
# Keep mapping explicit. Words like "定义" and "类型" collide across chapters.
CHAPTERS = {
    'basic_concepts': 'keyword identifier program_structure expression function hello_world',
    'basic_data_type': 'basic integer float bool characters strings unit nothing tuple array range basic_operators',
    'class': 'class class class class prop',
    'concurrency': 'concurrency_overview concurrency_overview create_thread sleep sync terminal_thread use_thread',
    'const': 'const_func_and_eval program_structure',
    'enum': 'enum enum enum enum option_type',
    'error_handle': 'exception_overview exception_overview handle use_option common_runtime_exceptions',
    'extend': 'extend_overview extend_overview direct_extension interface_extension access_rules',
    'for': 'expression expression range collection_iterable_collections expression collection_iterable_collections',
    'function': ('function define_functions call_functions first_class_citizen lambda closure nested_functions '
                 'function_overloading operator_overloading function_call_desugar'),
    'generic': ('generic_overview generic_overview generic_function generic_class generic_interface '
                'generic_struct generic_enum generic_constraint generic_subtype'),
    'interface': 'interface interface interface interface interface generic_interface interface prop',
    'option': 'option_type option_type option_type option_type option_type use_option other other',
    'package': 'package_overview package_overview package_name entry import toplevel_access',
    'pattern_match': 'match match pattern_overview pattern_refutability other',
    'reflect_and_annotation': 'anno anno dynamic_feature',
    'string': 'strings',
    'struct': 'define_struct define_struct create_instance mut',
    'type_system': 'subtype subtype subtype generic_subtype typecast typealias',
    'cffi': 'cangjie-c',
    'cffi.build': 'cangjie-c compile_options cangjie-c cjpm_manual',
    'macro': 'macro_introduction',
    'macro.overview': ('macro_introduction macro_introduction Tokens_types_and_quote_expressions '
                       'implementation_of_macros syntax_node defining_and_importing_macro_package practical_case'),
    'macro.build': ('compiling_error_reporting_and_debugging defining_and_importing_macro_package '
                    'compiling_error_reporting_and_debugging cjpm_manual'),
    'collections': 'collection_overview',
    'collections.array': 'array',
    'collections.arraylist': 'collection_arraylist',
    'collections.hashmap': 'collection_hashmap',
    'collections.hashset': 'collection_hashset',
}
TOOLS = {
    'cangjie-language-server': 'LSPServer_manual', 'chir-dis': 'chir_dis_manual',
    'cjc': 'compile_options', 'cjtrace-recover': 'cjtrace_recover_manual',
}
CJC_ANCHORS = {
    1: 'output-type-exe-staticlib-dylib-frontend', 2: 'package-p-frontend', 3: 'static',
    4: 'diagnostic-format-default-nocolor-json-frontend', 5: 'test-frontend',
    6: 'compile-macro-frontend', 7: 'cfg-value-frontend', 8: 'on-frontend',
    9: 'coverage-frontend', 10: 'target-value-frontend', 12: 'warn-off-woff-value-frontend',
}
CJPM_ANCHORS = {
    1: 'init', 2: '模块配置文件说明', 3: '命令说明', 4: 'dependencies',
    5: 'test', 6: 'profile', 7: '仓颉包管理规格说明',
    (2, 2): 'cjc-version', (2, 3): 'workspace', (2, 4): '示例的源代码',
    (3, 1): 'build', (3, 2): 'run', (3, 3): 'test', (3, 4): 'check', (3, 5): 'tree',
    (3, 6): 'install', (4, 2): 'test-dependencies', (4, 3): 'replace',
    (4, 4): 'script-dependencies', (5, 2): 'bench', (6, 2): 'ffi-c',
    (6, 3): 'target', (6, 4): '构建脚本', (6, 5): 'package-configuration', (7, 3): '命令扩展',
}


def route(doc_id):
    """Resolve by stable identifiers, never by a mutable translated title."""
    domain, *parts = doc_id.split('.')
    if not parts:
        return ('basic' if domain == 'language' else 'command_line_overview'), ''
    topic = parts[0]
    branch = '.'.join(parts[:2])
    if branch in CHAPTERS:
        topic = branch
    suffix = parts[len(topic.split('.')):]
    nums = tuple(int(m[1]) for name in suffix if (m := re.match(r'(\d+)-', name)))
    n = nums[0] if nums else 0
    m = int(suffix[1].split('-')[1]) if len(suffix) > 1 and re.match(r'\d+-\d+-', suffix[1]) else 0
    if domain == 'tools':
        if topic == 'stdx-setup':
            # The release resolver and lock protocol are project-specific.
            return None, ''
        if topic == 'cjc' and n == 1:
            return 'cjc_usage', ''
        if topic == 'cjc' and n == 2:
            return 'compile_options', CJC_ANCHORS.get(m, '')
        if topic == 'cjpm':
            return 'cjpm_manual', CJPM_ANCHORS.get((n, m), CJPM_ANCHORS.get(n, ''))
        return TOOLS.get(topic, topic + '_manual'), ''
    if topic == 'basic_concepts' and (n, m) == (3, 6):
        return 'match', ''
    if topic == 'basic_data_type':
        if (n, m) == (1, 6):
            return 'typecast', ''
        if (n, m) == (11, 10):
            return 'operator', ''
    if (topic, n, m) == ('struct', 1, 6):
        return 'prop', ''
    if (topic, n, m) == ('macro.overview', 6, 7):
        return 'syntax_node', ''
    if topic == 'macro.overview' and n == 6 and m in (5, 6):
        return 'implementation_of_macros', ''
    if topic == 'for' and (n, m) == (4, 4):
        return 'strings', ''
    if topic == 'cffi.build' and m == 2 and n == 2:
        return RELEASE, '不兼容变更说明'
    chapters = CHAPTERS[topic].split()
    anchors = HEADINGS.get((topic, n), '').split()
    anchor = anchors[m-1] if 0 < m <= len(anchors) else '-'
    return chapters[n if n < len(chapters) else 0], (anchor if anchor != '-' else '')


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


@dataclass
class Section:
    anchor: str
    title: str
    text: str
    paragraphs: list[str]
    group: str


class Page:
    def __init__(self, path, docs):
        self.url = BASE + path.relative_to(docs).as_posix()
        data = path.read_bytes()
        self.sha = digest(data)
        main = BeautifulSoup(data.decode('utf8'), 'html.parser').select_one('main .vp-doc')
        if not main or not main.h1:
            raise ValueError(f'Invalid official page {path}')
        for item in main.select('a.header-anchor,button,sup.footnote-ref'):
            item.decompose()
        self.sections = {}
        group = ''
        for heading in main.find_all(re.compile('^h[1-6]$')):
            title = clean(heading)
            if heading.name == 'h2' or (path.stem == 'runtime_env' and heading.name == 'h3' and not title.startswith('cj')):
                group = title
            paragraphs, body = [], []
            for node in heading.find_next_siblings():
                if re.fullmatch('h[1-6]', node.name):
                    break
                text = clean(node)
                if not text:
                    continue
                body.append(text)
                if node.name == 'p':
                    paragraphs.append(text)
            anchor = heading['id']
            if anchor in self.sections:
                raise ValueError(f'Duplicate heading {path}#{anchor}')
            self.sections[anchor] = Section(anchor, title, '\n'.join([title, *body]), paragraphs, group)
        self.root = next(iter(self.sections.values()))
        self.root.text = clean(main)

    def context(self, title):
        # Prefer literal heading matches. No similarity threshold that can send
        # users to a nearby but different rule, e.g. --test-only vs --test.
        key = re.sub(r'^[\d.]+\s*|[`\\]', '', title).strip()
        if len(key) > 1:
            for s in self.sections.values():
                if s.title == key:
                    return s
        return self.root


def clean(node):
    return ' '.join(node.get_text().replace('\u200b', '').split())


def link(db, doc_id, page, anchor='', *, rule=None, primary=False):
    section = page.sections[anchor] if anchor else page.root
    if rule and rule not in section.text:
        raise ValueError(f'Untraceable excerpt at {page.url}#{section.anchor}')
    db.execute('INSERT OR IGNORE INTO evidence VALUES(?,?,?,?,?)',
               (doc_id, page.url, section.anchor, 'rule' if rule else 'topic', digest(rule or section.text)))
    if primary:
        db.execute('UPDATE documents SET source=? WHERE id=?', (page.url + '#' + section.anchor, doc_id))


def add(db, parent, key, title, summary, text=None):
    row = db.execute('SELECT * FROM documents WHERE id=?', (parent,)).fetchone()
    doc_id = parent + '.' + key
    level, kind = row['level'] + 1, 'guide-leaf' if text is not None else 'guide-topic'
    filename = key + ('.md' if text is not None else '/index.md')
    path = (Path(row['path']).parent / filename).as_posix()
    back = 'index.md' if text is not None else '../index.md'
    if text is None:
        text = summary + '\n\n| 规则/任务 | 摘要 |\n|---|---|'
    body = (f'<!-- cj-doc kind="{kind}" level="{level}" id="{doc_id}" parent="{parent}" -->\n'
            f'# {title}\n\n[← {row["title"]}]({back})\n\n{text.strip()}\n')
    db.execute('''INSERT INTO documents(id,parent_id,domain,declared_domain,kind,level,title,summary,
                  path,package,signature,signatures,body,source) VALUES(?,?,?,'',?,?,?,?,?,'','','[]',?,'')''',
               (doc_id, parent, row['domain'], kind, level, title, summary, path, body))
    line = f'| [{title}]({filename}) | {summary} |\n'
    db.execute('UPDATE documents SET body=? WHERE id=?', (row['body'].rstrip() + '\n' + line, parent))
    return doc_id


def example(key, program, output):
    name = 'guide106.' + key
    return (f'\n\n```cangjie cjtest=run id={name} form=unit timeout=30s\n{program.strip()}\n```\n\n'
            f'```text cjtest=expect for={name} stream=stdout match=exact\n{output}\n```\n')


def revise(db):
    # Immutable IDs and paths preserve external links, even when the legacy
    # title contained an incorrect term. Always change the parent summaries.
    substitutions = (
        ('clone` — 深拷贝', 'clone` — 浅拷贝'),
        ('clone — 深拷贝', 'clone — 浅拷贝'),
        ('`func clone(): Array<T>`：深拷贝。', '`Array.clone()` 复制元素槽位，引用类型元素仍指向原对象。'),
        ('macOS `DYLD_LIBRARY_PATH`', 'macOS `DYLD_FALLBACK_LIBRARY_PATH`'),
        ('export DYLD_LIBRARY_PATH=.:$DYLD_LIBRARY_PATH',
         'export DYLD_FALLBACK_LIBRARY_PATH="$PWD${DYLD_FALLBACK_LIBRARY_PATH:+:$DYLD_FALLBACK_LIBRARY_PATH}"'),
        ('cjc-version = "1.0.5"', 'cjc-version = "1.0.6"'),
        ('1.0.5 编译器拒绝', '1.0.6 编译器拒绝'),
        ('1.0.5 会把单个实参', 'Linux x64 1.0.6 会把单个实参'),
        ('1.0.5 的 `run-args`', 'Linux x64 1.0.6 的 `run-args`'),
        ('`run-args` 是 1.0.5 的', '`run-args` 是 1.0.6 的'),
        ('Windows 上 cjpm 还不透传', 'Linux x64 1.0.6 实测 cjpm 还不透传'),
        ('且 Windows 上不透传', '且 Linux x64 1.0.6 实测不透传'),
        ('Windows 上 cjpm 1.0.5 不透传', 'Linux x64 上 cjpm 1.0.6 实测不透传'),
        ('仓颉 1.0.5 的 `cjpm run`', '仓颉 1.0.6 的 `cjpm run`'),
        ('仓颉 1.0.5 必须通过', '仓颉 1.0.6 必须通过'),
        ('仓颉 1.0.5 实测会在', 'Linux x64 1.0.6 实测会在'),
        ('；仓颉 1.0.5 没有 `getCommandLineArgs()` 全局函数', ''),
        ('--build-args="-s -j16"', '--build-args="-j 4"'),
        ('--lto=[full\\|thin]` | 链接时优化（仅 Linux）', '--lto=[full\\|thin]` | 链接时优化（仅 Linux），不可与 `-Os` 或 `-Oz` 同用'),
    )
    rows = db.execute("""SELECT id,title,summary,body FROM documents WHERE
                         kind LIKE 'guide-%' OR id LIKE 'examples.cli-process%'""").fetchall()
    for doc, title, summary, body in rows:
        old = (title, summary, body)
        for a, b in substitutions:
            title, summary, body = (s.replace(a, b) for s in (title, summary, body))
        if doc.startswith('examples.cli-process') or (doc.startswith('tools.cjpm.') and 'run-args' in body):
            body = body.replace('Windows x64 cjnative 1.0.5 实测中', 'Linux x64 cjnative 1.0.6 实测中')
            body = body.replace('`target/release/bin/main.exe`（其他平台为 `main`）',
                                '`target/release/bin/main`（Windows 为 `main.exe`）')
        if doc.endswith('.7-1-clone-深拷贝'):
            body += '\n替换副本中的元素不会改变原数组。通过共享的引用修改对象则两边都能观察到。' + example('clone', """
class Cell { var value = 0 }

main() {
    let original = [Cell()]
    let copied = original.clone()
    copied[0].value = 7
    copied[0] = Cell()
    println(original[0].value)
    println(copied[0].value)
}""", "7\n0")
        if doc == 'language.collections.array.2-构造.overview':
            body += '\n用 `repeat:` 填充引用对象时，所有位置共享同一个对象。需要每项独立时，用索引初始化函数逐个创建。' + example('repeat', """
class Cell { var value = 0 }

main() {
    let shared = Array<Cell>(2, repeat: Cell())
    let unique = Array<Cell>(2, { _ => Cell() })
    shared[0].value = 1
    unique[0].value = 1
    println(shared[1].value)
    println(unique[1].value)
}""", "1\n0")
        if doc.endswith('.2-4-值类型与引用类型'):
            body = body.split('\n\n- **值类型**')[0] + """

- `let` 限制绑定，不能据此推断深层对象不可变。`struct` 赋值复制各成员的值，其中的引用仍可指向同一对象。
- `class` 实例和 `Array` 赋值后可共享可变数据。`String` 本身不可修改。
- `VArray` 按值复制元素。`Array` 的赋值、切片与 `clone()` 语义有别，后者分配独立槽位，但不会递归复制引用对象。
"""
            summary = '赋值时区分绑定、值的复制和底层对象共享。'
        if doc.endswith('.2-7-条件编译'):
            summary = '用 `@When` 选择导入与声明，`--cfg` 或 `cfg.toml` 提供自定义条件。'
            body = body.split('\n\n命令')[0] + '\n\n' + summary + """

- `@When[...]` 可以标记导入和除 `package` 外的声明。用 `&&`、`||`、`!`、括号组合条件，不可在同一声明上叠加标记。宏展开的结果不能引入 `@When`。
- `os` 可取 `Windows`、`Linux`、`macOS`。1.0.6 移除了 `HarmonyOS` 条件值。`arch` 可取 `x86_64`、`aarch64`，本版 `backend` 为 `cjnative`。三者使用 `==` 或 `!=`。
- `cjc_version` 还支持有序比较。`debug`、`test` 分别随 `-g`、`--test` 生效。
- `cjc main.cj --cfg "env=prod"` 直接传值，`--cfg "./cfg"` 指定 `cfg.toml` 的搜索目录。自定义键不得与内置变量重名或重复定义。命令行直接传键值时忽略配置文件。
""" + example('when', """
@When[cjc_version >= "1.0.6"]
func versionOK(): Bool { true }

@When[cjc_version < "1.0.6"]
func versionOK(): Bool { false }

main() { println(versionOK()) }""", 'true')
        if old != (title, summary, body):
            db.execute('UPDATE documents SET title=?,summary=?,body=? WHERE id=?', (title,summary,body,doc))
            if summary != old[1] and len(old[1]) > 10:
                db.execute('''UPDATE documents SET body=replace(body,?,?)
                            WHERE id=(SELECT parent_id FROM documents WHERE id=?)''', (old[1], summary, doc))


def cards(db, pages):
    def insert(parent, key, title, desc, content, *refs):
        doc = add(db, parent, key, title, desc, content)
        for i, ref in enumerate(refs):
            page, _, anchor = ref.partition('#')
            link(db, doc, pages[page], anchor, primary=(i == 0))
        return doc

    insert('tools', 'runtime', 'SDK 与运行时', '1.0.6 升级、安装、动态库部署、二进制兼容性与 GC 调优。',
           None, 'runtime_deploy')
    insert('tools.runtime', 'migration', '1.0.5 升级到 1.0.6', '检查 @When 平台分支和 macOS 库搜索路径。',
           """1.0.6 是维护发布，未新增语言特性。迁移前检查两项不兼容变化。

1. `@When` 的 `os` 条件不再列出 `HarmonyOS`。按实际目标选择 `Linux`、`Windows` 或 `macOS`，应用自定义平台条件用 `--cfg` 传入。
2. macOS 动态库查找改用 `DYLD_FALLBACK_LIBRARY_PATH`。部署手册中的旧变量示例与版本说明不一致，按本版说明检查加载顺序，避免误用旧库。

本次修复涉及宏展开中的 `foreign` 声明、管道与重载函数的类型推断、运行时资源回收、HTTP 超时竞争、JSON 流边界检查、cjpm 依赖路径和 cjlint VAR01 告警。回归测试应使用真实依赖版本。""",
           RELEASE + '#不兼容变更说明', RELEASE + '#版本介绍', 'conditional_compilation#os')
    insert('tools.runtime', 'installation', '安装工具链与环境检查', '加载 envsetup，核对 cjc 和 cjpm 版本及目标架构。',
           """从仓颉官网下载 1.0.6 对应架构的 SDK，核对 SHA-256 后解压。Linux 版支持 x86_64、aarch64，检查 glibc、libstdc++ 与 OpenSSL 3 依赖。macOS 包面向 Apple Silicon。

- Linux、macOS 或 Windows Bash 在当前 shell 中执行 `source cangjie/envsetup.sh`。
- Windows ZIP 包可在 CMD 中运行 `cangjie\\envsetup.bat`，PowerShell 使用 `. .\\cangjie\\envsetup.ps1`。
- 执行 `cjc -v` 和 `cjpm -v`。检查二者版本均为 1.0.6，确认编译器输出的 Target。若另开终端后命令失效，重新加载脚本或在 shell 启动文件中设置绝对路径。""",
           'install', 'linux_toolchain_install')
    insert('tools.runtime', 'deployment', '部署动态库与独立可执行文件', '动态链接时为运行目标提供同架构 runtime，另行配置第三方库。',
           """运行环境可仅部署 SDK 中匹配目标的运行时库。全静态链接仓颉库时无需另装仓颉运行时，仍要检查系统库、C 依赖和第三方动态库。

- Linux 将 `runtime/lib/linux_x86_64_cjnative` 或 `runtime/lib/linux_aarch64_cjnative` 加入 `LD_LIBRARY_PATH`。
- macOS 按 1.0.6 版本说明，将相应运行时目录加入 `DYLD_FALLBACK_LIBRARY_PATH`。
- Windows 将 `runtime\\lib\\windows_x86_64_cjnative` 加入 `PATH`。修改时保留原有路径。

用直接启动产物的方式测试打包结果，避免依赖开发机上 `cjpm run` 提供的环境。""",
           'runtime_deploy', 'run', RELEASE + '#不兼容变更说明')
    insert('tools.runtime', 'compatibility', '包版本检查与 IncompatiblePackageException',
           '加载时的版本检查只筛查部分二进制不兼容问题。',
           """0.59.4 起，运行时在加载包时检查版本。运行时与包的主版本均为 0 时，三段版本号必须一致。两者主版本均非 0 时，要求主版本相同。其余情况不能通过这项检查。

若 `core` 不兼容，运行时终止执行。其他包不兼容时抛出 `IncompatiblePackageException`。先核对报错中两端版本与实际加载路径。版本检查通过并不能证明 ABI、目标架构或 stdx 资产完全匹配。""", 'cangjie_package_compatibility#检查规则')
    insert('language.macro', 'builtin', '内置编译标记与源码位置',
           '用 @sourceLine 定位源码，区分 @FastNative、@Frozen、@Attribute 与 @Deprecated。',
           """`@sourcePackage()` 与 `@sourceFile()` 在编译期生成字符串。`@sourceLine()` 生成 Int64 行号，在默认参数中指向定义处。

- `@FastNative` 只标在 `foreign` 函数上。C 函数须短时返回，不得阻塞或回调仓颉。
- `@Frozen` 为函数或属性作出版本承诺，后续不能修改其签名和实现。
- `@Attribute` 为声明添加标识符或字符串属性，通过 AST 的 `getAttrs()`、`hasAttr()` 查询。
- `@Deprecated` 可附迁移消息和废弃版本，使用方默认收到警告，`strict: true` 时触发编译错误。""" + example('position', """
main() {
    let file: String = @sourceFile()
    let line: Int64 = @sourceLine()
    println(!file.isEmpty() && line > 0)
}""", 'true'), 'builtin_compilation_flags#源码位置', 'builtin_compilation_flags#fastnative',
           'builtin_compilation_flags#frozen', 'builtin_compilation_flags#attribute',
           'builtin_compilation_flags#deprecated-参数')
    insert('language', 'streams', 'I/O 与网络编程', '标准流和文件、缓冲、TCP 与 UDP、HTTP 和 WebSocket。',
           None, 'basic_IO_overview', 'net_overview')
    insert('language.streams', 'io', '字节流、标准流与文件', '按 read 的返回值处理有效字节，区分输入结束和缓冲区剩余空间。',
           """`std.io.InputStream.read` 把数据写入 `Array<Byte>`，返回本次读取字节数。每次只消费前 n 字节，不能假定一次 read 读满。处理 UTF-8 时要考虑多字节字符跨块，文本按行读取可选 `StringReader`。

- `std.env` 的 `getStdIn()`、`getStdOut()`、`getStdErr()` 分别获取标准输入、标准输出和诊断流。
- `std.fs.File` 可作为文件流，尽量使用资源管理语句关闭文件。频繁的小块读写可包装为 `BufferedInputStream`、`BufferedOutputStream`，输出时用 `flush()` 将缓存提交给下层流。""" + example('buffer', """
import std.io.{ByteBuffer, BufferedOutputStream}

main() {
    let data = ByteBuffer()
    let out = BufferedOutputStream(data)
    out.write("ABC".toArray())
    out.flush()
    let buf = Array<Byte>(2, repeat: 0)
    let first = data.read(buf)
    println(String.fromUtf8(buf[..first]))
    let last = data.read(buf)
    println(String.fromUtf8(buf[..last]))
}""", "AB\nC"), 'basic_IO_overview#输入流', 'basic_IO_source_stream', 'basic_IO_process_stream')
    insert('language.streams', 'socket', 'TCP 流和 UDP 数据报', 'std.net 的连接、绑定、读写与阻塞语义。',
           """`std.net` 的阻塞式调用会暂停当前仓颉线程。并发处理多个连接时，可为不同连接启动仓颉线程。

- TCP 服务端创建 `TcpServerSocket`，绑定监听地址，再接受连接。客户端用 `TcpSocket` 指定远端地址并连接。连接建立后按字节流读写，消息边界由应用协议约定。
- UDP 两端使用 `UdpSocket` 绑定本端地址，按数据报收发。可选地固定远端地址，随后仅接收该远端的报文，发送时也无需重复传地址。""",
           'net_socket', 'net_overview')
    insert('language.streams', 'http', 'HTTP 请求与 WebSocket 升级', '用 stdx.net.http 处理请求、读取响应体和收发帧。',
           """先配置与编译器匹配的 stdx，导入 `stdx.net.http`。HTTP 服务端用 `ServerBuilder` 构建服务，在 distributor 注册路径处理函数后调用 `serve()`。客户端用 `ClientBuilder` 创建客户端，发起请求后按流读取响应体，使用完毕后关闭客户端。

WebSocket 在 HTTP 握手成功后切换到双向帧通信。按 `frameType` 区分应用数据和 Ping、Pong、Close 控制帧。处理分段消息时结合 `fin` 判断结束并合并载荷，不要把单个帧直接当作完整消息。""",
           'net_http', 'net_websocket')


def parameters(db, pages):
    page = pages['runtime_env']
    groups = {
        'runtime 初始化可选配置': ('memory', '堆、线程与 GC 环境变量', '调节堆上限、GC 频率、并行度和栈大小。'),
        '运维日志可选配置': ('logging', '运行时日志与堆快照', '配置诊断日志、GC 日志与内存耗尽时的堆快照。'),
        '运行环境可选配置': ('stack', '栈溢出诊断', '设置栈检查及 StackOverflowError 调用栈的折叠策略。'),
        '仓颉 GWP-Asan 内存安全检测': ('gwp-asan', 'GWP-Asan 内存采样', '在 Linux 下抽样检查 C 互操作期间的部分写越界和未释放的数组引用。'),
    }
    for group, (key, title, summary) in groups.items():
        lines = []
        rules = []
        for sec in page.sections.values():
            if sec.group != group or not re.fullmatch(r'[a-zA-Z]\w+', sec.title):
                continue
            rule = next(s for s in sec.paragraphs if len(s) > 5)
            if sec.title == 'cjLargeThresholdSize':
                rule = sec.paragraphs[1]
            if sec.title == 'cjGwpAsanSampleRate':
                # The rendered upstream equation is empty; retain prose only.
                rule = rule.split('。')[-2] + '。'
            lines.append(f'- `{sec.title}`  {rule}')
            rules.append((sec.anchor, rule))
        if not rules:
            raise ValueError(f'No settings in {group!r}')
        doc = add(db, 'tools.runtime', key, title, summary, summary + '\n\n' + '\n'.join(lines))
        for i, (anchor, rule) in enumerate(rules):
            link(db, doc, page, anchor, rule=rule, primary=(i == 0))


def apply(db: sqlite3.Connection, docs: Path):
    """Mutate only this migration transaction. Caller performs consistency checks and indexing."""
    pages = {}
    for subdir in ('dev-guide', 'tools', 'release-notes'):
        for path in sorted((docs / subdir).rglob('*.html')):
            if path.stem in pages:
                raise ValueError(f'Ambiguous guide path: {path}')
            page = pages[path.stem] = Page(path, docs)
            db.execute('INSERT OR IGNORE INTO sources VALUES(?,?,?,?)',
                       (page.url, page.sha, '1.0.6', page.root.title))
    if len(pages) != 117:
        raise ValueError(f'Expected 117 guide/tool/release pages, got {len(pages)}')
    revise(db)
    # Read the original guide tree before adding new topics.
    for doc, title in db.execute("""SELECT id,title FROM documents
                     WHERE kind LIKE 'guide-%' OR id IN ('language','tools')""").fetchall():
        stem, anchor = route(doc)
        if stem:
            page = pages[stem]
            link(db, doc, page, anchor or page.context(title).anchor, primary=True)
    cards(db, pages)
    parameters(db, pages)
    compiler_options(db, pages["compile_options"])
    for prefix, extra in (
            ('language.macro.overview.2-%.2-1-%', 'tokenkind_type'),
            ('language.function.8-%.8-2-%', 'operator_function'),
            ('tools.cjc.2-%.2-7-%', 'conditional_compilation'),
            ('tools.cjpm.1-%', 'cjpm_usage'),
            ('tools.stdx-setup.options-troubleshooting', RELEASE)):
        doc, = db.execute('SELECT id FROM documents WHERE id LIKE ?', (prefix,)).fetchone()
        link(db, doc, pages[extra], '不兼容变更说明' if extra == RELEASE else '')
    counts = dict(db.execute("""SELECT s.url,count(e.doc_id) FROM sources s
                  LEFT JOIN evidence e USING(url) GROUP BY s.url"""))
    missing = [name for name,p in pages.items() if not counts[p.url]]
    if missing:
        raise ValueError(f'Unlinked source pages: {missing}')
    return {'pages': len(pages), 'links': sum(counts[p.url] for p in pages.values())}


# These sections have a persistent numbering in the v2 logical paths. Index
# pages lacking the last component should still point at the chapter, not the
# first fine-grained rule.
HEADINGS = {
    ('basic_concepts', 2): '- 变量 const-变量 值类型和引用类型变量 作用域',
    ('basic_concepts', 3): '- if-表达式 while-表达式 for-in-表达式 break-与-continue-表达式 -',
    ('basic_data_type', 1): '- 整数类型字面量 整数类型字面量 字符字节字面量 整数类型支持的操作 -',
    ('basic_data_type', 2): '- 浮点类型字面量 浮点类型字面量 浮点类型支持的操作',
    ('basic_data_type', 5): '字符串字面量 - 插值字符串 字符串类型支持的操作',
    ('basic_data_type', 9): 'array varray',
    ('basic_data_type', 11): ('赋值操作符 算术操作符 复合赋值操作符 关系操作符 逻辑操作符 位运算操作符 '
                              '自增自减操作符 coalescing-操作符 区间操作符'),
    ('class', 1): ('class-定义 class-定义 class-成员变量 class-静态初始化器 class-构造函数 '
                   'class-终结器 class-成员函数 class-成员的访问修饰符 this-类型'),
    ('class', 3): 'class-的继承 class-的继承 父类构造函数调用 覆盖和重定义',
    ('class', 4): '属性定义 属性定义 属性定义 修饰符 抽象属性 属性使用',
    ('struct', 1): '- struct-成员变量 struct-静态初始化器 struct-构造函数 struct-成员函数 - struct-成员的访问修饰符 禁止递归-struct',
    ('struct', 3): '- mut-函数定义 mut-函数定义 mut-函数的使用限制 - mut-函数的使用限制 接口中的-mut-函数 mut-函数的使用限制',
    ('concurrency', 4): '原子操作-atomic 可重入互斥锁-mutex condition synchronized-关键字 线程局部变量-threadlocal',
    ('function', 1): '- 参数列表 函数返回值类型 函数体',
    ('function', 9): '尾随-lambda pipeline-表达式 composition-表达式 变长参数',
    ('pattern_match', 2): '常量模式 通配符模式 绑定模式 tuple-模式 类型模式 enum-模式 模式的嵌套组合',
    ('reflect_and_annotation', 1): '确保正确使用整数运算溢出策略的内置编译标记 测试框架内置编译标记 自定义注解',
    ('macro.overview', 2): 'token-类型 tokens-类型 quote-表达式和插值 quote-表达式和插值',
    ('extend', 4): ('扩展的修饰符 扩展的修饰符 扩展的修饰符 扩展的孤儿规则 扩展的访问和遮盖 扩展的访问和遮盖 '
                    '扩展的访问和遮盖 扩展的访问和遮盖 扩展的访问和遮盖 扩展的导入导出 扩展的导入导出'),
}


def compiler_options(db, page):
    flags = {}
    for s in page.sections.values():
        if s.title.startswith('--'):
            key = s.title.split()[0].split('=')[0].rstrip(',')
            flags[key] = s
    groups = (
        ('diagnostics', '编译依赖、耗时与内存分析',
         '定位依赖、保留中间文件，分别度量各编译阶段的资源开销。',
         '--save-temps --scan-dependency --profile-compile-time --profile-compile-memory'),
        ('optimizer', '并行编译与 CHIR 优化',
         '按阶段控制编译并行度和内联等优化，注意浮点精度及二进制可重复性。',
         '--aggressive-parallel-compile --parallel-macro-expansion '
         '--fchir-constant-propagation --fno-chir-constant-propagation --fchir-function-inlining '
         '--fno-chir-function-inlining --fchir-devirtualization --fno-chir-devirtualization --fast-math'),
        ('linker', '工具链、目标 CPU 和链接参数',
         '为目标架构选择二进制工具和链接选项。链接器可用参数取决于目标平台。',
         '--target-cpu --toolchain --link-options --discard-eh-frame'),
        ('symbols', '编译混淆与符号映射',
         '区分符号、常量和字符串处理选项。需要还原调用栈时，保留匹配该构建的符号映射。',
         ' '.join(k for k,s in flags.items() if s.group == '代码混淆选项')),
    )
    for key, title, summary, options in groups:
        rules = []
        lines = [summary, '']
        for opt in options.split():
            sec = flags[opt]
            signature = sec.title.removesuffix(' [frontend]').replace('<value>1', '<value>')
            rule = sec.paragraphs[0]
            if opt == '--aggressive-parallel-compile':
                rule = rule.partition('。')[0] + '。' if '。' in rule else sec.paragraphs[1]
            lines.append(f'- `{signature}` {rule}')
            rules.append((sec.anchor, rule))
        if key == 'optimizer':
            lines += ['', '开启 `--apc`（即 `--aggressive-parallel-compile`）可加快编译，但可能影响运行性能。'
                      '更改其开关或并行度后不保证二进制一致。']
        if key == 'linker':
            lines += ['', '`--link-options` 可重复传入。`--discard-eh-frame` 不支持 macOS 目标。']
        if not rules:
            raise ValueError(f'No options in {title}')
        doc = add(db, 'tools.cjc', key, title, summary, '\n'.join(lines))
        for i, (anchor, rule) in enumerate(rules):
            link(db, doc, page, anchor, rule=rule, primary=(i == 0))
    doc = add(db, 'tools.cjc', 'experimental', '实验性编译选项的版本边界',
              'Linux x64 的 1.0.6 编译器不识别 --enable-eh。核对实际工具链再使用实验选项。',
              """`--experimental` 用于启用受支持的实验功能，不代表所有开发分支功能均可用。

- 官方编译选项附录提及 `--enable-eh` 与 Effect Handlers，但 Linux x64 的 1.0.6 发布版在同时指定 `--experimental` 时仍报告 `invalid option`。不要据此选项生成依赖效应处理器的项目。
- `--plugin` 在该版手册中限内部验证。`cjc -h` 对 `--no-prelude` 的说明将它限定于编译 `std.core`。""")
    for i, opt in enumerate(('--enable-eh', '--experimental', '--plugin', '--no-prelude')):
        link(db, doc, page, flags[opt].anchor, primary=(i == 0))



def verify_sdk():
    """Check the Linux x64 exceptions documented above using a disposable module."""
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory(prefix='guide106_') as work:
        def run(*argv, status=0):
            result = subprocess.run(argv, cwd=work, timeout=60, check=False,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding='utf8')
            if result.returncode != status:
                raise AssertionError(f'{argv} returned {result.returncode}, expected {status}: {result.stdout}')
            return result.stdout

        def contains(output, *parts):
            for part in parts:
                if part not in output:
                    raise AssertionError(f'Missing {part!r} in {output!r}')

        contains(run('cjc', '-v'), 'Compiler: 1.0.6 (cjnative)', 'x86_64-unknown-linux-gnu')
        contains(run('cjpm', '-v'), 'Manager: 1.0.6')
        contains(run('cjc', '-h'), '--no-prelude', 'only applicable when compiling std.core')
        run('cjpm', 'init', '--name', 'guide106')
        (Path(work) / 'src/main.cj').write_text(
            'package guide106\nmain(args: Array<String>): Int64 {\n'
            '    for (arg in args) { println(arg) }\n    27\n}\n', encoding='utf8')
        # Use an otherwise valid input. Both argument boundaries and exit status
        # matter to an Agent implementing a CLI integration test.
        contains(run('cjpm', 'run', '--run-args=--mode=fast'), '--mode\nfast\n')
        binary = str(Path(work) / 'target/release/bin/main')
        contains(run(binary, '--mode=fast', status=27), '--mode=fast\n')
        contains(run('cjpm', 'run', '--', 'value', status=1), "unknown command '--'")
        contains(run('cjc', '--experimental', '--enable-eh', 'src/main.cj', status=1),
                 'invalid option', '--enable-eh')


if __name__ == '__main__':
    verify_sdk()
    print('1.0.6 Linux x64 cjc/cjpm behavior verified')
