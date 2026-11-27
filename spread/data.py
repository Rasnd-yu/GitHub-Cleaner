"""Repositories and accounts as stored in the dataset."""

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .db import ClickHouse, batches
from .store import core_developers, fill_ids

ROOT = Path(__file__).resolve().parents[1]


def parse_ts(value: Any) -> Optional[dt.datetime]:
    if not value:
        return None
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    text = str(value).replace('T', ' ').replace('Z', '')[:19]
    if text.startswith('1970-01-01'):
        return None
    return dt.datetime.strptime(text, '%Y-%m-%d %H:%M:%S').replace(tzinfo=dt.timezone.utc)


def db_time(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


@dataclass
class Repo:
    id: int
    full_name: str
    source: str = ''
    owner: str = ''
    name: str = ''
    owner_type: str = ''
    description: str = ''
    topics: List[str] = field(default_factory=list)
    language: str = ''
    stars: Optional[int] = None
    forks: Optional[int] = None
    created_at: Optional[dt.datetime] = None
    is_fork: bool = False
    parent_full_name: str = ''
    default_branch: str = ''
    has_snapshot: bool = False
    core_developers: List[str] = field(default_factory=list)

    @property
    def html_url(self) -> str:
        return f'https://github.com/{self.full_name}'


SNAPSHOT_COLUMNS = ("repo_id, full_name, owner_login, owner_type, description, topics, primary_language, stargazers, forks, "
                    "toString(created_at) AS created, is_fork, parent_full_name, default_branch")


def load_repos(ch: ClickHouse, entries: List[Dict[str, Any]]) -> List[Repo]:
    """[{"id", "full_name", "source"}] -> [Repo] in input order (metadata as of the reference time)."""
    ids = sorted({int(e['id']) for e in entries if e.get('id')})
    snaps: Dict[int, Dict[str, Any]] = {}
    for chunk in batches(ids):
        for r in ch.query(f"SELECT {SNAPSHOT_COLUMNS} FROM repo_snapshots WHERE repo_id IN {{ids:Array(UInt64)}}",
                          {'ids': chunk}):
            snaps[int(r['repo_id'])] = r
    devs = core_developers(ch, ids)
    out = []
    for e in entries:
        if not e.get('id'):
            continue
        rid = int(e['id'])
        s = snaps.get(rid)
        repo = Repo(id=rid, full_name=str(e.get('full_name') or ''), source=str(e.get('source') or ''),
                    core_developers=devs.get(rid, []))
        if s:
            repo.full_name = s['full_name'] or repo.full_name
            repo.owner_type, repo.description = s['owner_type'], s['description'] or ''
            repo.topics, repo.language = list(s['topics'] or []), s['primary_language'] or ''
            repo.stars, repo.forks = int(s['stargazers']), int(s['forks'])
            repo.created_at = parse_ts(s['created'])
            repo.is_fork, repo.parent_full_name = bool(s['is_fork']), s['parent_full_name'] or ''
            repo.default_branch, repo.has_snapshot = s['default_branch'] or '', True
        repo.owner, _, repo.name = repo.full_name.partition('/')
        if s and s['owner_login']:
            repo.owner = s['owner_login']
        out.append(repo)
    return out


def user_ids(ch: ClickHouse, logins: Iterable[str]) -> Dict[str, int]:
    """Lower-case login -> account id (event history first, then profiles)."""
    logins = sorted({l.lower() for l in logins if l})
    out = fill_ids(ch, logins)
    for chunk in batches([l for l in logins if l not in out]):
        for r in ch.query("SELECT lower(login) AS l, user_id AS id FROM user_snapshots "
                          "WHERE lower(login) IN {l:Array(String)} AND user_id > 0", {'l': chunk}):
            out[r['l']] = int(r['id'])
    return out


@dataclass
class Account:
    login: str
    user_id: int = 0
    status: str = 'none'            # profile: ok / not_found / none (not in the dataset)
    name: str = ''
    email: str = ''
    bio: str = ''
    blog: str = ''
    twitter: str = ''
    followers: Optional[int] = None
    public_repos: Optional[int] = None
    repos_listed: bool = False      # the list of owned repositories is available
    stars_total: Optional[int] = None


def accounts(ch: ClickHouse, logins: Iterable[str]) -> Dict[str, Account]:
    """Lower-case login -> Account (profile and the star total of owned repositories)."""
    logins = sorted({l.lower() for l in logins if l})
    ids = user_ids(ch, logins)
    out = {l: Account(login=l, user_id=ids.get(l, 0)) for l in logins}
    by_id = {v: l for l, v in ids.items()}
    for chunk in batches(sorted({v for v in ids.values() if v})):
        for r in ch.query("SELECT user_id, status, name, JSONExtractString(raw, 'email') AS email, "
                          "JSONExtractString(raw, 'bio') AS bio, JSONExtractString(raw, 'blog') AS blog, "
                          "JSONExtractString(raw, 'twitter_username') AS twitter, followers, public_repos, repos_listed "
                          "FROM user_snapshots WHERE user_id IN {ids:Array(UInt64)}", {'ids': chunk}):
            a = out[by_id[int(r['user_id'])]]
            a.status, a.name, a.email = r['status'], r['name'] or '', r['email'] or ''
            a.bio, a.blog, a.twitter = r['bio'] or '', r['blog'] or '', r['twitter'] or ''
            a.followers, a.public_repos = int(r['followers']), int(r['public_repos'])
            if int(r['repos_listed']):
                a.repos_listed, a.stars_total = True, 0
        for r in ch.query("SELECT user_id, sum(stars) AS stars FROM user_repos WHERE user_id IN {ids:Array(UInt64)} "
                          "GROUP BY user_id", {'ids': chunk}):
            a = out[by_id[int(r['user_id'])]]
            a.repos_listed, a.stars_total = True, int(r['stars'])
    return out


def owned_repos(ch: ClickHouse, user_id: int, limit: int = 5) -> List[Dict[str, Any]]:
    """Repositories owned by an account, most recently pushed first."""
    return ch.query("SELECT repo_id, full_name, stars FROM user_repos WHERE user_id = {u:UInt64} "
                    "ORDER BY pushed_at DESC LIMIT {n:UInt32}", {'u': user_id, 'n': limit})


def repos_by_owner(ch: ClickHouse, owner: str, limit: int = 5) -> List[Dict[str, Any]]:
    """Repositories named owner/* in the event history, most recently seen first."""
    return ch.query(
        "SELECT repo_id, argMax(repo_name, ls) AS full_name FROM (SELECT repo_id, anyLast(repo_name) AS repo_name, "
        "max(last_seen) AS ls FROM repo_names WHERE startsWith(repo_name_lc, {p:String}) GROUP BY repo_name_lc, repo_id) "
        "GROUP BY repo_id ORDER BY max(ls) DESC LIMIT {n:UInt32}", {'p': owner.lower() + '/', 'n': limit})
