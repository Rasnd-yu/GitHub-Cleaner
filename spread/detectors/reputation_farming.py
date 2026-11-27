"""
Reputation Farming (RF): approvals or content-free comments on long-closed issues and merged / closed pull requests,
left by accounts unrelated to the project, which make the account look involved in well-known repositories.

A repository is flagged when, at least post_resolution_delay_days after an item was resolved, accounts that are not
members or contributors left >= min_approvals approvals or >= min_content_free_comments content-free comments
(OpenSSF Siren, "Reputation Farming Using Closed GitHub Issues / PRs", 2024). Excluded actors: members and
contributors (author_association, pushers, PR authors, maintainers who triage items, collaborators), the repository
owner and core developers, the item author, earlier participants of the item, and bots. Accounts whose names look
automated are kept separately in `machine_evidences` (media for role attribution) and do not count.
"""

import re
from collections import defaultdict
from typing import Dict, List, Set

from spread.base import Detector, Result
from spread.data import Repo, db_time, parse_ts
from spread.store import is_machine

MEMBER_ASSOCIATIONS = {'OWNER', 'MEMBER', 'COLLABORATOR', 'CONTRIBUTOR'}

# Greetings, thanks and agreement: a comment that contains only these words after removing quotes, links and
# mentions has no substantive content.
GENERIC_WORDS = set("""
hi hii hiii hello helo hey heya yo hola bonjour ciao namaste salut greetings morning evening everyone everybody all
guys folks friends there team sir sirs bro bros dude man
thanks thank thx thnx thanx ty tq tks thankyou gracias merci danke obrigado arigato
you u your so very much really a lot lots for the this that it its is are was
plusone lgtm looks look looking good great nice cool awesome amazing excellent perfect superb wonderful fantastic brilliant
beautiful impressive incredible outstanding fine ok okay okk k kk yes yeah yep yup sure alright
wow woah omg lol lmao haha hahaha hehe xd hmm ah oh
love like liked loving project repo repository work job done well congrats congratulations welcome cheers bye
approve approved approving bump up same me too here again just checking check test testing
""".split())
_QUOTE = re.compile(r'^\s*>.*$', re.M)
_URL = re.compile(r'(?:\b[a-z][a-z0-9+.-]*://|\bwww\.)\S+', re.I)
_MENTION = re.compile(r'@[\w-]+')
_PLUS_ONE = re.compile(r'(?<![\w+])\+1(?!\d)')
_WORDS = re.compile(r'[^\W\d_]+', re.U)


def content_free(text: str) -> bool:
    """True if, after removing quoted lines, links and mentions, only GENERIC_WORDS (or nothing) remain."""
    t = _QUOTE.sub(' ', text or '')
    t = _URL.sub(' ', t)
    t = _MENTION.sub(' ', t)
    t = _PLUS_ONE.sub(' plusone ', t)
    words = [w.lower() for w in _WORDS.findall(t)]
    cjk_greetings = {'你好', '谢谢', '感谢', '大家好', '赞', '顶', '好', '哈哈', 'ありがとう', 'こんにちは', '감사합니다', '안녕하세요'}
    return all(w in GENERIC_WORDS or w in cjk_greetings for w in words)


