"""
Spoofed Contributor (SC): commits attributed to a reputable developer (as author or Co-authored-by) who never took
part in the repository, so that the developer appears among its contributors (CAPEC-692).

Only small repositories (stars and forks <= 1000). A reputable developer u (reference/famous_developers.json, >= 1,000
followers, service and organization accounts excluded) is impersonated when commits attributed to u were pushed by
other accounts and cannot be explained: u never acted in the repository (including under former logins) nor in
other repositories of the same owner, the pushers are not mirroring services, and the commits are not imported or
shared history (committed before the repository was created, from the upstream of a fork, present in repositories
of other owners that existed earlier or belong to u, or copied by >= min_replica_owners owners), not merged through
u's own pull request, and not created by GitHub's web interface. When most checked commits of u are upstream history,
the rest are treated as cherry-picks. A repository is flagged when >= min_unexplained_commits such commits exist.
"""

import datetime as dt
import json
import re
from collections import defaultdict
from typing import Dict, List, Optional, Set, Tuple

from spread.base import Detector, Result
from spread.data import ROOT, Repo, accounts, db_time, parse_ts
from spread.store import (DEFAULT_REFS, NOREPLY, commit_checks, commit_meta, commit_search, is_machine,
                          known_emails, lookup_history)

GHARCHIVE_START = dt.datetime(2011, 2, 12, tzinfo=dt.timezone.utc)     # first event in GH Archive
# Workflows configured by the maintainers: the bot is only a medium, not a mirroring service
WORKFLOW_PUSHERS = {'github-actions[bot]'}


CO_AUTHOR = re.compile(r'^\s*co-authored-by:\s*(.*?)\s*<\s*([^<>\s]+@[^<>\s]+)\s*>\s*$', re.I | re.M)
PASSIVE_EVENTS = ('WatchEvent', 'ForkEvent')


