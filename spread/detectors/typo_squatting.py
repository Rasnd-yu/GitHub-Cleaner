"""
Typo Squatting (TS): a copycat repository whose name imitates a popular repository and whose README copies it.

Targets come from a fixed table of popular repositories (reference/hot_repos_2026-05-01.jsonl: well-known rankings,
>= 1,000 stars at the reference time; GitHub template repositories excluded). A repository is flagged when, for a
target, (1) the names are identical, differ only in delimiters, or are one Damerau-Levenshtein edit apart (package
confusion patterns, Neupane et al. 2023); (2) the README (or the description when there is none) has similarity
>= similarity_threshold with the target's README; (3) the target has >= min_star_ratio times the stars and
>= min_fork_ratio times the forks; and (4) the repository was created after the target. Forks of the target,
repositories of well-known organizations and awesome lists are skipped.
"""

import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional

from rapidfuzz.distance import DamerauLevenshtein, Levenshtein

from spread.base import Detector, Result
from spread.data import ROOT, Repo, parse_ts
from spread.detectors.text_similarity import similarity
from spread.store import readmes

AWESOME_NAME = [re.compile(p) for p in (r'^awesome[-_]?', r'^awesome$', r'^awesome[a-z]')]
AWESOME_DESC = ('awesome list', 'awesome collection', 'awesome resources', 'curated list of awesome', 'awesome ',
                'list of awesome')


def is_awesome(name: str, description: str = '') -> bool:
    low = (name or '').strip().lower()
    if low and any(p.match(low) for p in AWESOME_NAME):
        return True
    desc = (description or '').lower()
    return bool(desc) and any(k in desc for k in AWESOME_DESC)


def name_similarity(a: str, b: str) -> float:
    """0.4 Levenshtein + 0.4 Damerau-Levenshtein + 0.2 SequenceMatcher (case-insensitive)."""
    a, b = (a or '').strip().lower(), (b or '').strip().lower()
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    n = max(len(a), len(b))
    lev = 1 - Levenshtein.distance(a, b) / n
    dam = 1 - DamerauLevenshtein.distance(a, b) / n
    return 0.4 * lev + 0.4 * dam + 0.2 * SequenceMatcher(None, a, b).ratio()


_DELIM = re.compile(r'[-_.]+')


def name_match(a: str, b: str, min_len: int = 4) -> Optional[str]:
    """Confusion type: identical / delimiter / typo (one Damerau-Levenshtein edit), or None."""
    a, b = (a or '').strip().lower(), (b or '').strip().lower()
    if not a or not b:
        return None
    if a == b:
        return 'identical'
    da, db = _DELIM.sub('', a), _DELIM.sub('', b)
    if da == db:
        return 'delimiter'
    if min(len(da), len(db)) >= min_len and DamerauLevenshtein.distance(da, db) == 1:
        return 'typo'
    return None


class NameIndex:
    """Name index of the popular repositories (exact key and deletion neighborhood); candidates are confirmed with
    name_match."""

    def __init__(self, entries: List[dict]):
        self.exact: Dict[str, List[dict]] = {}
        self.dels: Dict[str, List[dict]] = {}
        for e in entries:
            key = _DELIM.sub('', e['name'].lower())
            self.exact.setdefault(key, []).append(e)
            for d in self._deletions(key):
                self.dels.setdefault(d, []).append(e)

    @staticmethod
    def _deletions(key: str) -> set:
        return {key[:i] + key[i + 1:] for i in range(len(key))}

    def lookup(self, name: str) -> List[dict]:
        key = _DELIM.sub('', (name or '').lower())
        if not key:
            return []
        out = {id(e): e for e in self.exact.get(key, [])}
        for e in self.dels.get(key, []):
            out[id(e)] = e
        for d in self._deletions(key):
            for e in self.exact.get(d, []) + self.dels.get(d, []):
                out[id(e)] = e
        return list(out.values())


def load_hot_repos(path: Path) -> List[dict]:
    """Popular repositories listed in well-known rankings."""
    return [e for e in map(json.loads, open(path, encoding='utf-8')) if e.get('listed')]


