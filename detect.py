#!/usr/bin/env python3
"""Detect the eight abuse behaviors on a list of repositories.

    python detect.py data/benchmark_repos.jsonl                     # all categories
    python detect.py data/benchmark_repos.jsonl -c issue_spam,reputation_farming
    python detect.py --repo owner/name                               # one repository, printed to the screen

The input is JSONL (or CSV) with at least an `id` (GitHub repository id) or `full_name` per line; a `category` field
restricts a line to one category (as in the benchmark). Results are written to results/<input name>.jsonl and .csv.
"""

import argparse
import csv
import datetime as dt
import json
import logging
from pathlib import Path

from spread.base import Context
from spread.data import load_repos
from spread.db import ClickHouse
from spread.detectors import CATEGORIES
from spread.runner import Runner, write_csv
from spread.store import lookup_history

HERE = Path(__file__).resolve().parent


def read_rows(path: Path):
    if path.suffix == '.csv':
        with open(path, encoding='utf-8-sig') as f:
            return list(csv.DictReader(f))
    return [json.loads(line) for line in open(path, encoding='utf-8') if line.strip()]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('input', nargs='?', type=Path)
    src.add_argument('--repo', help='a single repository owner/name')
    ap.add_argument('-c', '--categories', default='', help='comma-separated, default: all')
    ap.add_argument('-o', '--output', type=Path, help='output JSONL (default results/<input name>.jsonl)')
    ap.add_argument('--as-of', default='2026-05-01T00:00', help='reference time (UTC) of the study')
    ap.add_argument('--config', type=Path, default=HERE / 'config.json')
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    categories = [c.strip() for c in args.categories.split(',') if c.strip()] or list(CATEGORIES)
    unknown = set(categories) - set(CATEGORIES)
    if unknown:
        raise SystemExit(f'unknown categories: {sorted(unknown)}')
    ch = ClickHouse()
    rows = [{'full_name': args.repo}] if args.repo else read_rows(args.input)
    names = [r['full_name'] for r in rows if not r.get('id') and r.get('full_name')]
    found = lookup_history(ch, names) if names else {}
    for r in rows:
        if not r.get('id') and r.get('full_name') in found:
            r['id'] = found[r['full_name']][0]
    rows = [r for r in rows if r.get('id')]

    as_of = dt.datetime.fromisoformat(args.as_of).replace(tzinfo=dt.timezone.utc)
    runner = Runner(json.loads(args.config.read_text(encoding='utf-8')), categories, Context(ch, as_of))
    repos = load_repos(ch, rows)
    if args.repo:
        for c in runner.categories:
            runner.detector(c).precompute(repos)
        print(json.dumps({c: runner.detect(c, repos[0]).to_json() for c in runner.categories}, indent=2, default=str))
        return
    out = args.output or HERE / 'results' / f'{args.input.stem}.jsonl'
    only = {int(r['id']): r['category'] for r in rows if r.get('category') in CATEGORIES}
    records = runner.run(repos, out, only)
    write_csv(out.with_suffix('.csv'), rows, records, runner.categories)
    counts = {c: sum(r['results'].get(c, {}).get('status') == 'yes' for r in records.values()) for c in runner.categories}
    logging.info('done: %s', counts)


if __name__ == '__main__':
    main()
