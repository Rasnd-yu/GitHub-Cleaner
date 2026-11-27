#!/usr/bin/env python3
"""Precision, recall and F1 of a detection run against labeled items.

    python evaluate.py data/benchmark.jsonl results/benchmark.jsonl

Labels: one line per item with `id`, `category` and `label` (abuse / benign).
"""
import json
import sys
from collections import defaultdict


def main() -> None:
    items = [json.loads(l) for l in open(sys.argv[1], encoding='utf-8') if l.strip()]
    found = {}
    for line in open(sys.argv[2], encoding='utf-8'):
        if line.strip():
            rec = json.loads(line)
            found[int(rec['id'])] = rec['results']
    m = defaultdict(lambda: defaultdict(int))
    for it in items:
        pred = found.get(int(it['id']), {}).get(it['category'], {}).get('status') == 'yes'
        gold = it['label'] == 'abuse'
        for c in (it['category'], 'overall'):
            m[c][('tp' if gold else 'fp') if pred else ('fn' if gold else 'tn')] += 1
    print(f"{'category':22} {'n':>4} {'P':>5} {'R':>5} {'F1':>5} {'Acc':>5}")
    for c in sorted(m, key=lambda c: (c == 'overall', c)):
        x = m[c]
        p = x['tp'] / (x['tp'] + x['fp']) if x['tp'] + x['fp'] else 0.0
        r = x['tp'] / (x['tp'] + x['fn']) if x['tp'] + x['fn'] else 0.0
        f = 2 * p * r / (p + r) if p + r else 0.0
        n = sum(x.values())
        print(f"{c:22} {n:4d} {p:5.2f} {r:5.2f} {f:5.2f} {(x['tp'] + x['tn']) / n:5.2f}")


if __name__ == '__main__':
    main()
