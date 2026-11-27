"""RQ1: manual verification of the detection results on the scanning corpus (table rows and numbers)."""
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT); os.makedirs('analysis/output', exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, 'analysis'))
import pandas as pd

GROUPS = [
    ('Discovery Manipulation', [('fake_stars', 'Fake Stars', 'FS'), ('automatic_updates', 'Automatic Updates', 'AU'),
                                ('keyword_stuffing', 'Keyword Stuffing', 'KS'), ('typo_squatting', 'Typo Squatting', 'TS')]),
    ('Collaboration Abuse', [('issue_spam', 'Issue Spam', 'IS'), ('reputation_farming', 'Reputation Farming', 'RF')]),
    ('Credential Forgery', [('spoofed_contributor', 'Spoofed Contributor', 'SC'), ('fake_stats', 'Fake Stats', 'FK')]),
]
f2 = lambda v: f'{v:.2f}'

sheet = list(csv.DictReader(open('analysis/data/verify_12k_sheet.csv', encoding='utf-8-sig')))
assert all(r['verified'] in ('abuse', 'benign') for r in sheet)
scan = pd.read_csv('results/scan_12k/scan_12k_final.csv')

def stats(rows):
    flag = [r for r in rows if r['detector'] == 'abuse']
    ctrl = [r for r in rows if r['detector'] == 'benign']
    tp = sum(r['verified'] == 'abuse' for r in flag)
    tn = sum(r['verified'] == 'benign' for r in ctrl)
    return {'flag_n': len(flag), 'tp': tp, 'p': tp / len(flag), 'ctrl_n': len(ctrl), 'tn': tn, 'npv': tn / len(ctrl),
            'acc': (tp + tn) / len(rows)}

lines, rows_tex, total_scan = [], [], 0
for gname, cats in GROUPS:
    rows_tex.append(f'\\multicolumn{{8}}{{l}}{{\\textit{{{gname}}}}} \\\\')
    for key, name, ab in cats:
        s = stats([r for r in sheet if r['category'] == ab])
        n_scan = int((scan[key] == 'yes').sum())
        total_scan += n_scan
        rows_tex.append(f"\\hspace{{0.4em}}{name} & {n_scan} & {s['flag_n']} & {s['tp']} & {f2(s['p'])} & "
                        f"{s['ctrl_n']} & {s['tn']} & {f2(s['npv'])} \\\\")
        lines.append(f"{ab}: scan flags {n_scan}; flagged {s['tp']}/{s['flag_n']} P={f2(s['p'])}; "
                     f"unflagged benign {s['tn']}/{s['ctrl_n']} NPV={f2(s['npv'])}")
t = stats(sheet)
rows_tex += ['\\midrule', f"Overall & {total_scan} & {t['flag_n']} & {t['tp']} & {f2(t['p'])} & "
                          f"{t['ctrl_n']} & {t['tn']} & {f2(t['npv'])} \\\\"]
lines.append(f"Overall: scan flags {total_scan}; flagged {t['tp']}/{t['flag_n']} P={f2(t['p'])}; "
             f"unflagged benign {t['tn']}/{t['ctrl_n']} NPV={f2(t['npv'])}; accuracy {f2(t['acc'])}")
lines.append('Disagreements: ' + ', '.join(f"{r['item_id']}({r['detector']}->{r['verified']})"
                                           for r in sheet if r['detector'] != r['verified']))
open('analysis/output/RQ1_verify_table.tex', 'w').write('\n'.join(rows_tex) + '\n')
open('analysis/output/RQ1_verify_statistics.txt', 'w').write('\n'.join(lines) + '\n')
print('\n'.join(lines))
