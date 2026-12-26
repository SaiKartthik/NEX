"""Local, dated NSE daily-price import and transparent opportunity screening."""
import csv
import io
import math
import re
import sqlite3
import threading
import time
import zipfile
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from common.paths import DATA, ROOT

DB = DATA / 'market-history.sqlite3'
CSV_DIR = ROOT / 'Database'
SOURCE = 'https://www.nseindia.com/all-reports'
ARCHIVE = 'https://nsearchives.nseindia.com/content/cm/'
IST = timezone(timedelta(hours=5, minutes=30))
SESSIONS = 21
CSV_RETENTION_SECONDS = 30 * 24 * 60 * 60
MAX_CSV_FILES = 100
DEFAULT_MARKET_CAP = 10_000
CSV_NAME = re.compile(r'BhavCopy_NSE_CM_0_0_0_\d{8}_F_0000\.csv\Z')
SYNC_LOCK = threading.Lock()
last_sync = None
sync_warning = None
SCHEMA = '''CREATE TABLE IF NOT EXISTS prices (
    date TEXT NOT NULL, symbol TEXT NOT NULL, series TEXT NOT NULL,
    close REAL NOT NULL, volume REAL, turnover REAL, imported_at TEXT NOT NULL,
    PRIMARY KEY (date, symbol, series))'''


def prune_csv_cache(now=None):
    """Remove expired NSE CSVs, then retain at most the 100 newest files.

    Age is measured from when the file was saved, not its trading date.
    Called while holding SYNC_LOCK. Other files are never removed.
    """
    if not CSV_DIR.exists():
        return
    now = time.time() if now is None else now
    files = []
    for path in CSV_DIR.iterdir():
        if path.is_symlink() or not path.is_file() or not CSV_NAME.fullmatch(path.name):
            continue
        try:
            modified = path.stat().st_mtime
            if now - modified >= CSV_RETENTION_SECONDS:
                path.unlink()
            else:
                files.append((modified, path.name, path))
        except FileNotFoundError:
            continue
    files.sort(reverse=True)
    for _, _, path in files[MAX_CSV_FILES:]:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def prune_sqlite_history(now=None):
    """Retain sessions imported within 30 days, up to the 100 newest sessions."""
    if not DB.exists():
        return 0
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=30)).isoformat()
    with closing(sqlite3.connect(DB, timeout=15)) as connection:
        connection.execute(SCHEMA)
        with connection:
            connection.execute('BEGIN IMMEDIATE')
            before = connection.total_changes
            connection.execute("""
                DELETE FROM prices WHERE date IN (
                    SELECT date FROM prices GROUP BY date
                    HAVING MAX(julianday(imported_at)) IS NULL
                       OR MAX(julianday(imported_at)) <= julianday(?)
                )
            """, (cutoff,))
            connection.execute("""
                DELETE FROM prices WHERE date IN (
                    SELECT date FROM prices GROUP BY date
                    ORDER BY MAX(julianday(imported_at)) DESC, date DESC
                    LIMIT -1 OFFSET ?
                )
            """, (MAX_CSV_FILES,))
            removed = connection.total_changes - before
        if removed:
            connection.execute('VACUUM')
        return removed


def field(row, *names):
    for name in names:
        value = row.get(name.lower())
        if value is not None and str(value).strip():
            return str(value).strip()
    return ''


def number(value):
    try:
        result = float(value.replace(',', ''))
        return result if math.isfinite(result) and result >= 0 else None
    except (AttributeError, ValueError):
        return None


def analysis_date(value=None):
    today = datetime.now(IST).date()
    if value is None:
        return today
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError('Choose a valid trading date.') from None
    if day > today:
        raise ValueError('Trading date cannot be in the future.')
    return day


def session_count(value=21):
    try:
        count = int(value)
    except (ValueError, TypeError):
        raise ValueError('Enter a whole number of trading days from 2 to 100.') from None
    if not 2 <= count <= 100:
        raise ValueError('Enter a whole number of trading days from 2 to 100.')
    return count


def market_cap_threshold(value):
    threshold = number(str(value))
    if threshold is None:
        raise ValueError('Enter a non-negative market cap in ₹ crore.')
    return threshold


