"""RQ4: profiles (account age, asset value, social network, activity) of the accounts in each role, compared with
reference accounts from repositories without detected abuse (Mann-Whitney U with BH correction, Cliff's delta)."""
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
CATS = [('fake_stars', 'FS'), ('automatic_updates', 'AU'), ('keyword_stuffing', 'KS'), ('typo_squatting', 'TS'),
        ('issue_spam', 'IS'), ('reputation_farming', 'RF'), ('spoofed_contributor', 'SC'), ('fake_stats', 'FK')]
AB = dict(CATS)
ROLES = ['perpetrator', 'medium', 'beneficiary', 'victim']
ROLE_AB = {'perpetrator': 'P', 'medium': 'M', 'beneficiary': 'B', 'victim': 'V'}
ROLE_LAB = {'perpetrator': 'Perpetrator', 'medium': 'Medium', 'beneficiary': 'Beneficiary', 'victim': 'Victim'}
SAME_AS_PERP = {'issue_spam', 'reputation_farming', 'fake_stats'}
DIMS = {'asset': ['public_repos_count', 'total_stars', 'total_forks'],
        'social': ['followers', 'following', 'follow_ratio'],
        'activity': ['commits', 'issues', 'prs']}
DIM_LAB = {'age': 'Account age (years)', 'asset': 'Asset value', 'social': 'Social network', 'activity': 'Activity'}
F4 = list(DIM_LAB)

out = []
def say(s=''):
    out.append(s); print(s)
pc = lambda x, n: f'{100 * x / n:.2f}%' if n else '-'

acc = pd.read_csv(S + 'roles_accounts.csv')
ref = pd.read_csv(S + 'roles_reference.csv')
feat = pd.read_csv(S + 'roles_features.csv')
act = pd.read_csv('analysis/data/rq4_activity.csv')
feat['k'] = feat.username.str.lower()
feat = feat.drop_duplicates('k').set_index('k')

acc['key'] = [str(int(i)) if pd.notna(i) and i > 0 else 'login:' + str(l).lower() for i, l in zip(acc.id, acc.login)]
acc['k'] = acc.key.map(acc.groupby('key').login.first().str.lower())
acc['org'] = (acc.account_type == 'Organization') | (acc.k.map(feat.account_type) == 'Organization')
ref['k'] = ref.login.str.lower()
ref = ref[~ref.k.isin(set(acc.k))]

want = set(acc.k) | set(ref.k)
P = pd.DataFrame(index=[u for u in feat.index if u in want] + sorted(want - set(feat.index)))
P['user_id'] = P.index.map(feat.user_id)
P = P.join(feat[['account_age_days', 'public_repos_count', 'total_stars', 'total_forks', 'followers', 'following']])
P = P.merge(act, on='user_id', how='left').set_index(P.index)
P.loc[P.user_id.isna() | (P.user_id <= 0), ['commits', 'issues', 'prs']] = np.nan
P['age'] = P.account_age_days / 365.25
P.loc[P.age < 0, 'age'] = np.nan
P['follow_ratio'] = P.followers / (P.following + 1)

P['why'] = np.select([P.user_id.isna() | (P.user_id <= 0), P.followers.isna(), P.total_stars.isna(), P.age.isna()],
                     ['no_id', 'profile_not_found', 'stats_missing', 'age_after_asof'], 'ok')
P = P[P.index.isin(set(acc[~acc.org].k) | set(ref.k))]
V = P[P.why == 'ok'].copy()
for cols in DIMS.values():
    for c in cols:
        x = np.log1p(V[c].astype(float))
        V[c + '_s'] = (x - x.min()) / (x.max() - x.min()) * 10
for d, cols in DIMS.items():
    V[d] = V[[c + '_s' for c in cols]].mean(axis=1)
assert V[F4].notna().all().all()
V.to_csv('analysis/data/rq4_accounts.csv', index_label='login_lower')

n_all = acc.key.nunique()
role_h = acc[~acc.org]
say(f'Role accounts (RQ2): {n_all}; organization {acc[acc.org].key.nunique()}; '
    f'machine {acc[acc.machine & ~acc.org].key.nunique()} (kept); personal {role_h.k.nunique()}')
w = P.loc[sorted(set(role_h.k))].why.value_counts()
say(f'  unavailable: {int(w.drop("ok").sum())} ' + str(w.drop('ok').to_dict()) + f'; analyzed {int(w["ok"])}')
wr = P.loc[sorted(set(ref.k))].why.value_counts()
say(f'Reference accounts: {ref.k.nunique()} ' + str(ref.groupby('group').k.nunique().to_dict()) +
    f'; unavailable {int(wr.drop("ok").sum())} ' + str(wr.drop('ok').to_dict()) + f'; analyzed {int(wr["ok"])}')
