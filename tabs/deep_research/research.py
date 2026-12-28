"""Summarize saved EQ closes over the trailing calendar year."""
import math
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

from common.config import CONFIG
from tabs.opportunities import opportunities


def research_setting(key, default, minimum, maximum):
    """Accept older configs without a Deep Research section and validate custom values."""
    value = CONFIG.get('deep_research', {}).get(key, default)
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'config.toml: deep_research.{key} must be an integer from {minimum} to {maximum}.')
    return value


def display_settings():
    """Send the form defaults alongside the saved slots."""
    return {
        'lookbackDays': research_setting('lookback_days', 365, 1, 365),
        'defaultIntervals': research_setting('default_daily_change_intervals', 5, 2, 50),
        'progressTimeoutSeconds': opportunities.SETTINGS['progress_timeout_seconds'],
    }


def history_period():
    """Return the daily window and month starts, including the monthly baseline."""
    end = datetime.now(opportunities.IST).date()
    start = end - timedelta(days=research_setting('lookback_days', 365, 1, 365) - 1)
    month = end.replace(day=1)
    month_starts = [month]
    for _ in range(research_setting('monthly_return_months', 12, 1, 12)):
        month = (month - timedelta(days=1)).replace(day=1)
        month_starts.append(month)
    return start, end, list(reversed(month_starts))


def backfill_history(on_progress):
    """Fill shared NSE history before the browser reloads its selected stock."""
    start, end, months = history_period()
    opportunities.prune_sqlite_history(compact=False)
    # Keep a prior close for the first daily comparison as well as the monthly baseline.
    padding = research_setting('baseline_padding_days', 14, 1, 31)
    first_report = min(months[0], start - timedelta(days=padding))
    available, warning, _ = opportunities.sync_history(end, None, start=first_report, on_progress=on_progress)
    opportunities.prune_sqlite_history(compact=False)
    return {'warning': warning, 'reportsReady': available}


def percent_change(close, previous_close):
    change = (close - previous_close) / previous_close * 100
    return change if math.isfinite(change) else None


def monthly_returns(months, month_ends, history):
    rows = []
    for previous, month in zip(months, months[1:]):
        start_date = month_ends.get(previous)
        end_date = month_ends.get(month)
        start_price = history.get(start_date)
        end_price = history.get(end_date)
        change = percent_change(end_price[0], start_price[0]) if start_price and end_price else None
        rows.append({'month': month, 'startDate': start_date, 'endDate': end_date,
                     'changePercent': change, 'monthToDate': month == months[-1]})
    return rows


def summarize(symbols):
    symbols = list(dict.fromkeys(value.strip().upper() for value in symbols))
    if not 1 <= len(symbols) <= 5 or any(
        not re.fullmatch(r'[A-Z0-9][A-Z0-9&.\-]{0,29}', symbol) for symbol in symbols
    ):
        raise ValueError('Choose between one and five valid NSE symbols.')
    start, end, month_starts = history_period()
    months = [day.isoformat()[:7] for day in month_starts]
    dates, records = [], []
    if opportunities.DB.exists():
        with closing(sqlite3.connect(opportunities.DB.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            # One read snapshot keeps session coverage and stock values consistent.
            db.execute('BEGIN')
            before = db.execute('SELECT MAX(date) FROM prices WHERE series=? AND date<?',
                                ('EQ', start.isoformat())).fetchone()[0]
            query_start = min(before or start.isoformat(), month_starts[0].isoformat())
            # Seek to the next session instead of scanning every equity in each session.
            dates = [row[0] for row in db.execute(
                """WITH RECURSIVE sessions(date) AS (
                       SELECT MIN(date) FROM prices WHERE date >= ? AND date <= ? AND series = 'EQ'
                       UNION ALL
                       SELECT (SELECT MIN(p.date) FROM prices p
                               WHERE p.date > sessions.date AND p.date <= ? AND p.series = 'EQ')
                       FROM sessions WHERE date IS NOT NULL
                   )
                   SELECT date FROM sessions WHERE date IS NOT NULL ORDER BY date""",
                (query_start, end.isoformat(), end.isoformat()))]
            placeholders = ','.join('?' for _ in symbols)
            if dates:
                date_placeholders = ','.join('?' for _ in dates)
                records = db.execute(
                    f'SELECT symbol,date,close,volume FROM prices WHERE series=? '
                    f'AND date IN ({date_placeholders}) AND symbol IN ({placeholders})',
                    ('EQ', *dates, *symbols)).fetchall()
    values = {symbol: {} for symbol in symbols}
    for symbol, day, close, volume in records:
        if close is not None and math.isfinite(close) and close > 0:
            values[symbol][day] = (close, volume)
    period_dates = [day for day in dates if day >= start.isoformat()]
    month_ends = {day[:7]: day for day in dates}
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
            change_percent = None
            if previous:
                direction = 'advances' if close > previous[0] else 'dips' if close < previous[0] else 'unchanged'
                change_percent = percent_change(close, previous[0])
            counts[direction] += 1
            timeline.append({'date': day, 'close': close, 'direction': direction,
                             'changePercent': change_percent})
        results.append(dict(symbol=symbol, **counts, sessions=len(timeline),
                            tradedSessions=sum(history[row['date']][1] is not None and history[row['date']][1] > 0 for row in timeline),
                            first=timeline[0]['date'] if timeline else None,
                            last=timeline[-1]['date'] if timeline else None, timeline=timeline,
                            monthlyReturns=monthly_returns(months, month_ends, history)))
    return {'start': start.isoformat(), 'end': end.isoformat(), 'savedSessions': len(period_dates),
            'latestSavedSession': period_dates[-1] if period_dates else None, 'stocks': results}
