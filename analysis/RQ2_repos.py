"""RQ2 (repositories): prevalence by source group and by stars, activity and age; Firth logistic regression.
Inputs: results/scan_12k/scan_12k_final.csv, analysis/data/scan_12k_repo_covariates.csv."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT); os.makedirs('analysis/output', exist_ok=True); sys.path.insert(0, os.path.join(ROOT, 'analysis'))
os.environ.setdefault('MPLBACKEND', 'Agg')
for _v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(_v, '1')
import warnings
from style import SERIF
import numpy as np
import pandas as pd
from firth import firth
from scipy.stats import chi2_contingency
from sklearn.metrics import roc_auc_score
from statsmodels.stats.proportion import proportion_confint
from statsmodels.stats.outliers_influence import variance_inflation_factor
import matplotlib.pyplot as plt
from matplotlib.colors import LogNorm, LinearSegmentedColormap

det = pd.read_csv('results/scan_12k/scan_12k_final.csv')
cov = pd.read_csv('analysis/data/scan_12k_repo_covariates.csv')
d = det.merge(cov, on='id', how='left')
assert len(d) == 12000 and d.stars.notna().all()

CATS = [('fake_stars', 'Fake Stars', 'FS'), ('automatic_updates', 'Automatic Updates', 'AU'),
        ('keyword_stuffing', 'Keyword Stuffing', 'KS'), ('typo_squatting', 'Typo Squatting', 'TS'),
        ('issue_spam', 'Issue Spam', 'IS'), ('reputation_farming', 'Reputation Farming', 'RF'),
        ('spoofed_contributor', 'Spoofed Contributor', 'SC'), ('fake_stats', 'Fake Stats', 'FK')]
for k, _, _ in CATS:
    d[k] = (d[k] == 'yes').astype(int)
d['any'] = (d.abuse_count > 0).astype(int)
GROUPS = [('trending', 'Trending', 'T'), ('companion', 'Companion', 'C'), ('general', 'General', 'G')]
d['grp'] = pd.Categorical(d.group, ['general', 'companion', 'trending'])
d['age_years'] = d.age_days / 365.25
d['org'] = (d.owner_type == 'Organization').astype(int)

TIERS = {
    'stars': ([-1, 9, 99, 999, 9999, np.inf], ['<10', '10+', '100+', '1K+', '10K+']),
    'contributors': ([-1, 0, 9, 99, np.inf], ['0', '1+', '10+', '100+']),
    'age_years': ([0, 2, 5, 10, np.inf], ['<2', '2+', '5+', '10+']),
}
for c, (b, lab) in TIERS.items():
    d[c + '_t'] = pd.cut(d[c], b, labels=lab, right=(c != 'age_years'))

f2 = lambda v: f'{v:.2f}'
pct = lambda v: f'{100 * v:.2f}\\%'
fp = lambda p: '<0.001' if p < 0.001 else f'{p:.2f}' if p >= 0.01 else f'{p:.3f}'
out = []
def say(s=''):
    out.append(s); print(s)

say('== 1. Overall and by source group ==')
n, k = len(d), d['any'].sum()
say(f'Overall: {k}/{n} = {100*k/n:.2f}%')
for g, name, _ in GROUPS:
    s = d[d.group == g]
    say(f'  {name}: {s["any"].sum()}/{len(s)} = {100*s["any"].mean():.2f}%')
ct = pd.crosstab(d.group, d['any'])
chi2, p, dof, _ = chi2_contingency(ct)
say(f'  3x2 chi2={chi2:.2f} dof={dof} p={fp(p)} CramerV={np.sqrt(chi2/n):.2f}')
for a, b in [('trending', 'general'), ('trending', 'companion'), ('companion', 'general')]:
    t2 = pd.crosstab(d[d.group.isin([a, b])].group, d['any'])
    c2, p2, _, _ = chi2_contingency(t2)
    say(f'  {a} vs {b}: chi2={c2:.2f} p={fp(p2)} RR={d[d.group==a]["any"].mean()/d[d.group==b]["any"].mean():.2f}')

say('\nRepository characteristics by group (median [IQR]):')
for c in ('stars', 'forks', 'contributors', 'age_years'):
    say('  ' + c + ': ' + '; '.join(
        f'{name} {d[d.group==g][c].median():.2f} [{d[d.group==g][c].quantile(.25):.2f}, {d[d.group==g][c].quantile(.75):.2f}]'
        for g, name, _ in GROUPS))
say('  share with no active account in the past two years: ' + '; '.join(
    f'{name} {100*(d[d.group==g].contributors==0).mean():.2f}%' for g, name, _ in GROUPS))
say('  organization-owned: ' + '; '.join(f'{name} {100*d[d.group==g].org.mean():.2f}%' for g, name, _ in GROUPS))

say('\nPer category by group (counts T/C/G, chi2 over 3x2, Cramer V; Fisher when expected < 5):')
for key, name, ab in CATS:
    t = pd.crosstab(d.group, d[key]).reindex(columns=[0, 1], fill_value=0)
    cnt = '/'.join(str(int(t.loc[g, 1])) for g, _, _ in GROUPS)
    c2, p2, _, exp = chi2_contingency(t)
    say(f'  {ab} {name}: n={d[key].sum()} T/C/G={cnt} chi2={c2:.2f} p={fp(p2)} V={np.sqrt(c2/n):.2f}'
        + (' (expected<5)' if (exp < 5).any() else ''))

say('\n== 2. Prevalence by tier (percent, n) ==')
for c in TIERS:
    tab = d.groupby(c + '_t', observed=False).agg(n=('any', 'size'), k=('any', 'sum'))
    say(f'  {c}: ' + '; '.join(f'{i} {100*r.k/r.n:.2f}% ({r.k}/{r.n})' for i, r in tab.iterrows()))
    for key, _, ab in CATS:
        s = d.groupby(c + '_t', observed=False)[key].mean()
        say(f'    {ab}: ' + ', '.join(f'{i} {100*v:.2f}' for i, v in s.items()))
say('  any abuse by stars tier x group:')
for g, name, _ in GROUPS:
    s = d[d.group == g].groupby('stars_t', observed=False)['any'].agg(['mean', 'size'])
    say(f'    {name}: ' + ', '.join(f'{i} {100*r["mean"]:.2f}% (n={int(r["size"])})' for i, r in s.iterrows()))

def zlog(v):
    v = np.log10(v)
    return (v - v.mean()) / v.std(), v.mean(), v.std()
d['z_stars'], *ms = zlog(d.stars + 1); SD = {'stars': ms}
d['z_contrib'], *ms = zlog(d.contributors + 1); SD['contributors'] = ms
d['z_age'], *ms = zlog(d.age_years); SD['age'] = ms
d['comp'] = (d.group == 'companion').astype(int)
d['trend'] = (d.group == 'trending').astype(int)
d['const'] = 1
say('\n== 3. Firth logistic regression ==')
say('  log10 predictors (mean, sd): ' + ', '.join(f'{c} {m:.2f}, {s:.2f}' for c, (m, s) in SD.items()))
M1 = ['const', 'trend', 'comp']
M2 = ['const', 'trend', 'comp', 'z_stars', 'z_contrib', 'z_age', 'org']
Xv = d[M2[1:] + ['const']].values.astype(float)
say('  VIF: ' + ', '.join(f'{c}={variance_inflation_factor(Xv, i):.2f}' for i, c in enumerate(M2[1:])))
say('  Spearman rho stars~contributors: ' + f2(d[['stars', 'contributors']].corr('spearman').iloc[0, 1]))
say(f'  covariate sources: activity {d.activity_source.value_counts().to_dict()}, stars {d.star_source.value_counts().to_dict()}')
OUTCOMES = [('any', 'Any abuse', 'Any')] + [(k, nm, ab) for k, nm, ab in CATS]
fits = {}
def fit(y, cols, data=d):
    r, prob = firth(data[cols].values, data[y].values, cols)
    return r, roc_auc_score(data[y], prob)
for y, nm, ab in OUTCOMES:
    r1, a1 = fit(y, M1)
    r2, a2 = fit(y, M2)
    fits[y] = (r1, r2, a1, a2)
    say(f'  [{ab}] events={d[y].sum()}  AUC group-only={a1:.2f} full={a2:.2f}')
    for lab, r in (('group-only', r1), ('full', r2)):
        say(f'    {lab}: ' + '; '.join(f'{t} OR={v[0]:.2f} [{v[1]:.2f}, {v[2]:.2f}] p={fp(v[3])}'
                                    for t, v in r.items() if t != 'const'))
say(f'  Any: Trending OR {fits["any"][0]["trend"][0]:.2f} -> {fits["any"][1]["trend"][0]:.2f}; '
    f'Companion OR {fits["any"][0]["comp"][0]:.2f} -> {fits["any"][1]["comp"][0]:.2f}')
open('analysis/output/RQ2_repos_statistics.txt', 'w').write('\n'.join(out) + '\n')

def sig(p):
    return '^{***}' if p < 0.001 else '^{**}' if p < 0.01 else '^{*}' if p < 0.05 else ''
def num(v):
    return '$\\infty$' if not np.isfinite(v) else '$>$999' if v >= 1000 else f'{v:.2f}'
COLS = [(0, 'trend'), (0, 'comp'), (1, 'trend'), (1, 'comp'), (1, 'z_stars'), (1, 'z_contrib'), (1, 'z_age'), (1, 'org')]
GROUP_ROWS = [(None, OUTCOMES[:1]), ('Discovery Manipulation', OUTCOMES[1:5]),
              ('Collaboration Abuse', OUTCOMES[5:7]), ('Credential Forgery', OUTCOMES[7:])]
rows = []
for gname, outs in GROUP_ROWS:
    if gname:
        rows.append(f'\\multicolumn{{11}}{{l}}{{\\textit{{{gname}}}}} \\\\')
    for y, nm, ab in outs:
        r = fits[y]
        ors = [f'${r[m][t][0]:.2f}{sig(r[m][t][3])}$' for m, t in COLS]
        cis = [f'{{\\scriptsize[{num(r[m][t][1])}, {num(r[m][t][2])}]}}' for m, t in COLS]
        ind = '' if gname is None else '\\hspace{0.4em}'
        rows.append(f'{ind}{nm} & {int(d[y].sum()):,} & ' + ' & '.join(ors) + f' & {r[3]:.2f} \\\\')
        rows.append(' & & ' + ' & '.join(cis) + ' & \\\\')
    if gname is None:
        rows.append('\\midrule')
open('analysis/output/RQ2_regression_table.tex', 'w').write('\n'.join(rows) + '\n')

FONT = 'Liberation Serif'
plt.rcParams.update({'font.family': [FONT] + SERIF, 'font.size': 8, 'axes.labelsize': 8.5, 'xtick.labelsize': 7.5,
                     'ytick.labelsize': 7.5, 'legend.fontsize': 7.5, 'pdf.fonttype': 42, 'ps.fonttype': 42,
                     'axes.linewidth': 0.6, 'xtick.major.width': 0.6, 'ytick.major.width': 0.6,
                     'xtick.major.size': 2.5, 'ytick.major.size': 2.5,
                     'mathtext.fontset': 'custom', 'mathtext.rm': FONT, 'mathtext.it': f'{FONT}:italic'})
INK, MUTED = '#1f1f1f', '#6b6b6b'
GCOL = {'trending': '#2a78d6', 'companion': '#eb6834', 'general': '#1baf7a'}
GMARK = {'trending': 'o', 'companion': 's', 'general': '^'}
BLUES = LinearSegmentedColormap.from_list('seq', ['#f4f8fd', '#cde2fb', '#9ec5f4', '#6da7ec', '#3987e5',
                                                  '#256abf', '#184f95', '#0d366b'])

fig = plt.figure(figsize=(7.16, 2.9))
gs = fig.add_gridspec(1, 2, width_ratios=[1, 3.1], wspace=0.2, left=0.06, right=0.995, top=0.83, bottom=0.17)

ax = fig.add_subplot(gs[0])
labs = TIERS['stars'][1]
x = np.arange(len(labs))
off = {'trending': -0.14, 'companion': 0.0, 'general': 0.14}
for g, name, _ in GROUPS:
    s = d[d.group == g].groupby('stars_t', observed=False)['any'].agg(['sum', 'size']).reindex(labs)
    ok = s['size'] >= 20
    pr = 100 * s['sum'] / s['size']
    lo, hi = proportion_confint(s['sum'].fillna(0), s['size'].replace(0, 1), method='wilson')
    xs = x[ok.values] + off[g]
    ax.vlines(xs, 100 * lo[ok], 100 * hi[ok], color=GCOL[g], lw=1.1, alpha=0.6, zorder=2)
    ax.plot(xs, pr[ok], color=GCOL[g], lw=1.4, marker=GMARK[g], ms=4.8, mec='white', mew=0.7, zorder=3,
            label=f'{name} ({100*d[d.group==g]["any"].mean():.2f}%)')
ax.set_xticks(x, labs, fontsize=9)
ax.tick_params(axis='y', labelsize=9, width=1.1, length=3.5)
ax.tick_params(axis='x', width=1.1, length=3.5)
ax.set_xlabel('Stars', fontsize=10)
ax.set_ylabel('Repositories with abuse (%)', fontsize=10)
ax.set_ylim(0, 52)
for sp in ('top', 'right'):
    ax.spines[sp].set_visible(False)
for sp in ('left', 'bottom'):
    ax.spines[sp].set_linewidth(1.1)
ax.legend(loc='upper left', frameon=False, handlelength=1.8, borderaxespad=0.1, fontsize=8.5,
          title='Source group (overall)', title_fontsize=8.5, alignment='left')
fig.text(0.005, 0.975, '(a) Any abuse by stars', fontsize=9, va='top')

ax = fig.add_subplot(gs[1])
blocks = [('Source group', 'group', [g for g, _, _ in GROUPS], ['Trend.', 'Comp.', 'Gen.']),
          ('Stars', 'stars_t', TIERS['stars'][1], TIERS['stars'][1]),
          ('Active accounts (2 years)', 'contributors_t', TIERS['contributors'][1], TIERS['contributors'][1]),
          ('Age (years)', 'age_years_t', TIERS['age_years'][1], TIERS['age_years'][1])]
rows_k = [('any', 'Any abuse')] + [(k, ab) for k, _, ab in CATS]
cols, xt, xpos, pos = [], [], [], 0
for bi, (title, col, levels, labels) in enumerate(blocks):
    if bi:
        pos += 0.35
    for lv, lb in zip(levels, labels):
        cols.append((col, lv)); xt.append(lb); xpos.append(pos); pos += 1
M = np.array([[100 * d.loc[d[c] == lv, k].mean() for c, lv in cols] for k, _ in rows_k])
NN = np.array([(d[c] == lv).sum() for c, lv in cols])
norm = LogNorm(vmin=0.05, vmax=50)
for i in range(M.shape[0]):
    for j in range(M.shape[1]):
        v = M[i, j]
        fc = '#fafafa' if v == 0 else BLUES(norm(max(v, 0.05)))
        ax.add_patch(plt.Rectangle((xpos[j] - 0.5, i - 0.5), 1, 1, fc=fc, ec='white', lw=1.0))
        dark = v > 0 and norm(v) > 0.62
        ax.text(xpos[j], i, f'{v:.2f}', ha='center', va='center', fontsize=5.8,
                fontweight='bold' if i == 0 else 'normal',
                color='white' if dark else (MUTED if v == 0 else INK))

ny = len(rows_k) - 0.5 + 1.15
for j, nn in enumerate(NN):
    ax.text(xpos[j], ny, f'{nn:,}', ha='center', va='center', fontsize=6.5, color=INK)
ax.set_xlim(xpos[0] - 0.5, xpos[-1] + 0.5); ax.set_ylim(len(rows_k) - 0.5, -0.5)
ax.set_xticks(xpos, xt, rotation=0, fontsize=7)
ax.set_yticks(range(len(rows_k)), [r[1] for r in rows_k], fontsize=7.5)
ax.get_yticklabels()[0].set_fontweight('bold')
ax.text(-0.5 - 0.12, ny, 'Repos', ha='right', va='center', fontsize=7.5, fontweight='bold', color=INK,
        transform=ax.transData, clip_on=False)
ax.tick_params(length=0)
for sp in ax.spines.values():
    sp.set_visible(False)
start = 0
for title, col, levels, _ in blocks:
    xs = xpos[start:start + len(levels)]
    ax.text((xs[0] + xs[-1]) / 2, -0.95, title, ha='center', va='bottom', fontsize=7.5, color=INK)
    ax.plot([xs[0] - 0.4, xs[-1] + 0.4], [-0.75, -0.75], color=MUTED, lw=0.6, clip_on=False)
    start += len(levels)
fig.text(0.315, 0.975, '(b) Prevalence (%) by abuse type and repository characteristic', fontsize=9, va='top')
fig.savefig('analysis/output/RQ2_prevalence.pdf')
print('saved analysis/output/RQ2_prevalence.pdf')
