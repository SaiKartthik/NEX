"""Market caps and industry labels used to enrich the opportunity screen."""
import csv
import io
import math
import threading
import time
import zipfile
from datetime import datetime
from urllib.request import Request, urlopen

from common.json_cache import read_json_cache, write_json_cache
from common.paths import DATA

CAP_SOURCE = 'https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/'
SECTOR_SOURCE = 'https://www.niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv'
LOCK = threading.Lock()
MAX_BYTES = 8_000_000


def fetch(url):
    with urlopen(Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=5) as response:
        content = response.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError('Reference report exceeds the download limit.')
    return content


def closing_prices(archive, day):
    """Use traded closes, never the paid-up value fallback in the cap file."""
    prices = {}
    expected = {f'pd{day:%d%m%Y}.csv', f'pd{day:%d%m%y}.csv'}
    name = next((entry for entry in archive.namelist() if entry.lower() in expected), None)
    if name is None or archive.getinfo(name).file_size > MAX_BYTES:
        return prices
    with archive.open(name) as stream:
        reader = csv.DictReader(io.TextIOWrapper(stream, encoding='utf-8-sig', errors='replace'))
        for row in reader:
            symbol = (row.get('SYMBOL') or '').strip()
            series = (row.get('SERIES') or '').strip()
            if not symbol or not series:
                continue
            try:
                price = float(row.get('CLOSE_PRICE') or '')
                volume = int(row.get('NET_TRDQTY') or '')
            except ValueError:
                continue
            if math.isfinite(price) and price > 0 and volume > 0:
                prices[f'{symbol}|{series}'] = price
    return prices


def fetch_market_caps(day, *, all_series=False, prices=None):
    day = datetime.fromisoformat(day)
    with zipfile.ZipFile(io.BytesIO(fetch(f'{CAP_SOURCE}PR{day:%d%m%y}.zip'))) as archive:
        if prices is not None:
            prices.update(closing_prices(archive, day))
        expected = f'mcap{day:%d%m%Y}.csv'
        entry = next((item for item in archive.infolist() if item.filename.lower() == expected), None)
        if entry is None:
            if prices:
                return {}
            raise ValueError('NSE market-cap file is unavailable for this session.')
        if entry.file_size > MAX_BYTES:
            raise ValueError('Market-cap report exceeds the download limit.')
        content = archive.read(entry).decode('utf-8-sig')
    reader = csv.DictReader(io.StringIO(content))
    reader.fieldnames = [field.strip() for field in reader.fieldnames or []]
    expected_date = day.strftime('%d %b %Y').upper()
    caps = {}
    for row in reader:
        if ' '.join((row.get('Trade Date') or '').upper().split()) != expected_date:
            raise ValueError('Unexpected NSE market-cap report date.')
        symbol = row['Symbol'].strip()
        series = row['Series'].strip()
        category = row['Category'].strip().lower()
        if not symbol or not series or category not in ('listed', 'permitted'):
            continue
        if not all_series and (series != 'EQ' or category != 'listed'):
            continue
        try:
            cap = float(row['Market Cap(Rs.)'].replace(',', '')) / 10_000_000
        except (ValueError, AttributeError):
            continue
        if math.isfinite(cap) and cap > 0:
            caps[f'{symbol}|{series}' if all_series else symbol] = cap
    return caps


def fetch_sectors():
    reader = csv.DictReader(io.StringIO(fetch(SECTOR_SOURCE).decode('utf-8-sig')))
    return {row['Symbol'].strip(): row['Industry'].strip()
            for row in reader if row['Symbol'] and row['Industry']}


def cached_reference(name, key, loader):
    path = DATA / f'opportunities-{name}.json'
    with LOCK:
        try:
            saved, _ = read_json_cache(path)
        except (OSError, ValueError):
            saved = {}
        matches = saved.get('key') == key and saved.get('values')
        if matches and (name == 'caps' or time.time() - saved['savedAt'] < 86400):
            return saved['values'], None
        try:
            values = loader()
            if not values:
                raise ValueError('Reference report has no usable rows.')
        except (OSError, ValueError, KeyError, zipfile.BadZipFile, csv.Error):
            return (saved['values'] if matches else {}), f'{name.title()} reference data could not be refreshed.'
        try:
            write_json_cache(path, {'key': key, 'savedAt': time.time(), 'values': values})
        except OSError:
            return values, f'Could not save the {name} reference cache.'
        return values, None
