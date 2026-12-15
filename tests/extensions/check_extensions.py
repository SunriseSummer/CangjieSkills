"""Compile concrete witnesses for the official extension leaf contracts."""
import argparse
import concurrent.futures
import collections
import json
import re
import sqlite3
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
DEFAULT = BASE / '.agents/skills/cangjie-coding/references/knowledge.sqlite3'
EXTRA = {
    'std.ast': 'std.collection',
    'std.math.numeric': 'std.math std.convert',
    'std.unittest': 'std.unittest.common',
    'std.unittest.common': 'std.collection',
    'std.unittest.prop_test': 'std.collection std.random',
    'stdx.encoding.json': 'stdx.serialization.serialization',
    'stdx.encoding.json.stream': 'std.collection std.math.numeric std.time',
    'stdx.log': 'std.collection std.time',
    'stdx.serialization.serialization': 'std.collection',
}


def witness(idx, sig):
    # Only compile known declaration shapes. Never run database examples.
    if sig == "EXTEND":
        return f'func check{idx}(): TokenKind {{ TokenKind.EXTEND }}'
    if sig in ('extend Int64', 'extend Float64'):
        return f'func check{idx}(x: {sig.split()[-1]}, d: Duration): Duration {{ x * d }}'
    if sig == 'extend MethodActionSelector<Unit>':
        return f'func check{idx}(x: MethodActionSelector<Unit>) {{ x.returns() }}'
    match = re.fullmatch(r'extend(?:<([\w ,]+)>)? ([\w<>, ]+) <: ([\w<>, ]+?)(?: where [\w<:>, &]+)?', sig)
    if not match:
        raise ValueError(sig)
    params, typ, bound = match.groups()
    if params:
        for p in params.split(','):
            actual = {'ToTokens': 'Token', 'PrettyPrintable': 'PrettyPrintable'}.get(bound, 'Int64')
            pattern = r'\b' + p.strip() + r'\b'
            typ = re.sub(pattern, actual, typ)
            bound = re.sub(pattern, actual, bound)
    return (f'func require{idx}<X>(x: X): X where X <: {bound} {{ x }}\n'
            f'func check{idx}(v: {typ}): {typ} {{ require{idx}<{typ}>(v) }}')


def compile_group(package, group, stdx):
    imports = [package, *EXTRA.get(package, '').split()]
    lines = ['package checkextensions'] + ['import ' + i + '.*' for i in imports if i != 'std.core']
    for idx, (doc, sig) in enumerate(group):
        lines.append(witness(idx, sig))
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, 'probe.cj').write_text('\n'.join(lines)+'\n', encoding='utf8')
        cmd = ['cjc', '--output-type=staticlib', '--diagnostic-format=noColor',
               'probe.cj', '-o', 'check.a']
        if package.startswith('stdx.'):
            cmd.extend(['--import-path', str(stdx)])
        p = subprocess.run(cmd, cwd=tmp, timeout=45, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding='utf8')
        if p.returncode:
            return p.stdout or f"compiler failed with status {p.returncode}"
        return ''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DEFAULT)
    parser.add_argument('--stdx', type=Path, required=True)
    parser.add_argument('--report', type=Path, help='write a per-document JSON report')
    args = parser.parse_args()
    stdx = args.stdx.resolve()
    if not (stdx / 'stdx.log.cjo').is_file():
        parser.error('expected the directory containing stdx.log.cjo')
    version = subprocess.check_output(['cjc', '-v'], text=True)
    if 'Compiler: 1.0.6 (' not in version:
        parser.error(version)
    groups = collections.defaultdict(list)
    with sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True) as db:
        for pkg, doc, sig in db.execute("""SELECT package,id,signature FROM documents d
          WHERE kind='api-extension' AND NOT EXISTS (SELECT 1 FROM documents c WHERE c.parent_id=d.id)
          ORDER BY id"""):
            groups[pkg].append((doc, sig))
    total = sum(map(len, groups.values()))
    if total != 334:
        raise SystemExit(f'expected 334 extensions, found {total}; review changes before updating')
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = {p: pool.submit(compile_group, p, rows, stdx) for p, rows in groups.items()}
        results = []
        passed = 0
        for pkg, job in jobs.items():
            err = job.result()
            for i, (doc, sig) in enumerate(groups[pkg]):
                results.append({'id': doc, 'signature': sig, 'witness': witness(i, sig),
                                'package_compiled': not err})
            if err:
                print(pkg, err)
                continue
            passed += len(groups[pkg])
    print(f'Compiled {passed}/{total} extension witnesses in {len(groups)} packages')
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open('x', encoding='utf8') as output:
            json.dump({'version': version, 'total': total, 'passed': passed, 'cases': results},
                      output, ensure_ascii=False, indent=2)
    if passed != total:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
