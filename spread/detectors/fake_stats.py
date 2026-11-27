"""
Fake Stats (FK): a core developer's profile README inflates the developer's statistics.

A repository is flagged when any of its core developers shows, in the profile README (owner/owner, otherwise a recently
pushed owned repository named like profile / home / readme; README at the reference time):
1. inflated stars (fake_user_stars): the largest claimed star count (text, stats cards, project lists) exceeds
   star_discrepancy_threshold times the actual stars, i.e. the stars of owned repositories plus those of projects the
   developer took part in (pushes, pull requests, releases, or core developer); or
2. someone else's statistics card (others_stats_abuse): a personal stats card (github-readme-stats, streak-stats,
   profile-trophy, profile-summary-cards, activity-graph, contributor-stats, pixel-profile, star badges) shows an
   account that is not the developer, and the account is not a former login, not a non-existent / empty / organization
   / placeholder account, not a card service or template author (reference/fk_template_accounts.json), and not
   plausibly the developer's alternate account (same e-mail, website or Twitter, profile pointing to the developer,
   matching names). Alternate accounts are recorded as `possible_same_person_accounts` and are not abuse.
Pin cards only count when they present someone else's repository as the developer's own.
"""

import datetime as dt
import logging
import re
import time
import html
import json
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from spread.base import Detector, Result
from spread.data import ROOT, Account, Repo, accounts, owned_repos, repos_by_owner
from spread.store import login_lookups, lookup_history, readmes

logger = logging.getLogger(__name__)

ABUSE_TYPES = ('fake_user_stars', 'others_stats_abuse')

GITHUB_LOGIN = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$')
PLACEHOLDER = re.compile(r'your|username|usuario|user-?name|github-?user', re.I)
CARD_SERVICES = (('github-profile-trophy', 'trophy'), ('profile-summary-cards', 'summary'),
                 ('readme-activity-graph', 'activity'), ('contributor-stats', 'contrib'),
                 ('git-stats-readme', 'stats'), ('pixel-profile', 'stats'))
STAR_BADGE_HOSTS = ('shields.io', 'badgen.net', 'custom-icon-badges')
LINKED_IMG = re.compile(r'\[!\[[^\]]*\]\(\s*<?([^)\s>]+)>?[^)]*\)\]\(\s*<?([^)\s>]+)')
ANCHOR_IMG = re.compile(r'<a\b[^>]*?href\s*=\s*["\']([^"\']+)["\'][^>]*>(?:(?!</a>).){0,600}?<img\b[^>]*?src\s*=\s*["\']([^"\']+)["\']',
                        re.I | re.S)
MD_IMG = re.compile(r'!\[[^\]]*\]\(\s*<?([^)\s>]+)')
HTML_IMG = re.compile(r'<img\b[^>]*?src\s*=\s*["\']?([^"\'\s>]+)', re.I)
REPO_LINK = re.compile(r'github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100})', re.I)
NOT_OWNER = {'orgs', 'sponsors', 'settings', 'topics', 'features', 'marketplace', 'apps', 'users', 'search', 'about',
             'pricing', 'login', 'join', 'collections', 'trending', 'explore', 'readme', 'site', 'contact', 'notifications'}
PARTICIPATION = ('PushEvent', 'PullRequestEvent', 'ReleaseEvent')
TEMPLATES_PATH = ROOT / 'reference' / 'fk_template_accounts.json'

def card_of(url: str) -> Optional[dict]:
    """URL of a stats card / pin card -> {'kind', 'user', 'repo'}, or None (recognized by service, incl. self-hosted)."""
    try:
        u = urllib.parse.urlparse(html.unescape(url.strip()))
    except ValueError:
        return None
    host, path = u.netloc.lower(), u.path.lower()
    if host == 'camo.githubusercontent.com':
        try:
            return card_of(bytes.fromhex(u.path.rstrip('/').rsplit('/', 1)[-1]).decode('utf-8'))
        except ValueError:
            return None
    q = {k.lower(): v for k, v in urllib.parse.parse_qs(u.query).items()}

    def param(*names):
        for n in names:
            if q.get(n) and q[n][0].strip():
                return q[n][0].strip()
        return None

    if 'readme-stats' in host or 'readme-stats' in path:
        if '/pin' in path:
            return {'kind': 'pin', 'user': param('username', 'user'), 'repo': param('repo')}
        if '/gist' in path or '/wakatime' in path:
            return None
        return {'kind': 'top-langs' if 'top-langs' in path else 'stats', 'user': param('username', 'user', 'login'), 'repo': None}
    if 'streak-stats' in host or 'streak-stats' in path:
        return {'kind': 'streak', 'user': param('user', 'username'), 'repo': None}
    for key, kind in CARD_SERVICES:
        if key in host or key in path:
            return {'kind': kind, 'user': param('username', 'user', 'login'), 'repo': None}
    if any(h in host for h in STAR_BADGE_HOSTS):
        m = re.match(r'^/(?:badge/)?github/stars/([^/?#]+)/?$', u.path)
        if m:
            return {'kind': 'stars-badge', 'user': urllib.parse.unquote(m.group(1)), 'repo': None}
    return None