class ReputationFarming(Detector):
    category = 'reputation_farming'

    def late_comments(self, repo: Repo) -> List[dict]:
        """Comments made at least `delay` days after the item was closed."""
        return self.ch.query("""
            SELECT number, comment_id, any(body) AS body, any(login) AS login, any(user_type) AS user_type,
                   any(assoc) AS assoc, toString(min(t)) AS created, toString(any(closed_t)) AS closed, any(author) AS author,
                   max(is_pr) AS is_pr
            FROM (
                SELECT number, JSONExtractUInt(raw, 'payload', 'comment', 'id') AS comment_id,
                       JSONExtractString(raw, 'payload', 'comment', 'body') AS body,
                       if(JSONExtractString(raw, 'payload', 'comment', 'user', 'login') != '',
                          JSONExtractString(raw, 'payload', 'comment', 'user', 'login'), actor_login) AS login,
                       JSONExtractString(raw, 'payload', 'comment', 'user', 'type') AS user_type,
                       upper(JSONExtractString(raw, 'payload', 'comment', 'author_association')) AS assoc,
                       coalesce(parseDateTimeBestEffortOrNull(
                           JSONExtractString(raw, 'payload', 'comment', 'created_at'), 'UTC'), created_at) AS t,
                       parseDateTimeBestEffortOrNull(JSONExtractString(raw, 'payload', 'issue', 'closed_at'), 'UTC') AS closed_t,
                       JSONExtractString(raw, 'payload', 'issue', 'user', 'login') AS author,
                       JSONExtractString(raw, 'payload', 'issue', 'pull_request', 'url') != '' AS is_pr
                FROM events
                WHERE repo_id = {r:UInt64} AND event_type = 'IssueCommentEvent' AND action = 'created'
                  AND created_at <= {now:DateTime}
                  AND JSONExtractString(raw, 'payload', 'issue', 'state') = 'closed'
            )
            WHERE closed_t IS NOT NULL AND dateDiff('day', closed_t, t) >= {d:UInt32}
            GROUP BY number, comment_id""",
                             {'r': repo.id, 'now': db_time(self.ctx.now), 'd': int(self.params['post_resolution_delay_days'])})

    def approvals(self, repo: Repo) -> List[dict]:
        return self.ch.query("""
            SELECT number, review_id, any(login) AS login, any(user_type) AS user_type, any(assoc) AS assoc,
                   any(body) AS body, toString(min(t)) AS submitted
            FROM (
                SELECT number, JSONExtractUInt(raw, 'payload', 'review', 'id') AS review_id,
                       if(JSONExtractString(raw, 'payload', 'review', 'user', 'login') != '',
                          JSONExtractString(raw, 'payload', 'review', 'user', 'login'), actor_login) AS login,
                       JSONExtractString(raw, 'payload', 'review', 'user', 'type') AS user_type,
                       upper(JSONExtractString(raw, 'payload', 'review', 'author_association')) AS assoc,
                       JSONExtractString(raw, 'payload', 'review', 'body') AS body,
                       coalesce(parseDateTimeBestEffortOrNull(
                           JSONExtractString(raw, 'payload', 'review', 'submitted_at'), 'UTC'), created_at) AS t
                FROM events
                WHERE repo_id = {r:UInt64} AND event_type = 'PullRequestReviewEvent' AND action IN ('created', 'submitted')
                  AND created_at <= {now:DateTime}
                  AND upper(JSONExtractString(raw, 'payload', 'review', 'state')) = 'APPROVED'
            )
            GROUP BY number, review_id""", {'r': repo.id, 'now': db_time(self.ctx.now)})

    def pr_resolutions(self, repo: Repo, numbers: List[int]) -> Dict[int, dict]:
        """{number: {'resolved_at', 'merged', 'author'}} for merged or closed (not reopened) pull requests."""
        if not numbers:
            return {}
        rows = self.ch.query("""
            SELECT number,
                   toString(minIf(actual_created_at, action = 'merged' OR (action = 'closed'
                       AND JSONExtractBool(raw, 'payload', 'pull_request', 'merged')))) AS merge_evt,
                   toString(max(parseDateTimeBestEffortOrNull(
                       JSONExtractString(raw, 'payload', 'pull_request', 'merged_at')))) AS merged_json,
                   toString(maxIf(actual_created_at, action = 'closed')) AS closed_evt,
                   toString(max(parseDateTimeBestEffortOrNull(
                       JSONExtractString(raw, 'payload', 'pull_request', 'closed_at')))) AS closed_json,
                   toString(maxIf(actual_created_at, action = 'reopened')) AS reopened_evt,
                   anyIf(JSONExtractString(raw, 'payload', 'pull_request', 'user', 'login'),
                         JSONExtractString(raw, 'payload', 'pull_request', 'user', 'login') != '') AS author
            FROM events
            WHERE repo_id = {r:UInt64} AND number IN {nums:Array(UInt32)} AND created_at <= {now:DateTime}
              AND event_type IN ('PullRequestEvent', 'PullRequestReviewEvent', 'PullRequestReviewCommentEvent')
            GROUP BY number""", {'r': repo.id, 'nums': numbers, 'now': db_time(self.ctx.now)})
        out = {}
        for r in rows:
            merged = parse_ts(r['merge_evt']) or parse_ts(r['merged_json'])
            closed, reopened = parse_ts(r['closed_evt']) or parse_ts(r['closed_json']), parse_ts(r['reopened_evt'])
            resolved = merged or closed
            if not resolved or (reopened and reopened > resolved):
                continue
            out[int(r['number'])] = {'resolved_at': resolved, 'merged': bool(merged), 'author': r['author']}
        return out

    def contributors(self, repo: Repo) -> Set[str]:
        """Accounts (lower case) that pushed, opened PRs, closed / merged / triaged others' items, or were added as
        collaborators."""
        rows = self.ch.query("""
            SELECT DISTINCT lower(a) AS a FROM (
                SELECT multiIf(
                    event_type = 'MemberEvent', JSONExtractString(raw, 'payload', 'member', 'login'),
                    event_type = 'PushEvent', actor_login,
                    event_type = 'PullRequestEvent' AND action = 'opened', actor_login,
                    event_type = 'PullRequestEvent' AND action IN ('closed', 'merged', 'reopened')
                        AND lower(actor_login) != lower(JSONExtractString(raw, 'payload', 'pull_request', 'user', 'login')), actor_login,
                    event_type = 'IssuesEvent' AND action IN ('closed', 'reopened', 'labeled', 'assigned')
                        AND lower(actor_login) != lower(JSONExtractString(raw, 'payload', 'issue', 'user', 'login')), actor_login,
                    '') AS a
                FROM events
                WHERE repo_id = {r:UInt64} AND created_at <= {now:DateTime}
                  AND event_type IN ('MemberEvent', 'PushEvent', 'PullRequestEvent', 'IssuesEvent')
            ) WHERE a != ''""", {'r': repo.id, 'now': db_time(self.ctx.now)})
        return {r['a'] for r in rows}

    def prior_participants(self, repo: Repo, numbers: List[int]) -> Dict[int, Dict[str, str]]:
        """{number: {login: time of the first comment or review}}"""
        if not numbers:
            return {}
        rows = self.ch.query("""
            SELECT number, lower(login) AS l, toString(min(t)) AS first FROM (
                SELECT number,
                       multiIf(event_type = 'IssueCommentEvent', JSONExtractString(raw, 'payload', 'comment', 'user', 'login'),
                               event_type = 'PullRequestReviewCommentEvent', JSONExtractString(raw, 'payload', 'comment', 'user', 'login'),
                               JSONExtractString(raw, 'payload', 'review', 'user', 'login')) AS jl,
                       if(jl != '', jl, actor_login) AS login, created_at AS t
                FROM events
                WHERE repo_id = {r:UInt64} AND number IN {nums:Array(UInt32)} AND created_at <= {now:DateTime}
                  AND event_type IN ('IssueCommentEvent', 'PullRequestReviewEvent', 'PullRequestReviewCommentEvent')
            ) GROUP BY number, l""", {'r': repo.id, 'nums': numbers, 'now': db_time(self.ctx.now)})
        out: Dict[int, Dict[str, str]] = defaultdict(dict)
        for r in rows:
            out[int(r['number'])][r['l']] = r['first']
        return out

    def detect(self, repo: Repo) -> Result:
        p = self.params
        delay = int(p['post_resolution_delay_days'])
        comments, approvals = self.late_comments(repo), self.approvals(repo)
        prs = self.pr_resolutions(repo, sorted({int(a['number']) for a in approvals}))
        candidates = []
        for c in comments:
            candidates.append((int(c['number']), 'comment', c['login'], parse_ts(c['created']), parse_ts(c['closed']),
                               c['author'], c['assoc'], c['user_type'], c['body'], bool(int(c['is_pr']))))
        for a in approvals:
            pr = prs.get(int(a['number']))
            when = parse_ts(a['submitted'])
            if not pr or not when or (when - pr['resolved_at']).days < delay:
                continue
            candidates.append((int(a['number']), 'approve', a['login'], when, pr['resolved_at'], pr['author'],
                               a['assoc'], a['user_type'], a['body'], True))
        excluded: Dict[str, int] = defaultdict(int)
        if not candidates:
            return self.no(f'no comments or approvals {delay} days after an item was resolved',
                           {'late_interactions': 0, 'excluded': {}})
        members = self.contributors(repo) | {repo.owner.lower()} | {d.lower() for d in repo.core_developers}
        prior = self.prior_participants(repo, sorted({c[0] for c in candidates}))
        evidences: List[dict] = []
        machine_evidences: List[dict] = []
        for number, kind, login, when, resolved, author, assoc, user_type, body, is_pr in candidates:
            low = (login or '').lower()
            if not low or user_type == 'Bot' or low.endswith('[bot]'):
                excluded['bot'] += 1
                continue
            machine = is_machine(low, user_type)
            if kind == 'comment' and not content_free(body):
                excluded['substantive_comment'] += 1
                continue
            if assoc in MEMBER_ASSOCIATIONS or low in members:
                excluded['member_or_contributor'] += 1
                continue
            if low == (author or '').lower():
                excluded['item_author'] += 1
                continue
            first = parse_ts(prior.get(number, {}).get(low))
            if first and resolved and first < resolved:
                excluded['earlier_participant'] += 1
                continue
            path = 'pull' if is_pr else 'issues'
            (machine_evidences if machine else evidences).append({'repo_name': repo.full_name, 'target_url': f'{repo.html_url}/{path}/{number}',
                              'target_type': 'pr' if is_pr else 'issue', 'user_name': login, 'action_type': kind,
                              'action_date': db_time(when), 'resolved_at': db_time(resolved) if resolved else '',
                              'days_after_resolution': (when - resolved).days if resolved else None,
                              'author_association': assoc or '', 'content': (body or '')[:200]})
        by_user: Dict[str, List[dict]] = defaultdict(list)
        for e in evidences:
            by_user[e['user_name']].append(e)
        users = sorted(({'user_name': u, 'user_url': f'https://github.com/{u}', 'abuse_count': len(v),
                         'approvals': sum(x['action_type'] == 'approve' for x in v),
                         'first_activity': min(x['action_date'] for x in v), 'last_activity': max(x['action_date'] for x in v),
                         'evidences': v} for u, v in by_user.items()), key=lambda x: -x['abuse_count'])
        n_appr = sum(e['action_type'] == 'approve' for e in evidences)
        n_cf = len(evidences) - n_appr
        if machine_evidences:
            excluded['bot'] += len(machine_evidences)
        by_machine: Dict[str, List[dict]] = defaultdict(list)
        for e in machine_evidences:
            by_machine[e['user_name']].append(e)
        details = {'late_interactions': len(candidates), 'excluded': dict(excluded), 'approvals': n_appr,
                   'content_free_comments': n_cf, 'abuse_activity_count': len(evidences),
                   'abuse_user_count': len(users), 'suspicious_users_evidence': users,
                   'machine_evidences': [{'user_name': u, 'abuse_count': len(v), 'evidences': v}
                                         for u, v in sorted(by_machine.items(), key=lambda kv: -len(kv[1]))]}
        kept = (f"{len(candidates)} comments / approvals {delay}+ days after resolution: {n_appr} approvals and {n_cf} "
                f"content-free comments by non-members (excluded: {', '.join(f'{k} {v}' for k, v in excluded.items()) or 'none'})")
        if n_appr >= p['min_approvals'] or n_cf >= p['min_content_free_comments']:
            who = ', '.join(f"{u['user_name']}({u['abuse_count']})" for u in users[:5]) + (' ...' if len(users) > 5 else '')
            return self.yes(kept + f'; by {len(users)} accounts: {who}', details)
        return self.no(kept + f" (requires approvals >= {p['min_approvals']} or content-free comments >= "
                              f"{p['min_content_free_comments']})", details)