def import_csv(text, trading_date, *, replace=True):
    day = analysis_date(trading_date)
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    if not reader.fieldnames:
        raise ValueError('The NSE daily equity CSV is empty.')
    reader.fieldnames = [re.sub(r'[^a-z0-9]', '', h.lower()) for h in reader.fieldnames]
    if not {'symbol', 'tckrsymb'}.intersection(reader.fieldnames):
        raise ValueError('Expected an NSE daily equity CSV with SYMBOL or TckrSymb and a closing price.')
    trading_date = day.isoformat()
    imported_at = datetime.now(timezone.utc).isoformat()
    rows = []
    for raw in reader:
        symbol = field(raw, 'SYMBOL', 'TckrSymb').upper()
        series = field(raw, 'SERIES', 'SctySrs').upper()
        close = number(field(raw, 'CLOSE', 'ClsPric'))
        if not re.fullmatch(r'[A-Z0-9&.\-]{1,32}', symbol) or series != 'EQ' or close is None or close <= 0:
            continue
        raw_date = field(raw, 'TradDt', 'TIMESTAMP')
        if raw_date:
            parsed = None
            for fmt in ('%Y-%m-%d', '%d-%b-%Y', '%d-%b-%y'):
                try:
                    parsed = datetime.strptime(raw_date, fmt).date()
                    break
                except ValueError:
                    pass
            if parsed is None or parsed != day:
                raise ValueError('CSV trading date does not match the selected date.')
        rows.append((trading_date, symbol, series, close,
                     number(field(raw, 'TOTTRDQTY', 'TtlTradgVol')),
                     number(field(raw, 'TOTTRDVAL', 'TtlTrfVal')),
                     imported_at))
    if not rows:
        raise ValueError('No EQ stocks with valid closing prices were found.')
    DB.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(DB)) as connection:
        with connection:
            connection.execute(SCHEMA)
            # Acquire the write lock before checking for a simultaneous manual import.
            connection.execute('BEGIN IMMEDIATE')
            if replace:
                connection.execute('DELETE FROM prices WHERE date = ?', (trading_date,))
            elif connection.execute('SELECT 1 FROM prices WHERE date = ? LIMIT 1', (trading_date,)).fetchone():
                return {'date': trading_date, 'stocks': 0, 'source': SOURCE}
            connection.executemany('INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?)', rows)
    return {'date': trading_date, 'stocks': len(rows), 'source': SOURCE}