def extract_cards(text: str) -> List[dict]:
    """Cards in a README: [{'kind', 'user', 'repo', 'link' (enclosing link or ''), 'url'}]"""
    out, seen = [], set()

    def add(img: str, link: str) -> None:
        img = img.strip()
        if img in seen:
            return
        c = card_of(img)
        if c and c.get('user'):
            seen.add(img)
            user = c['user'].strip()
            m = re.match(r'[A-Za-z0-9-]+', user)
            if m and re.fullmatch(r'[\\"\'`]*', user[m.end():]):
                user = m.group(0)
            repo = c.get('repo')
            if repo:
                m = re.match(r'[A-Za-z0-9._-]+', repo.strip())
                repo = m.group(0) if m else repo
            out.append({**c, 'user': user, 'repo': repo, 'link': (link or '').strip(), 'url': img})

    for m in LINKED_IMG.finditer(text):
        add(m.group(1), m.group(2))
    for m in ANCHOR_IMG.finditer(text):
        add(m.group(2), m.group(1))
    for rx in (MD_IMG, HTML_IMG):
        for m in rx.finditer(text):
            add(m.group(1), '')
    return out

def valid_login(name: str) -> bool:
    return bool(GITHUB_LOGIN.match(name or '')) and not PLACEHOLDER.search(name)

def _letters(text: str) -> str:
    """Letters only."""
    return re.sub(r'[^a-z]', '', (text or '').lower())

