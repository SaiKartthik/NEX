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
from concurrent.futures import Future, wait
from contextlib import closing, nullcontext
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from common.config import CONFIG
from common.paths import DATA, ROOT

DB = DATA / 'market-history.sqlite3'
CSV_DIR = ROOT / 'Database'
SOURCE = 'https://www.nseindia.com/all-reports'
ARCHIVE = 'https://nsearchives.nseindia.com/content/cm/'
IST = timezone(timedelta(hours=5, minutes=30))
SETTINGS = CONFIG['opportunities']
RETENTION = SETTINGS['retention']
SESSIONS = SETTINGS['default_trading_days']
MAX_ANALYSIS_SESSIONS = SETTINGS['max_trading_days']
CSV_RETENTION_SECONDS = RETENTION['csv_days'] * 24 * 60 * 60
MAX_CSV_FILES = RETENTION['csv_files']
MAX_SQLITE_SESSIONS = RETENTION['sqlite_sessions']
DEFAULT_MARKET_CAP = SETTINGS['default_market_cap_crore']
CSV_NAME = re.compile(r'BhavCopy_NSE_CM_0_0_0_\d{8}_F_0000\.csv\Z')
DOWNLOAD_LOCK = threading.Lock()
ANALYSIS_LOCK = threading.Lock()
ACTIVE_ANALYSES = {}
# Remember missing archives briefly so holidays do not trigger repeated downloads.
MISSING_ARCHIVES = {}
SCHEMA = '''CREATE TABLE IF NOT EXISTS prices (
    date TEXT NOT NULL, symbol TEXT NOT NULL, series TEXT NOT NULL,
    close REAL NOT NULL, volume REAL, turnover REAL, imported_at TEXT NOT NULL,
    PRIMARY KEY (date, symbol, series))'''


def prune_csv_cache(now=None):
    """Remove expired NSE CSVs and apply the configured file limit.

    Age is measured from when the file was saved, not its trading date.
    Called at startup or while holding DOWNLOAD_LOCK. Other files are never removed.
    """
    if not CSV_DIR.exists():
        return 0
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
    return min(len(files), MAX_CSV_FILES)