def download_day(day, *, allow_network=True, on_download=None):
    name = f'BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv'
    local = CSV_DIR / name
    if local.is_file():
        return local.read_text(encoding='utf-8-sig')
    legacy = DATA / 'downloads' / name
    if legacy.is_file():
        return legacy.read_text(encoding='utf-8-sig')
    if not allow_network or day.weekday() >= 5:
        return None
    if on_download:
        on_download()
    try:
        request = Request(ARCHIVE + name + '.zip', headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/zip'})
        with urlopen(request, timeout=8) as response:
            content = response.read(4_000_001)
    except HTTPError as error:
        with error:
            if error.code in (404, 410):
                return None
            raise
    if len(content) > 4_000_000:
        raise ValueError('NSE archive is too large.')
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        entry = archive.getinfo(name)
        if entry.file_size > 4_000_000:
            raise ValueError('NSE daily CSV is too large.')
        return archive.read(entry).decode('utf-8-sig')


def sync_history(cutoff=None, sessions=21, *, on_progress=None):
    """Save and index up to 21 exchange reports on or before the cutoff."""
    global last_sync, sync_warning
    cutoff = cutoff or analysis_date()
    sessions = session_count(sessions)
    if on_progress and SYNC_LOCK.locked():
        on_progress('waiting', 'Waiting for another history update to finish.', 0, sessions)
    with SYNC_LOCK:
        if on_progress:
            on_progress('checking', 'Preparing saved NSE history.', 0, sessions)
        CSV_DIR.mkdir(exist_ok=True)
        prune_csv_cache()
        prune_sqlite_history()
        if last_sync and last_sync[0] == (cutoff, sessions) and time.monotonic() - last_sync[1] < 10:
            return sync_warning
        sync_warning = None
        existing = set()
        if DB.exists():
            with closing(sqlite3.connect(DB)) as connection:
                connection.execute(SCHEMA)
                existing = {row[0] for row in connection.execute('SELECT DISTINCT date FROM prices')}

        deadline = time.monotonic() + 40
        available = 0
        rate_limited = False
        for offset in range(sessions * 2 + 30):
            if offset >= cutoff.toordinal():
                break
            day = cutoff - timedelta(days=offset)
            key = day.isoformat()
            destination = CSV_DIR / f'BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv'
            downloading = False
            if key not in existing or not destination.is_file():
                if time.monotonic() >= deadline and not sync_warning:
                    sync_warning = 'History download is partial. Refresh later to continue.'
                try:
                    def report_download():
                        nonlocal downloading
                        downloading = True
                        if on_progress:
                            on_progress('downloading', f'Downloading missing files {available + 1} of {sessions} ({key}).',
                                        available, sessions)

                    text = download_day(day, allow_network=not rate_limited and time.monotonic() < deadline,
                                        on_download=report_download)
                    if text is None and key not in existing:
                        continue
                    if text is not None:
                        import_csv(text, key, replace=False)
                        if not destination.is_file():
                            with NamedTemporaryFile(mode='w', encoding='utf-8', newline='', dir=CSV_DIR, delete=False) as file:
                                temp_path = CSV_DIR / file.name
                                file.write(text)
                            temp_path.replace(destination)
                            prune_csv_cache()
                except (OSError, ValueError, KeyError, csv.Error, zipfile.BadZipFile) as error:
                    rate_limited = rate_limited or getattr(error, 'code', None) == 429
                    if not sync_warning:
                        sync_warning = f'Could not fetch or save the NSE report for {key} ({getattr(error, "code", type(error).__name__)}). Results use available history. Try again later.'
                    if key not in existing:
                        continue
            available += 1
            if on_progress and not downloading:
                on_progress('saved', f'Using saved files {available} of {sessions} ({key}).', available, sessions)
            if available == sessions:
                break
        prune_sqlite_history()
        last_sync = ((cutoff, sessions), time.monotonic())
        return sync_warning


def screen(min_turnover=10_000_000, *, cutoff=None, sessions=21, min_market_cap=None):
    cutoff = cutoff or analysis_date()
    sessions = session_count(sessions)
    empty = {'rows': [], 'topStocks': [], 'sectors': [], 'sessions': 0, 'requiredSessions': sessions, 'asOf': None, 'warning': 'No NSE history available for this date. Check the download message and try again.'}
    if not DB.exists():
        return empty
    with closing(sqlite3.connect(DB)) as connection:
        connection.execute(SCHEMA)
        dates = [r[0] for r in connection.execute('SELECT DISTINCT date FROM prices WHERE date <= ? ORDER BY date DESC LIMIT ?', (cutoff.isoformat(), sessions))]
        if not dates:
            return empty
        latest = dates[0]
        rows = connection.execute('SELECT symbol, date, close, volume, turnover FROM prices WHERE date BETWEEN ? AND ? AND series = ? ORDER BY symbol, date DESC', (dates[-1], latest, 'EQ')).fetchall()
    grouped = {}
    for symbol, day, close, volume, turnover in rows:
        grouped.setdefault(symbol, []).append((day, close, volume, turnover))
    results = []
    for symbol, history in grouped.items():
        if len(history) < sessions or history[0][0] != latest or history[-1][0] != dates[-1] or history[-1][1] <= 0:
            continue
        if any(h[3] is None for h in history):
            continue
        avg_turnover = sum(h[3] for h in history) / sessions
        if avg_turnover < min_turnover:
            continue
        change = (history[0][1] / history[-1][1] - 1) * 100
        if change <= 0:
            continue
        results.append({'symbol': symbol, 'close': history[0][1], 'change': round(change, 2), 'change20': round(change, 2),
                        'avgTurnover': round(avg_turnover), 'asOf': latest})
    results.sort(key=lambda row: (-row['change20'], row['symbol']))
    warning = None if len(dates) >= sessions else f'Only {len(dates)} of {sessions} requested sessions are available. Run the analysis again to continue downloading.'
    if (cutoff - date.fromisoformat(latest)).days > 4:
        warning = (warning + ' ' if warning else '') + f'Latest imported trading day is {latest}; check for missing sessions.'
    if min_market_cap is not None and results:
        results, reference_warning = enrich_gainers(results, latest, min_market_cap)
        warning = ' '.join(filter(None, (warning, reference_warning))) or None
    counts = Counter(row.get('sector') or 'Unclassified' for row in results)
    sectors = [{'name': name, 'gainers': count} for name, count in
               sorted(counts.items(), key=lambda item: (-item[1], item[0]))]
    return {'rows': results[:100], 'topStocks': results[:5], 'sectors': sectors,
            'matches': len(results), 'sessions': len(dates), 'requiredSessions': sessions, 'asOf': latest,
            'source': SOURCE, 'warning': warning,
            'method': f'Price change from the first to last of {sessions} trading days ({sessions-1} intervals). Positive returns and average daily traded value of at least ₹1 crore. Unadjusted prices exclude dividends and corporate actions.'}


def enrich_gainers(rows, day, threshold):
    from tabs.opportunities.reference_data import cached_reference, fetch_market_caps, fetch_sectors

    caps, cap_warning = cached_reference('caps', day, lambda: fetch_market_caps(day))
    eligible = []
    unknown = 0
    for row in rows:
        cap = caps.get(row['symbol'])
        unknown += cap is None
        if threshold and (cap is None or cap <= threshold):
            continue
        eligible.append(dict(row, marketCap=cap))
    sectors, sector_warning = cached_reference('sectors', 'nifty-total-market', fetch_sectors) if eligible else ({}, None)
    for row in eligible:
        row['sector'] = sectors.get(row['symbol'], 'Unclassified')
    missing = f'{unknown} gainer(s) were excluded because market cap was unavailable.' if threshold and unknown else None
    return eligible, ' '.join(filter(None, (cap_warning, sector_warning, missing)))
