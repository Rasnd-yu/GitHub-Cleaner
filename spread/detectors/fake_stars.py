"""
Fake Stars (FS), following the low-activity heuristic of StarScout (He et al., "Six Million (Suspected) Fake Stars on
GitHub", ICSE 2026; https://github.com/hehao98/StarScout).

Window [start_date, as-of). A stargazer is low-activity when all its events in the window happen on a single day and
involve <= max_actions timestamps, <= max_repos repositories and <= max_orgs organizations. A repository is flagged
when it has >= min_stars low-activity stars that make up >= min_fake_ratio of all stars in the window.
"""

import datetime as dt
from typing import Any, Dict, List

from spread.base import Detector, Result
from spread.data import Repo


class FakeStars(Detector):
    category = 'fake_stars'

    def window(self):
        return dt.date.fromisoformat(self.params['start_date']).isoformat(), self.ctx.now.date().isoformat()

    def precompute(self, repos: List[Repo]) -> None:
        """Monthly stars and low-activity stars of a batch of repositories in one scan."""
        la = self.params['low_activity']
        a, r, o = int(la['max_actions']), int(la['max_repos']), int(la['max_orgs'])
        limit = int(self.params['max_users_in_report'])
        start, end = self.window()
        rows = self.ch.query(f"""
            WITH stargazers AS (
                SELECT repo_id, actor_id, min(created_at) AS starred_at
                FROM events
                WHERE repo_id IN {{rids:Array(UInt64)}} AND event_type = 'WatchEvent' AND actor_id > 0
                  AND created_at >= {{start:Date}} AND created_at < {{end:Date}}
                GROUP BY repo_id, actor_id
            ),
            low AS (
                SELECT actor_id, any(actor_login) AS login
                FROM stargazer_activity
                WHERE actor_id IN (SELECT actor_id FROM stargazers)
                  AND created_at >= {{start:Date}} AND created_at < {{end:Date}}
                GROUP BY actor_id
                HAVING toDate(min(created_at)) = toDate(max(created_at))
                   AND uniqUpTo({a})(created_at) <= {a}
                   AND uniqUpTo({r})(repo_id) <= {r}
                   AND uniqUpTo({o})(nullIf(org_id, 0)) <= {o}
            )
            SELECT s.repo_id AS repo_id, toString(toStartOfMonth(s.starred_at)) AS month, count() AS n_stars,
                   countIf(l.actor_id != 0) AS n_low, groupArrayIf({limit})(l.login, l.actor_id != 0) AS logins
            FROM stargazers AS s LEFT JOIN low AS l ON s.actor_id = l.actor_id
            GROUP BY repo_id, month ORDER BY repo_id, month""",
                             {'rids': sorted({x.id for x in repos}), 'start': start, 'end': end})
        self._pre: Dict[int, Dict[str, Any]] = {x.id: {'monthly': [], 'logins': []} for x in repos}
        for row in rows:
            d = self._pre[int(row['repo_id'])]
            d['monthly'].append({'month': row['month'][:7], 'n_stars': int(row['n_stars']), 'n_low': int(row['n_low'])})
            d['logins'].extend(row['logins'])

    def detect(self, repo: Repo) -> Result:
        pre = getattr(self, '_pre', {}).pop(repo.id, None)
        if pre is None:
            self.precompute([repo])
            pre = self._pre.pop(repo.id)
        total = sum(m['n_stars'] for m in pre['monthly'])
        n_low = sum(m['n_low'] for m in pre['monthly'])
        ratio = n_low / total if total else 0.0
        details = {'window': list(self.window()), 'total_stars': total, 'low_activity_stars': n_low,
                   'fake_percentage': round(ratio, 4), 'monthly': pre['monthly'],
                   'low_activity_users': pre['logins'][:int(self.params['max_users_in_report'])]}
        summary = f"{n_low:,} of {total:,} stars in the window are low-activity ({ratio:.0%})"
        if n_low >= self.params['low_activity']['min_stars'] and ratio >= self.params['min_fake_ratio']:
            return self.yes(summary, details)
        return self.no(summary, details)
