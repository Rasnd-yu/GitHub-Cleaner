"""RQ4: k-means clustering (RobustScaler, MiniBatch K-Means, k by silhouette) of the account profiles."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT); os.makedirs('analysis/output', exist_ok=True); sys.path.insert(0, os.path.join(ROOT, 'analysis'))
os.environ.setdefault('MPLBACKEND', 'Agg')
from style import SERIF
import numpy as np
import pandas as pd
from sklearn.preprocessing import RobustScaler
from sklearn.cluster import MiniBatchKMeans
from sklearn.metrics import silhouette_score
import matplotlib.pyplot as plt

SEED = 42
S = 'results/scan_12k/'
P = pd.read_csv('analysis/data/rq4_accounts.csv', index_col='login_lower')
acc = pd.read_csv(S + 'roles_accounts.csv')
ref = pd.read_csv(S + 'roles_reference.csv')

acc['key'] = [str(int(i)) if pd.notna(i) and i > 0 else 'login:' + str(l).lower() for i, l in zip(acc.id, acc.login)]
acc['k'] = acc.key.map(acc.groupby('key').login.first().str.lower())
ref['k'] = ref.login.str.lower()
CATS = [('fake_stars', 'FS'), ('automatic_updates', 'AU'), ('keyword_stuffing', 'KS'), ('typo_squatting', 'TS'),
        ('issue_spam', 'IS'), ('reputation_farming', 'RF'), ('spoofed_contributor', 'SC'), ('fake_stats', 'FK')]
AB = dict(CATS)
ROLES = ['perpetrator', 'medium', 'beneficiary', 'victim']
SAME_AS_PERP = {'issue_spam', 'reputation_farming', 'fake_stats'}

out = []
def say(s=''):
    out.append(s); print(s)
pc = lambda x, n: f'{100 * x / n:.2f}%' if n else '-'

P['age_log'] = np.log1p(P.account_age_days)
F = ['age_log', 'asset', 'social', 'activity']
X = P.dropna(subset=F)
say(f'Accounts clustered (all analyzed accounts of RQ4_profiles.py): {len(X)}')
Z = RobustScaler().fit_transform(X[F].values)
rng = np.random.default_rng(SEED)
sample = rng.choice(len(Z), size=min(10000, len(Z)), replace=False)
sil = {}
for k in range(2, 9):
    km = MiniBatchKMeans(n_clusters=k, random_state=SEED, n_init=10, batch_size=2048).fit(Z)
    sil[k] = silhouette_score(Z[sample], km.labels_[sample])
say('Silhouette: ' + ', '.join(f'k={k} {v:.2f}' for k, v in sil.items()))
best = max(sil, key=sil.get)
km = MiniBatchKMeans(n_clusters=best, random_state=SEED, n_init=10, batch_size=2048).fit(Z)
lab = km.labels_

order = np.argsort([np.median(X[F].values[lab == c].sum(axis=1)) for c in range(best)])
remap = {c: i for i, c in enumerate(order)}
X = X.assign(cluster=[remap[c] for c in lab])
X[['cluster']].to_csv('analysis/data/rq4_clusters.csv')
say(f'Chosen k = {best} (silhouette {sil[best]:.2f})')
for c in range(best):
    s = X[X.cluster == c]
    say(f'  Cluster {c}: {len(s)} ({pc(len(s), len(X))}); medians ' +
        ', '.join(f'{f} {s[f].median():.2f}' for f in ['account_age_days', 'asset', 'social', 'activity']) +
        f'; age(years) {s.account_age_days.median() / 365.25:.2f}')

groups = []
for cat, ab in CATS:
    for role in ROLES:
        if role == 'beneficiary' and cat in SAME_AS_PERP:
            continue
        ks = set(acc[(acc.category == cat) & (acc.role == role)].k) & set(X.index)
        if ks:
            groups.append((f'{ab} {role}', role, ks))
REFK = (set(ref.k) - set(acc.k)) & set(X.index)
for r in ['owner_core', 'participant', 'stargazer']:
    say(f'  reference {r}: low-profile {pc(int((X.loc[sorted((set(ref[ref.group == r].k) - set(acc.k)) & set(X.index))].cluster == 0).sum()), len((set(ref[ref.group == r].k) - set(acc.k)) & set(X.index)))}')
groups.append(('REF', 'reference', REFK))
say('\nShare of each group per cluster:')
share = {}
for name, role, ks in groups:
    s = X.loc[sorted(ks)]
    share[name] = [(s.cluster == c).mean() for c in range(best)]
    say(f'  {name:<26} n={len(s):>6} ' + ' '.join(f'C{c} {pc(int((s.cluster == c).sum()), len(s))}' for c in range(best)))

say('\nComposition of each cluster (accounts may hold several roles):')
role_of = {}
for name, role, ks in groups:
    for k in ks:
        role_of.setdefault(k, set()).add(role)
for c in range(best):
    s = X[X.cluster == c].index
    cnt = {r: sum(1 for k in s if r in role_of.get(k, ())) for r in ROLES + ['reference']}
    fs_m = len(set(s) & set(acc[(acc.category == 'fake_stars') & (acc.role == 'medium')].k))
    say(f'  Cluster {c}: ' + ', '.join(f'{r} {v} ({pc(v, len(s))})' for r, v in cnt.items()) + f'; FS media {fs_m}')

open('analysis/output/RQ4_cluster_statistics.txt', 'w', encoding='utf-8').write('\n'.join(out) + '\n')