class TypoSquatting(Detector):
    category = 'typo_squatting'

    def __init__(self, params, ctx):
        super().__init__(params, ctx)
        self.hot = load_hot_repos(ROOT / params['hot_repos_path'])
        self.index = NameIndex([e for e in self.hot if e.get('name') and e['stars'] >= 1000])
        self.famous_orgs = {o.lower() for o in params['famous_orgs']}
        self._templates: Dict[int, List[str]] = {}
        self._forks = {int(r['repo_id']): int(r['forks']) for r in self.ch.query("SELECT repo_id, forks FROM repo_forks_asof")}

    def skip_reason(self, repo: Repo) -> Optional[str]:
        if not repo.has_snapshot:
            return 'no repository metadata (stars / forks unknown)'
        if repo.owner.lower() in self.famous_orgs:
            return f'owned by the well-known organization {repo.owner}'
        if is_awesome(repo.name, repo.description):
            return 'awesome list'
        return None

    def candidates(self, repo: Repo) -> List[dict]:
        p = self.params
        out = []
        self._templates.pop(repo.id, None)
        for e in self.index.lookup(repo.name):
            if e['id'] == repo.id or e['owner'].lower() == repo.owner.lower():
                continue
            kind = name_match(repo.name, e['name'], p['min_typo_name_length'])
            if not kind or is_awesome(e['name'], e.get('description', '')):
                continue
            if e.get('is_template'):
                self._templates.setdefault(repo.id, []).append(e['full_name'])
                continue
            out.append({**e, 'name_match': kind, 'name_similarity': name_similarity(repo.name, e['name'])})
        out.sort(key=lambda c: (-c['stars'], c['id']))
        return out[:p['max_candidates']]

    def forks_asof(self, c: dict) -> int:
        """Forks of a target at the reference time (ranking snapshot, otherwise counted from fork creation dates)."""
        if c.get('forks_asof') is not None:
            return c['forks_asof']
        return self._forks.get(int(c['id']), c.get('forks_now') or 0)

    def _star_fork_ok(self, stars: int, forks: int, c_stars: int, c_forks: int) -> bool:
        p = self.params
        star_ok = c_stars >= 1000 if stars == 0 else c_stars >= stars * p['min_star_ratio']
        fork_ok = c_forks >= 1 if forks == 0 else c_forks >= forks * p['min_fork_ratio']
        return star_ok and fork_ok

    def detect(self, repo: Repo) -> Result:
        p = self.params
        reason = self.skip_reason(repo)
        if reason:
            return self.skip(reason)
        cands = self.candidates(repo)
        details = {'repository_stars': repo.stars, 'repository_forks': repo.forks, 'fork_parent': repo.parent_full_name,
                   'candidates': [{k: c[k] for k in ('full_name', 'stars', 'name_match', 'sources')} for c in cands]}
        skipped_tpl = self._templates.pop(repo.id, None)
        if skipped_tpl:
            details['skipped_template_targets'] = skipped_tpl
        if not cands:
            return self.no('no popular repository with a confusable name', details)
        texts = readmes(self.ch, [repo.id] + [c['id'] for c in cands])
        if repo.id not in texts:
            return self.missing('README not available', details)
        current = texts[repo.id] if texts[repo.id] is not None else repo.description
        if not current:
            return self.skip('no README and no description', details)
        evidences, compared = [], []
        for c in cands:
            if repo.is_fork and repo.parent_full_name.lower() in (c['full_name'].lower(), (c.get('full_name_now') or '').lower()):
                compared.append({'similar_repo': c['full_name'], 'skipped': 'fork of the target'})
                continue
            if c['id'] not in texts:
                compared.append({'similar_repo': c['full_name'], 'skipped': 'README not available'})
                continue
            other = texts[c['id']] if texts[c['id']] is not None else c.get('description')
            if not other:
                continue
            content_sim = similarity(current, other)
            c_forks = self.forks_asof(c)
            star_ratio, fork_ratio = c['stars'] / max(repo.stars, 1), c_forks / max(repo.forks, 1)
            target_created = parse_ts(c.get('created_at'))
            later = bool(repo.created_at and target_created and repo.created_at > target_created)
            row = {'similar_repo': c['full_name'], 'content_similarity': round(content_sim, 4),
                   'name_similarity': round(c['name_similarity'], 4), 'name_match': c['name_match'],
                   'current_stars': repo.stars, 'current_forks': repo.forks, 'similar_stars': c['stars'],
                   'similar_forks': c_forks, 'star_ratio': round(star_ratio, 2), 'fork_ratio': round(fork_ratio, 2),
                   'similar_created_at': c.get('created_at') or '', 'created_after_target': later}
            compared.append(row)
            if (content_sim >= p['similarity_threshold'] and self._star_fork_ok(repo.stars, repo.forks, c['stars'], c_forks)
                    and c['stars'] >= 1000 and later):
                evidences.append(row)
        details.update({'compared': compared, 'evidences': sorted(evidences, key=lambda e: -e['content_similarity'])})
        if evidences:
            best = details['evidences'][0]
            more = f' and {len(evidences) - 1} more' if len(evidences) > 1 else ''
            return self.yes(f"imitates {best['similar_repo']}{more} (README similarity {best['content_similarity']:.0%}, "
                            f"target stars {best['similar_stars']:,})", details)
        top = max((x for x in compared if 'content_similarity' in x), key=lambda x: x['content_similarity'], default=None)
        summary = f'{len(cands)} confusable popular repositories, none meets the copycat conditions'
        if top:
            summary += f" (highest README similarity {top['content_similarity']:.0%}, {top['similar_repo']})"
        return self.no(summary, details)
