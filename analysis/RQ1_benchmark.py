"""RQ1: detection results on the benchmark (476 instances): P/R/F1 figure, table rows and numbers."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT); os.makedirs('analysis/output', exist_ok=True); sys.path.insert(0, os.path.join(ROOT, 'analysis'))
os.environ.setdefault('MPLBACKEND', 'Agg')
from style import SERIF
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

BENCH = 'results/benchmark'
ev = pd.read_csv(f'{BENCH}/evaluation.csv', encoding='utf-8-sig').set_index('category')
for c in ('n', 'tp', 'fp', 'fn', 'tn'):
    ev[c] = ev[c].astype(int)
det = pd.read_csv(f'{BENCH}/benchmark_detection.csv', encoding='utf-8-sig')

GROUPS = [
    ('Discovery Manipulation', [('fake_stars', 'Fake Stars', 'FS'), ('automatic_updates', 'Automatic Updates', 'AU'),
                                ('keyword_stuffing', 'Keyword Stuffing', 'KS'), ('typo_squatting', 'Typo Squatting', 'TS')]),
    ('Collaboration Abuse', [('issue_spam', 'Issue Spam', 'IS'), ('reputation_farming', 'Reputation Farming', 'RF')]),
    ('Credential Forgery', [('spoofed_contributor', 'Spoofed Contributor', 'SC'), ('fake_stats', 'Fake Stats', 'FK')]),
]
f2 = lambda v: f'{v:.2f}'
INTS = ('n', 'tp', 'fp', 'fn', 'tn')


def row(k):
    r = ev.loc[k].copy()
    return r.astype(object).where(~r.index.isin(INTS), r.astype(float).round().astype(int).astype(object))

lines = []
for _, cats in GROUPS:
    for key, name, ab in cats:
        r = row(key)
        lines.append(f'{ab}: n={r.n} abuse={r.tp + r.fn} benign={r.fp + r.tn} TP={r.tp} FP={r.fp} FN={r.fn} TN={r.tn} '
                     f'P={f2(r.precision)} R={f2(r.recall)} F1={f2(r.f1)} Acc={f2(r.accuracy)}')
t = row('total')
lines.append(f'Overall: n={t.n} abuse={t.tp + t.fn} benign={t.fp + t.tn} TP={t.tp} FP={t.fp} FN={t.fn} TN={t.tn} '
             f'P={f2(t.precision)} R={f2(t.recall)} F1={f2(t.f1)} Acc={f2(t.accuracy)}')
kind = det.assign(ok=det.correct == True).groupby('kind').ok.agg(['sum', 'count'])
lines.append('By item kind (correct/total): ' + ', '.join(f'{k} {v["sum"]}/{v["count"]}' for k, v in kind.iterrows()))
fp_kind = det[(det.label == 'benign') & (det.detector == 'yes')].kind.value_counts()
lines.append('False positives by kind: ' + ', '.join(f'{k} {v}' for k, v in fp_kind.items()))
open('analysis/output/RQ1_benchmark_statistics.txt', 'w').write('\n'.join(lines) + '\n')
print('\n'.join(lines))

best = {m: max(ev.loc[k, m] for _, cs in GROUPS for k, _, _ in cs) for m in ('precision', 'recall', 'f1', 'accuracy')}
def cell(v, m):
    s = f2(v)
    return f'\\textbf{{{s}}}' if round(v, 2) == round(best[m], 2) else s
rows = []
for gi, (gname, cats) in enumerate(GROUPS):
    rows.append(f'\\multicolumn{{11}}{{l}}{{\\textit{{{gname}}}}} \\\\')
    for key, name, ab in cats:
        r = row(key)
        rows.append(f'\\hspace{{0.4em}}{name} & {r.tp + r.fn} & {r.fp + r.tn} & {r.tp} & {r.fp} & {r.fn} & {r.tn} & '
                    + ' & '.join(cell(r[m], m) for m in ('precision', 'recall', 'f1', 'accuracy')) + ' \\\\')
rows.append('\\midrule')
rows.append(f'Overall & {t.tp + t.fn} & {t.fp + t.tn} & {t.tp} & {t.fp} & {t.fn} & {t.tn} & '
            + ' & '.join(f2(t[m]) for m in ('precision', 'recall', 'f1', 'accuracy')) + ' \\\\')
open('analysis/output/RQ1_benchmark_table.tex', 'w').write('\n'.join(rows) + '\n')

FONT = 'Liberation Serif'
plt.rcParams.update({'font.family': [FONT] + SERIF, 'font.size': 8, 'axes.labelsize': 8, 'xtick.labelsize': 7.5,
                     'ytick.labelsize': 8, 'legend.fontsize': 7.5, 'pdf.fonttype': 42, 'ps.fonttype': 42,
                     'mathtext.fontset': 'custom', 'mathtext.rm': FONT, 'mathtext.it': f'{FONT}:italic'})
INK = '#000000'

SERIES = [('precision', 'Precision', '#9BB7D9', 'o'),
          ('recall', 'Recall', '#4F7CB3', 'o'),
          ('f1', '$F_1$', '#1B365D', 'D')]
X0, X1 = 0.70, 1.00
LINE_GAP = 0.24
ROW = 1.0

ypos, labels, keys, y = [], [], [], 0.0
for _, cats in GROUPS:
    for key, name, ab in cats:
        ypos.append(y); labels.append(ab); keys.append(key); y += ROW
ypos.append(y + 0.25); labels.append('Overall'); keys.append('total')

fig, ax = plt.subplots(figsize=(3.45, 3.0))
for yy, k in zip(ypos, keys):
    for j, (m, lab, c, mk) in enumerate(SERIES):
        v, ly = ev.loc[k, m], yy + (j - 1) * LINE_GAP
        ax.plot([X0, v], [ly, ly], color=c, lw=1.3, solid_capstyle='butt', zorder=2)
        ax.scatter(v, ly, s=20 if m == 'f1' else 16, marker=mk, color=c, edgecolor='white', linewidth=0.5, zorder=3)
    ax.text(1.016, yy + LINE_GAP, f2(ev.loc[k, 'f1']), va='center', ha='left', fontsize=7.5, color=INK,
            fontweight='bold' if k == 'total' else 'normal', clip_on=False)
ax.text(1.016, -0.85, '$F_1$', va='center', ha='left', fontsize=7.5, color=INK, clip_on=False)

ax.set_yticks(ypos)
ax.set_yticklabels(labels)
for tl in ax.get_yticklabels():
    if tl.get_text() == 'Overall':
        tl.set_fontweight('bold')
ax.set_ylim(ypos[-1] + 0.5, -0.5)
ax.set_xlim(X0, X1 + 0.005)
ax.set_xticks([0.70, 0.75, 0.80, 0.85, 0.90, 0.95, 1.00])
ax.set_xticklabels([f'{v:.2f}' for v in ax.get_xticks()])
ax.set_xlabel('Score on the benchmark', color=INK, labelpad=2)
ax.tick_params(axis='y', length=0, pad=4, colors=INK)
ax.tick_params(axis='x', length=2, width=0.6, color=INK, colors=INK)
for sp_ in ('top', 'right'):
    ax.spines[sp_].set_visible(False)
for sp_ in ('bottom', 'left'):
    ax.spines[sp_].set_color(INK); ax.spines[sp_].set_linewidth(0.6)

handles = [Line2D([], [], color=c, lw=1.3, marker=mk, markersize=4.5 if m == 'f1' else 4.2,
                  markeredgecolor='white', markeredgewidth=0.5, label=lab) for m, lab, c, mk in SERIES]
ax.legend(handles=handles, loc='lower center', bbox_to_anchor=(0.45, 1.0), ncol=3, frameon=False,
          handlelength=1.6, handletextpad=0.4, columnspacing=1.4, borderaxespad=0.2)
fig.tight_layout(pad=0.3)
fig.savefig('analysis/output/RQ1_benchmark.pdf', bbox_inches='tight', pad_inches=0.02)
print('wrote analysis/output/RQ1_benchmark.pdf')
