#!/usr/bin/env python3
"""Load the SPREAD dataset (Parquet files) into ClickHouse.

    python data/load.py /path/to/spread-dataset        # directory with <table>.parquet files

Connection: SPREAD_CLICKHOUSE_URL (default http://127.0.0.1:8123/), SPREAD_CLICKHOUSE_USER, SPREAD_CLICKHOUSE_PASSWORD,
database SPREAD_DATABASE (default spread).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spread.db import DATABASE, ClickHouse  # noqa: E402


def main() -> None:
    src = Path(sys.argv[1])
    admin = ClickHouse(database='default')
    admin.command(f'CREATE DATABASE IF NOT EXISTS {DATABASE}')
    ch = ClickHouse()
    for stmt in (Path(__file__).with_name('schema.sql')).read_text().split(';'):
        stmt = '\n'.join(l for l in stmt.splitlines() if not l.strip().startswith('--')).strip()
        if stmt:
            ch.command(stmt)
    for f in sorted(src.glob('*.parquet')):
        table = f.stem.split('.')[0]
        ch.session.post(ch.url, params={'database': DATABASE, 'query': f'INSERT INTO {table} FORMAT Parquet'},
                        data=open(f, 'rb'), timeout=ch.timeout).raise_for_status()
        print('loaded', f.name)


if __name__ == '__main__':
    main()
