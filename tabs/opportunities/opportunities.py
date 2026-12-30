"""Local, dated NSE daily-price import and transparent opportunity screening."""
import csv
import io
import math
import re
import sqlite3
import time
import zipfile
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from common.config import CONFIG
from common.equity_store import DB, SCHEMA
from common.paths import DATA, REPORTS

CSV_DIR = REPORTS
SOURCE = 'https://www.nseindia.com/all-reports'
ARCHIVE = 'https://nsearchives.nseindia.com/content/cm/'
IST = timezone(timedelta(hours=5, minutes=30))
SETTINGS = CONFIG['opportunities']
RETENTION = SETTINGS['retention']
SESSIONS = SETTINGS['default_trading_days']
MAX_ANALYSIS_SESSIONS = SETTINGS['max_trading_days']
CSV_RETENTION_SECONDS = RETENTION['csv_days'] * 24 * 60 * 60
MAX_CSV_FILES = RETENTION['csv_files']
DEFAULT_MARKET_CAP = SETTINGS['default_market_cap_crore']
CSV_NAME = re.compile(r'BhavCopy_NSE_CM_0_0_0_\d{8}_F_0000\.csv\Z')
# Remember missing archives briefly so holidays do not trigger repeated downloads.
MISSING_ARCHIVES = {}
def prune_csv_cache(now=None, *, preferred_files=()):
    """Remove expired NSE CSVs and apply the configured file limit.

    Age is measured from when the file was saved, not its trading date.
    Called at startup or by the history worker. Other files are never removed.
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
    files.sort(key=lambda entry: (entry[1] in preferred_files, entry[0], entry[1]), reverse=True)
    for _, _, path in files[MAX_CSV_FILES:]:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    return min(len(files), MAX_CSV_FILES)


def prune_sqlite_history(now=None):
    """Expire equity history by trading date, with room for the analysis baseline."""
    if not DB.exists():
        return 0
    now = now or datetime.now(IST)
    cutoff = historical_start(now.date()) - timedelta(days=45)
    with closing(sqlite3.connect(DB, timeout=15)) as connection, connection:
        connection.execute('DELETE FROM reports WHERE day < ?', (cutoff.isoformat(),))
        return connection.execute('DELETE FROM daily WHERE day < ?', (cutoff.isoformat(),)).rowcount


def historical_start(end):
    """Return the calendar date five years before the supplied session."""
    return end.replace(year=end.year - 5, day=28 if end.month == 2 and end.day == 29 else end.day)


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
        'period': SETTINGS.get('default_period', '5y'),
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
        opening, high, low = (number(field(raw, legacy, modern))
                              for legacy, modern in [('OPEN', 'OpnPric'), ('HIGH', 'HghPric'), ('LOW', 'LwPric')])
        volume = number(field(raw, 'TOTTRDQTY', 'TtlTradgVol'))
        if (None in (opening, high, low, volume) or low <= 0
                or not low <= min(opening, close) <= max(opening, close) <= high):
            opening = high = low = None
        rows.append((trading_date, symbol, field(raw, 'FinInstrmNm') or symbol, field(raw, 'ISIN'),
                     opening, high, low, close, number(field(raw, 'PREVCLOSE', 'PrvsClsgPric')),
                     volume, number(field(raw, 'TOTTRDVAL', 'TtlTrfVal'))))
    if not rows:
        raise ValueError('No EQ stocks with valid closing prices were found.')
    has_candles = any(row[4] is not None for row in rows)
    db.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(db)) as connection:
        with connection:
            connection.executescript(SCHEMA)
            # Acquire the write lock before checking for a simultaneous manual import.
            connection.execute('BEGIN IMMEDIATE')
            if replace:
                connection.execute('DELETE FROM daily WHERE day = ?', (trading_date,))
                connection.execute('DELETE FROM reports WHERE day = ?', (trading_date,))
            elif has_candles:
                if connection.execute('SELECT 1 FROM reports WHERE day = ?', (trading_date,)).fetchone():
                    return {'date': trading_date, 'stocks': 0, 'source': SOURCE}
            elif connection.execute('SELECT 1 FROM prices WHERE date = ? LIMIT 1', (trading_date,)).fetchone():
                return {'date': trading_date, 'stocks': 0, 'source': SOURCE}
            connection.executemany('INSERT OR REPLACE INTO daily VALUES (?,?,?,?,?,?,?,?,?,?,?)', rows)
            if has_candles:
                stamp = 'imported:' + datetime.now(timezone.utc).isoformat()
                connection.execute('INSERT OR IGNORE INTO reports VALUES (?, ?)', (trading_date, stamp))
    return {'date': trading_date, 'stocks': len(rows), 'source': SOURCE}


def download_day(day, *, allow_network=True, on_download=None):
    name = report_filename(day)
    local = CSV_DIR / name
    if local.is_file():
        return local.read_text(encoding='utf-8-sig')
    legacy = DATA / 'downloads' / name
    if legacy.is_file():
        return legacy.read_text(encoding='utf-8-sig')
    if not allow_network:
        return None
    if on_download:
        on_download()
    legacy_format = day < date(2024, 7, 8)
    if legacy_format:
        month = day.strftime('%b').upper()
        name = f'cm{day.day:02}{month}{day.year}bhav.csv'
        url = f'https://nsearchives.nseindia.com/content/historical/EQUITIES/{day.year}/{month}/{name}.zip'
    else:
        url = ARCHIVE + name + '.zip'
    try:
        request = Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/zip'})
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


def report_filename(day):
    return f'BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv'


def fetch_and_index_day(day, db, destination, deadline, on_progress, available, sessions, preferred_files):
    """Publish a dated CSV and its SQLite rows from the single history worker."""
    if (MISSING_ARCHIVES.get(day, 0) > time.monotonic()
            and not destination.is_file()):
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
            recent_retry = max(300, int(CONFIG.get('nse_updates', {}).get('daily_report_seconds', 300)))
            ttl = recent_retry if day >= datetime.now(IST).date() - timedelta(days=1) else 86400
            MISSING_ARCHIVES[day] = time.monotonic() + ttl
            if len(MISSING_ARCHIVES) > 512:
                del MISSING_ARCHIVES[next(iter(MISSING_ARCHIVES))]
        return False, False
    import_csv(text, day.isoformat(), replace=False, db=db)
    if destination.name in preferred_files and not destination.is_file():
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
            prune_csv_cache(preferred_files=preferred_files)
    return True, downloaded


def sync_history(cutoff, sessions, *, start=None, on_progress=None, db=None, allow_network=True,
                 scheduled_days=None, required_csv_days=()):
    """Reuse saved reports and fill gaps by session count or a fixed calendar range."""
    db = DB if db is None else db
    span = (cutoff - start).days + 1 if start is not None else min(sessions * 2 + 30, cutoff.toordinal())
    if start is not None:
        sessions = len(scheduled_days) if scheduled_days is not None else sum(
            (cutoff - timedelta(days=offset)).weekday() < 5 for offset in range(span))
    preferred_files = {report_filename(day) for day in required_csv_days}
    if on_progress:
        on_progress('checking', 'Preparing saved NSE history.', 0, sessions)
    existing = set()
    if db.exists():
        with closing(sqlite3.connect(db)) as connection:
            connection.executescript(SCHEMA)
            query = 'SELECT day FROM reports' if scheduled_days is not None else 'SELECT DISTINCT date FROM prices'
            existing = {row[0] for row in connection.execute(query)}

    deadline = time.monotonic() + SETTINGS['download_budget_seconds']
    available = 0
    latest = None
    warning = None
    rate_limited = False
    reached_budget = False
    for offset in range(span):
        day = cutoff - timedelta(days=offset)
        if scheduled_days is not None and day not in scheduled_days:
            continue
        key = day.isoformat()
        destination = CSV_DIR / report_filename(day)
        missing_csv = destination.name in preferred_files and not destination.is_file()
        ready = key in existing and not missing_csv
        downloaded = False
        try:
            if not ready:
                text = None if missing_csv else download_day(day, allow_network=False)
                if text is not None:
                    import_csv(text, key, replace=False, db=db)
                    ready = True
                elif allow_network and not rate_limited and (
                    scheduled_days is not None or day.weekday() < 5
                ):
                    if time.monotonic() < deadline:
                        CSV_DIR.mkdir(exist_ok=True)
                        ready, downloaded = fetch_and_index_day(
                            day, db, destination, deadline, on_progress, available, sessions, preferred_files)
                    if not ready and time.monotonic() >= deadline:
                        reached_budget = True
        except (OSError, ValueError, KeyError, csv.Error, zipfile.BadZipFile) as error:
            rate_limited = rate_limited or getattr(error, 'code', None) == 429
            if not warning:
                warning = f'Could not fetch or index the NSE report for {key} ({getattr(error, "code", type(error).__name__)}).'
        if not ready:
            continue
        if latest is None:
            latest = key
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
    return available, warning, latest


def screen(min_turnover=SETTINGS['min_average_turnover_rupees'], *, cutoff=None, sessions=SESSIONS,
           min_market_cap=None, db=None, on_progress=None, partial_since=None, calendar_window=False):
    db = DB if db is None else db
    cutoff = cutoff or analysis_date()
    if not calendar_window:
        sessions = session_count(sessions)
    empty = {'rows': [], 'topStocks': [], 'sectors': [], 'sessions': 0, 'requiredSessions': sessions, 'asOf': None, 'warning': 'No NSE history available for this date. Check the download message and try again.'}
    if not db.exists():
        return empty
    with closing(sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
        connection.execute('BEGIN')
        dates = [r[0] for r in connection.execute(
            'SELECT DISTINCT date FROM prices WHERE date BETWEEN ? AND ? ORDER BY date DESC LIMIT ?',
            (partial_since.isoformat() if partial_since else '0001-01-01', cutoff.isoformat(),
             -1 if calendar_window else sessions))]
        if not dates:
            return empty
        latest = dates[0]
        results = []
        used_sessions = len(dates)
        if used_sessions >= 2 and (partial_since is not None or used_sessions == sessions):
            if on_progress:
                on_progress('screening', f'Ranking stocks across {used_sessions} saved trading sessions…')
            # Let SQLite aggregate each symbol instead of sending every daily row to Python.
            rows = connection.execute("""
                SELECT symbol, MAX(CASE WHEN date = ? THEN close END),
                       MAX(CASE WHEN date = ? THEN close END), AVG(turnover)
                FROM prices
                WHERE date BETWEEN ? AND ? AND series = 'EQ'
                GROUP BY symbol
                HAVING COUNT(*) = ? AND COUNT(turnover) = ? AND AVG(turnover) >= ?
            """, (latest, dates[-1], dates[-1], latest, used_sessions, used_sessions, min_turnover))
            for symbol, close, first_close, avg_turnover in rows:
                if close is None or first_close is None or first_close <= 0:
                    continue
                change = (close / first_close - 1) * 100
                if change <= 0:
                    continue
                results.append({'symbol': symbol, 'close': close, 'change': round(change, 2),
                                'change20': round(change, 2), 'avgTurnover': round(avg_turnover), 'asOf': latest})
    results.sort(key=lambda row: (-row['change20'], row['symbol']))
    warning = None if len(dates) >= sessions else f'Only {len(dates)} of {sessions} requested sessions are saved. Results use the available sessions.'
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
            'matches': len(results), 'sessions': len(dates), 'requiredSessions': sessions, 'asOf': latest, 'fromDate': dates[-1],
            'source': SOURCE, 'warning': warning,
            'method': f'Price change from the first to last of {used_sessions} saved trading days ({used_sessions-1} intervals). Positive returns and average daily traded value of at least ₹{min_turnover / 10_000_000:g} crore. Unadjusted prices exclude dividends and corporate actions.'}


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
