"""Lookups on the dataset tables (README texts, commit data, account and name resolution)."""

import re
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .db import ClickHouse, batches

NOREPLY = re.compile(r'^(?:(\d+)\+)?([a-z0-9][a-z0-9-]*(?:\[bot\])?)@users\.noreply\.github\.com$', re.I)
MACHINE_LOGINS = {
    'actions-user', 'web-flow', 'github-actions', 'dependabot', 'dependabot-preview', 'renovate', 'renovate-bot',
    'greenkeeper', 'greenkeeperio-bot', 'snyk-bot', 'imgbotapp', 'imgbot', 'pre-commit-ci', 'allcontributors',
    'all-contributors', 'semantic-release-bot', 'codecov-io', 'coveralls', 'travis-ci', 'circleci', 'netlify',
    'vercel', 'stale', 'mergify', 'kodiak', 'bors', 'gitter-badger', 'deepsource-autofix', 'pyup-bot',
    'weblate', 'transifex-integration', 'crowdin-bot', 'lgtm-com', 'sonarcloud', 'copilot', 'claude',
}
MACHINE_PATTERNS = [re.compile(p, re.I) for p in (
    r'\[bot\]$', r'(^|[-_])ci$', r'^ci[-_]', r'[-_]automation$', r'[-_](bot|robot)$', r'^(bot|robot)[-_]',
    r'[-_]bot[-_]', r'[-_]releases?$', r'^svc[-_]', r'[-_]trusted$', r'^github-actions',
)]
# Pushes to the default branch (and master / main).
DEFAULT_REFS = """(ref IN ('refs/heads/master', 'refs/heads/main')
               OR (repo_id, ref) IN (SELECT repo_id, concat('refs/heads/', default_branch) FROM repo_snapshots
                                     WHERE repo_id IN {ids:Array(UInt64)} AND default_branch != ''))"""
MAX_PATCH = 4000            # diffs are stored truncated to this length


def is_machine(login: Optional[str], account_type: Optional[str] = None) -> bool:
    """GitHub App / bot account type, a [bot] suffix, or a known automation account."""
    if account_type == 'Bot':
        return True
    low = (login or '').lower()
    return bool(low) and (low in MACHINE_LOGINS or any(p.search(low) for p in MACHINE_PATTERNS))


def readmes(ch: ClickHouse, ids: Iterable[int]) -> Dict[int, Optional[str]]:
    """repo_id -> README text at the reference time; None if the repository had no README."""
    out: Dict[int, Optional[str]] = {}
    for chunk in batches(sorted({int(i) for i in ids if i})):
        for r in ch.query("SELECT repo_id, status, content FROM repo_readmes WHERE repo_id IN {ids:Array(UInt64)}",
                          {'ids': chunk}):
            out[int(r['repo_id'])] = r['content'] if r['status'] == 'ok' else None
    return out


def core_developers(ch: ClickHouse, repo_ids: List[int]) -> Dict[int, List[str]]:
    out: Dict[int, List[str]] = {}
    for chunk in batches(sorted(set(repo_ids))):
        for r in ch.query("SELECT repo_id, developers FROM repo_core_developers WHERE repo_id IN {ids:Array(UInt64)}",
                          {'ids': chunk}):
            out[int(r['repo_id'])] = [d for d in r['developers'] if '<' not in d and not re.match(r'^user_\d+$', d)]
    return out


def lookup_history(ch: ClickHouse, names: List[str]) -> Dict[str, Tuple[int, str]]:
    """Repository names (case-insensitive) -> (repo_id, name); the most recently seen repository wins."""
    out: Dict[str, Tuple[int, str]] = {}
    for chunk in batches(sorted({n.lower() for n in names})):
        for r in ch.query(
                "SELECT repo_name_lc, argMax(repo_id, ls) AS repo_id, argMax(name, ls) AS repo_name FROM ("
                "  SELECT repo_name_lc, repo_id, max(last_seen) AS ls, anyLast(repo_name) AS name FROM repo_names"
                "  WHERE repo_name_lc IN {names:Array(String)} GROUP BY repo_name_lc, repo_id) GROUP BY repo_name_lc",
                {'names': chunk}):
            out[r['repo_name_lc']] = (int(r['repo_id']), r['repo_name'])
    return {n: out[n.lower()] for n in names if n.lower() in out}


def fill_ids(ch: ClickHouse, logins: Iterable[str]) -> Dict[str, int]:
    """Login -> account id seen in the event history."""
    out = {}
    for chunk in batches(sorted({l.lower() for l in logins if l})):
        for r in ch.query("SELECT actor_login_lc AS l, argMax(actor_id, ls) AS id FROM (SELECT actor_login_lc, actor_id, "
                          "max(last_seen) AS ls FROM actor_names WHERE actor_login_lc IN {l:Array(String)} AND actor_id != 0 "
                          "GROUP BY actor_login_lc, actor_id) GROUP BY l", {'l': chunk}):
            out[r['l']] = int(r['id'])
    return out


