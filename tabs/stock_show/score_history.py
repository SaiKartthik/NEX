"""Keep the first observed end-of-day score and compare it with later closes."""
import sqlite3
from contextlib import closing
from datetime import datetime

from tabs.stock_show import history

SCHEMA = """CREATE TABLE IF NOT EXISTS stock_score_history (
    day TEXT NOT NULL, symbol TEXT NOT NULL, isin TEXT, recorded_at TEXT NOT NULL,
    version TEXT NOT NULL, points INTEGER NOT NULL, coverage INTEGER NOT NULL,
    evidence TEXT NOT NULL, close REAL NOT NULL, PRIMARY KEY (symbol, day)
) WITHOUT ROWID"""


def capture(scan, now=None):
    if not scan['rows']:
        return
    stamp = (now or datetime.now(history.IST)).isoformat(timespec='seconds')
    with closing(sqlite3.connect(history.DB, timeout=10)) as db, db:
        db.execute(SCHEMA)
        db.execute('CREATE INDEX IF NOT EXISTS stock_score_history_day ON stock_score_history(day)')
        db.executemany('INSERT OR IGNORE INTO stock_score_history VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', (
            (scan['asOf'], row['symbol'], row['isin'], stamp, scan['version'],
             row['score']['points'], row['score']['coverage'],
             ''.join('0' if rule['state'] == 'missing' else '1'
                     for factor in row['score']['factors'] for rule in factor['rules']), row['price'])
            for row in scan['rows']
        ))


def latest_unrecorded_session():
    if not history.DB.is_file():
        return None
    with closing(sqlite3.connect(history.DB.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        latest = db.execute('SELECT MAX(day) FROM reports').fetchone()[0]
        if latest and not (has_history(db) and db.execute(
                'SELECT 1 FROM stock_score_history WHERE day=? LIMIT 1', (latest,)).fetchone()):
            return latest
        return None


def has_history(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stock_score_history'").fetchone()


def timeline(symbol):
    from common.history_status import scheduled_days

    with closing(sqlite3.connect(history.DB.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        if not has_history(db):
            return []
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        scores = [dict(row) for row in db.execute(
            'SELECT * FROM stock_score_history WHERE symbol=? ORDER BY day DESC LIMIT 30', (symbol,))]
        if not scores:
            return []
        sessions = [row[0] for row in db.execute(
            'SELECT day FROM reports WHERE day>=? ORDER BY day', (scores[-1]['day'],))]
        prices = {row['day']: row for row in db.execute(
            'SELECT day, isin, close, volume FROM daily WHERE symbol=? AND day>=?', (symbol, scores[-1]['day']))}
    positions = {day: index for index, day in enumerate(sessions)}
    missing = {day.isoformat() for day in scheduled_days(
        datetime.fromisoformat(sessions[0]).date(), datetime.fromisoformat(sessions[-1]).date()
    )} - positions.keys() if sessions else set()
    by_day = {row['day']: row for row in scores}
    for row in scores:
        index = positions.get(row['day'])
        row.update(scoreChange=None, priceChange=None, movement=None, forward={})
        if index is None:
            continue
        prior = by_day.get(sessions[index - 1]) if index else None
        if (prior and row['isin'] and row['isin'] == prior['isin'] and row['version'] == prior['version']
                and not any(prior['day'] < day < row['day'] for day in missing)):
            row['priceChange'] = 100 * (row['close'] / prior['close'] - 1)
            if row['evidence'] == prior['evidence']:
                delta = row['scoreChange'] = row['points'] - prior['points']
                if abs(delta) >= 8:
                    if abs(row['priceChange']) <= 1:
                        row['movement'] = 'Score building' if delta > 0 else 'Score weakening'
                    elif delta * row['priceChange'] > 0:
                        row['movement'] = 'Score and price rose' if delta > 0 else 'Score and price fell'
            else:
                row['movement'] = 'Evidence changed'
        if index + 1 >= len(sessions):
            continue
        opened = datetime.fromisoformat(sessions[index + 1]).replace(tzinfo=history.IST)
        if datetime.fromisoformat(row['recorded_at']) >= opened.replace(hour=9, minute=15):
            continue
        for horizon in (1, 5):
            if index + horizon >= len(sessions):
                continue
            end = sessions[index + horizon]
            if any(row['day'] < day < end for day in missing):
                continue
            later = prices.get(end)
            if later and row['isin'] and row['isin'] == later['isin'] and later['volume'] and later['close'] > 0:
                row['forward'][horizon] = 100 * (later['close'] / row['close'] - 1)
    return scores