def _edit(a: str, b: str, cap: int = 3) -> int:
    """Edit distance (cap + 1 when larger than cap)."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]

def names_match(card: str, names: List[str]) -> Optional[str]:
    """The card account matches one of the developer's names (login, display name): equal letters, one extra letter,
    or a one- or two-character typo."""
    c = _letters(card)
    c_raw = re.sub(r'[^a-z0-9]', '', card.lower())
    if len(c) < 3:
        return None
    for name in names:
        n, n_raw = _letters(name), re.sub(r'[^a-z0-9]', '', (name or '').lower())
        if len(n) < 3:
            continue
        if c == n:
            return f'{card} and {name} differ only in digits or separators'
        short, long_ = sorted((c, n), key=len)
        if len(long_) - len(short) == 1 and (long_.startswith(short) or long_.endswith(short)):
            return f'{card} and {name} differ by one letter'
        a, b = c_raw, n_raw
        lim = 2 if min(len(a), len(b)) >= 8 else 1 if min(len(a), len(b)) >= 5 else 0
        if lim and _edit(a, b, lim) <= lim:
            return f'{card} and {name} differ by {_edit(a, b, lim)} characters (typo)'
    return None

def load_templates() -> Dict[str, str]:
    try:
        data = json.loads(TEMPLATES_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return {k.lower(): v for k, v in (data.get('accounts') or {}).items()}

class FakeStatsCore:
    """Text parsing and decision; data access methods are at the end of the class."""

    def _compile_patterns(self):


        self.user_star_patterns = [
            r'(?:my|total|github)\s+(?:stars?|⭐)\s*[:\-]?\s*(\d+[,.]?\d*[kKmM]?)',
            r'(\d+[,.]?\d*[kKmM]?)\s+(?:stars?|⭐)\s+(?:on|across|in)\s+github',
            r'github\s+stars?\s*[:\-]?\s*(\d+[,.]?\d*[kKmM]?)',
            r'total\s+stars?\s*[:\-]?\s*(\d+[,.]?\d*[kKmM]?)',
            r'⭐\s*(\d+[,.]?\d*[kKmM]?)\+?\s*(?:stars?)?',
            r'🌟\s*(\d+[,.]?\d*[kKmM]?)\+?\s*(?:stars?)?',
            r'stars?\s*[:\-]?\s*(\d+[,.]?\d*[kKmM]?)\+?',
            r'(?:i\s+have|i\'ve\s+got|i\s+got)\s+(\d+[,.]?\d*[kKmM]?)\s+stars?',
        ]

        self.stats_url_patterns = [

            r'https?://github-readme-stats\.vercel\.app/api/?\?[^"\'\)\s>]*',
            r'https?://github-readme-stats\.vercel\.app/?\?[^"\'\)\s>]*',
            r'https?://github-readme-stats\.git\.app/api/?\?[^"\'\)\s>]*',
            r'https?://api\.github-readme-stats\.vercel\.app/?\?[^"\'\)\s>]*',
            r'https?://git-stats-readme\.vercel\.app/?\?[^"\'\)\s>]*',

            r'!\[.*?\]\((https?://github-readme-stats\.vercel\.app[^\)]+)\)',
            r'!\[.*?\]\((https?://github-readme-stats\.git\.app[^\)]+)\)',
            r'!\[.*?\]\((https?://api\.github-readme-stats\.vercel\.app[^\)]+)\)',

            r'<img[^>]+src=["\'](https?://github-readme-stats\.vercel\.app[^"\']+)["\'][^>]*>',
        ]

        self.stats_card_indicators = [
            'github-readme-stats',
            'stats',
            'top-langs',
            'wakatime',
            'streak-stats'
        ]

        self.compiled_user_star_patterns = [re.compile(pattern, re.IGNORECASE)
                                            for pattern in self.user_star_patterns]
        self.compiled_stats_patterns = [re.compile(pattern, re.IGNORECASE)
                                        for pattern in self.stats_url_patterns]

        self.profile_repo_keywords = [
            'profile', 'home', 'homepage', 'personal', 'readme'
        ]

    def _filter_valid_developers(self, developers: List[str]) -> List[str]:
        """Drop bots, user_N placeholders and test accounts."""
        filtered_developers = []

        bot_patterns = [
            r'(?i)^bot[-_]?\d*$',  # bot, bot1, bot_2
            r'(?i)^.*bot$',  # xxxbot
            r'(?i)^github-?actions?$',  # github-actions, githubactions
            r'(?i)^dependabot.*$',  # dependabot
            r'(?i)^renovate.*$',  # renovate
            r'(?i)^snyk-?bot$',  # snyk-bot
            r'(?i)^codecov.*$',  # codecov
            r'(?i)^coveralls.*$',  # coveralls
            r'(?i)^greenkeeper.*$',  # greenkeeper
            r'(?i)^travis-?ci$',  # travis-ci
            r'(?i)^circle-?ci$',  # circle-ci
            r'(?i)^semantic-release.*$',  # semantic-release
            r'(?i)^pre-commit-?ci$',  # pre-commit-ci
            r'(?i)^cla-?assistant$',  # cla-assistant
            r'(?i)^imgbot$',  # imgbot
            r'(?i)^stale$',  # stale bot
            r'(?i)^lock-?bot$',  # lock-bot
            r'(?i)^welcome-?bot$',  # welcome-bot
            r'(?i)^issue-?label-?bot$',  # issue-label-bot
            r'(?i)^mergify$',  # mergify
            r'(?i)^kodiak$',  # kodiak
            r'(?i)^bors-?.*$',  # bors
        ]

        user_number_pattern = re.compile(r'^user[-_]?\d+$', re.IGNORECASE)

        test_patterns = [
            r'(?i)^test.*$',  # test, test_user
            r'(?i)^demo.*$',  # demo, demo_user
            r'(?i)^example.*$',  # example
            r'(?i)^sample.*$',  # sample
            r'^placeholder$',  # placeholder
            r'^anonymous$',  # anonymous
            r'^unknown$',  # unknown
        ]

        for developer in developers:
            skip = False
            developer_lower = developer.lower()

            for pattern in bot_patterns:
                if re.match(pattern, developer_lower):
                    skip = True
                    break

            if skip:
                continue

            if user_number_pattern.match(developer_lower):
                continue

            for pattern in test_patterns:
                if re.match(pattern, developer_lower):
                    skip = True
                    break

            if skip:
                continue

            filtered_developers.append(developer)

        return filtered_developers

    def detect_user_abuse(self, username: str) -> Tuple[bool, List[Dict]]:
        """(is_abuse, evidences) of one developer."""
        evidences = []

        try:

            profile_repo = self._find_profile_repository(username)
            if not profile_repo:
                return False, []

            readme_content = self._get_readme_content(profile_repo['full_name'])
            if not readme_content:
                return False, []

            star_evidence = self._detect_fake_stars(username, readme_content)
            if star_evidence:
                evidences.extend(star_evidence)

            others_stats_evidence = self._detect_others_stats(username, readme_content)
            if others_stats_evidence:
                evidences.extend(others_stats_evidence)

            return len(evidences) > 0, evidences

        except Exception as e:
            logger.error(f"fake_stats {username}: {e}")
            return False, []

    def _detect_fake_stars(self, username: str, readme_content: str) -> List[Dict]:
        """Inflated star claims."""
        evidences = []

        star_claims = self._extract_user_star_numbers(readme_content, username)

        if star_claims:

            own_stars, _ = self._get_user_actual_stats(username)
            project_stars, projects = self._associated_projects(username, readme_content)
            actual_stars = own_stars + project_stars

            max_claimed = max([count for _, count in star_claims])
            discrepancy_threshold = self.config.get('star_discrepancy_threshold', 5)

            if max_claimed > actual_stars * discrepancy_threshold:
                evidence = {
                    'type': 'fake_user_stars',
                    'claimed_stars': max_claimed,
                    'actual_stars': actual_stars,
                    'discrepancy_ratio': round(max_claimed / max(actual_stars, 1), 2),
                    'own_stars': own_stars,
                    'project_stars': project_stars,
                    'projects': projects[:10],
                    'details': f"claims {max_claimed:,} stars but has {actual_stars:,} (own {own_stars:,}, projects {project_stars:,})",
                    'all_claims': [{'source': source, 'count': count}
                                   for source, count in star_claims[:5]]
                }
                evidences.append(evidence)

        return evidences

    def _extract_user_star_numbers(self, text: str, username: str = None) -> List[Tuple[str, int]]:
        """Star counts claimed in the text."""
        found_stars = []

        text_stars = self._extract_stars_from_text(text)
        found_stars.extend(text_stars)

        if username:
            badge_stars = self._extract_personal_stars_from_badges(text, username)
            found_stars.extend(badge_stars)

        stats_stars = self._extract_stars_from_stats_cards(text)
        found_stars.extend(stats_stars)

        project_stars = self._extract_stars_from_project_list(text)
        found_stars.extend(project_stars)

        unique_stars = []
        seen_counts = set()
        seen_texts = set()

        for source_text, count in found_stars:
            if count not in seen_counts and source_text not in seen_texts:
                unique_stars.append((source_text, count))
                seen_counts.add(count)
                seen_texts.add(source_text)

        unique_stars.sort(key=lambda x: x[1], reverse=True)
        return unique_stars

    def _extract_stars_from_text(self, text: str) -> List[Tuple[str, int]]:

        found_stars = []

        star_context_patterns = [
            r'(?:^|\s)(?:my|total|github)\s+(?:stars?|⭐)\s*[:\-]?\s*(\d+[,.]?\d*[kKmM]?)(?:\s|$|\.)',
            r'(?:^|\s)(\d+[,.]?\d*[kKmM]?)\s+(?:stars?|⭐)\s+(?:on|across|in)\s+github(?:\s|$|\.)',
            r'(?:^|\s)github\s+stars?\s*[:\-]?\s*(\d+[,.]?\d*[kKmM]?)(?:\s|$|\.)',
            r'(?:^|\s)total\s+stars?\s*[:\-]?\s*(\d+[,.]?\d*[kKmM]?)(?:\s|$|\.)',
            r'(?:^|\s)⭐\s*(\d+[,.]?\d*[kKmM]?)\+?\s*(?:stars?)?(?:\s|$|\.)',
            r'(?:^|\s)🌟\s*(\d+[,.]?\d*[kKmM]?)\+?\s*(?:stars?)?(?:\s|$|\.)',
            r'(?:^|\s)i\s+have\s+(\d+[,.]?\d*[kKmM]?)\s+stars?(?:\s|$|\.)',
            r'i\'ve\s+got\s+(\d+[,.]?\d*[kKmM]?)\s+stars?',
            r'i\s+got\s+(\d+[,.]?\d*[kKmM]?)\s+stars?',
            r'with\s+(\d+[,.]?\d*[kKmM]?)\s+stars?',
            r'received\s+(\d+[,.]?\d*[kKmM]?)\s+stars?',
            r'accumulated\s+(\d+[,.]?\d*[kKmM]?)\s+stars?',
        ]

        for pattern in star_context_patterns:
            matches = re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE)
            for match in matches:
                star_text = match.group(1)
                if self._is_likely_not_star_count(star_text, match.group(0)):
                    continue
                star_count = self._parse_star_count(star_text)
                if star_count >= self.config.get('min_fake_stars', 100) and star_count < 10000000:
                    found_stars.append((f"text:{star_text}", star_count))

        return found_stars

    def _extract_personal_stars_from_badges(self, text: str, username: str) -> List[Tuple[str, int]]:
        """Total stars of the author from profile badges."""
        found_stars = []

        badge_patterns = [
            r'!\[[^\]]*\]\(https?://img\.shields\.io/github/stars/([^/?]+)(?:\?[^\)]*)?\)',
            r'https?://img\.shields\.io/github/stars/([^/?]+)(?:\?[^\)\s]*)',
            r'github/stars/([^/?\s"\')]+)',
            r'\[!\[[^\]]*\]\([^\)]+\)\]\(https?://img\.shields\.io/github/stars/([^/?]+)',
            r'<img[^>]+src=["\']https?://img\.shields\.io/github/stars/([^/?]+)',
            r'https?://badgen\.net/github/stars/([^/?]+)',
            r'https?://github-readme-stats\.vercel\.app/api/?\?username=([^&]+)',
        ]

        for pattern in badge_patterns:
            matches = re.finditer(pattern, text, re.IGNORECASE)
            for match in matches:
                badge_username = match.group(1)
                if badge_username.lower() == username.lower():
                    stars = self._get_user_total_stars_from_api(username)
                    if stars and stars > 0:
                        found_stars.append((f"badge:{badge_username}", stars))

        return found_stars

    def _extract_stars_from_stats_cards(self, text: str) -> List[Tuple[str, int]]:
        """Star counts shown in stats cards."""
        found_stars = []

        stats_patterns = [
            r'(?:total|all-time|累计)\s+stars?[:\s]*(\d+[,.]?\d*[kKmM]?)',
            r'stars?[:\s]+(\d+[,.]?\d*[kKmM]?)(?:\s|$)',
            r'\|[^|]*stars?[^|]*\|[^|]*(\d+[,.]?\d*[kKmM]?)[^|]*\|',
            r'(\d+[,.]?\d*[kKmM]?)\s+(?:total\s+)?stars?',
        ]

        for pattern in stats_patterns:
            matches = re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE)
            for match in matches:
                star_text = match.group(1)
                if self._is_in_code_block(text, match.start()):
                    continue
                star_count = self._parse_star_count(star_text)
                if star_count >= self.config.get('min_fake_stars', 100):
                    context = text[max(0, match.start() - 30):min(len(text), match.end() + 30)]
                    if 'total' in context.lower() or 'stars' in context.lower():
                        found_stars.append((f"stats:{star_text}", star_count))

        return found_stars

    def _extract_stars_from_project_list(self, text: str) -> List[Tuple[str, int]]:
        """Star counts in project lists."""
        found_stars = []

        project_patterns = [
            r'([A-Za-z\-]+(?:\s+[A-Za-z\-]+)*)\s+[🟢🔴🟣🟡]\s*(\d+\.?\d*[kKmM]?)\s+[⬇️⬆️]\s*\d+\.?\d*[kKmM]?',
            r'([A-Za-z\-]+(?:\s+[A-Za-z\-]+)*)\s+[🟢🔴🟣🟡]\s*(\d+\.?\d*[kKmM]?)(?:\s|$)',
            r'([A-Za-z\-]+(?:\s+[A-Za-z\-]+)*)\s+⭐\s*(\d+\.?\d*[kKmM]?)',
        ]

        for pattern in project_patterns:
            matches = re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE)
            for match in matches:
                star_text = match.group(2)
                if self._is_in_code_block(text, match.start()):
                    continue
                star_count = self._parse_star_count(star_text)
                if star_count >= self.config.get('min_fake_stars', 100):
                    found_stars.append((f"project:{star_text}", star_count))

        return found_stars

    def _is_in_code_block(self, text: str, position: int) -> bool:

        before_text = text[:position]
        backticks = before_text.count('```')
        return backticks % 2 == 1

    def _is_likely_not_star_count(self, number_text: str, full_match: str) -> bool:

        number_text = number_text.lower()

        if number_text.isdigit() and len(number_text) == 4:
            year = int(number_text)
            if 1900 <= year <= 2099:
                year_context = ['copyright', '©', 'update', 'updated', 'since', 'as of', '©']
                if any(word in full_match.lower() for word in year_context):
                    return True
                if len(full_match.strip()) <= 10:
                    return True

        if '.' in number_text and number_text.replace('.', '').isdigit():
            version_parts = number_text.split('.')
            if len(version_parts) <= 3 and all(len(part) <= 3 for part in version_parts):
                return True

        common_non_star = ['2020', '2021', '2022', '2023', '2024', '2025', '2026']
        if number_text in common_non_star:
            return True

        try:
            num = float(number_text.replace('k', '').replace('m', ''))
            if num < 10 and 'star' not in full_match.lower():
                return True
        except ValueError:
            pass

        return False

    def _remove_comments(self, content: str) -> str:
        """Remove <!-- --> comments."""
        return re.sub(r'<!--.*?-->', '', content, flags=re.DOTALL)

    def _parse_star_count(self, star_text: str) -> int:

        star_text = star_text.lower().replace(',', '').strip()

        if len(star_text) > 15:
            return 0

        multiplier = 1
        if 'k' in star_text:
            multiplier = 1000
            star_text = star_text.replace('k', '')
        elif 'm' in star_text:
            multiplier = 1000000
            star_text = star_text.replace('m', '')

        try:
            number = float(star_text)
            if number * multiplier > 10000000:
                return 0
            return int(number * multiplier)
        except ValueError:
            return 0

    def cards(self, text: str) -> List[dict]:
        return extract_cards(self._remove_comments(text or ''))

    def _login_lookup(self, login: str) -> Optional[Tuple[int, str]]:
        key = login.lower()
        if key not in self._lookups:
            self._lookups.update({k: (v, '') for k, v in login_lookups(self.ch, [key]).items()})
        return self._lookups.get(key)

    def _account_type(self, user_id: int) -> str:
        if not user_id:
            return ''
        if user_id not in self._types:
            r = self.ch.query("SELECT argMax(if(JSONHas(raw, 'type'), JSONExtractString(raw, 'type'), "
                              "JSONExtractString(raw, '__typename')), fetched_at) AS t FROM user_snapshots "
                              "WHERE user_id = {u:UInt64}", {'u': user_id})
            self._types[user_id] = (r[0]['t'] if r else '') or ''
        return self._types[user_id]

    def _same_person(self, username: str, other: str, readme: str) -> Tuple[bool, str]:
        """Alternate account of the developer: linked accounts, the name used in the README, or a shared e-mail."""
        linked, ev = self._check_linked_accounts(username, other)
        if linked:
            return True, ev
        declared = [m.group(1).strip() for m in re.finditer(
            r'(?:my\s+name\s+is|i\s*am|i\'m)\s+([A-Z][\w\- ]{2,40}?)(?:[\.,!\n]|$)', readme or '')][:3]
        hit = names_match(other, declared) if declared else None
        if hit:
            return True, f'name used in the README: {hit}'
        return self._check_email_association(username, other)

    def _card_relation(self, username: str, other: str, readme: str) -> Tuple[str, str]:
        """Relation between the card account and the developer: self / template / invalid / not_found / unknown /
        empty / organization / same_person / other."""
        if other.lower() == username.lower():
            return 'self', ''
        if other.lower() in self.templates:
            return 'template', self.templates[other.lower()]
        if not valid_login(other):
            return 'invalid', f'{other} is not a valid GitHub login (placeholder or a name)'
        a, b = self.account(username), self.account(other)
        if a.user_id and b.user_id and a.user_id == b.user_id:
            return 'self', f'{other} is a former login of {username}'
        if not b.user_id:
            hit = self._login_lookup(other)
            if hit is not None and hit[0] == 0:
                return 'not_found', f'{other} does not exist on GitHub'
            self._gap(f'no profile of {other}')
            return 'unknown', ''
        if b.status == 'not_found':
            return 'not_found', f'{other} no longer exists'
        if b.status == 'none':
            self._gap(f'no profile of {other}')
            return 'unknown', ''
        if self._account_type(b.user_id) == 'Organization':
            return 'organization', f'{other} is an organization'
        if not b.public_repos:
            return 'empty', f'{other} has no public repositories'
        same, ev = self._same_person(username, other, readme)
        if same:
            return 'same_person', ev
        return 'other', f'{other} ({b.name or "no display name"}, {b.public_repos} public repositories, {b.followers} followers)'

    def _participated(self, username: str, full_name: str) -> bool:
        """The developer pushed, opened a PR or published a release in the repository, or is a core developer."""
        hit = lookup_history(self.ch, [full_name]).get(full_name)
        if not hit:
            return False
        acc = self.account(username)
        cond = 'actor_id = {u:UInt64}' if acc.user_id else 'lower(actor_login) = {l:String}'
        if self.ch.query(f"SELECT count() AS n FROM events WHERE repo_id = {{r:UInt64}} AND {cond} AND event_type IN {{t:Array(String)}} "
                         f"AND created_at < {{now:DateTime}}", {'r': hit[0], 'u': acc.user_id, 'l': username.lower(),
                                                               't': list(PARTICIPATION),
                                                               'now': self.now.strftime('%Y-%m-%d %H:%M:%S')})[0]['n']:
            return True
        r = self.ch.query("SELECT argMax(developers, fetched_at) AS d FROM repo_core_developers WHERE repo_id = {r:UInt64}",
                          {'r': hit[0]})
        return bool(r) and username.lower() in {x.lower() for x in r[0]['d'] or []}

    def _detect_others_stats(self, username: str, readme: str) -> List[Dict]:
        used, same, seen = [], [], set()
        own_link = re.compile(rf'github\.com/{re.escape(username.lower())}/', re.I)
        for c in self.cards(readme):
            user = c['user']
            if c['kind'] == 'pin':

                if (user.lower() != username.lower() and user.lower() not in self.templates and own_link.search(c['link'])
                        and not self._participated(username, f"{user}/{c['repo']}")):
                    key = ('pin', user.lower(), (c['repo'] or '').lower())
                    if key not in seen:
                        seen.add(key)
                        used.append({'username': user, 'card': 'pin', 'details':
                                     f"pin card of {user}/{c['repo']} links to {c['link']}"})
                continue
            if user.lower() in seen:
                continue
            seen.add(user.lower())
            rel, ev = self._card_relation(username, user, readme)
            if rel == 'other':
                used.append({'username': user, 'card': c['kind'], 'details': ev})
            elif rel == 'same_person':
                same.append({'username': user, 'evidence': ev})
        out = []
        if same:
            out.append({'type': 'possible_same_person_accounts', 'username': username, 'related_accounts': same,
                        'details': f"possibly alternate accounts: {', '.join(u['username'] for u in same)}"})
        if used:
            out.append({'type': 'others_stats_abuse', 'username': username, 'stats_users_used': used,
                        'details': f"shows stats cards of other accounts: {', '.join(u['username'] for u in used)}"})
        return out

    def _core_repos_named(self, username: str, readme: str) -> Dict[int, str]:
        """Repositories of others named in the README of which the developer is a core developer: {repo_id: name}"""
        rows = self.ch.query("SELECT repo_id, argMax(developers, fetched_at) AS d FROM repo_core_developers "
                             "GROUP BY repo_id HAVING has(arrayMap(x -> lower(x), d), {l:String})", {'l': username.lower()})
        ids = [int(r['repo_id']) for r in rows]
        if not ids:
            return {}
        names = {int(r['repo_id']): r['n'] for r in self.ch.query(
            "SELECT repo_id, argMax(full_name, fetched_at) AS n FROM repo_snapshots WHERE repo_id IN {i:Array(UInt64)} "
            "GROUP BY repo_id", {'i': ids})}
        text = (readme or '').lower()
        out = {}
        for rid, full in names.items():
            owner, name = full.split('/', 1)
            if owner.lower() == username.lower() or len(name) < 4:
                continue
            if re.search(rf'(?<![\w-]){re.escape(name.lower())}(?![\w-])', text):
                out[rid] = full
        return out

    def _associated_projects(self, username: str, readme: str) -> Tuple[int, List[dict]]:
        """Projects of others the developer took part in (linked from the README, plus the current repository)."""
        names = {}
        for m in REPO_LINK.finditer(readme or ''):
            owner, name = m.group(1), re.sub(r'\.git$', '', m.group(2).rstrip('.'))
            if owner.lower() in NOT_OWNER or owner.lower() == username.lower():
                continue
            names.setdefault(f'{owner}/{name}'.lower(), f'{owner}/{name}')
        found = lookup_history(self.ch, list(names.values())[:60]) if names else {}
        repo_ids = {v[0]: v[1] for v in found.values()}
        core_named = self._core_repos_named(username, readme)
        repo_ids.update(core_named)
        cur = self.current_repo
        if cur and cur.owner.lower() != username.lower():
            repo_ids[cur.id] = cur.full_name
        if not repo_ids:
            return 0, []
        ids = sorted(repo_ids)
        acc = self.account(username)
        cond = 'actor_id = {u:UInt64}' if acc.user_id else 'lower(actor_login) = {l:String}'
        part = {int(r['repo_id']) for r in self.ch.query(
            f"SELECT DISTINCT repo_id FROM events WHERE repo_id IN {{ids:Array(UInt64)}} AND {cond} "
            f"AND event_type IN {{t:Array(String)}} AND created_at < {{now:DateTime}}",
            {'ids': ids, 'u': acc.user_id, 'l': username.lower(), 't': list(PARTICIPATION),
             'now': self.now.strftime('%Y-%m-%d %H:%M:%S')})}
        for r in self.ch.query("SELECT repo_id, argMax(developers, fetched_at) AS d FROM repo_core_developers "
                               "WHERE repo_id IN {ids:Array(UInt64)} GROUP BY repo_id", {'ids': ids}):
            if username.lower() in {x.lower() for x in r['d']}:
                part.add(int(r['repo_id']))
        if cur and cur.id in repo_ids:
            part.add(cur.id)
        part |= set(core_named)
        if not part:
            return 0, []
        stars = {int(r['repo_id']): int(r['s']) for r in self.ch.query(
            "SELECT repo_id, argMax(stargazers, fetched_at) AS s FROM repo_snapshots WHERE repo_id IN {ids:Array(UInt64)} "
            "AND status = 'ok' GROUP BY repo_id", {'ids': sorted(part)})}
        items = sorted(({'repo': repo_ids[i], 'stars': stars[i]} for i in part if i in stars), key=lambda x: -x['stars'])
        return sum(x['stars'] for x in items), items

    def __init__(self, ch, params: Dict):
        self.ch = ch
        self.config = params
        self._compile_patterns()
        self._stats_cache: Dict[str, Tuple[int, int]] = {}
        self._username_cache: Dict[str, Tuple[bool, str]] = {}
        self._profile_repo_cache: Dict[str, Optional[Dict]] = {}
        self._accounts: Dict[str, Account] = {}
        self._emails: Dict[str, List[str]] = {}
        self.gaps: List[str] = []
        self.now = dt.datetime.now(dt.timezone.utc)
        self.notes: List[str] = []
        self.templates = load_templates()
        self._lookups: Dict[str, Tuple[int, str]] = {}
        self._types: Dict[int, str] = {}
        self.current_repo: Optional[Repo] = None

    def begin(self) -> None:
        self.gaps, self.notes = [], []

    def _gap(self, text: str) -> None:
        if text not in self.gaps:
            self.gaps.append(text)

    def account(self, username: str) -> Account:
        key = username.lower()
        if key not in self._accounts:
            self._accounts.update(accounts(self.ch, [key]))
        return self._accounts[key]

    def _find_profile_repository(self, username: str) -> Optional[Dict]:
        """Profile repository: owner/owner, otherwise a recently pushed owned repository named like profile."""
        if username in self._profile_repo_cache:
            return self._profile_repo_cache[username]
        result = None
        hit = lookup_history(self.ch, [f'{username}/{username}']).get(f'{username}/{username}')
        if hit:
            result = {'id': hit[0], 'full_name': hit[1], 'name': hit[1].split('/', 1)[-1],
                      'html_url': f'https://github.com/{hit[1]}'}
        else:
            n = self.config.get('max_profile_repos_to_check', 5)
            acc = self.account(username)
            repos = owned_repos(self.ch, acc.user_id, n) if acc.repos_listed else repos_by_owner(self.ch, username, n)
            for repo in repos:
                name = repo['full_name'].split('/', 1)[-1].lower()
                if any(k in name for k in self.profile_repo_keywords):
                    result = {'id': int(repo['repo_id']), 'full_name': repo['full_name'],
                              'name': repo['full_name'].split('/', 1)[-1], 'html_url': f"https://github.com/{repo['full_name']}"}
                    break
        self._profile_repo_cache[username] = result
        return result

    def _get_readme_content(self, repo_full_name: str) -> Optional[str]:
        """Profile README at the reference time, without HTML comments."""
        owner = repo_full_name.split('/', 1)[0]
        repo = self._profile_repo_cache.get(owner) or next(
            (r for r in self._profile_repo_cache.values() if r and r['full_name'] == repo_full_name), None)
        if not repo:
            return None
        got = readmes(self.ch, [repo['id']])
        if repo['id'] not in got:
            self._gap(f'no README record of {repo_full_name}')
            return None
        return self._remove_comments(got[repo['id']]) if got[repo['id']] is not None else None

    def _get_user_actual_stats(self, username: str) -> Tuple[int, int]:
        """(stars of owned repositories, public repositories); raises LookupError when the list is unavailable."""
        cache_key = f'stats_{username}'
        if cache_key in self._stats_cache:
            return self._stats_cache[cache_key]
        acc = self.account(username)
        if not acc.repos_listed:
            self._gap(f'no repository list of {username}')
            raise LookupError(username)
        result = (acc.stars_total or 0, acc.public_repos or 0)
        self._stats_cache[cache_key] = result
        return result

    def _get_user_total_stars_from_api(self, username: str) -> Optional[int]:
        try:
            return self._get_user_actual_stats(username)[0]
        except LookupError:
            return None

    @staticmethod
    def _alnum(text: str) -> str:
        return re.sub(r'[^a-z0-9]', '', (text or '').lower())

    @staticmethod
    def _site(url: str) -> str:
        u = (url or '').strip().lower()
        u = re.sub(r'^https?://', '', u)
        u = re.sub(r'^www\.', '', u)
        return u.rstrip('/')

    def _check_linked_accounts(self, username: str, other: str) -> Tuple[bool, str]:
        """Linked accounts: same website or Twitter, profile or profile README pointing to the developer, same display
        name, or matching names."""
        a, b = self.account(username), self.account(other)
        if b.status == 'none':
            self._gap(f'no profile of {other}')
        na, nb = self._alnum(a.name), self._alnum(b.name)
        if len(na) >= 4 and na == nb:
            return True, f"same display name ({a.name})"
        hit = names_match(other, [username, a.name]) or (names_match(b.name, [a.name]) if b.name else None)
        if hit:
            return True, hit
        if a.blog and self._site(a.blog) == self._site(b.blog):
            return True, f"same website ({a.blog})"
        if a.twitter and a.twitter.lower().lstrip('@') == (b.twitter or '').lower().lstrip('@'):
            return True, f"same Twitter ({a.twitter})"
        pointer = re.compile(rf'(?:@|github\.com/){re.escape(username.lower())}(?![\w-])')
        if pointer.search(f"{b.bio} {b.blog}".lower()):
            return True, f"profile of {other} points to {username}"
        profile = self._find_profile_repository(other)
        readme = self._get_readme_content(profile['full_name']) if profile else None
        if readme and pointer.search(readme.lower()):
            return True, f"profile README of {other} points to {username}"
        return False, ''

    def _user_emails(self, username: str) -> List[str]:
        """Public profile e-mail plus commit author e-mails in the account's latest 30 public events (90 days)."""
        key = username.lower()
        if key in self._emails:
            return self._emails[key]
        acc = self.account(username)
        emails = {acc.email.lower()} if acc.email else set()
        if acc.user_id:
            since = self.now - dt.timedelta(days=90)
            recent = self.ch.query(
                "SELECT repo_id, event_id FROM events WHERE actor_id = {u:UInt64} AND created_at >= {s:DateTime} "
                "ORDER BY created_at DESC LIMIT 30", {'u': acc.user_id, 's': since.strftime('%Y-%m-%d %H:%M:%S')})
            pushes = recent
            if pushes:
                for r in self.ch.query(
                        "SELECT DISTINCT lower(JSONExtractString(c, 'author', 'email')) AS e FROM ("
                        "  SELECT raw FROM events WHERE repo_id IN {r:Array(UInt64)} AND event_type = 'PushEvent' "
                        "  AND event_id IN {e:Array(UInt64)}) ARRAY JOIN JSONExtractArrayRaw(raw, 'payload', 'commits') AS c",
                        {'r': sorted({int(p['repo_id']) for p in pushes}), 'e': [int(p['event_id']) for p in pushes]}):
                    if r['e']:
                        emails.add(r['e'])
        self._emails[key] = sorted(emails)
        return self._emails[key]

    def _check_email_association(self, username: str, extracted_username: str) -> Tuple[bool, str]:

        common = set(self._user_emails(username)) & set(self._user_emails(extracted_username))
        if common:
            return True, f"same e-mail {sorted(common)[0]}"
        return False, ""


