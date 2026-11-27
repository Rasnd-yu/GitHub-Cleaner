"""
Automatic Updates (AU): frequent, trivial commits that make a repository look actively maintained.

A repository is flagged when, in the time_window_hours before the reference time,
1. its default branch received >= min_commits commits,
2. the latest max_commits_to_check commits change <= max_avg_changes lines on average, and
3. >= min_info_free_share of the content_sample latest commits bring no new information: empty commits, or commits
   whose added text equals the removed text once dates, times, Unix timestamps, UUIDs and hex strings are masked,
   counters that only step by one, or added text repeated in >= template_repeat commits.
   Binary files and long diffs count as new content, which separates legitimate automation such as git scraping
   (S. Willison, 2020) from this behavior.
"""

import datetime as dt
import re
from collections import Counter
from typing import Dict, List, Optional, Tuple

from spread.base import Detector, Result
from spread.data import Repo, db_time
from spread.store import MAX_PATCH, commit_files, commit_stats

API_PAGE = 100          # the commit count is capped at one API page

_MON = r'(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?'
_DAY = r'(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?'
VOLATILE = [re.compile(p, re.I) for p in (
    rf'\b{_DAY}\s+{_MON}\s+\d{{1,2}}\s+\d{{1,2}}:\d{{2}}(?::\d{{2}})?(?:\s+[a-z]{{2,5}})?\s+\d{{4}}\b',  # date(1)
    rf'\b(?:{_DAY}\s+)?\d{{1,2}}\s+{_MON},?\s+\d{{4}}\b', rf'\b(?:{_DAY}\s+)?{_MON}\s+\d{{1,2}},?\s+\d{{4}}\b',
    r'\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[ T_]\d{1,2}[:\-]\d{2}(?:[:\-]\d{2}(?:\.\d+)?)?)?(?:\s?(?:z|[+-]\d{2}:?\d{2}|utc|gmt))?',
    r'\b\d{1,2}[/.]\d{1,2}[/.]\d{2,4}\b',
    r'\b\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:\s?(?:am|pm))?(?:\s?(?:z|utc|gmt|[+-]\d{2}:?\d{2}))?',
    r'\b1\d{9}(?:\d{3})?(?:\.\d+)?\b',                                   # Unix timestamp (s / ms)
    r'\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b',  # UUID
    r'\b[0-9a-f]{16,}\b',                                                # hashes, random hex strings
)]
_NUM = re.compile(r'-?\d+(?:\.\d+)?')


def strip_volatile(line: str) -> str:
    for p in VOLATILE:
        line = p.sub(' ', line)
    return re.sub(r'\s+', ' ', line).strip()


def _counter_step(old: str, new: str) -> bool:
    """Same template, a single integer changed by one (a counter)."""
    if _NUM.sub('#', old) != _NUM.sub('#', new):
        return False
    a, b = _NUM.findall(old), _NUM.findall(new)
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    return len(diff) == 1 and all('.' not in v for v in diff[0]) and abs(int(diff[0][0]) - int(diff[0][1])) == 1


def new_content(files: List[dict]) -> Tuple[Optional[str], str]:
    """(signature, reason) of a commit: None = new content (e.g. a binary file); '' = no new content; otherwise the
    added text with volatile tokens masked (to detect repeated templates)."""
    if not files:
        return '', 'empty commit'
    sig: List[str] = []
    for f in files:
        if f['binary'] and f['change'] != 'removed':
            return None, f"binary file {f['path']}"
        if len(f['patch'] or '') >= MAX_PATCH:
            return None, f"long change in {f['path']} (diff truncated at {MAX_PATCH} characters)"
        added, removed = [], []
        for line in (f['patch'] or '').splitlines():
            if line.startswith('+') and not line.startswith('+++'):
                added.append(line[1:])
            elif line.startswith('-') and not line.startswith('---'):
                removed.append(line[1:])
        rem = Counter(strip_volatile(x) for x in removed)
        rem_raw = list(removed)
        for line in added:
            s = strip_volatile(line)
            if not s:
                continue
            if rem[s] > 0:
                rem[s] -= 1                                  # replaced in place: only volatile tokens changed
                continue
            if any(_counter_step(strip_volatile(o), s) for o in rem_raw):
                continue                                      # counter step
            sig.append(f"{f['path']}|{s}")
    return '\n'.join(sorted(sig)), ('only timestamps, counters or random strings changed' if not sig else 'added text')


def information_free(commits: Dict[str, List[dict]], min_repeat: int = 3) -> Dict[str, Tuple[bool, str]]:
    """{sha: (information-free, reason)}: no added text, or the same added text as >= min_repeat - 1 other commits."""
    sigs = {sha: new_content(files) for sha, files in commits.items()}
    counts = Counter(s for s, _ in sigs.values() if s)
    out = {}
    for sha, (s, why) in sigs.items():
        if s is None:
            out[sha] = (False, why)
        elif s == '':
            out[sha] = (True, why)
        elif counts[s] >= min_repeat:
            out[sha] = (True, f'same added text as {counts[s] - 1} other commits (timestamps masked)')
        else:
            out[sha] = (False, 'distinct added text (data or content)')
    return out


