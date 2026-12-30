"""Store paired provisional cash-market flows for NSE, BSE and MSEI."""
import csv
import io
import json
import logging
import math
import sqlite3
from contextlib import closing
from datetime import date, datetime

from common.history_status import trading_day
from common.nse_updates import REPORT_SECONDS, in_report_window
from common.paths import DATA
from tabs.stock_show.history import IST
from tabs.stock_show.sources import fetch

DB = DATA / 'stock_show' / 'institutional-flows.sqlite3'
LATEST = 'https://www.nseindia.com/api/fiidiiTradeReact'
ARCHIVE = 'https://chartmine.ai/open-data/files/fii-dii-daily.csv'
FIELDS = ('fii_buy', 'fii_sell', 'fii_net', 'dii_buy', 'dii_sell', 'dii_net')


def amounts(*values):
    parsed = tuple(float(str(value).replace(',', '')) for value in values)
    if not all(math.isfinite(value) for value in parsed):
        raise ValueError('Non-finite flow value.')
    for buy, sell, net in (parsed[:3], parsed[3:]):
        if min(buy, sell) < 0 or abs(buy - sell - net) > 0.021:
            raise ValueError('Inconsistent institutional flow totals.')
    return parsed


def archive_rows(raw, today):
    rows = []
    for row in csv.DictReader(io.StringIO(raw)):
        session = date.fromisoformat(row['date'])
        if session <= today:
            rows.append((session.isoformat(), *amounts(*(row[key + '_cr'] for key in FIELDS))))
    return rows


def latest_rows(raw, today):
    groups = {}
    labels = {'FII/FPI': 'fii', 'FPI': 'fii', 'FII': 'fii', 'DII': 'dii'}
    payload = json.loads(raw)
    if not isinstance(payload, list):
        raise ValueError('Unexpected NSE institutional report.')
    for row in payload:
        label = labels.get(row['category'].strip().upper())
        if label:
            session = datetime.strptime(row['date'], '%d-%b-%Y').date()
            if session <= today:
                groups.setdefault(session, {})[label] = tuple(row[key] for key in ('buyValue', 'sellValue', 'netValue'))
    return [(day.isoformat(), *amounts(*pair['fii'], *pair['dii']))
            for day, pair in sorted(groups.items()) if 'fii' in pair and 'dii' in pair]


def store(rows, source, stamp):
    if not rows:
        raise ValueError('Institutional flow report contained no paired sessions.')
    DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB)) as conn, conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS flows (
            date TEXT PRIMARY KEY, fii_buy REAL NOT NULL, fii_sell REAL NOT NULL, fii_net REAL NOT NULL,
            dii_buy REAL NOT NULL, dii_sell REAL NOT NULL, dii_net REAL NOT NULL, source TEXT NOT NULL)''')
        conn.execute('CREATE TABLE IF NOT EXISTS updates (source TEXT PRIMARY KEY, checked_at TEXT NOT NULL)')
        if source == 'nse':
            # An updated direct NSE report may revise the same session.
            statement = 'INSERT OR REPLACE INTO flows VALUES (?, ?, ?, ?, ?, ?, ?, ?)'
        else:
            statement = 'INSERT OR IGNORE INTO flows VALUES (?, ?, ?, ?, ?, ?, ?, ?)'
        conn.executemany(statement, [(*row, source) for row in rows])
        conn.execute('INSERT OR REPLACE INTO updates VALUES (?, ?)', (source, stamp))


def snapshot():
    rows, updates = [], {}
    if DB.is_file():
        with closing(sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'flows' in tables:
                rows = [dict(row) for row in conn.execute('SELECT * FROM flows ORDER BY date')]
            if 'updates' in tables:
                updates = dict(conn.execute('SELECT source, checked_at FROM updates').fetchall())
    today = datetime.now(IST).date()
    return {'rows': rows, 'asOf': rows[-1]['date'] if rows else None, 'updates': updates,
            'today': today.isoformat(), 'tradingDay': trading_day(today)}


def refresh(source):
    now = datetime.now(IST)
    if source == 'nse':
        rows = latest_rows(fetch(LATEST), now.date())
    else:
        rows = archive_rows(fetch(ARCHIVE), now.date())
    store(rows, source, now.isoformat(timespec='seconds'))


def run(stop):
    """Capture the latest release and backfill gaps even without an open browser."""
    startup = True
    while not stop.is_set():
        for source in ('nse', 'archive'):
            try:
                if source == 'nse' and not startup and not in_report_window(datetime.now(IST)):
                    continue
                if source == 'archive':
                    stamp = snapshot()['updates'].get('archive')
                    if stamp and (datetime.now(IST) - datetime.fromisoformat(stamp)).total_seconds() < 86400:
                        continue
                refresh(source)
            except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, csv.Error) as error:
                logging.warning('Institutional flows (%s): %s', source, error)
            if stop.is_set():
                return
        startup = False
        stop.wait(REPORT_SECONDS)
