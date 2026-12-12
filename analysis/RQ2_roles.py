"""RQ2 (accounts): accounts involved in each behavior by role (perpetrator, medium, beneficiary, victim)."""
import os, sys, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT); os.makedirs('analysis/output', exist_ok=True); sys.path.insert(0, os.path.join(ROOT, 'analysis'))
import pandas as pd

S = 'results/scan_12k/'
a = pd.read_csv(S + 'roles_accounts.csv')
att = [json.loads(l) for l in open(S + 'roles_attribution.jsonl')]
det = pd.read_csv(S + 'scan_12k_final.csv')
a['group'] = a.repo.map(det.set_index('full_name').group)
assert a.group.notna().all()

a['key'] = [str(int(i)) if pd.notna(i) and i > 0 else 'login:' + str(l).lower() for i, l in zip(a.id, a.login)]

CATS = [('fake_stars', 'Fake Stars', 'FS'), ('automatic_updates', 'Automatic Updates', 'AU'),
        ('keyword_stuffing', 'Keyword Stuffing', 'KS'), ('typo_squatting', 'Typo Squatting', 'TS'),
        ('issue_spam', 'Issue Spam', 'IS'), ('reputation_farming', 'Reputation Farming', 'RF'),
        ('spoofed_contributor', 'Spoofed Contributor', 'SC'), ('fake_stats', 'Fake Stats', 'FK')]
ROLES = ['perpetrator', 'medium', 'beneficiary', 'victim']
INIT = {}
for r in att:
    INIT.setdefault(r['category'], set()).add(r['initiation'])
INIT = {k: v.pop() for k, v in INIT.items() if len(v) == 1}
INIT_LABEL = {'internal': 'Internal', 'external': 'External', 'unobservable': 'Unobservable'}
flagged = {k: int((det[k] == 'yes').sum()) for k, _, _ in CATS}

out = []
def say(s=''):
    out.append(s); print(s)
pc = lambda x, n: f'{100 * x / n:.2f}%'

U = a.key.nunique()
say(f'Accounts with any role: {U}; rows {len(a)}; machine accounts {a[a.machine].key.nunique()}; '
    f'organization accounts {a[a.account_type == "Organization"].key.nunique()}')
for role in ROLES:
    s = a[a.role == role]
    say(f'  {role}: {s.key.nunique()} accounts ({pc(s.key.nunique(), U)}), repos {s.repo.nunique()}')

say('\nPer category (unique accounts; repos with that role; machine accounts):')
tab = {}
for k, name, ab in CATS:
    s = a[a.category == k]
    row = {'init': INIT.get(k, '-'), 'repos': flagged[k]}
    for role in ROLES:
        x = s[s.role == role]
        row[role] = x.key.nunique()
        row[role + '_repos'] = x.repo.nunique()
        row[role + '_machine'] = x[x.machine].key.nunique()
    tab[k] = row
    say(f'  {ab}: init={row["init"]} flagged={row["repos"]} ' + ' '.join(
        f'{r}={row[r]} (repos {row[r + "_repos"]}, machine {row[r + "_machine"]})' for r in ROLES))

ext = a[a.category.map(INIT) == 'external']
inn = a[a.category.map(INIT) == 'internal']
say('\nInitiation:')
for nm, s in (('external (IS, RF)', ext), ('internal (AU, KS, TS, SC, FK)', inn)):
    say(f'  {nm}: perpetrators {s[s.role=="perpetrator"].key.nunique()}, media {s[s.role=="medium"].key.nunique()}, '
        f'beneficiaries {s[s.role=="beneficiary"].key.nunique()}, victims {s[s.role=="victim"].key.nunique()} '
        f'in {s[s.role=="victim"].repo.nunique()} repos')
v_ext = ext[ext.role == 'victim']
say(f'  external victims by basis: {v_ext.basis.value_counts().to_dict()}')
p_int = inn[inn.role == 'perpetrator']
say(f'  internal perpetrators evidence level: {p_int.drop_duplicates(["key", "category", "repo"]).level.value_counts().to_dict()}')
say(f'  internal perpetrators by category basis: ' + '; '.join(
    f'{k}: {g.basis.value_counts().head(3).to_dict()}' for k, g in p_int.groupby('category')))

m = a[a.machine]
say('\nMachine accounts:')
say(f'  roles: {m.groupby("role").key.nunique().to_dict()}')
say(f'  by category: {m.groupby("category").key.nunique().to_dict()}')
say(f'  repos reached by machine media: ' + ', '.join(f'{k} {g.repo.nunique()}' for k, g in m.groupby('category')))
mr = m.groupby('key').repo.nunique()
say(f'  machine accounts in >=2 repos: {(mr >= 2).sum()}/{len(mr)}, max {mr.max()}')
ism = m[m.category == 'issue_spam']
say(f'  IS: machine media authored spam in {ism.repo.nunique()}/{flagged["issue_spam"]} IS repos '
    f'({pc(ism.repo.nunique(), flagged["issue_spam"])}); IS repos with only machine authors: '
    f'{len(set(ism.repo) - set(a[(a.category=="issue_spam") & (a.role=="perpetrator")].repo))}')