class SpoofedContributor(Detector):
    category = 'spoofed_contributor'

    def __init__(self, params, ctx):
        super().__init__(params, ctx)
        data = json.loads((ROOT / params['famous_developers_path']).read_text(encoding='utf-8'))
        excluded = json.loads((ROOT / params['excluded_accounts_path']).read_text(encoding='utf-8'))['accounts']
        excluded = {k.lower() for k in excluded}
        self.famous: Dict[str, int] = {}                    # lower-case login -> account id
        for login, info in (data.items() if isinstance(data, dict) else ((d.get('login'), d) for d in data)):
            low = (login or '').lower()
            if low and low not in excluded and not is_machine(low, (info or {}).get('type')) \
                    and (info or {}).get('type', 'User') == 'User':
                self.famous[low] = int((info or {}).get('id') or 0)
        self._aliases: Optional[Dict[str, Tuple[str, List[Tuple[str, str]]]]] = None
        self._activity: Dict[tuple, Dict[str, List[str]]] = {}
        self._owner_repos: Dict[int, List[int]] = {}

    def eligible(self, repo: Repo) -> bool:
        p = self.params
        return repo.has_snapshot and repo.forks <= p['max_repo_forks'] and repo.stars <= p['max_repo_stars']

    def attributions(self, repo: Repo) -> Dict[str, dict]:
        """{reputable login: {'login', 'commits': {sha: {'role', 'pushers', 'pushed_at'}}}}"""
        rows = self.ch.query(f"""
            SELECT c.1 AS sha, lower(c.2) AS email, c.3 AS login, c.4 AS uid, c.5 AS message,
                   actor_login AS pusher, toString(created_at) AS pushed_at
            FROM events
            ARRAY JOIN arrayConcat(
                arrayMap(x -> (JSONExtractString(x, 'sha'), JSONExtractString(x, 'author', 'email'),
                               JSONExtractString(x, 'author', 'login'), JSONExtractUInt(x, 'author', 'id'),
                               JSONExtractString(x, 'message')),
                         JSONExtractArrayRaw(raw, 'payload', 'commits')),
                arrayMap(x -> (JSONExtractString(x, 1), JSONExtractString(x, 2), '', toUInt64(0), JSONExtractString(x, 3)),
                         JSONExtractArrayRaw(raw, 'payload', 'shas'))) AS c
            WHERE repo_id IN {{ids:Array(UInt64)}} AND event_type = 'PushEvent' AND {DEFAULT_REFS}
              AND c.1 != '' AND created_at <= {{now:DateTime}}""",
                             {'ids': [repo.id], 'now': db_time(self.ctx.now)}, max_threads=8)
        emails: Set[str] = set()
        parsed = []
        for r in rows:
            co = [(m.group(1), m.group(2).lower()) for m in CO_AUTHOR.finditer(r['message'] or '')]
            emails.add(r['email'])
            emails.update(e for _, e in co)
            parsed.append((r, co))
        known = known_emails(self.ch, emails)

        def account(email: str, login: str = '', uid: int = 0) -> str:
            acc = known.get(email)
            if acc and acc['method'] in ('noreply', 'github') and acc['login']:
                return acc['login']
            if login and uid:
                return login
            m = NOREPLY.match(email or '')
            return m.group(2) if m else ''

        out: Dict[str, dict] = {}
        for r, co in parsed:
            people = [(account(r['email'], r['login'], int(r['uid'] or 0)), 'author')] + [(account(e), 'co-author') for _, e in co]
            for login, role in people:
                low = login.lower()
                if low not in self.famous or low == repo.owner.lower():
                    continue
                person = out.setdefault(low, {'login': login, 'commits': {}})
                c = person['commits'].setdefault(r['sha'], {'role': role, 'pushers': set(), 'pushed_at': r['pushed_at']})
                if role == 'author':
                    c['role'] = 'author'
                c['pushers'].add(r['pusher'])
                c['pushed_at'] = min(c['pushed_at'], r['pushed_at'])
        return out

    def _load_aliases(self) -> Dict[str, Tuple[str, List[Tuple[str, str]]]]:
        """Former logins of the reputable developers: {old login: (login, [periods when it belonged to others])}"""
        if self._aliases is None:
            by_id = {v: k for k, v in self.famous.items() if v}
            out: Dict[str, Tuple[str, List[Tuple[str, str]]]] = {}
            for r in self.ch.query("SELECT DISTINCT actor_login_lc AS n, actor_id AS i FROM actor_names "
                                   "WHERE actor_id IN {i:Array(UInt64)}", {'i': sorted(by_id)}):
                login = by_id.get(int(r['i']))
                if r['n'] and login and r['n'] != login and r['n'] not in self.famous:
                    out[r['n']] = (login, [])
            names = sorted(out)
            for k in range(0, len(names), 5000):
                for r in self.ch.query("SELECT actor_login_lc AS n, actor_id AS i, toString(min(first_seen)) AS f, "
                                       "toString(max(last_seen)) AS l FROM actor_names WHERE actor_login_lc IN {n:Array(String)} "
                                       "AND actor_id != 0 GROUP BY n, i", {'n': names[k:k + 5000]}):
                    login = out[r['n']][0]
                    if int(r['i']) != self.famous.get(login):
                        out[r['n']][1].append((r['f'], r['l']))
            self._aliases = out
        return self._aliases

    def aliases(self, logins: List[str]) -> Dict[str, Tuple[str, List[Tuple[str, str]]]]:
        """Former logins of these developers."""
        want = set(logins)
        return {k: v for k, v in self._load_aliases().items() if v[0] in want}

    def own_activity(self, repo_ids, logins: List[str], members: bool = True) -> Dict[str, List[str]]:
        """{login: [event types]}: the developer's own actions in these repositories (stars and forks excluded) and,
        with members=True, being added as a collaborator. Former logins count as the same developer."""
        if not logins:
            return {}
        repo_ids = [repo_ids] if isinstance(repo_ids, int) else sorted(set(repo_ids))
        if not repo_ids:
            return {}
        key = (tuple(repo_ids), tuple(sorted(logins)), members)
        if key not in self._activity:
            if len(self._activity) > 5000:
                self._activity.clear()
            self._activity[key] = self._own_activity(repo_ids, logins, members)
        return self._activity[key]

    def _own_activity(self, repo_ids: List[int], logins: List[str], members: bool) -> Dict[str, List[str]]:
        ids = [self.famous[l] for l in logins if self.famous.get(l)]
        alias = self.aliases(logins)
        q = {'r': repo_ids, 'l': logins, 'i': ids or [0], 'now': db_time(self.ctx.now), 'p': list(PASSIVE_EVENTS),
             'al': sorted(alias) or ['']}
        out: Dict[str, List[str]] = defaultdict(list)
        for r in self.ch.query("""
                SELECT lower(actor_login) AS a, groupUniqArray(event_type) AS types FROM events
                WHERE repo_id IN {r:Array(UInt64)} AND created_at <= {now:DateTime} AND event_type NOT IN {p:Array(String)}
                  AND (actor_id IN {i:Array(UInt64)} OR lower(actor_login) IN {l:Array(String)})
                GROUP BY a""", q):
            out[r['a']].extend(r['types'])
        for r in (self.ch.query("""
                SELECT DISTINCT lower(JSONExtractString(raw, 'payload', 'member', 'login')) AS a FROM events
                PREWHERE repo_id IN {r:Array(UInt64)} AND event_type = 'MemberEvent' AND created_at <= {now:DateTime}
                WHERE lower(JSONExtractString(raw, 'payload', 'member', 'login')) IN {l:Array(String)}""", q)
                  if members else []):
            out[r['a']].append('MemberEvent(collaborator)')
        # matched by account id after a rename
        by_id = {v: k for k, v in self.famous.items() if v}
        for r in self.ch.query("""
                SELECT DISTINCT actor_id AS i FROM events
                WHERE repo_id IN {r:Array(UInt64)} AND created_at <= {now:DateTime} AND event_type NOT IN {p:Array(String)}
                  AND actor_id IN {i:Array(UInt64)}""", q):
            login = by_id.get(int(r['i']))
            if login and login not in out:
                out[login].append('(by account id)')
        if alias:                                           # early events without account ids match by name
            for r in self.ch.query("""
                    SELECT lower(actor_login) AS a, actor_id AS i, event_type AS t, toString(created_at) AS c FROM events
                    WHERE repo_id IN {r:Array(UInt64)} AND created_at <= {now:DateTime} AND event_type NOT IN {p:Array(String)}
                      AND lower(actor_login) IN {al:Array(String)} LIMIT 1 BY a, t""", q):
                login, others = alias[r['a']]
                if int(r['i']) and int(r['i']) != self.famous.get(login):
                    continue
                if not int(r['i']) and any(f <= r['c'] <= l for f, l in others):
                    continue
                out[login].append(f"{r['t']}(former login {r['a']})")
        return out

    def owner_repo_ids(self, repo: Repo) -> List[int]:
        """Other repositories of the same owner (owner/* in the name history)."""
        if repo.id not in self._owner_repos:
            rows = self.ch.query("SELECT DISTINCT repo_id AS i FROM repo_names WHERE startsWith(repo_name_lc, {o:String})",
                                 {'o': repo.owner.lower() + '/'})
            self._owner_repos[repo.id] = [int(r['i']) for r in rows if int(r['i']) != repo.id]
        return self._owner_repos[repo.id]

    def parent_id(self, repo: Repo) -> Optional[int]:
        if not repo.is_fork or not repo.parent_full_name:
            return None
        hit = lookup_history(self.ch, [repo.parent_full_name]).get(repo.parent_full_name)
        return hit[0] if hit else None

    def analyze(self, repo: Repo, meta: Optional[Dict[str, dict]] = None) -> dict:
        """Verdict per attributed reputable developer."""
        attrib = self.attributions(repo)
        logins = sorted(attrib)
        own = self.own_activity(repo.id, logins)
        pid = self.parent_id(repo)
        upstream = self.own_activity(pid, logins) if pid else {}
        rest = [l for l in logins if l not in own and l not in upstream]
        same_owner = self.own_activity(self.owner_repo_ids(repo), rest, members=False) if rest else {}
        all_shas = [sha for p in attrib.values() for sha in p['commits']]
        search = commit_search(self.ch, all_shas) if meta is not None and all_shas else {}
        shared_ok = self._shared_upstreams(repo, attrib, search) if meta is not None else {}
        own_names = self.own_same_name(repo, logins) if meta is not None else {}
        own_cache = commit_checks(self.ch, [(sha, own_names[low]) for low in own_names if low in attrib
                                                    for sha in attrib[low]['commits']]) if own_names else {}
        created = repo.created_at
        victims, cleared, pending = [], [], []
        for low in logins:
            person = attrib[low]
            commits = person['commits']
            pushers = sorted({p for c in commits.values() for p in c['pushers']})
            base = {'login': person['login'], 'attributed_commits': len(commits),
                    'roles': sorted({c['role'] for c in commits.values()}), 'pushers': pushers}
            if low in own:
                cleared.append({**base, 'reason': 'own_activity', 'detail': sorted(set(own[low]))})
                continue
            if pushers and all(is_machine(p) and p.lower() not in WORKFLOW_PUSHERS for p in pushers):
                cleared.append({**base, 'reason': 'pushed_by_machine'})
                continue
            if low in upstream:
                cleared.append({**base, 'reason': 'upstream_history', 'detail': repo.parent_full_name})
                continue
            if low in same_owner:
                cleared.append({**base, 'reason': 'same_owner_project', 'detail': sorted(set(same_owner[low]))})
                continue
            if meta is None:
                pending.append({**base, 'shas': sorted(commits, key=lambda s: commits[s]['pushed_at'])
                                [:self.params['max_commits_checked']]})
                continue
            unexplained, explained, unknown, need_search = [], defaultdict(int), [], []
            for sha in sorted(commits, key=lambda s: commits[s]['pushed_at'])[:self.params['max_commits_checked']]:
                m = meta.get(sha)
                c = {'sha': sha, 'role': commits[sha]['role'], 'pushers': sorted(commits[sha]['pushers']),
                     'pushed_at': commits[sha]['pushed_at']}
                if m is None:
                    unknown.append(sha)
                    continue
                if m['status'] != 'ok':
                    explained['commit_gone'] += 1
                    continue
                committed = parse_ts(m['committed_at'])
                if created and committed and committed < created:
                    explained['imported_history'] += 1
                    continue
                if committed and committed < GHARCHIVE_START:
                    explained['before_gharchive'] += 1
                    continue
                if low in {a.lower() for a in m['pr_authors'] if a}:
                    explained['own_pr'] += 1
                    continue
                if c['role'] == 'author' and m.get('signed_by_github') and m['signature_valid']:
                    explained['github_web'] += 1
                    continue
                if sha not in search:
                    need_search.append(sha)
                    continue
                if shared_ok.get((low, sha)):
                    explained['shared_history'] += 1
                    continue
                own_repo = own_names.get(low)
                if own_repo:
                    if (sha, own_repo.lower()) not in own_cache:
                        need_search.append(sha)
                        continue
                    if own_cache[(sha, own_repo.lower())]:
                        explained['shared_history'] += 1
                        continue
                unexplained.append({**c, 'committed_at': m['committed_at'], 'signature_state': m['signature_state'] or 'UNSIGNED',
                                    'signature_valid': bool(m['signature_valid']), 'pr_numbers': m['pr_numbers'],
                                    'pr_authors': m['pr_authors']})
            upstream_n = explained['imported_history'] + explained['shared_history']
            checked = upstream_n + len(unexplained) + sum(v for k, v in explained.items()
                                                          if k not in ('imported_history', 'shared_history'))
            if (unexplained and not need_search and not unknown and checked
                    and upstream_n >= self.params.get('min_upstream_share', 0.5) * checked):
                explained['upstream_cherry_pick'] = len(unexplained)
                unexplained = []
            if len(unexplained) >= self.params['min_unexplained_commits']:
                victims.append({**base, 'unexplained_commits': unexplained, 'explained': dict(explained),
                                'unknown': unknown, 'actors': sorted({p for c in unexplained for p in c['pushers']})})
            elif unknown or need_search:
                pending.append({**base, 'shas': unknown, 'search_shas': need_search})
            else:
                cleared.append({**base, 'reason': 'explained', 'detail': dict(explained)})
        return {'victims': victims, 'cleared': cleared, 'pending': pending}

    def _shared_upstreams(self, repo: Repo, attrib: Dict[str, dict], search: Dict[str, dict]) -> Dict[Tuple[str, str], str]:
        """{(login, sha): upstream}: the same sha exists in a repository of another owner that appeared before this
        repository was created, belongs to u, or where u took part."""
        owner = repo.owner.lower()
        others: Dict[str, List[list]] = {}
        for low, person in attrib.items():
            for sha in person['commits']:
                hit = search.get(sha)
                if hit:
                    others[sha] = [x for x in hit.get('repos') or [] if int(x[0]) != repo.id
                                   and x[1].split('/')[0].lower() != owner]
        names = sorted({x[1].lower() for xs in others.values() for x in xs})
        first = {}
        for i in range(0, len(names), 2000):
            for r in self.ch.query("SELECT repo_id AS i, toString(min(first_seen)) AS f FROM repo_names "
                                   "WHERE repo_name_lc IN {n:Array(String)} GROUP BY repo_id", {'n': names[i:i + 2000]}):
                first[int(r['i'])] = r['f']
        created = db_time(repo.created_at) if repo.created_at else ''
        out: Dict[Tuple[str, str], str] = {}
        need_activity: Dict[str, Set[int]] = defaultdict(set)
        min_owners = int(self.params.get('min_replica_owners', 10))
        for low, person in attrib.items():
            for sha in person['commits']:
                owners = {x[1].split('/')[0].lower() for x in others.get(sha, [])}
                if len(owners) >= min_owners:
                    out[(low, sha)] = f'repositories of {len(owners)} other owners'
                    continue
                for rid, name, _ in others.get(sha, []):
                    if name.split('/')[0].lower() == low or (created and first.get(int(rid), '9999') < created):
                        out[(low, sha)] = name
                        break
                else:
                    need_activity[low].update(int(x[0]) for x in others.get(sha, []))
        for low, rids in need_activity.items():
            if rids and low in self.own_activity(sorted(rids), [low], members=False):
                for sha in attrib[low]['commits']:
                    if (low, sha) not in out and others.get(sha):
                        out[(low, sha)] = others[sha][0][1]
        return out

    def own_same_name(self, repo: Repo, logins: List[str]) -> Dict[str, str]:
        """{login: 'login/<repository name>'} for developers who own a repository of the same name."""
        if not logins:
            return {}
        want = {f"{l}/{repo.name.lower()}": l for l in logins if l != repo.owner.lower()}
        rows = self.ch.query("SELECT DISTINCT repo_name_lc AS n FROM repo_names WHERE repo_name_lc IN {n:Array(String)}",
                             {'n': sorted(want)})
        return {want[r['n']]: r['n'] for r in rows}

    def detect(self, repo: Repo) -> Result:
        if not repo.has_snapshot:
            return self.missing('no repository metadata')
        repo_info = {'forks': repo.forks, 'stars': repo.stars, 'created_at': db_time(repo.created_at) if repo.created_at else '',
                     'is_fork': repo.is_fork, 'parent': repo.parent_full_name}
        if not self.eligible(repo):
            return self.skip(f"not a small repository (stars {repo.stars}, forks {repo.forks})", {'repo_info': repo_info})
        first = self.analyze(repo)
        shas = [s for x in first['pending'] for s in x['shas']]
        result = self.analyze(repo, commit_meta(self.ch, repo.id, shas)) if shas else first
        victims, cleared, pending = result['victims'], result['cleared'], result['pending']
        details = {'repo_info': repo_info, 'impersonated_developers': victims, 'cleared_developers': cleared,
                   'pending_developers': pending, 'actors': sorted({a for v in victims for a in v['actors']})}
        if victims:
            info = accounts(self.ch, [v['login'] for v in victims])
            for v in victims:
                a = info.get(v['login'].lower())
                v['followers'] = a.followers if a else None
            who = ', '.join(f"{v['login']} ({len(v['unexplained_commits'])} commits pushed by {', '.join(v['actors'][:3])})"
                            for v in victims[:5])
            return self.yes(f'reputable developers who never took part are credited with commits pushed by others: {who}',
                            details)
        if pending:
            return self.missing(f"{len(pending)} attributed reputable developers lack commit metadata or search results",
                                details)
        if cleared:
            reasons = {'own_activity': 'took part', 'pushed_by_machine': 'pushed by a mirroring service',
                       'upstream_history': 'upstream history', 'same_owner_project': 'took part in a sibling repository',
                       'explained': 'imported / shared history, own PR or GitHub web commit'}
            return self.no('all attributed reputable developers are explained: ' +
                           ', '.join(f"{c['login']} ({reasons[c['reason']]})" for c in cleared[:5]), details)
        return self.no('no reputable developer credited in the commits', details)
