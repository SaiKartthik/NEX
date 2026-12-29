"""Index actual NSE daily reports and optional dated reference data for Stock Show."""
import csv
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from itertools import groupby
from threading import Lock
from urllib.parse import urlsplit

from common.paths import DATA
from common.config import CONFIG
from tabs.opportunities.opportunities import CSV_DIR, CSV_NAME, IST

EXTRA = CSV_DIR / 'stock_show'
ARCHIVE = EXTRA / 'raw'
DB = DATA / 'stock-show.sqlite3'
INDEX_LOCK = Lock()
SOURCE = 'https://www.nseindia.com/all-reports'
SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (day TEXT PRIMARY KEY, fingerprint TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS daily (
 day TEXT NOT NULL, symbol TEXT NOT NULL, name TEXT, isin TEXT, open REAL NOT NULL,
 high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL, previous REAL,
 volume REAL NOT NULL, turnover REAL, PRIMARY KEY (day,symbol)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS daily_symbol ON daily(symbol,day);
"""


def number(value):
    try:
        result = float(str(value).replace(',', ''))
        return result if math.isfinite(result) and abs(result) < 1e18 else None
    except (TypeError, ValueError):
        return None


def report_files():
    """Prefer explicitly archived reports over the disposable shared download cache."""
    files = {}
    today = datetime.now(IST).date()
    years = CONFIG.get('stock_show', {}).get('archive_years', 5)
    if type(years) is not int or not 1 <= years <= 5:
        raise ValueError('stock_show.archive_years must be from 1 to 5.')
    oldest = today - timedelta(days=366 * years)
    for root in (CSV_DIR, ARCHIVE):
        for path in root.glob('BhavCopy_NSE_CM_0_0_0_*_F_0000.csv'):
            if not CSV_NAME.fullmatch(path.name):
                continue
            try:
                day = datetime.strptime(path.name.split('_')[6], '%Y%m%d').date()
                stat = path.stat()
            except (OSError, ValueError, IndexError):
                continue
            if oldest <= day <= today:
                files[day.isoformat()] = (path, f'{path}:{stat.st_size}:{stat.st_mtime_ns}')
    return files


def parse_report(path, day):
    """Check the report date, OHLC ordering, and duplicate equity symbols."""
    rows = {}
    duplicates = set()
    with path.open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle):
            symbol = row.get('TckrSymb', '').strip().upper()
            if row.get('SctySrs', '').strip() != 'EQ' or not symbol or row.get('TradDt') != day:
                continue
            op, hi, lo, close, volume = map(lambda key: number(row.get(key)),
                ('OpnPric', 'HghPric', 'LwPric', 'ClsPric', 'TtlTradgVol'))
            if None in (op, hi, lo, close, volume) or min(op, hi, lo, close) <= 0 or volume < 0:
                continue
            if hi < max(op, lo, close) or lo > min(op, close):
                continue
            data = (day, symbol, row.get('FinInstrmNm') or symbol, row.get('ISIN') or '',
                    op, hi, lo, close, number(row.get('PrvsClsgPric')), volume,
                    number(row.get('TtlTrfVal')))
            if symbol in rows and rows[symbol] != data:
                duplicates.add(symbol)
            else:
                rows[symbol] = data
    return [row for symbol, row in rows.items() if symbol not in duplicates]


def update_index():
    """Import each changed report once. Keep indexed history when a cache file expires."""
    with INDEX_LOCK:
        DB.parent.mkdir(parents=True, exist_ok=True)
        files = report_files()
        with closing(sqlite3.connect(DB, timeout=20)) as db:
            db.execute('PRAGMA journal_mode=WAL')
            # This index is rebuildable from the exchange files. Batch writes to avoid a sync per report.
            db.execute('PRAGMA synchronous=NORMAL')
            db.executescript(SCHEMA)
            known = dict(db.execute('SELECT day,fingerprint FROM reports'))
            oldest = (datetime.now(IST).date() - timedelta(
                days=366 * CONFIG.get('stock_show', {}).get('archive_years', 5))).isoformat()
            if known and min(known) < oldest:
                with db:
                    db.execute('DELETE FROM daily WHERE day < ?', (oldest,))
                    db.execute('DELETE FROM reports WHERE day < ?', (oldest,))
                known = {day: fingerprint for day, fingerprint in known.items() if day >= oldest}
            failures = []
            batch = []

            def flush():
                with db:
                    for day, fingerprint, rows in batch:
                        db.execute('DELETE FROM daily WHERE day=?', (day,))
                        db.executemany('INSERT INTO daily VALUES (?,?,?,?,?,?,?,?,?,?,?)', rows)
                        db.execute('INSERT OR REPLACE INTO reports VALUES (?,?)', (day, fingerprint))
                        known[day] = fingerprint
                batch.clear()

            for day, (path, fingerprint) in sorted(files.items()):
                if known.get(day) == fingerprint:
                    continue
                try:
                    rows = parse_report(path, day)
                except (OSError, UnicodeError, csv.Error):
                    rows = []
                if not rows:
                    failures.append(day)
                    continue
                batch.append((day, fingerprint, rows))
                if len(batch) == 12:
                    flush()
            if batch:
                flush()
    return tuple(sorted(known.items())), failures


def index_progress():
    files = report_files()
    if not DB.is_file():
        return {'savedFiles': len(files), 'indexedFiles': 0}
    try:
        with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            indexed = {row[0] for row in db.execute('SELECT day FROM reports')}
    except sqlite3.Error:
        indexed = set()
    return {'savedFiles': len(files), 'indexedFiles': len(indexed & files.keys())}


def histories(end, symbol=None, start=None):
    """Return an exchange-date snapshot with bounded, optionally symbol-specific history."""
    begin = start or (date.fromisoformat(end) - timedelta(days=6 * 366)).isoformat()
    with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        dates = [row[0] for row in db.execute(
            'SELECT day FROM reports WHERE day BETWEEN ? AND ? ORDER BY day', (begin, end))]
        query = 'SELECT * FROM daily WHERE day BETWEEN ? AND ?'
        args = (begin, end)
        if symbol:
            query += ' AND symbol=?'
            args += (symbol,)
        rows = defaultdict(list)
        for row in db.execute(query + ' ORDER BY day', args):
            rows[row['symbol']].append(dict(row))
    return dates, rows


def scan_groups(first, last):
    """Stream one stock at a time so a full exchange scan keeps bounded memory."""
    with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""SELECT * FROM daily WHERE day BETWEEN ? AND ?
                            ORDER BY symbol,day""", (first, last))
        for symbol, group in groupby(rows, key=lambda row: row['symbol']):
            yield symbol, [dict(row) for row in group]


def supplemental(filename):
    """Read optional normalized CSVs supplied from an authorized local source."""
    try:
        with (EXTRA / filename).open(encoding='utf-8-sig', newline='') as handle:
            yield from csv.DictReader(handle)
    except (OSError, UnicodeError, csv.Error):
        return


def dated_rows(filename):
    for row in supplemental(filename):
        try:
            day = date.fromisoformat(row.get('date', '')).isoformat()
        except (TypeError, ValueError):
            continue
        yield day, row


def published_events(symbol, cutoff, records=None):
    """Show sourced events only when their publication timestamp is known."""
    events = []
    for row in supplemental('events.csv') if records is None else records:
        if row.get('symbol', '').strip().upper() != symbol:
            continue
        publication = row.get('published_at') or ''
        url = row.get('source_url') or ''
        try:
            timestamp = datetime.fromisoformat(publication)
            parsed_url = urlsplit(url)
        except ValueError:
            continue
        if (timestamp.tzinfo is None or timestamp.astimezone(IST) > cutoff
                or parsed_url.scheme != 'https' or not parsed_url.hostname or not row.get('summary')):
            continue
        hostname = parsed_url.hostname.lower()
        exchange_source = any(hostname == domain or hostname.endswith('.' + domain)
                              for domain in ('nseindia.com', 'nseindia.in'))
        verified = exchange_source and str(row.get('verified')).lower() in ('true', '1', 'yes')
        label = (row.get('sentiment') or '').lower()
        try:
            event_date = date.fromisoformat(row.get('event_date') or '').isoformat()
        except ValueError:
            event_date = None
        events.append((timestamp, {'publishedAt': publication, 'eventDate': event_date,
                       'summary': row['summary'][:500], 'category': (row.get('category') or 'Disclosure')[:100],
                       'relevance': (row.get('relevance') or '')[:250], 'source': url,
                       'verified': verified, 'sentiment': label if label in ('bullish', 'bearish', 'neutral') else 'neutral'}))
    return [event for _, event in sorted(events, key=lambda pair: pair[0], reverse=True)[:30]]


def stock_context(symbol, signal_day, plan):
    """Read sourced intraday, ownership and fundamentals independently of daily scores."""
    next_dates = []
    intervals = set()
    for row in supplemental('intraday.csv'):
        if (row.get('symbol') or '').strip().upper() != symbol:
            continue
        try:
            stamp = datetime.fromisoformat(row.get('timestamp') or '')
            interval = int(row.get('interval_minutes', ''))
        except (TypeError, ValueError):
            continue
        close = number(row.get('close'))
        if stamp.tzinfo is None or interval not in (5, 15, 30) or close is None or close <= 0:
            continue
        end = stamp.astimezone(IST)
        if end > datetime.now(IST):
            continue
        intervals.add(interval)
        if interval == 15 and end.date().isoformat() > signal_day:
            next_dates.append((end, close))
    confirmation = None
    if next_dates and plan.get('entry') is not None:
        from common.history_status import trading_day
        expected = date.fromisoformat(signal_day) + timedelta(days=1)
        while not trading_day(expected):
            expected += timedelta(days=1)
        rows = sorted((stamp, close) for stamp, close in next_dates if stamp.date() == expected)
        if rows:
            stamp, close = rows[0]
            # A close above the trigger confirms the price condition, not a fill.
            confirmation = {'barEnd': stamp.isoformat(), 'close': close,
                            'confirmed': plan['entry'] <= close <= plan['maxEntry']}
    disclosures = []
    for filename, kind in (('fundamentals.csv', 'Fundamental disclosure'),
                           ('ownership.csv', 'Ownership disclosure'), ('deals.csv', 'Bulk or block deal')):
        for published, row in dated_rows(filename):
            url = row.get('source_url') or ''
            if ((row.get('symbol') or '').strip().upper() == symbol and published <= signal_day
                    and url.startswith('https://') and row.get('summary')):
                disclosures.append({'date': published, 'type': kind, 'summary': row['summary'][:500], 'source': url})
    disclosures.sort(key=lambda row: row['date'], reverse=True)
    return {'intradayIntervals': sorted(intervals), 'nextSessionConfirmation': confirmation,
            'disclosures': disclosures[:20]}
