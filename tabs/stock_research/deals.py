"""Retrieve dated bulk and block disclosures from the NSE CSV archive."""
import csv
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import io
from threading import Lock
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from common.config import CONFIG
from tabs.stock_research.research import numeric, valid_symbol

SOURCE = 'https://www.nseindia.com/report-detail/display-bulk-and-block-deals'
ARCHIVE = 'https://www.nseindia.com/api/historicalOR/bulk-block-short-deals'
IST = timezone(timedelta(hours=5, minutes=30))
MAX_BYTES = 16 * 1024 * 1024
CACHE_SECONDS = 300
RETRY_SECONDS = 60
LOOKBACK = max(1, min(365, CONFIG.get('stock_research', {}).get('deals_lookback_days', 365)))
CACHE = {}
RETRY_AFTER = {}
LOCK = Lock()
FIELDS = {'Date', 'Symbol', 'Client Name', 'Buy / Sell', 'Quantity Traded', 'Trade Price / Wght. Avg. Price'}


def read_report(content, kind, start, end):
    reader = csv.DictReader(io.StringIO(content.decode('utf-8-sig'), newline=''), strict=True)
    reader.fieldnames = [field.strip() for field in reader.fieldnames or []]
    if not FIELDS.issubset(reader.fieldnames):
        raise ValueError('Unexpected NSE deal report columns.')
    by_symbol = defaultdict(list)
    for row in reader:
        day = datetime.strptime(row['Date'].strip(), '%d-%b-%Y').date()
        symbol = row['Symbol'].strip().upper()
        if not start <= day <= end or not symbol:
            raise ValueError('Unexpected NSE deal report row.')
        by_symbol[symbol].append(dict(
            kind=kind, date=day.isoformat(), participant=row['Client Name'].strip(),
            side=row['Buy / Sell'].strip(), quantity=numeric(row['Quantity Traded']),
            price=numeric(row['Trade Price / Wght. Avg. Price']),
        ))
    return dict(by_symbol)


def download_report(kind, start, end):
    query = urlencode({'optionType': kind.lower() + '_deals', 'from': start.strftime('%d-%m-%Y'),
                       'to': end.strftime('%d-%m-%Y'), 'csv': 'true'})
    request = Request(f'{ARCHIVE}?{query}', headers={
        'User-Agent': 'Mozilla/5.0', 'Accept': 'text/csv', 'Referer': SOURCE,
    })
    with urlopen(request, timeout=15) as response:
        content = response.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError('NSE deal report exceeds the download limit.')
    return read_report(content, kind, start, end)


def history_for_kind(kind, start, end, symbol):
    with LOCK:
        saved = CACHE.get(kind)
        now = monotonic()
        same_window = saved is not None and saved[:2] == (start, end)
        if same_window and now - saved[2] < CACHE_SECONDS:
            return saved[3].get(symbol, []), 'available', saved[4]
        retry_window, retry_after = RETRY_AFTER.get(kind, (None, 0))
        if retry_window != (start, end) or now >= retry_after:
            try:
                rows = download_report(kind, start, end)
            except (OSError, ValueError, csv.Error, AttributeError):
                RETRY_AFTER[kind] = ((start, end), monotonic() + RETRY_SECONDS)
            else:
                fetched_at = datetime.now(timezone.utc).isoformat()
                CACHE[kind] = (start, end, monotonic(), rows, fetched_at)
                RETRY_AFTER.pop(kind, None)
                return rows.get(symbol, []), 'available', fetched_at
        if same_window:
            return saved[3].get(symbol, []), 'saved', saved[4]
        return [], 'unavailable', None


def historical_deals(symbol):
    symbol = valid_symbol(symbol)
    end = datetime.now(IST).date()
    start = end - timedelta(days=LOOKBACK - 1)
    rows, coverage, fetched_at = [], {}, {}
    for kind in ('Bulk', 'Block'):
        deals, coverage[kind], fetched_at[kind] = history_for_kind(kind, start, end, symbol)
        rows.extend(deals)
    return {'rows': sorted(rows, key=lambda row: row['date'], reverse=True),
            'fromDate': start.isoformat(), 'toDate': end.isoformat(),
            'coverage': coverage, 'fetchedAt': fetched_at, 'source': SOURCE}