class AutomaticUpdates(Detector):
    category = 'automatic_updates'

    def __init__(self, params, ctx):
        super().__init__(params, ctx)
        self._pushes: Dict[int, dict] = {}

    def window(self) -> tuple:
        end = self.ctx.now
        return end - dt.timedelta(hours=self.params['time_window_hours']), end

    def commits(self, repo: Repo) -> dict:
        """Commits pushed to the default branch within the window (newest first, unique by sha)."""
        if repo.id in self._pushes:
            return self._pushes[repo.id]
        refs = ['refs/heads/master', 'refs/heads/main']
        if repo.default_branch:
            refs.append(f'refs/heads/{repo.default_branch}')
        start, end = self.window()
        rows = self.ch.query("""
            SELECT event_id, toString(created_at) AS t, JSONExtractString(raw, 'payload', 'head') AS head,
                   arrayMap(x -> JSONExtractString(x, 'sha'), JSONExtractArrayRaw(raw, 'payload', 'commits')) AS shas,
                   arrayMap(x -> JSONExtractString(x, 1), JSONExtractArrayRaw(raw, 'payload', 'shas')) AS old_shas,
                   if(JSONHas(raw, 'payload', 'distinct_size'), JSONExtractUInt(raw, 'payload', 'distinct_size'),
                      JSONExtractUInt(raw, 'payload', 'size')) AS size
            FROM events
            WHERE repo_id = {r:UInt64} AND event_type = 'PushEvent' AND ref IN {refs:Array(String)}
              AND created_at >= {s:DateTime} AND created_at < {e:DateTime}
            ORDER BY created_at DESC""", {'r': repo.id, 'refs': refs, 's': db_time(start), 'e': db_time(end)})
        pushes: Dict[int, dict] = {}
        for r in rows:
            listed = [s for s in (r['shas'] or r['old_shas']) if s]
            prev = pushes.get(int(r['event_id']))
            if prev is None or len(listed) > len(prev['listed']):
                pushes[int(r['event_id'])] = {'t': r['t'], 'head': r['head'], 'listed': listed, 'size': int(r['size'])}
        shas: List[str] = []
        seen, unlisted, no_list, truncated = set(), 0, 0, 0
        for p in sorted(pushes.values(), key=lambda p: p['t'], reverse=True):
            listed = p['listed']
            if not listed and p['head']:
                listed, no_list = [p['head']], no_list + 1
            elif p['size'] > len(listed):
                unlisted, truncated = unlisted + p['size'] - len(listed), truncated + 1
            for s in reversed(listed):                     # payload.commits is oldest first
                if s not in seen:
                    seen.add(s)
                    shas.append(s)
        info = {'window': [db_time(start), db_time(end)], 'pushes': len(pushes), 'shas': shas,
                'total_commits': min(len(shas) + unlisted, API_PAGE), 'incomplete_pushes': no_list,
                'truncated_pushes': truncated}
        self._pushes[repo.id] = info
        return info

    def detect(self, repo: Repo) -> Result:
        p = self.params
        info = self.commits(repo)
        self._pushes.pop(repo.id, None)
        details = {k: v for k, v in info.items() if k != 'shas'}
        notes = []
        if info['incomplete_pushes'] or info['truncated_pushes']:
            notes.append(f"incomplete commit lists: {info['incomplete_pushes']} pushes with head only, "
                         f"{info['truncated_pushes']} truncated")
        n = info['total_commits']
        hours = p['time_window_hours']
        if n < p['min_commits']:
            return self.no(f"{n} commits in {hours} hours (< {p['min_commits']})", details, notes)
        checked = info['shas'][:p['max_commits_to_check']]
        stats = commit_stats(self.ch, repo.id, checked)
        if not stats:
            return self.missing(f'{n} commits in {hours} hours, but their line counts are unavailable', details, notes)
        total = sum(a + d for a, d in stats.values())
        avg = total / len(stats)
        details.update({'valid_commits_checked': len(stats), 'total_changes': total, 'avg_changes': round(avg, 2),
                        'commits': [{'sha': s, 'additions': stats[s][0], 'deletions': stats[s][1]}
                                    for s in checked if s in stats]})
        if len(stats) < len(checked):
            notes.append(f'{len(checked) - len(stats)} commits without line counts')
        summary = f"{n} commits in {hours} hours, {avg:.1f} changed lines on average over the latest {len(stats)}"
        if avg > p['max_avg_changes']:
            return self.no(summary + f" (> {p['max_avg_changes']})", details, notes)
        sample = checked[:p['content_sample']]
        got = commit_files(self.ch, repo.id, sample)
        usable = {s: got[s]['files'] for s in sample if s in got and got[s]['status'] == 'ok'}
        if len(usable) < min(p['min_content_sampled'], len(sample)):
            return self.missing(summary + ', but the diffs of the sampled commits are unavailable', details, notes)
        verdicts = information_free(usable, p['template_repeat'])
        free = sum(v[0] for v in verdicts.values())
        share = free / len(verdicts)
        details.update({'content_checked': len(verdicts), 'information_free': free, 'information_free_share': round(share, 3),
                        'content': [{'sha': s, 'files': [f['path'] for f in usable[s]][:5], 'information_free': v[0],
                                     'reason': v[1]} for s, v in verdicts.items()]})
        summary += f"; {free} of {len(verdicts)} sampled commits bring no new information"
        if share >= p['min_info_free_share']:
            reasons = Counter(v[1] for v in verdicts.values() if v[0]).most_common(1)[0][0]
            return self.yes(summary + f" (mostly: {reasons})", details, notes)
        reasons = Counter(v[1] for v in verdicts.values() if not v[0]).most_common(1)[0][0]
        return self.no(summary + f" (< {p['min_info_free_share']:.0%}; the others bring new content, e.g. {reasons})",
                       details, notes)
