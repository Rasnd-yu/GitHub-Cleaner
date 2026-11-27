"""Minimal ClickHouse HTTP client.

SQL uses ClickHouse server-side parameters ({name:Type}); values are passed separately, never interpolated.
Connection settings come from environment variables (see README).
"""

import json
import os
from typing import Any, Dict, Iterator, List, Optional, Sequence
from urllib.parse import quote_plus

import requests

URL = os.environ.get('SPREAD_CLICKHOUSE_URL', 'http://127.0.0.1:8123/')
USER = os.environ.get('SPREAD_CLICKHOUSE_USER', 'default')
PASSWORD = os.environ.get('SPREAD_CLICKHOUSE_PASSWORD', '')
DATABASE = os.environ.get('SPREAD_DATABASE', 'spread')
MAX_PARAM_BYTES = 100_000


class ClickHouseError(RuntimeError):
    pass


def _quote(s: str) -> str:
    return "'" + s.replace('\\', '\\\\').replace("'", "\\'") + "'"


def _param(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        return '[' + ','.join(_quote(v) if isinstance(v, str) else _param(v) for v in value) + ']'
    if isinstance(value, bool):
        return '1' if value else '0'
    return str(value)


def batches(values: Sequence[Any], max_bytes: int = MAX_PARAM_BYTES) -> Iterator[list]:
    """Split a list passed as an array parameter so that the request URL stays short."""
    batch, size = [], 0
    for v in values:
        n = len(quote_plus(_quote(v) if isinstance(v, str) else str(v))) + 3
        if batch and size + n > max_bytes:
            yield batch
            batch, size = [], 0
        batch.append(v)
        size += n
    if batch:
        yield batch


class ClickHouse:
    def __init__(self, url: str = URL, user: str = USER, password: str = PASSWORD, database: str = DATABASE,
                 timeout: int = 3600):
        self.url, self.database, self.timeout = url, database, timeout
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({'X-ClickHouse-User': user, 'X-ClickHouse-Key': password})

    def _post(self, sql: str, params: Optional[Dict[str, Any]] = None, **settings) -> requests.Response:
        qs = {'database': self.database, **{k: str(v) for k, v in settings.items()}}
        qs.update({f'param_{k}': _param(v) for k, v in (params or {}).items()})
        resp = self.session.post(self.url, params=qs, data=sql.encode('utf-8'), timeout=self.timeout)
        if resp.status_code != 200 or resp.headers.get('X-ClickHouse-Exception-Code'):
            raise ClickHouseError(resp.text.strip()[:4000])
        return resp

    def query(self, sql: str, params: Optional[Dict[str, Any]] = None, **settings) -> List[Dict[str, Any]]:
        resp = self._post(sql + '\nFORMAT JSONEachRow', params, wait_end_of_query=1, **settings)
        return [json.loads(line) for line in resp.text.split('\n') if line]

    def command(self, sql: str, params: Optional[Dict[str, Any]] = None, **settings) -> None:
        self._post(sql, params, wait_end_of_query=1, **settings)
