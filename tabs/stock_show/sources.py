"""Collect dated index, delivery and announcement snapshots from NSE."""
import csv
import io
import json
import logging
import re
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

from common.config import CONFIG
from tabs.opportunities.opportunities import IST
from tabs.stock_show.history import EXTRA, number, report_files

REFERENCE = EXTRA / 'exchange'
INDEX_ARCHIVE = 'https://nsearchives.nseindia.com/content/indices/'
DELIVERY_ARCHIVE = 'https://nsearchives.nseindia.com/archives/equities/mto/'
ANNOUNCEMENTS = 'https://www.nseindia.com/api/corporate-announcements?index=equities'
LARGE_DEALS = 'https://www.nseindia.com/api/snapshot-capital-market-largedeal'
DEALS_SOURCE = 'https://www.nseindia.com/report-detail/display-bulk-and-block-deals'


def fetch(url):
    request = Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': '*/*', 'Referer': 'https://www.nseindia.com/'})
    with closing(urlopen(request, timeout=5)) as response:
        data = response.read(6_000_001)
    if len(data) > 6_000_000:
        raise ValueError('NSE reference report exceeded the size limit.')
    return data.decode('utf-8-sig')


def cache(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(content)
            handle.close()
            temporary.replace(path)
        finally:
            handle.close()
            temporary.unlink(missing_ok=True)


def archive_rows(kind, day, raw):
    if kind == 'indices':
        for row in csv.DictReader(io.StringIO(raw)):
            if row.get('Index Date') == day.strftime('%d-%m-%Y') and row.get('Index Name') and number(row.get('Closing Index Value')):
                yield {'date': day.isoformat(), 'index': row['Index Name'], 'close': row['Closing Index Value']}
    elif len(headers := raw.split('\n', 2)) > 1 and day.strftime('%d%m%Y') in headers[1].split(','):
        for row in csv.reader(io.StringIO(raw)):
            if len(row) >= 7 and row[0] == '20' and row[3].strip() == 'EQ':
                yield {'date': day.isoformat(), 'symbol': row[2].strip(), 'delivery_quantity': row[5],
                       'delivery_percent': row[6]}


def saved_reference(kind):
    for path in sorted(REFERENCE.glob(f'{kind}-*.csv')):
        try:
            with path.open(encoding='utf-8', newline='') as file:
                yield from csv.DictReader(file)
        except (OSError, UnicodeError, csv.Error):
            continue


def announcement_rows(payload):
    if not isinstance(payload, list):
        return
    for row in payload:
        if not isinstance(row, dict) or not row.get('symbol') or not row.get('attchmntFile'):
            continue
        try:
            published = datetime.strptime(row.get('an_dt', ''), '%d-%b-%Y %H:%M:%S').replace(tzinfo=IST)
        except (ValueError, TypeError):
            continue
        headline = str(row.get('attchmntText') or row.get('desc') or '')[:500]
        sentiment = 'neutral'
        if re.search(r'\b(?:rating downgrade|defaulted on|termination of (?:an? )?order)\b', headline, re.I):
            sentiment = 'bearish'
        elif re.search(r'\b(?:has received|has been awarded|bagged)\b.{0,50}\b(?:order|contract)\b', headline, re.I):
            sentiment = 'bullish'
        yield {'symbol': row['symbol'], 'published_at': published.isoformat(), 'event_date': '',
               'source_url': row['attchmntFile'], 'summary': headline, 'verified': '1', 'sentiment': sentiment,
               'category': str(row.get('desc') or 'Disclosure'),
               'relevance': 'Disclosure filed by this listed company.'}


def saved_announcements():
    for path in REFERENCE.glob('announcements-*.json'):
        try:
            yield from announcement_rows(json.loads(path.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            continue


def saved_large_deals(symbol, through):
    for path in sorted(REFERENCE.glob('large-deals-*.json'), reverse=True):
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        for key, kind in (('BULK_DEALS_DATA', 'Bulk deal'), ('BLOCK_DEALS_DATA', 'Block deal')):
            for row in payload.get(key, []):
                if not isinstance(row, dict) or str(row.get('symbol', '')).upper() != symbol:
                    continue
                value = str(row.get('date') or payload.get('as_on_date') or '').strip()
                published_session = None
                for pattern in ('%d-%b-%Y', '%d-%m-%Y', '%Y-%m-%d'):
                    try:
                        published_session = datetime.strptime(value, pattern).date().isoformat()
                        break
                    except ValueError:
                        continue
                if published_session and published_session <= through:
                    yield {'date': published_session, 'type': kind, 'source': DEALS_SOURCE,
                           'summary': ' · '.join(str(row[key]) for key in ('clientName', 'buySell', 'qty', 'watp')
                                                 if row.get(key) is not None)[:500]}


def refresh(stop):
    """Small backfill batches run after the shared NSE history worker publishes coverage."""
    settings = CONFIG.get('stock_show', {})
    if not settings.get('refresh_exchange_references', True):
        return
    dates = sorted(report_files(), reverse=True)
    for kind, count, prefix, template in (
        ('indices', settings.get('index_history_sessions', 30), INDEX_ARCHIVE, 'ind_close_all_%d%m%Y.csv'),
        ('delivery', settings.get('delivery_history_sessions', 7), DELIVERY_ARCHIVE, 'MTO_%d%m%Y.DAT'),
    ):
        deadline = time.monotonic() + 20
        for value in dates[:count]:
            if stop.is_set() or time.monotonic() >= deadline:
                break
            path = REFERENCE / f'{kind}-{value}.csv'
            if path.is_file():
                continue
            try:
                day = datetime.fromisoformat(value).date()
                rows = list(archive_rows(kind, day, fetch(prefix + day.strftime(template))))
                if rows:
                    buffer = io.StringIO()
                    writer = csv.DictWriter(buffer, list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)
                    cache(path, buffer.getvalue())
            except (OSError, ValueError, csv.Error) as error:
                logging.info('Stock Show %s archive for %s unavailable: %s', kind, value, error)
    if not stop.is_set():
        try:
            today = datetime.now(IST).date()
            path = REFERENCE / f'announcements-{today.isoformat()}.json'
            if not path.is_file() or time.time() - path.stat().st_mtime > 900:
                payload = json.loads(fetch(ANNOUNCEMENTS))
                if isinstance(payload, list):
                    prior = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else []
                    merged = {row.get('attchmntFile'): row for row in [*prior, *payload]
                              if isinstance(row, dict) and row.get('attchmntFile')}
                    cache(path, json.dumps(list(merged.values()), ensure_ascii=False))
        except (OSError, ValueError, TypeError):
            logging.info('Stock Show NSE announcements could not refresh.')
    if not stop.is_set():
        try:
            path = REFERENCE / f'large-deals-{datetime.now(IST).date().isoformat()}.json'
            if not path.is_file() or time.time() - path.stat().st_mtime > 3600:
                payload = json.loads(fetch(LARGE_DEALS))
                if isinstance(payload, dict) and isinstance(payload.get('BULK_DEALS_DATA'), list):
                    cache(path, json.dumps(payload, ensure_ascii=False))
        except (OSError, ValueError, TypeError):
            logging.info('Stock Show NSE large-deal snapshot could not refresh.')