def known_emails(ch: ClickHouse, emails: Iterable[str]) -> Dict[str, dict]:
    """Commit e-mail -> resolved GitHub account."""
    out: Dict[str, dict] = {}
    for chunk in batches(sorted(set(emails))):
        for r in ch.query("SELECT email, user_id, login, method FROM email_accounts WHERE email IN {e:Array(String)}",
                          {'e': chunk}):
            out[r['email']] = r
    return out


def _commit_rows(ch: ClickHouse, table: str, columns: str, repo_id: int, shas: Sequence[str]) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for chunk in batches(sorted(set(shas))):
        for r in ch.query(f"SELECT sha, {columns} FROM {table} WHERE repo_id = {{r:UInt64}} AND sha IN {{s:Array(String)}}",
                          {'r': repo_id, 's': chunk}):
            out[r['sha']] = r
    return out


def commit_stats(ch: ClickHouse, repo_id: int, shas: Sequence[str]) -> Dict[str, Tuple[int, int]]:
    """sha -> (additions, deletions) for commits still available on GitHub."""
    rows = _commit_rows(ch, 'commit_stats', 'status, additions, deletions', repo_id, shas)
    return {s: (int(r['additions']), int(r['deletions'])) for s, r in rows.items() if r['status'] == 'ok'}


def commit_files(ch: ClickHouse, repo_id: int, shas: Sequence[str]) -> Dict[str, dict]:
    """sha -> {'status', 'files': [{'path', 'change', 'additions', 'deletions', 'binary', 'patch'}]}"""
    rows = _commit_rows(ch, 'commit_files', 'status, paths, changes, additions, deletions, binary, patches', repo_id, shas)
    return {s: {'status': r['status'],
                'files': [{'path': p, 'change': c, 'additions': int(a), 'deletions': int(d), 'binary': bool(b), 'patch': t}
                          for p, c, a, d, b, t in zip(r['paths'], r['changes'], r['additions'], r['deletions'],
                                                      r['binary'], r['patches'])]}
            for s, r in rows.items()}


def commit_meta(ch: ClickHouse, repo_id: int, shas: Sequence[str]) -> Dict[str, dict]:
    """sha -> commit time, signature verification, and the pull requests that introduced the commit."""
    rows = _commit_rows(ch, 'commit_meta', "status, toString(authored_at) AS authored_at, toString(committed_at) AS "
                        "committed_at, committer_login, signature_state, signature_valid, signed_by_github, pr_numbers, "
                        "pr_authors", repo_id, shas)
    for r in rows.values():
        for k in ('authored_at', 'committed_at'):
            r[k] = '' if r[k] in (None, '', '\\N') else r[k]
    return rows


def login_lookups(ch: ClickHouse, names: Iterable[str]) -> Dict[str, int]:
    """Lower-case login -> account id; 0 means the login does not exist on GitHub. Unchecked logins are absent."""
    out: Dict[str, int] = {}
    for chunk in batches(sorted({n.lower() for n in names if n})):
        for r in ch.query("SELECT login_lc, user_id FROM login_lookups WHERE login_lc IN {l:Array(String)}", {'l': chunk}):
            out[r['login_lc']] = int(r['user_id'])
    return out


def commit_search(ch: ClickHouse, shas: Iterable[str]) -> Dict[str, dict]:
    """sha -> {'total', 'repos': [[repo_id, full_name, is_fork]]} from GitHub's commit search."""
    out: Dict[str, dict] = {}
    for chunk in batches(sorted(set(shas))):
        for r in ch.query("SELECT sha, total, repo_ids, repo_names, repo_forks FROM commit_search WHERE sha IN {s:Array(String)}",
                          {'s': chunk}):
            out[r['sha']] = {'sha': r['sha'], 'total': int(r['total']),
                             'repos': [[int(i), n, bool(f)] for i, n, f in zip(r['repo_ids'], r['repo_names'], r['repo_forks'])]}
    return out


def commit_checks(ch: ClickHouse, items: Iterable[Tuple[str, str]]) -> Dict[Tuple[str, str], bool]:
    """[(sha, repository name)] -> {(sha, lower-case name): whether the repository contains the commit}"""
    want = {(s, r.lower()) for s, r in items}
    out: Dict[Tuple[str, str], bool] = {}
    for chunk in batches(sorted({r for _, r in want})):
        for r in ch.query("SELECT repo_lc, sha, found FROM repo_commit_checks WHERE repo_lc IN {r:Array(String)}", {'r': chunk}):
            if (r['sha'], r['repo_lc']) in want:
                out[(r['sha'], r['repo_lc'])] = bool(int(r['found']))
    return out
