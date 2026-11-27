"""Run the detectors over a list of repositories and write the results.

Output: <name>.jsonl (one repository per line: status and summary per category, evidence for 'yes') and
<name>.csv (input fields + abuse_count, abuse_types, one yes/no column per category). Re-running skips repositories
already in the JSONL file.
"""

import csv
import json
import logging
import time
from pathlib import Path
from typing import Dict, List

from .base import Context, Result
from .data import Repo
from .detectors import CATEGORIES, create

log = logging.getLogger('spread')


class Runner:
    def __init__(self, config: dict, categories: List[str], ctx: Context, batch: int = 50):
        self.categories = [c for c in CATEGORIES if c in set(categories)]
        self.config, self.ctx, self.batch = config, ctx, batch
        self.detectors = {}

    def detector(self, category: str):
        if category not in self.detectors:
            self.detectors[category] = create(category, self.config[category], self.ctx)
        return self.detectors[category]

    def detect(self, category: str, repo: Repo) -> Result:
        try:
            return self.detector(category).detect(repo)
        except Exception as e:                      # noqa: BLE001 - one failing detector does not stop the run
            log.error('%s %s: %s', repo.full_name, category, e, exc_info=True)
            return Result(category, 'no', f'error: {type(e).__name__}: {e}'[:500])

    def run(self, repos: List[Repo], out: Path, only: Dict[int, str] = None) -> Dict[int, dict]:
        """only: {repo_id: category} to detect a single category for some repositories (e.g. benchmark items)."""
        done: Dict[int, dict] = {}
        if out.exists():
            for line in open(out, encoding='utf-8'):
                if line.strip():
                    rec = json.loads(line)
                    done[int(rec['id'])] = rec
        todo = [r for r in repos if r.id not in done]
        log.info('%d repositories, %d to detect -> %s', len(repos), len(todo), out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, 'a', encoding='utf-8') as f:
            for i in range(0, len(todo), self.batch):
                chunk = todo[i:i + self.batch]
                cats = {r.id: [c for c in self.categories if not only or r.id not in only or c == only[r.id]] for r in chunk}
                for c in self.categories:
                    batch = [r for r in chunk if c in cats[r.id]]
                    if batch:
                        self.detector(c).precompute(batch)
                for repo in chunk:
                    t = time.monotonic()
                    results = {c: self.detect(c, repo) for c in cats[repo.id]}
                    rec = {'id': repo.id, 'full_name': repo.full_name, 'source': repo.source,
                           'results': {c: r.to_json() for c, r in results.items()}}
                    f.write(json.dumps(rec, ensure_ascii=False, default=str) + '\n')
                    f.flush()
                    done[repo.id] = rec
                    log.info('%s %s (%.1fs)', repo.full_name,
                             ' '.join(f'{c}={r.status}' for c, r in results.items()), time.monotonic() - t)
        return done


def write_csv(path: Path, rows: List[dict], records: Dict[int, dict], categories: List[str]) -> None:
    fields = list(dict.fromkeys(k for r in rows for k in r)) + ['abuse_count', 'abuse_types'] + categories
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        for row in rows:
            res = records.get(int(row['id']), {}).get('results', {})
            abuse = [c for c in categories if res.get(c, {}).get('status') == 'yes']
            w.writerow({**row, 'abuse_count': len(abuse), 'abuse_types': '; '.join(abuse),
                        **{c: res.get(c, {}).get('status', '') for c in categories}})
