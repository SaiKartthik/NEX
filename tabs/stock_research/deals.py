"""Retrieve dated bulk and block disclosures from the NSE CSV archive."""
import csv
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import io
from threading import Lock
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from common.config import CONFIG
from tabs.opportunities.opportunities import historical_start
from tabs.stock_research.research import numeric, valid_symbol

SOURCE = 'https://www.nseindia.com/report-detail/display-bulk-and-block-deals'
ARCHIVE = 'https://www.nseindia.com/api/historicalOR/bulk-block-short-deals'
IST = timezone(timedelta(hours=5, minutes=30))
MAX_BYTES = 16 * 1024 * 1024
CACHE_SECONDS = 300
RETRY_SECONDS = 60
LOOKBACK = max(1, min(1830, CONFIG.get('stock_research', {}).get('deals_lookback_days', 1830)))
CACHE = {}
RETRY_AFTER = {}
LOCKS = {'Bulk': Lock(), 'Block': Lock()}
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
    key = kind, start, end
    with LOCKS[kind]:
        saved = CACHE.get(key)
        now = monotonic()
        ttl = CACHE_SECONDS if end.year == datetime.now(IST).year else 86400
        if saved is not None and now - saved[2] < ttl:
            return saved[3].get(symbol, []), 'available', saved[4]
        for expired in [entry for entry in tuple(RETRY_AFTER) if entry[0] == kind and RETRY_AFTER[entry] <= now]:
            del RETRY_AFTER[expired]
        if now >= RETRY_AFTER.get(key, 0):
            try:
                rows = download_report(kind, start, end)
            except (OSError, ValueError, csv.Error, AttributeError):
                RETRY_AFTER[key] = monotonic() + RETRY_SECONDS
            else:
                fetched_at = datetime.now(timezone.utc).isoformat()
                CACHE[key] = (start, end, monotonic(), rows, fetched_at)
                entries = [entry for entry in tuple(CACHE) if entry[0] == kind]
                for old in entries[:-7]:
                    CACHE.pop(old, None)
                RETRY_AFTER.pop(key, None)
                return rows.get(symbol, []), 'available', fetched_at
        if saved is not None:
            return saved[3].get(symbol, []), 'saved', saved[4]
        return [], 'unavailable', None


def historical_deals(symbol):
    symbol = valid_symbol(symbol)
    end = datetime.now(IST).date()
    start = max(historical_start(end), end - timedelta(days=LOOKBACK - 1))

    def collect(kind):
        rows, periods, stamps = [], [], []
        for year in range(start.year, end.year + 1):
            first = max(start, date(year, 1, 1))
            last = min(end, date(year, 12, 31))
            deals, state, stamp = history_for_kind(kind, first, last, symbol)
            rows.extend(deals)
            periods.append({'from': first.isoformat(), 'to': last.isoformat(), 'state': state})
            if stamp:
                stamps.append(stamp)
        return rows, periods, max(stamps, default=None)

    kinds = ('Bulk', 'Block')
    rows, coverage, fetched_at, periods = [], {}, {}, {}
    with ThreadPoolExecutor(max_workers=2) as workers:
        for kind, (deals, windows, retrieved) in zip(kinds, workers.map(collect, kinds)):
            rows.extend(deals)
            periods[kind] = windows
            fetched_at[kind] = retrieved
            states = {window['state'] for window in windows}
            coverage[kind] = next(iter(states)) if len(states) == 1 else 'partial'
    return {'rows': sorted(rows, key=lambda row: row['date'], reverse=True),
            'fromDate': start.isoformat(), 'toDate': end.isoformat(),
            'coverage': coverage, 'periods': periods, 'fetchedAt': fetched_at, 'source': SOURCE}
