"""Summarize saved EQ closes over the trailing calendar year."""
import math
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

from tabs.opportunities import opportunities


def summarize(symbols):
    symbols = list(dict.fromkeys(value.strip().upper() for value in symbols))
    if not 1 <= len(symbols) <= 5 or any(
        not re.fullmatch(r'[A-Z0-9][A-Z0-9&.\-]{0,29}', symbol) for symbol in symbols
    ):
        raise ValueError('Choose between one and five valid NSE symbols.')
    end = datetime.now(opportunities.IST).date()
    start = end - timedelta(days=364)
    dates, records = [], []
    if opportunities.DB.exists():
        with closing(sqlite3.connect(opportunities.DB.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            # One read snapshot keeps session coverage and stock values consistent.
            db.execute('BEGIN')
            before = db.execute('SELECT MAX(date) FROM prices WHERE series=? AND date<?',
                                ('EQ', start.isoformat())).fetchone()[0]
            dates = [row[0] for row in db.execute(
                'SELECT DISTINCT date FROM prices WHERE series=? AND date BETWEEN ? AND ? ORDER BY date',
                ('EQ', before or start.isoformat(), end.isoformat()))]
            placeholders = ','.join('?' for _ in symbols)
            records = db.execute(
                f'SELECT symbol,date,close,volume FROM prices WHERE series=? AND date BETWEEN ? AND ? AND symbol IN ({placeholders})',
                ('EQ', before or start.isoformat(), end.isoformat(), *symbols)).fetchall()
    values = {symbol: {} for symbol in symbols}
    for symbol, day, close, volume in records:
        if close is not None and math.isfinite(close) and close > 0:
            values[symbol][day] = (close, volume)
    period_dates = [day for day in dates if day >= start.isoformat()]
    results = []
    for symbol in symbols:
        history = values[symbol]
        counts = dict(advances=0, dips=0, unchanged=0, unclassified=0)
        timeline = []
        for index, day in enumerate(dates):
            if day < start.isoformat() or day not in history:
                continue
            previous = history.get(dates[index-1]) if index else None
            close, volume = history[day]
            direction = 'unclassified'
            if previous:
                direction = 'advances' if close > previous[0] else 'dips' if close < previous[0] else 'unchanged'
            counts[direction] += 1
            timeline.append({'date': day, 'close': close, 'direction': direction})
        results.append(dict(symbol=symbol, **counts, sessions=len(timeline),
                            tradedSessions=sum(history[row['date']][1] is not None and history[row['date']][1] > 0 for row in timeline),
                            first=timeline[0]['date'] if timeline else None,
                            last=timeline[-1]['date'] if timeline else None, timeline=timeline))
    return {'start': start.isoformat(), 'end': end.isoformat(), 'savedSessions': len(period_dates),
            'latestSavedSession': period_dates[-1] if period_dates else None, 'stocks': results}