class FakeStats(Detector):
    category = 'fake_stats'

    def __init__(self, params, ctx):
        super().__init__(params, ctx)
        self.core = FakeStatsCore(ctx.ch, params)

    def developers(self, repo: Repo) -> List[str]:
        return self.core._filter_valid_developers(list(repo.core_developers))

    def detect(self, repo: Repo) -> Result:
        if not repo.core_developers:
            return self.missing('no core developers')
        devs = self.developers(repo)
        if not devs:
            return self.skip('core developers are bots or test accounts', {'core_developers': repo.core_developers})
        self.core.begin()
        self.core.now = self.ctx.now
        self.core.as_of = self.ctx.as_of
        self.core.current_repo = repo
        checked, evidences, per_dev = 0, [], []
        for d in devs:
            n_gaps = len(self.core.gaps)
            _, ev = self.core.detect_user_abuse(d)
            for e in ev:
                e['developer'] = d
            evidences.extend(ev)
            complete = len(self.core.gaps) == n_gaps
            checked += complete
            profile = self.core._profile_repo_cache.get(d)
            per_dev.append({'developer': d, 'profile_repo': profile['full_name'] if profile else None,
                            'data_complete': complete, 'evidence_types': sorted({e['type'] for e in ev})})
        abuse = [e for e in evidences if e.get('type') in ABUSE_TYPES]
        same_person = [{'developer': e['developer'], 'accounts': e['related_accounts']}
                       for e in evidences if e.get('type') == 'possible_same_person_accounts']
        details = {'core_developers': repo.core_developers, 'developers_checked': per_dev,
                   'total_evidences': len(abuse), 'evidences': evidences, 'possible_same_person': same_person,
                   'developers_with_fake_stars': sorted({e['developer'] for e in abuse if e['type'] == 'fake_user_stars'}),
                   'developers_with_others_stats': sorted({e['developer'] for e in abuse
                                                           if e['type'] == 'others_stats_abuse'}),
                   'thresholds': {'star_discrepancy_threshold': self.params['star_discrepancy_threshold'],
                                  'min_fake_stars': self.params['min_fake_stars']}}
        notes = list(self.core.notes)
        if self.core.gaps:
            notes.append('missing data: ' + '; '.join(self.core.gaps))
        if abuse:
            parts = []
            for e in abuse:
                if e['type'] == 'fake_user_stars':
                    parts.append(f"{e['developer']} claims {e['claimed_stars']:,} stars (actual {e['actual_stars']:,})")
                else:
                    parts.append(f"{e['developer']} shows cards of {', '.join(u['username'] for u in e['stats_users_used'])}")
            return self.yes('; '.join(parts), details, notes)
        if not checked:
            return self.missing('incomplete data of the core developers: ' + '; '.join(self.core.gaps), details, notes)
        with_profile = sum(1 for x in per_dev if x['profile_repo'])
        alt = ('; cards of ' + ', '.join(u['username'] for x in same_person for u in x['accounts']) +
               ' are possibly alternate accounts (not abuse)' if same_person else '')
        return self.no(f"no fake statistics for {len(devs)} core developers ({with_profile} with a profile repository)" + alt,
                       details, notes)
