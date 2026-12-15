#!/usr/bin/env python3
"""Run local regression checks without executing the knowledge base examples."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / 'reports'


def run(*args):
    print('+ python', *args, flush=True)
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True,
                   env=dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1'))


def retrieval():
    # Keep the labeled sets disjoint. Never pass the expected paths to the CLI.
    seen_queries, seen_targets = set(), set()
    for dataset, minimum in [('queries106', (192, 219, 41)), ('holdout106', (87, 104, 26))]:
        path = ROOT / 'scripts/tests/data' / (dataset + '.json')
        rows = json.loads(path.read_text(encoding='utf-8'))
        queries = {r['query'].casefold() for r in rows}
        targets = {p for r in rows for p in r['relevant']}
        if seen_queries & queries or seen_targets & targets:
            raise ValueError('overlap between labeled retrieval sets')
        seen_queries.update(queries)
        seen_targets.update(targets)
        output = REPORTS / (dataset + '-check.json')
        run('scripts/evaluation/benchmark106.py', '--dataset', path, '--output', output,
            '--single-samples', '0')
        scores = json.loads(output.read_text(encoding='utf-8'))['variants']['python_hybrid']['overall']
        values = tuple(scores[k] for k in ('hits_at_1', 'hits_at_5', 'correct_abstentions'))
        if any(x < limit for x, limit in zip(values, minimum)):
            raise ValueError(f'{dataset} retrieval regression: {values} below {minimum}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--symbols', action='store_true', help='Also scan every eligible Type.member query')
    args = parser.parse_args()
    REPORTS.mkdir(exist_ok=True)
    run('build.py', '--check')
    run('scripts/validation/validate_structure.py', '--json', 'reports/structure.json')
    run('scripts/validation/test_examples.py', '--list', '--strict', '--json', 'reports/inventory.json')
    run('scripts/validation/check_fragments.py')
    run('-m', 'unittest', 'discover', '-s', 'scripts/tests')
    run('-m', 'unittest', 'discover', '-s', 'web')
    run('tests/api_calls/test_check_api_calls.py')
    retrieval()
    if args.symbols:
        run('scripts/evaluation/symbols106.py')
    print('Local checks passed. See docs/testing.md for SDK and browser runs.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