say(f'Accounts analyzed in total: {len(V)}')
say('Unavailable role accounts by category/role:')
for cat, ab in CATS:
    for role in ROLES:
        ks = set(role_h[(role_h.category == cat) & (role_h.role == role)].k)
        if ks:
            x = P.loc[sorted(ks)]
            say(f'  {ab} {role:<12} {len(x):>6}  unavailable {int((x.why != "ok").sum()):>5} ({pc(int((x.why != "ok").sum()), len(x))})')

groups = []
for cat, ab in CATS:
    s = role_h[role_h.category == cat]
    for role in ROLES:
        ks = set(s[s.role == role].k) & set(V.index)
        if ks:
            groups.append(dict(cat=cat, ab=ab, role=role, ks=ks, n=len(ks)))
REF = set(ref.k) & set(V.index)
say('\nBeneficiaries identical to perpetrators: ' + ', '.join(
    f'{AB[c]} {set(role_h[(role_h.category == c) & (role_h.role == "beneficiary")].k) == set(role_h[(role_h.category == c) & (role_h.role == "perpetrator")].k)}'
    for c in SAME_AS_PERP))

def cliff(x, y):
    """Cliff's delta = P(X > Y) - P(X < Y), derived from the Mann-Whitney U."""
    u = stats.mannwhitneyu(x, y, alternative='two-sided')
    return 2 * u.statistic / (len(x) * len(y)) - 1, u.pvalue

def mag(d):
    a = abs(d)
    return 'negligible' if a < 0.147 else 'small' if a < 0.33 else 'medium' if a < 0.474 else 'large'

RAW = ['age', 'public_repos_count', 'total_stars', 'total_forks', 'followers', 'following', 'commits', 'issues', 'prs']
say('\n=== Medians of raw metrics (analyzed accounts) ===')
say(f'{"group":<22}{"n":>7}' + ''.join(f'{c[:9]:>10}' for c in RAW))
for g in groups + [dict(ab='REF', role='', ks=REF)]:
    sub = V.loc[sorted(g['ks'])]
    say(f'{g["ab"] + " " + g["role"]:<22}{len(sub):>7}' + ''.join(f'{sub[c].median():>10.2f}' for c in RAW))
say('\nShare with no activity in the two years / no followers / no owned repos / younger than one year:')
for g in groups + [dict(ab='REF', role='', ks=REF)]:
    sub = V.loc[sorted(g['ks'])]
    say(f'  {g["ab"] + " " + g["role"]:<22} inactive {pc(int((sub[["commits", "issues", "prs"]].sum(axis=1) == 0).sum()), len(sub))}'
        f'  0 followers {pc(int((sub.followers == 0).sum()), len(sub))}  0 repos {pc(int((sub.public_repos_count == 0).sum()), len(sub))}'
        f'  age<1y {pc(int((sub.age < 1).sum()), len(sub))}')

say('\n=== Mann-Whitney U vs the reference (BH-adjusted), Cliff\'s delta ===')
tests = []
y = V.loc[sorted(REF)]
for g in groups:
    x = V.loc[sorted(g['ks'])]
    if len(x) < 5:
        continue
    for d in F4:
        dl, p = cliff(x[d].values, y[d].values)
        tests.append(dict(g=g, d=d, n=len(x), delta=dl, p=p, mx=x[d].median(), my=y[d].median()))
pv = np.array([t['p'] for t in tests])
order = np.argsort(pv); m = len(pv); q = np.empty(m)
q[order] = np.minimum.accumulate((pv[order] * m / np.arange(1, m + 1))[::-1])[::-1]
say(f'{"group":<22}{"dim":<10}{"n":>6}{"med":>7}{"refmed":>8}{"delta":>8}{"":>12}{"q":>10}')
for t, qq in zip(tests, np.minimum(q, 1)):
    t['q'] = qq
    say(f'{t["g"]["ab"] + " " + t["g"]["role"]:<22}{t["d"]:<10}{t["n"]:>6}{t["mx"]:>7.2f}{t["my"]:>8.2f}'
        f'{t["delta"]:>8.2f}{mag(t["delta"]):>12}{qq:>10.2g}')

FONT = 'Liberation Serif'
plt.rcParams.update({'font.family': [FONT] + SERIF, 'font.size': 8, 'pdf.fonttype': 42, 'ps.fonttype': 42,
                     'axes.linewidth': 0.6, 'xtick.major.width': 0.6, 'ytick.major.width': 0.6,
                     'xtick.major.size': 2.5, 'ytick.major.size': 0})
INK = '#1f1f1f'