fsm = a[(a.category == 'fake_stars') & (a.role == 'medium')]
say(f'  FS media (low-activity stargazers): {fsm.key.nunique()} accounts in {fsm.repo.nunique()} repos; '
    f'share of all media {pc(fsm.key.nunique(), a[a.role=="medium"].key.nunique())}; '
    f'machine {fsm[fsm.machine].key.nunique()}')
for name, f in (('fake stargazers', 'rabbit_fake_stargazers.csv'), ('reference stargazers', 'rabbit_reference_stargazers.csv')):
    rb = pd.read_csv(S + f)
    c = rb[rb.rabbit.isin(['Bot', 'Human'])]
    say(f'  RABBIT {name}: {len(rb)} accounts; ' + ', '.join(f'{k} {v} ({pc(v, len(rb))})' for k, v in rb.rabbit.value_counts().items())
        + f'; Bot among classifiable {(c.rabbit == "Bot").sum()}/{len(c)} ({pc((c.rabbit == "Bot").sum(), len(c))})')

say('\nAccounts across repositories and roles:')
for role in ('perpetrator', 'medium'):
    s = a[a.role == role].groupby('key').repo.nunique()
    say(f'  {role}: in >=2 repos {(s >= 2).sum()}/{len(s)} ({pc((s >= 2).sum(), len(s))}), max {s.max()}')
    by = a[a.role == role].groupby(['category', 'key']).repo.nunique().reset_index()
    say('    by category: ' + ', '.join(f'{c} {(g.repo >= 2).sum()}/{len(g)}' for c, g in by.groupby('category')))
combo = a.groupby('key').role.agg(lambda x: '+'.join(sorted(set(x))))
say(f'  role combinations: {combo.value_counts().to_dict()}')
multi_cat = a.groupby('key').category.nunique()
say(f'  accounts in >=2 categories: {(multi_cat >= 2).sum()}')

pv = a[a.role.isin(['perpetrator', 'victim'])].groupby('key').role.nunique()
say(f'  accounts both perpetrator and victim (different repos/categories): {(pv == 2).sum()}')

say('\nBy source group (unique accounts per role; share of the role):')
for role in ROLES:
    s = a[a.role == role].drop_duplicates(['key', 'group'])
    cnt = s.group.value_counts()
    say(f'  {role}: ' + ', '.join(f'{g} {cnt.get(g, 0)} ({pc(cnt.get(g, 0), a[a.role==role].key.nunique())})'
                                  for g in ('trending', 'companion', 'general')))
say('  victims of external abuse by group: ' + ', '.join(
    f'{g} {v_ext[v_ext.group==g].key.nunique()}' for g in ('trending', 'companion', 'general')))
say(f'  per flagged repo (median accounts): ' + ', '.join(
    f'{ab} perp {a[(a.category==k)&(a.role=="perpetrator")].groupby("repo").key.nunique().median():.2f}'
    for k, _, ab in CATS if tab[k]['perpetrator']))
open('analysis/output/RQ2_roles_statistics.txt', 'w').write('\n'.join(out) + '\n')

GROUPS = [('Discovery Manipulation', CATS[:4]), ('Collaboration Abuse', CATS[4:6]), ('Credential Forgery', CATS[6:])]
fmt = lambda v: f'{v:,}' if v else '-'
def med(row):
    return fmt(row['medium'])
rows = []
for gname, cats in GROUPS:
    rows.append(f'\\multicolumn{{7}}{{l}}{{\\textit{{{gname}}}}} \\\\')
    for k, name, ab in cats:
        r = tab[k]
        rows.append(f'\\hspace{{0.4em}}{name} & {INIT_LABEL.get(r["init"], "-")} & {r["repos"]:,} & '
                    f'{fmt(r["perpetrator"])} & {med(r)} & {fmt(r["beneficiary"])} & {fmt(r["victim"])} \\\\')
rows.append('\\midrule')
tot = {role: a[a.role == role].key.nunique() for role in ROLES}
tm = a[(a.role == 'medium') & a.machine].key.nunique()
rows.append(f'Total (distinct) & - & {int((det.abuse_count > 0).sum()):,} & {tot["perpetrator"]:,} & '
            f'{tot["medium"]:,} & {tot["beneficiary"]:,} & {tot["victim"]:,} \\\\')
open('analysis/output/RQ2_roles_table.tex', 'w').write('\n'.join(rows) + '\n')
