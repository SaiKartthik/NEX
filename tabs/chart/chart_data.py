"""Build OHLCV candles from locally downloaded NSE daily Bhavcopy reports."""
import csv
import math
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime

from tabs.opportunities.opportunities import CSV_DIR


def candles(symbol, timeframe='day'):
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9&.\-]{0,29}', symbol):
        raise ValueError('Enter a valid NSE symbol.')
    paths = sorted(CSV_DIR.glob('BhavCopy_NSE_CM_0_0_0_*_F_0000.csv'))
    indexed, indexed_days = indexed_candles(symbol, paths)
    daily = indexed
    for path in paths:
        if path.name in indexed_days:
            continue
        try:
            with path.open(encoding='utf-8-sig', newline='') as handle:
                for row in csv.DictReader(handle):
                    if row.get('TckrSymb', '').strip() != symbol or row.get('SctySrs', '').strip() != 'EQ':
                        continue
                    day = date.fromisoformat(row['TradDt'])
                    values = [float(row[key]) for key in ('OpnPric', 'HghPric', 'LwPric', 'ClsPric', 'TtlTradgVol')]
                    op, high, low, close, volume = values
                    if not all(math.isfinite(value) for value in values) or min(op, high, low, close) <= 0 or volume < 0 or high < max(op, low, close) or low > min(op, high, close):
                        continue
                    daily.append({'time': day.isoformat(), 'open': op, 'high': high, 'low': low, 'close': close, 'volume': volume})
                    break
        except (OSError, ValueError, KeyError, csv.Error):
            continue
    return aggregate(daily, timeframe)


def indexed_candles(symbol, paths):
    """Reuse verified Stock Show rows and fall back to CSV for changed reports."""
    from tabs.stock_show.history import DB

    if not DB.is_file():
        return [], set()
    try:
        with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            db.execute('BEGIN')
            fingerprints = dict(db.execute('SELECT day, fingerprint FROM reports'))
            verified = {}
            for path in paths:
                try:
                    day = datetime.strptime(path.name.split('_')[6], '%Y%m%d').date().isoformat()
                    stat = path.stat()
                    fingerprint = f'{path}:{stat.st_size}:{stat.st_mtime_ns}'
                except (OSError, ValueError, IndexError):
                    continue
                if fingerprints.get(day) == fingerprint:
                    verified[day] = path.name
            if not verified:
                return [], set()
            rows = db.execute('SELECT day, open, high, low, close, volume FROM daily '
                              'WHERE symbol = ? AND day BETWEEN ? AND ? ORDER BY day',
                              (symbol, min(verified), max(verified)))
            candles = [dict(zip(('time', 'open', 'high', 'low', 'close', 'volume'), row))
                       for row in rows if row[0] in verified]
            return candles, set(verified.values())
    except sqlite3.Error:
        return [], set()


def aggregate(daily, timeframe):
    """Group dated daily bars without filling holidays or missing sessions."""
    if timeframe not in ('day', 'week', 'month'):
        raise ValueError('Timeframe must be day, week, or month.')
    daily = sorted(daily, key=lambda row: row['time'])
    if timeframe == 'day':
        return daily
    grouped = []
    last_key = None
    for row in daily:
        day = date.fromisoformat(row['time'])
        key = (day.isocalendar().year, day.isocalendar().week) if timeframe == 'week' else (day.year, day.month)
        if key != last_key:
            grouped.append(dict(row))
            last_key = key
        else:
            current = grouped[-1]
            current['high'] = max(current['high'], row['high'])
            current['low'] = min(current['low'], row['low'])
            current['close'] = row['close']
            current['volume'] += row['volume']
    return grouped
