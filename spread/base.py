"""Detector interface and detection results.

Each abuse behavior has one detector (spread/detectors/<category>.py). For each batch of repositories the runner calls
precompute(repos) once (optional bulk queries) and then detect(repo) for every repository.
A result is 'yes' (abuse) or 'no'; 'yes' results carry their evidence in `details`.
"""

import datetime as dt
from dataclasses import asdict, dataclass, field, is_dataclass
from typing import Any, Dict, List, Optional

from .data import Repo
from .db import ClickHouse


@dataclass
class Result:
    category: str
    status: str                                           # yes / no
    summary: str = ''
    details: Dict[str, Any] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    @property
    def is_abuse(self) -> bool:
        return self.status == 'yes'

    def to_json(self) -> Dict[str, Any]:
        out = {'status': self.status, 'summary': self.summary}
        if self.status == 'yes':
            out['details'] = self.details
        return out


def plain(obj: Any) -> Any:
    if is_dataclass(obj) and not isinstance(obj, type):
        return plain(asdict(obj))
    if isinstance(obj, dict):
        return {str(k): plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [plain(v) for v in obj]
    if isinstance(obj, (dt.datetime, dt.date)):
        return obj.isoformat()
    return obj


class Context:
    """Database connection and reference time shared by all detectors of a run."""

    def __init__(self, ch: Optional[ClickHouse] = None, as_of: Optional[dt.datetime] = None):
        self.ch = ch or ClickHouse()
        self.as_of = as_of

    @property
    def now(self) -> dt.datetime:
        return self.as_of or dt.datetime.now(dt.timezone.utc)


class Detector:
    category = ''

    def __init__(self, params: Dict[str, Any], ctx: Context):
        self.params, self.ctx, self.ch = params, ctx, ctx.ch

    def precompute(self, repos: List[Repo]) -> None:
        """Optional bulk queries for a batch of repositories."""

    def detect(self, repo: Repo) -> Result:
        raise NotImplementedError

    def yes(self, summary: str, details=None, notes=None) -> Result:
        return Result(self.category, 'yes', summary, plain(details or {}), [n for n in (notes or []) if n])

    def no(self, summary: str, details=None, notes=None) -> Result:
        return Result(self.category, 'no', summary, plain(details or {}), [n for n in (notes or []) if n])

    skip = no           # not applicable (e.g. no topics)
    missing = no        # required data not available