ROLE_COL = {'perpetrator': ('#24487F', '#172E52', '#FFFFFF'), 'medium': ('#A99BCB', '#6C5E90', '#3B3157'),
            'beneficiary': ('#A9C6EA', '#6487B3', '#26476F'), 'victim': ('#E07B5F', '#A4523A', '#FFFFFF')}
REF_COL = ('#7A7A7A', '#4F4F4F', '#FFFFFF')
BOX, GAP = 0.8, 1.0

rows, y = [], 0
for cat, ab in CATS:
    for g in [g for g in groups if g['cat'] == cat]:
        rows.append(dict(y=y, ab=ab, lab=f'{ROLE_AB[g["role"]]} ({g["n"]:,})', col=ROLE_COL[g['role']], ks=g['ks']))
        y += BOX
    y += GAP - BOX
    y += BOX
rows.append(dict(y=y, ab='', lab=f'Ref. ({len(REF):,})', col=REF_COL, ks=REF))
Y = y

fig, axes = plt.subplots(1, 4, figsize=(7.16, 4.45), sharey=True, gridspec_kw={'wspace': 0.12})
XL = {'age': (0, 20, 5), 'asset': (0, 8, 2), 'social': (0, 7, 1), 'activity': (0, 7, 1)}
rng = np.random.default_rng(1)
for ax, d in zip(axes, F4):
    lo, hi, step = XL[d]
    pad = (hi - lo) * 0.03
    for r in rows:
        fc, ec, mc = r['col']
        v = V.loc[sorted(r['ks']), d].values
        if len(v) < 10:
            jit = (rng.random(len(v)) - 0.5) * BOX * 0.55
            ax.scatter(v, r['y'] + jit, s=8, color=fc, edgecolor=ec, linewidth=0.5, zorder=3, clip_on=False)
            continue
        q1, q3 = np.percentile(v, [25, 75])
        flat = q3 - q1 < 0.02 * (hi - lo)
        ax.boxplot(v, positions=[r['y']], orientation='horizontal', widths=BOX, whis=(5, 95), showfliers=False,
                   patch_artist=True,
                   boxprops=dict(facecolor=fc, edgecolor=ec, linewidth=0.5),
                   medianprops=dict(color=ec if flat else mc, linewidth=1.2 if flat else 0.7, solid_capstyle='butt'),
                   whiskerprops=dict(color=ec, linewidth=0.5), capprops=dict(color=ec, linewidth=0.5))
    ax.set_xlim(lo - pad, hi + pad)
    ax.set_xticks(range(lo, hi + 1, step))
    ax.spines['bottom'].set_bounds(lo, hi)
    ax.set_ylim(Y + BOX / 2 + 0.75, -BOX / 2 - 0.2)
    for sp in ('top', 'right', 'left'):
        ax.spines[sp].set_visible(False)
    ax.tick_params(axis='x', labelsize=7.5, pad=2)
    ax.set_xlabel(DIM_LAB[d], fontsize=8.5, fontweight='bold', labelpad=3)
axes[0].set_yticks([r['y'] for r in rows], [r['lab'] for r in rows], fontsize=7.5)
axes[0].tick_params(axis='y', pad=2)
fig.subplots_adjust(left=0.105, right=0.99, top=0.935, bottom=0.1)
handles = [Patch(facecolor=ROLE_COL[r][0], edgecolor=ROLE_COL[r][1], linewidth=0.5, label=f'{ROLE_AB[r]}: {ROLE_LAB[r]}') for r in ROLES] + \
          [Patch(facecolor=REF_COL[0], edgecolor=REF_COL[1], linewidth=0.5, label='Ref.: Non-abuse reference')]
fig.legend(handles=handles, loc='upper center', ncol=5, frameon=False, fontsize=7.8, bbox_to_anchor=(0.5, 1.0),
           handlelength=1.3, handleheight=0.8, columnspacing=1.6, handletextpad=0.5)

fig.canvas.draw()
inv = fig.transFigure.inverted()
lab_x0 = min(inv.transform(t.get_window_extent())[0][0] for t, r in zip(axes[0].get_yticklabels(), rows) if r['ab'])
for cat, ab in CATS:
    yy = [r['y'] for r in rows if r['ab'] == ab]
    if yy:
        yf = inv.transform(axes[0].transData.transform((0, (min(yy) + max(yy)) / 2)))[1]
        fig.text(lab_x0 - 0.011, yf, ab, ha='right', va='center', fontsize=8, fontweight='bold', color=INK)
fig.savefig('analysis/output/RQ4_profiles.pdf')

open('analysis/output/RQ4_profiles_statistics.txt', 'w', encoding='utf-8').write('\n'.join(out) + '\n')
print('written analysis/output/RQ4_profiles.pdf and analysis/data/rq4_accounts.csv')
