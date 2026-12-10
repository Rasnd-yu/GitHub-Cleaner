"""RQ3: co-occurrence of abuse behaviors at the repository level (crude and Mantel-Haenszel ORs) and the account
level, and accounts recurring across repositories."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT); os.makedirs('analysis/output', exist_ok=True); sys.path.insert(0, os.path.join(ROOT, 'analysis'))
os.environ.setdefault('MPLBACKEND', 'Agg')
for _v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(_v, '1')
import itertools
from collections import Counter
from style import SERIF
import numpy as np
import pandas as pd
from firth import firth
from statsmodels.stats.contingency_tables import StratifiedTable, Table2x2
import matplotlib.pyplot as plt

S = 'results/scan_12k/'
CATS = [('fake_stars', 'Fake Stars', 'FS'), ('automatic_updates', 'Automatic Updates', 'AU'),
        ('keyword_stuffing', 'Keyword Stuffing', 'KS'), ('typo_squatting', 'Typo Squatting', 'TS'),
        ('issue_spam', 'Issue Spam', 'IS'), ('reputation_farming', 'Reputation Farming', 'RF'),
        ('spoofed_contributor', 'Spoofed Contributor', 'SC'), ('fake_stats', 'Fake Stats', 'FK')]
KEYS = [k for k, _, _ in CATS]
AB = {k: ab for k, _, ab in CATS}
GROUPS = [('trending', 'Trending', 'T'), ('companion', 'Companion', 'C'), ('general', 'General', 'G')]

d = pd.read_csv(S + 'scan_12k_final.csv').merge(pd.read_csv('analysis/data/scan_12k_repo_covariates.csv'), on='id', how='left')
assert len(d) == 12000 and d.stars.notna().all()
for k in KEYS:
    d[k] = (d[k] == 'yes').astype(int)
d['n_beh'] = d[KEYS].sum(axis=1)
assert (d.n_beh == d.abuse_count).all()
N = len(d)

a = pd.read_csv(S + 'roles_accounts.csv')
a['key'] = [str(int(i)) if pd.notna(i) and i > 0 else 'login:' + str(l).lower() for i, l in zip(a.id, a.login)]
a['ab'] = a.category.map(AB)
a['group'] = a.repo.map(d.set_index('full_name').group)
assert a.group.notna().all()

f2 = lambda v: f'{v:.2f}'
pc = lambda x, n: f'{100 * x / n:.2f}%'
fp = lambda p: '<0.001' if p < 0.001 else f'{p:.2f}' if p >= 0.01 else f'{p:.3f}'
out = []
def say(s=''):
    out.append(s); print(s)

say('== 1. Repository level ==')
fl = d[d.n_beh > 0]
multi = d[d.n_beh >= 2]
say(f'Flagged repos {len(fl)}; with >=2 behaviors {len(multi)} ({pc(len(multi), len(fl))} of flagged, {pc(len(multi), N)} of all); max {d.n_beh.max()}')
say('By number of behaviors x group:')
say(pd.crosstab(d.n_beh, d.group, margins=True).to_string())
for g, name, _ in GROUPS:
    s = fl[fl.group == g]
    say(f'  {name}: multi {int((s.n_beh >= 2).sum())}/{len(s)} flagged ({pc((s.n_beh >= 2).sum(), len(s))}); '
        f'share of all multi {pc((multi.group == g).sum(), len(multi))}')
combo = multi.apply(lambda r: '+'.join(AB[k] for k in KEYS if r[k]), axis=1)
multi = multi.assign(combo=combo)
say('Combinations (count; T/C/G):')
for c, s in multi.groupby('combo'):
    say(f'  {c}: {len(s)}; ' + '/'.join(str(int((s.group == g).sum())) for g, _, _ in GROUPS))
say('Repos with 3 behaviors: ' + ', '.join(f'{r.full_name} ({r.combo}, {r.group}, {int(r.stars):,} stars)'
                                           for r in multi[multi.n_beh >= 3].itertuples()))
say('Per behavior: share of its repos that also show another behavior:')
for k, name, ab in CATS:
    s = d[d[k] == 1]
    say(f'  {ab}: {int((s.n_beh >= 2).sum())}/{len(s)} ({pc((s.n_beh >= 2).sum(), len(s))})')

def zlog(v):
    v = np.log10(v)
    return (v - v.mean()) / v.std()
d['z_stars'] = zlog(d.stars + 1)
d['z_contrib'] = zlog(d.contributors + 1)
d['z_age'] = zlog(d.age_days / 365.25)
d['org'] = (d.owner_type == 'Organization').astype(int)
d['trend'] = (d.group == 'trending').astype(int)
d['comp'] = (d.group == 'companion').astype(int)
d['const'] = 1
d['stars_t'] = pd.cut(d.stars, [-1, 9, 99, 999, 9999, np.inf])
d['contributors_t'] = pd.cut(d.contributors, [-1, 0, 9, 99, np.inf])
d['age_t'] = pd.cut(d.age_days / 365.25, [0, 2, 5, 10, np.inf], right=False)
COV = ['z_stars', 'z_contrib', 'z_age', 'org', 'trend', 'comp']

d['strat'] = d.stars_t.astype(str) + '|' + d.contributors_t.astype(str) + '|' + d.age_t.astype(str) + '|' + d.group
say('\nPairwise association (crude OR; Mantel-Haenszel OR stratified by stars x active accounts x age x source group; '
    'Firth checks in both directions with RQ2 covariates):')
pairs, zero = [], 0
for x, y in itertools.combinations(KEYS, 2):
    n11 = int((d[x] & d[y]).sum())
    if n11 == 0:
        zero += 1
        continue
    exp = d[x].sum() * d[y].sum() / N
    t2 = Table2x2(pd.crosstab(d[x], d[y]).reindex(index=[1, 0], columns=[1, 0], fill_value=0).values)
    crude = (t2.oddsratio, *t2.oddsratio_confint(), t2.oddsratio_pvalue())
    tabs = []
    for _, g in d.groupby('strat'):
        t = pd.crosstab(g[x], g[y]).reindex(index=[1, 0], columns=[1, 0], fill_value=0).values
        if t.sum(0).min() > 0 and t.sum(1).min() > 0:
            tabs.append(t)
    st = StratifiedTable(tabs)
    mh = (st.oddsratio_pooled, *st.oddsratio_pooled_confint(), st.test_null_odds(correction=True).pvalue)
    r2, _ = firth(d[['const', x] + COV].values.astype(float), d[y].values, ['const', x] + COV)
    rr, _ = firth(d[['const', y] + COV].values.astype(float), d[x].values, ['const', y] + COV)
    pairs.append(dict(pair=f'{AB[x]}-{AB[y]}', n11=n11, exp=exp, lift=n11 / exp, crude=crude, adj=mh))
    say(f'  {AB[x]}-{AB[y]}: co-occur {n11}, expected {exp:.2f}, lift {n11 / exp:.2f}; '
        f'crude OR {crude[0]:.2f} [{crude[1]:.2f}, {crude[2]:.2f}] p={fp(crude[3])}; '
        f'MH OR {mh[0]:.2f} [{mh[1]:.2f}, {mh[2]:.2f}] p={fp(mh[3])} ({len(tabs)} strata); '
        f'check Firth {AB[y]}~{AB[x]} {r2[x][0]:.2f} [{r2[x][1]:.2f}, {r2[x][2]:.2f}] p={fp(r2[x][3])}, '
        f'{AB[x]}~{AB[y]} {rr[y][0]:.2f} [{rr[y][1]:.2f}, {rr[y][2]:.2f}] p={fp(rr[y][3])}')
say(f'  pairs never co-occurring: {zero}/28')
pairs.sort(key=lambda p: -p['n11'])

isrf = set(multi[(multi.issue_spam == 1) & (multi.reputation_farming == 1)].full_name)
act = a[a.role.isin(['perpetrator', 'medium']) & a.repo.isin(isrf) & a.category.isin(['issue_spam', 'reputation_farming'])]
both = act.groupby(['repo', 'key']).category.nunique()
both = both[both == 2]
say(f'IS+RF repos: {len(isrf)}; repos where one account is active in both: {both.reset_index().repo.nunique()} '
    f'({list(both.index)}); active accounts IS {act[act.category=="issue_spam"].key.nunique()}, '
    f'RF {act[act.category=="reputation_farming"].key.nunique()}')
say(f'  RF among IS repos {pc(len(isrf), d.issue_spam.sum())}; RF among non-IS repos '
    f'{pc(((d.issue_spam == 0) & (d.reputation_farming == 1)).sum(), (d.issue_spam == 0).sum())}')
say(f'  IS+RF repos stars median {multi[multi.full_name.isin(isrf)].stars.median():,.0f}; '
    f'trending {int((multi[multi.full_name.isin(isrf)].group == "trending").sum())}')

say('\n== 2. Account level: multiple behaviors, multiple roles, and their overlap ==')
ORD = [ab for _, _, ab in CATS]
RL = {'perpetrator': 'P', 'medium': 'M', 'beneficiary': 'B', 'victim': 'V'}
g = a.groupby('key')
nb, nr = g.category.nunique(), g.role.nunique()
U = len(nb)
MB, MR = set(nb[nb >= 2].index), set(nr[nr >= 2].index)
I = MB & MR
say(f'Distinct accounts {U}; multiple behaviors {len(MB)} ({pc(len(MB), U)}), max {nb.max()}; '
    f'multiple roles {len(MR)} ({pc(len(MR), U)}); both {len(I)}; behaviors only {len(MB - MR)}; roles only {len(MR - MB)}; '
    f'union {len(MB | MR)}')
say('  role sets of multi-role accounts: ' + str(g.role.agg(lambda x: '+'.join(sorted({RL[r] for r in x}, key='PMBV'.index)))[list(MR)].value_counts().to_dict()))
def sig(k):
    x = a[a.key == k]
    return ' / '.join(f"{b}:{''.join(sorted({RL[r] for r in x[x.ab == b].role}, key='PMBV'.index))}"
                      for b in sorted(set(x.ab), key=ORD.index))
for name, keys in (('multiple behaviors only (single role)', MB - MR), ('both', I), ('multiple roles only (single behavior)', MR - MB)):
    c = Counter(sig(k) for k in keys)
    say(f'  {name}: {len(keys)}; ' + ', '.join(f'{k} {v}' for k, v in c.most_common()))
pb_self = sum(1 for k in MR - MB if set(a[a.key == k].role) == {'perpetrator', 'beneficiary'})
say(f'  roles-only accounts that are perpetrators also benefiting (P+B only): {pb_self}')
same_repo = a[a.key.isin(MB)].groupby(['key', 'repo']).category.nunique().groupby(level=0).max()
say(f'  multi-behavior accounts with at least two behaviors on one repository: {int((same_repo >= 2).sum())}/{len(MB)} '
    f'({pc((same_repo >= 2).sum(), len(MB))}); with ALL behaviors on one repository: '
    f'{int((same_repo == nb[same_repo.index]).sum())}/{len(MB)} ({pc((same_repo == nb[same_repo.index]).sum(), len(MB))})')
for k in I:
    x = a[a.key == k]
    if {'perpetrator', 'medium'} & set(x.role):
        say(f'    both, with P/M: {x.login.iloc[0]} ({x.account_type.iloc[0]}): ' + ', '.join(
            f'{r.ab}:{r.role}@{r.repo}' for r in x.itertuples() if r.basis != 'perpetrator_own_benefit'))

say('\n== 3. Account level: reuse across repositories (same role and behavior) ==')
ROLES = ['perpetrator', 'medium', 'victim']
reuse = []
for role in ROLES:
    s = a[a.role == role].groupby('key').repo.nunique()
    say(f'  {role}: {int((s >= 2).sum())}/{len(s)} in >=2 repos ({pc((s >= 2).sum(), len(s))}), max {s.max()}')
    for k, name, ab in CATS:
        x = a[(a.role == role) & (a.category == k)]
        if x.empty:
            continue
        r = x.groupby('key').agg(n=('repo', 'nunique'), login=('login', 'first'), machine=('machine', 'any'))
        k2 = int((r.n >= 2).sum())
        reuse.append(dict(role=role, ab=ab, name=name, n=len(r), k=k2, mx=int(r.n.max()),
                          machine=int(r[r.n >= 2].machine.sum()), top=r.n.idxmax(), toplogin=r.loc[r.n.idxmax(), 'login']))
        say(f'    {ab}: {k2}/{len(r)} ({pc(k2, len(r))}), max {r.n.max()} ({r.loc[r.n.idxmax(), "login"]}), '
            f'machine among reused {int(r[r.n >= 2].machine.sum())}; repos per account dist {r.n.value_counts().sort_index().to_dict()}')
mr = a[a.role == 'medium'].groupby('key').agg(n=('repo', 'nunique'), machine=('machine', 'any'))
say(f'  machine media in >=2 repos: {int(((mr.n >= 2) & mr.machine).sum())}/{int(mr.machine.sum())}; '
    f'human media in >=2 repos: {int(((mr.n >= 2) & ~mr.machine).sum())}/{int((~mr.machine).sum())}')
ism = a[(a.role == 'medium') & (a.category == 'issue_spam')]
top = ism.groupby('key').repo.nunique().sort_values(ascending=False)
say(f'  IS bots: top {top.head(5).to_dict()}; repos reached by the reused IS bots: '
    f'{ism[ism.key.isin(top[top >= 2].index)].repo.nunique()}/{int(d.issue_spam.sum())}')
rfp = a[(a.role == 'perpetrator') & (a.category == 'reputation_farming')]
t = rfp.groupby('key').repo.nunique()
say(f'  RF perpetrators: in >=2 repos {int((t >= 2).sum())}, account-repo pairs by reused accounts '
    f'{int(t[t >= 2].sum())}/{int(t.sum())} ({pc(t[t >= 2].sum(), t.sum())}); repos touched by reused perpetrators '
    f'{rfp[rfp.key.isin(t[t >= 2].index)].repo.nunique()}/{int(d.reputation_farming.sum())}')
fsm = a[(a.role == 'medium') & (a.category == 'fake_stars')]
say(f'  FS stargazers: {fsm.key.nunique()} accounts over {fsm.repo.nunique()} repos; shared by >=2 repos: '
    f'{int((fsm.groupby("key").repo.nunique() >= 2).sum())}; per repo median {fsm.groupby("repo").key.nunique().median():.0f}, '
    f'range {fsm.groupby("repo").key.nunique().min()}-{fsm.groupby("repo").key.nunique().max()}')
open('analysis/output/RQ3_statistics.txt', 'w').write('\n'.join(out) + '\n')

FONT = 'Liberation Serif'
plt.rcParams.update({'font.family': [FONT] + SERIF, 'font.size': 8, 'pdf.fonttype': 42, 'ps.fonttype': 42,
                     'axes.linewidth': 0.8, 'xtick.major.width': 0.8, 'ytick.major.width': 0.8,
                     'xtick.major.size': 3, 'ytick.major.size': 3,
                     'mathtext.fontset': 'custom', 'mathtext.rm': FONT, 'mathtext.it': f'{FONT}:italic'})
INK, MUTED, FAINT = '#1f1f1f', '#6b6b6b', '#cfcfcf'
CRUDE, ADJ = '#9BB7D9', '#1B365D'
ROLE_COL = {'perpetrator': '#1B365D', 'medium': '#4F7CB3', 'victim': '#9BB7D9'}
TICK_FS, YLAB_FS, XLAB_FS, NOTE_FS, TITLE_FS = 8.5, 9, 9.5, 8, 9.5
def clean(ax, keep=('left', 'bottom')):
    for sp in ax.spines:
        ax.spines[sp].set_visible(sp in keep)

# layout in inches: included at 0.85\textwidth (6.07 in, natural size) in a figure*; (a) left, (b) right, plot areas
# share top and bottom; panel titles bold, centered below
W, H = 6.07, 2.6
AX_B, AX_T = 0.68, 2.6 - 0.29
A_L, A_W = 0.62, 1.95
B_L, B_W = 3.42, 2.33
TITLE_Y = 0.05
fig = plt.figure(figsize=(W, H))
fx, fy = (lambda v: v / W), (lambda v: v / H)

ax = fig.add_axes([fx(A_L), fy(AX_B), fx(A_W), fy(AX_T - AX_B)])
ys = np.arange(len(pairs))
for yi, p in zip(ys, pairs):
    for (o, lo, hi, pv), dy, adj in ((p['crude'], -0.17, False), (p['adj'], 0.17, True)):
        lo, hi = max(lo, 0.06), min(hi, 200)
        col = ADJ if adj else CRUDE
        ax.plot([lo, hi], [yi + dy] * 2, color=col, lw=1.4, solid_capstyle='round', zorder=2)
        ax.scatter([o], [yi + dy], s=24, marker='o', zorder=3, lw=1.1,
                   facecolor=col if adj else 'white', edgecolor=col)
    ax.text(250, yi, f'{p["n11"]}', ha='left', va='center', fontsize=NOTE_FS, color=INK, clip_on=False)
ax.text(250, -0.95, '$n$', ha='left', va='center', fontsize=NOTE_FS, color=INK, clip_on=False)
ax.axvline(1, color=MUTED, lw=0.8, ls=(0, (3, 2)), zorder=1)
ax.set_xscale('log')
ax.set_xlim(0.06, 200)
ax.set_xticks([0.1, 1, 10, 100], ['0.1', '1', '10', '100'], fontsize=TICK_FS)
ax.minorticks_off()
ax.set_yticks(ys, [p['pair'].replace('-', ' & ') for p in pairs], fontsize=YLAB_FS)
ax.set_ylim(len(pairs) - 0.5, -0.6)
ax.tick_params(axis='y', length=0)
ax.set_xlabel('Odds ratio (log scale, 95% CI)', fontsize=XLAB_FS)
clean(ax, ('bottom',))
h1 = ax.scatter([], [], s=24, facecolor='white', edgecolor=CRUDE, lw=1.1)
h2 = ax.scatter([], [], s=24, facecolor=ADJ, edgecolor=ADJ, lw=1.1)
ax.legend([h1, h2], ['Crude', 'Adjusted'], loc='lower center', bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False,
          fontsize=NOTE_FS, handletextpad=0.2, columnspacing=1.2, borderaxespad=0.1, borderpad=0.1)
axa = ax

ax = fig.add_axes([fx(B_L), fy(AX_B), fx(B_W), fy(AX_T - AX_B)])
ROLE_LAB = {'perpetrator': 'Perpetrators', 'medium': 'Media', 'victim': 'Victims'}
y, yl, yt, spans = 0.0, [], [], []
for role in ROLES:
    rs = sorted([r for r in reuse if r['role'] == role and r['n'] >= 20], key=lambda r: -r['k'] / r['n'])
    y0 = y
    for v in rs:
        share = 100 * v['k'] / v['n']
        col = ROLE_COL[role]
        ax.plot([0, share], [y, y], color=col, lw=1.8, solid_capstyle='butt', zorder=1)
        ax.scatter([share], [y], s=28, zorder=2, lw=1.2, clip_on=False,
                   facecolor=col if share > 0 else 'white', edgecolor=col)
        lab = f'{v["k"]:,}/{v["n"]:,}' + (f'  (max {v["mx"]})' if v['mx'] >= 2 else '')
        ax.text(share + 1.3, y, lab, ha='left', va='center', fontsize=NOTE_FS, color=INK)
        yl.append(y); yt.append(v['ab'])
        y += 1
    spans.append((role, y0, y - 1))
    y += 0.6
for role, a0, a1 in spans:
    ax.plot([1.03, 1.03], [a0 - 0.3, a1 + 0.3], color=ROLE_COL[role], lw=2.2, transform=ax.get_yaxis_transform(),
            clip_on=False, solid_capstyle='butt')
    ax.text(1.055, (a0 + a1) / 2, ROLE_LAB[role], rotation=270, ha='left', va='center', fontsize=NOTE_FS,
            fontstyle='italic', color=INK, transform=ax.get_yaxis_transform(), clip_on=False)
ax.set_yticks(yl, yt, fontsize=YLAB_FS)
ax.set_ylim(y - 0.6 - 0.5, -0.6)
ax.tick_params(axis='y', length=0, pad=6)
ax.set_xlim(0, 40)
ax.set_xticks([0, 10, 20, 30, 40], ['0', '10', '20', '30', '40'], fontsize=TICK_FS)
ax.set_xlabel('Accounts in two or more repositories (%)', fontsize=XLAB_FS)
clean(ax, ('bottom',))
axb = ax

fig.text(fx(A_L + A_W / 2), fy(TITLE_Y), '(a) Pairwise association of behaviors', fontsize=TITLE_FS,
         fontweight='bold', ha='center', va='bottom')
fig.text(fx(B_L + B_W / 2), fy(TITLE_Y), '(b) Accounts recurring across repositories', fontsize=TITLE_FS,
         fontweight='bold', ha='center', va='bottom')
fig.savefig('analysis/output/RQ3_cooccurrence.pdf')
print('saved analysis/output/RQ3_cooccurrence.pdf')
