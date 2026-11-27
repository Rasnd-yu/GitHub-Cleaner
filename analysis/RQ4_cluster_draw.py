"""RQ4: profiles of the involved and reference accounts in the two clusters (box plots)."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT); os.makedirs('analysis/output', exist_ok=True); sys.path.insert(0, os.path.join(ROOT, 'analysis'))
os.environ.setdefault('MPLBACKEND', 'Agg')
from style import SERIF
import numpy as np
import pandas as pd
from scipy import stats
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

S = 'results/scan_12k/'
V = pd.read_csv('analysis/data/rq4_accounts.csv', index_col='login_lower')
C = pd.read_csv('analysis/data/rq4_clusters.csv', index_col=0).cluster
acc = pd.read_csv(S + 'roles_accounts.csv')
ref = pd.read_csv(S + 'roles_reference.csv')
INV = set(acc.login.str.lower()) & set(V.index)
REF = (set(ref.login.str.lower()) - set(acc.login.str.lower())) & set(V.index)
V = V.join(C, how='inner')
V['grp'] = np.where(V.index.isin(INV), 'inv', np.where(V.index.isin(REF), 'ref', ''))
V = V[V.grp != '']
F4 = {'age': 'Account age (years)', 'asset': 'Asset value', 'social': 'Social network', 'activity': 'Activity'}
GROUPS = [(0, 'inv'), (0, 'ref'), (1, 'inv'), (1, 'ref')]
LAB = {(0, 'inv'): 'C0 Involved', (0, 'ref'): 'C0 Reference', (1, 'inv'): 'C1 Involved', (1, 'ref'): 'C1 Reference'}

out = []
def say(s=''):
    out.append(s); print(s)
pc = lambda x, n: f'{100 * x / n:.2f}%'

def cliff(x, y):
    u = stats.mannwhitneyu(x, y, alternative='two-sided')
    return 2 * u.statistic / (len(x) * len(y)) - 1, u.pvalue

say(f'Accounts: {len(V)} (involved {int((V.grp == "inv").sum())}, reference {int((V.grp == "ref").sum())})')
for c in (0, 1):
    s = V[V.cluster == c]
    say(f'Cluster {c}: {len(s)} ({pc(len(s), len(V))}); involved {int((s.grp == "inv").sum())} ({pc(int((s.grp == "inv").sum()), len(s))}), '
        f'reference {int((s.grp == "ref").sum())}')
say('\nMedians (age in years) and Cliff\'s delta involved vs. reference within each cluster:')
for c in (0, 1):
    s = V[V.cluster == c]
    for d in F4:
        x, y = s[s.grp == 'inv'][d].values, s[s.grp == 'ref'][d].values
        dl, p = cliff(x, y)
        say(f'  C{c} {d:<9} involved {np.median(x):6.2f}  reference {np.median(y):6.2f}  delta {dl:5.2f}  p {p:.2g}')
say('\nInvolved accounts in cluster 0 by role (share of the cluster-0 involved accounts that are FS media):')
fsm = set(acc[(acc.category == 'fake_stars') & (acc.role == 'medium')].login.str.lower())
s0 = V[(V.cluster == 0) & (V.grp == 'inv')]
say(f'  FS media {int(s0.index.isin(fsm).sum())} of {len(s0)} ({pc(int(s0.index.isin(fsm).sum()), len(s0))})')
say('\nCluster 1: each role vs. the cluster-1 reference accounts (median involved/reference, Cliff\'s delta):')
R1 = V[(V.cluster == 1) & (V.grp == 'ref')]
perps = set(acc[acc.role == 'perpetrator'].login.str.lower()) & set(V.index)
say(f'  perpetrators analyzed {len(perps)}, in cluster 1 {len(perps & set(V[V.cluster == 1].index))} '
    f'({pc(len(perps & set(V[V.cluster == 1].index)), len(perps))})')
for role in ['perpetrator', 'beneficiary', 'victim']:
    ks = set(acc[acc.role == role].login.str.lower()) & set(V[V.cluster == 1].index)
    x = V.loc[sorted(ks)]
    say(f'  {role:<12} n={len(x):>5} ' + '  '.join(f'{d} {x[d].median():.2f}/{R1[d].median():.2f} δ {cliff(x[d].values, R1[d].values)[0]:.2f}' for d in F4))
open('analysis/output/RQ4_cluster_draw_statistics.txt', 'w', encoding='utf-8').write('\n'.join(out) + '\n')

plt.rcParams.update({'font.family': ['Liberation Serif'] + SERIF, 'font.size': 8, 'pdf.fonttype': 42, 'ps.fonttype': 42,
                     'axes.linewidth': 0.6, 'xtick.major.size': 0, 'ytick.major.size': 2.5, 'ytick.major.width': 0.6})
INK = '#1f1f1f'

COL = {(0, 'inv'): ('#24487F', '#172E52', '#FFFFFF'), (0, 'ref'): ('#A9C6EA', '#6487B3', '#26476F'),
       (1, 'inv'): ('#D0664B', '#93432F', '#FFFFFF'), (1, 'ref'): ('#F2C1B2', '#B97A66', '#6E3B2C')}
YL = {'age': (0, 20, 5), 'asset': (0, 8, 2), 'social': (0, 6, 2), 'activity': (0, 6, 2)}
fig, axes = plt.subplots(1, 4, figsize=(3.5, 2.35), gridspec_kw={'wspace': 0.55})
W = 0.8
for ax, d in zip(axes, F4):
    lo, hi, step = YL[d]
    for i, g in enumerate(GROUPS):
        fc, ec, mc = COL[g]
        v = V[(V.cluster == g[0]) & (V.grp == g[1])][d].values
        q1, q3 = np.percentile(v, [25, 75])
        flat = q3 - q1 < 0.02 * (hi - lo)
        ax.boxplot(v, positions=[i], widths=W, whis=(5, 95), showfliers=False, patch_artist=True,
                   boxprops=dict(facecolor=fc, edgecolor=ec, linewidth=0.5),
                   medianprops=dict(color=ec if flat else mc, linewidth=1.2 if flat else 0.7, solid_capstyle='butt'),
                   whiskerprops=dict(color=ec, linewidth=0.5), capprops=dict(color=ec, linewidth=0.5))
    pad = (hi - lo) * 0.03
    ax.set_ylim(lo - pad, hi + pad)
    ax.set_yticks(range(lo, hi + 1, step))
    ax.spines['left'].set_bounds(lo, hi)
    ax.set_xlim(-0.75, 3.75)
    ax.set_xticks([])
    for sp in ('top', 'right', 'bottom'):
        ax.spines[sp].set_visible(False)
    ax.tick_params(axis='y', labelsize=7)
    ax.set_xlabel(F4[d].replace(' (years)', '\n(years)') if d == 'age' else F4[d].replace(' ', '\n'),
                  fontsize=7.8, fontweight='bold', labelpad=3)
handles = [Patch(facecolor=COL[g][0], edgecolor=COL[g][1], linewidth=0.5, label=LAB[g]) for g in GROUPS]
fig.legend(handles=handles, loc='upper center', ncol=4, frameon=False, fontsize=7, bbox_to_anchor=(0.5, 1.0),
           handlelength=1.1, handleheight=0.8, columnspacing=0.8, handletextpad=0.4)
fig.subplots_adjust(left=0.07, right=0.99, top=0.9, bottom=0.2)
fig.savefig('analysis/output/RQ4_cluster.pdf')
print('written analysis/output/RQ4_cluster.pdf')