def prune_sqlite_history(now=None, *, compact=True):
    """Apply the configured age and session limits to imported prices."""
    if not DB.exists():
        return 0
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=RETENTION['sqlite_days'])).isoformat()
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
            """, (MAX_SQLITE_SESSIONS,))
            removed = connection.total_changes - before
        # Runtime requests can reuse freed pages. Full compaction can wait for startup.
        if removed and compact:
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


def opportunity_settings():
    """Return the analysis defaults used by the browser and API."""
    return {
        'date': analysis_date(SETTINGS['default_date'] or None).isoformat(),
        'days': session_count(),
        'maxDays': MAX_ANALYSIS_SESSIONS,
        'minMarketCap': market_cap_threshold(DEFAULT_MARKET_CAP),
        'minTurnover': SETTINGS['min_average_turnover_rupees'],
        'topSectors': SETTINGS['top_sector_limit'],
        'progressTimeout': SETTINGS['progress_timeout_seconds'],
    }


def session_count(value=SESSIONS):
    try:
        count = int(value)
    except (ValueError, TypeError):
        raise ValueError(f'Enter a whole number of trading days from 2 to {MAX_ANALYSIS_SESSIONS}.') from None
    if not 2 <= count <= MAX_ANALYSIS_SESSIONS:
        raise ValueError(f'Enter a whole number of trading days from 2 to {MAX_ANALYSIS_SESSIONS}.')
    return count


def market_cap_threshold(value):
    threshold = number(str(value))
    if threshold is None:
        raise ValueError('Enter a non-negative market cap in ₹ crore.')
    return threshold


def import_csv(text, trading_date, *, replace=True, db=None):
    db = DB if db is None else db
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
    db.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(db)) as connection:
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


def fetch_and_index_day(day, db, destination, deadline, on_progress, available, sessions):
    """Fetch and publish one missing report, sharing it with other requests."""
    if DOWNLOAD_LOCK.locked() and on_progress:
        on_progress('waiting', f'Waiting to check NSE for the {day} report.', available, sessions)
    while not DOWNLOAD_LOCK.acquire(timeout=max(0, min(5, deadline - time.monotonic()))):
        if time.monotonic() >= deadline:
            return False, False
        if on_progress:
            on_progress('waiting', f'Waiting to check NSE for the {day} report.', available, sessions)
    try:
        # A concurrent request may have saved this report while we waited.
        if db.is_file():
            with closing(sqlite3.connect(db)) as connection:
                if connection.execute('SELECT 1 FROM prices WHERE date = ? LIMIT 1',
                                      (day.isoformat(),)).fetchone():
                    return True, False
        if MISSING_ARCHIVES.get(day, 0) > time.monotonic() and not destination.is_file():
            return False, False
        downloaded = False

        def report_download():
            nonlocal downloaded
            downloaded = True
            if on_progress:
                on_progress('downloading', f'Checking NSE for the {day} report.', available, sessions)

        text = download_day(day, allow_network=time.monotonic() < deadline, on_download=report_download)
        if text is None:
            if downloaded:
                ttl = 900 if day >= datetime.now(IST).date() - timedelta(days=1) else 86400
                MISSING_ARCHIVES[day] = time.monotonic() + ttl
                if len(MISSING_ARCHIVES) > 512:
                    del MISSING_ARCHIVES[next(iter(MISSING_ARCHIVES))]
            return False, False
        import_csv(text, day.isoformat(), replace=False, db=db)
        if not destination.is_file():
            temp_path = None
            try:
                with NamedTemporaryFile(mode='w', encoding='utf-8', newline='', dir=CSV_DIR, delete=False) as file:
                    temp_path = Path(file.name)
                    file.write(text)
                temp_path.replace(destination)
            finally:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)
            if sum(1 for path in CSV_DIR.iterdir() if CSV_NAME.fullmatch(path.name)) > MAX_CSV_FILES:
                prune_csv_cache()
        return True, downloaded
    finally:
        DOWNLOAD_LOCK.release()


def sync_history(cutoff, sessions, *, start=None, on_progress=None, db=None, allow_network=True):
    """Reuse saved reports and fill gaps by session count or a fixed calendar range."""
    db = DB if db is None else db
    span = (cutoff - start).days + 1 if start is not None else min(sessions * 2 + 30, cutoff.toordinal())
    if start is not None:
        sessions = sum((cutoff - timedelta(days=offset)).weekday() < 5 for offset in range(span))
    if on_progress:
        on_progress('checking', 'Preparing saved NSE history.', 0, sessions)
    existing = set()
    if db.exists():
        with closing(sqlite3.connect(db)) as connection:
            connection.execute(SCHEMA)
            existing = {row[0] for row in connection.execute('SELECT DISTINCT date FROM prices')}

    deadline = time.monotonic() + SETTINGS['download_budget_seconds']
    available = 0
    warning = None
    rate_limited = False
    reached_budget = False
    for offset in range(span):
        day = cutoff - timedelta(days=offset)
        key = day.isoformat()
        ready = key in existing
        downloaded = False
        try:
            if not ready:
                text = download_day(day, allow_network=False)
                if text is not None:
                    import_csv(text, key, replace=False, db=db)
                    ready = True
                elif allow_network and not rate_limited and day.weekday() < 5:
                    if time.monotonic() < deadline:
                        CSV_DIR.mkdir(exist_ok=True)
                        destination = CSV_DIR / f'BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv'
                        ready, downloaded = fetch_and_index_day(
                            day, db, destination, deadline, on_progress, available, sessions)
                    reached_budget |= not ready and time.monotonic() >= deadline
        except (OSError, ValueError, KeyError, csv.Error, zipfile.BadZipFile) as error:
            rate_limited = rate_limited or getattr(error, 'code', None) == 429
            if not warning:
                warning = f'Could not fetch or index the NSE report for {key} ({getattr(error, "code", type(error).__name__)}).'
        if not ready:
            continue
        available += 1
        if on_progress and (start is None or downloaded or available % 20 == 0):
            action = 'Downloaded' if downloaded else 'Using saved report'
            target = f'{available} reports ready' if start is not None else f'{available} of {sessions} reports ready'
            on_progress('saved', f'{action} for {key}. {target}.', available, sessions)
        if start is None and available == sessions:
            break
    if available < sessions and reached_budget:
        detail = 'The NSE download time limit was reached. Retry to continue with the saved reports.'
        warning = ' '.join(filter(None, (warning, detail)))
    return available, warning


def analyze(cutoff, sessions, min_market_cap, *, local=False, on_progress=None):
    """Share an in-flight analysis only when all request parameters match."""
    key = (cutoff, sessions, min_market_cap, local)
    with ANALYSIS_LOCK:
        result = ACTIVE_ANALYSES.get(key)
        leader = result is None
        if leader:
            result = ACTIVE_ANALYSES[key] = Future()
    if not leader:
        while not result.done():
            if on_progress:
                on_progress('waiting', 'An identical analysis is running. This tab will receive the same result.')
            wait([result], timeout=5)
        # Each route can add response metadata without modifying the shared result.
        return result.result().copy()

    try:
        data = run_analysis(cutoff, sessions, min_market_cap, local=local, on_progress=on_progress)
        result.set_result(data)
        return data.copy()
    except BaseException as error:
        result.set_exception(error)
        raise
    finally:
        with ANALYSIS_LOCK:
            del ACTIVE_ANALYSES[key]


def run_analysis(cutoff, sessions, min_market_cap, *, local, on_progress):
    workspace = TemporaryDirectory() if sessions > MAX_SQLITE_SESSIONS else nullcontext()
    with workspace as directory:
        db = Path(directory) / 'analysis.sqlite3' if directory else None
        if db is not None and DB.is_file():
            # Reuse indexed sessions without expanding the persistent cache.
            with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True)) as source:
                with closing(sqlite3.connect(db)) as target:
                    source.backup(target)
        warning = None
        if db is not None or not local:
            # A cached request can finish even if another request is fetching from NSE.
            if local or DOWNLOAD_LOCK.locked():
                available, warning = sync_history(cutoff, sessions, on_progress=on_progress, db=db, allow_network=False)
                if not local and available == sessions:
                    warning = 'Analysis used saved reports while another request was downloading.'
            else:
                available = 0
            if not local and available < sessions:
                _, warning = sync_history(cutoff, sessions, on_progress=on_progress, db=db)
        if on_progress:
            on_progress('coverage', 'Checking saved report coverage…')
        result = screen(cutoff=cutoff, sessions=sessions, min_market_cap=min_market_cap, db=db,
                        on_progress=on_progress)
    if db is None and not local:
        if on_progress:
            on_progress('cleanup', 'Applying saved history retention…')
        prune_sqlite_history(compact=False)
    result['warning'] = ' '.join(filter(None, (warning, result['warning']))) or None
    return result


def screen(min_turnover=SETTINGS['min_average_turnover_rupees'], *, cutoff=None, sessions=SESSIONS,
           min_market_cap=None, db=None, on_progress=None):
    db = DB if db is None else db
    cutoff = cutoff or analysis_date()
    sessions = session_count(sessions)
    empty = {'rows': [], 'topStocks': [], 'sectors': [], 'sessions': 0, 'requiredSessions': sessions, 'asOf': None, 'warning': 'No NSE history available for this date. Check the download message and try again.'}
    if not db.exists():
        return empty
    with closing(sqlite3.connect(db)) as connection:
        connection.execute(SCHEMA)
        connection.execute('BEGIN')
        dates = [r[0] for r in connection.execute('SELECT DISTINCT date FROM prices WHERE date <= ? ORDER BY date DESC LIMIT ?', (cutoff.isoformat(), sessions))]
        if not dates:
            return empty
        latest = dates[0]
        results = []
        if len(dates) == sessions:
            if on_progress:
                on_progress('screening', f'Ranking stocks across {sessions} saved trading sessions…')
            # Let SQLite aggregate each symbol instead of sending every daily row to Python.
            rows = connection.execute("""
                SELECT symbol, MAX(CASE WHEN date = ? THEN close END),
                       MAX(CASE WHEN date = ? THEN close END), AVG(turnover)
                FROM prices
                WHERE date BETWEEN ? AND ? AND series = 'EQ'
                GROUP BY symbol
                HAVING COUNT(*) = ? AND COUNT(turnover) = ? AND AVG(turnover) >= ?
            """, (latest, dates[-1], dates[-1], latest, sessions, sessions, min_turnover))
            for symbol, close, first_close, avg_turnover in rows:
                if close is None or first_close is None or first_close <= 0:
                    continue
                change = (close / first_close - 1) * 100
                if change <= 0:
                    continue
                results.append({'symbol': symbol, 'close': close, 'change': round(change, 2),
                                'change20': round(change, 2), 'avgTurnover': round(avg_turnover), 'asOf': latest})
    results.sort(key=lambda row: (-row['change20'], row['symbol']))
    warning = None if len(dates) >= sessions else f'Only {len(dates)} of {sessions} requested sessions are available. Run the analysis again to continue downloading.'
    if (cutoff - date.fromisoformat(latest)).days > 4:
        warning = (warning + ' ' if warning else '') + f'Latest imported trading day is {latest}; check for missing sessions.'
    if min_market_cap is not None and results:
        if on_progress:
            on_progress('reference', 'Applying market cap and sector information…')
        results, reference_warning = enrich_gainers(results, latest, min_market_cap)
        warning = ' '.join(filter(None, (warning, reference_warning))) or None
    counts = Counter(row.get('sector') or 'Unclassified' for row in results)
    sectors = [{'name': name, 'gainers': count} for name, count in
               sorted(counts.items(), key=lambda item: (-item[1], item[0]))]
    return {'rows': results[:SETTINGS['result_limit']], 'topStocks': results[:SETTINGS['top_stock_limit']], 'sectors': sectors,
            'matches': len(results), 'sessions': len(dates), 'requiredSessions': sessions, 'asOf': latest,
            'source': SOURCE, 'warning': warning,
            'method': f'Price change from the first to last of {sessions} trading days ({sessions-1} intervals). Positive returns and average daily traded value of at least ₹{min_turnover / 10_000_000:g} crore. Unadjusted prices exclude dividends and corporate actions.'}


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
