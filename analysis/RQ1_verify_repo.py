"""RQ1: repository-level manual verification on the scanning corpus (numbers in the text)."""
import csv
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT); os.makedirs('analysis/output', exist_ok=True)
CATS = ['FS', 'AU', 'KS', 'TS', 'IS', 'RF', 'SC', 'FK']
GROUPS = ['none', 'one', 'multiple']
f2 = lambda v: f'{v:.2f}'


def parse(text):
    got = set() if text == 'none' else set(text.split(';'))
    assert got <= set(CATS), text
    return got


sheet = list(csv.DictReader(open('analysis/data/verify_repo_sheet.csv', encoding='utf-8-sig')))
lines, tot = [], {'n': 0, 'exact': 0, 'dec': 0, 'dec_ok': 0}
for g in GROUPS:
    rows = [r for r in sheet if r['group'] == g]
    exact = dec_ok = any_ok = 0
    for r in rows:
        rep, ver = parse(r['detector']), parse(r['verified'])
        exact += rep == ver
        dec_ok += sum((a in rep) == (a in ver) for a in CATS)
        any_ok += bool(rep & ver)
    n = len(rows)
    tot['n'] += n; tot['exact'] += exact; tot['dec'] += n * len(CATS); tot['dec_ok'] += dec_ok
    line = (f'{g}: exact match {exact}/{n} ({f2(exact / n)}); '
            f'behavior decisions agree {dec_ok}/{n * len(CATS)} ({f2(dec_ok / (n * len(CATS)))})')
    if g != 'none':
        line += f'; at least one reported behavior confirmed {any_ok}/{n}'
    lines.append(line)
lines.append(f"Overall: exact match {tot['exact']}/{tot['n']} ({f2(tot['exact'] / tot['n'])}); "
             f"behavior decisions agree {tot['dec_ok']}/{tot['dec']} ({f2(tot['dec_ok'] / tot['dec'])})")
lines.append('Disagreements: ' + ', '.join(f"{r['item_id']}({r['detector']}->{r['verified']})"
                                           for r in sheet if parse(r['detector']) != parse(r['verified'])))
open('analysis/output/RQ1_verify_repo_statistics.txt', 'w').write('\n'.join(lines) + '\n')
print('\n'.join(lines))
