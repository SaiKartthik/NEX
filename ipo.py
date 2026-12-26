"""NSE IPO data and date classification; no third-party dependencies."""
import csv
import io
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

SOURCE = 'https://www.nseindia.in/market-data/all-upcoming-issues-ipo'
FEEDS = {'current': 'https://www.nseindia.com/api/ipo-current-issue',
         'upcoming': 'https://www.nseindia.in/api/all-upcoming-issues?category=ipo'}
DATA = Path(__file__).resolve().parent / 'data'
IST = timezone(timedelta(hours=5, minutes=30))
LOCK = threading.Lock()
LAST_RESULT = None
LAST_ATTEMPT = 0


def date_value(value):
    value = str(value or '').strip()
    for form in ('%d-%b-%Y', '%d-%m-%Y', '%Y-%m-%d', '%d/%m/%Y', '%d %b %Y', '%d-%b-%y'):
        try:
            return datetime.strptime(value, form).date().isoformat()
        except ValueError:
            pass
    return None


def normalize(rows):
    if not isinstance(rows, list):
        raise ValueError('Unexpected NSE IPO response format.')
    result = []
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        fields = {re.sub('[^a-z0-9]', '', str(k).lower()): v for k, v in raw.items()}
        def get(*keys):
            return next((str(fields[k]).strip() for k in keys if fields.get(k) not in (None, '', '-')), None)
        name = get('companyname', 'company', 'issuername', 'issuer', 'name')
        if not name:
            continue
        start = date_value(get('issuestartdate', 'issueopendate', 'opendate', 'bidstartdate', 'startdate'))
        end = date_value(get('issueenddate', 'issueclosedate', 'closedate', 'bidenddate', 'enddate'))
        if start and end and start > end:
            raise ValueError('An IPO closing date precedes its opening date.')
        result.append(dict(name=name, symbol=get('symbol'), start=start, end=end,
                           priceBand=get('priceband', 'issueprice', 'price', 'issuepricerange'),
                           lotSize=get('lotsize', 'bidlotsize', 'marketlot'),
                           issueSize=get('issuesize', 'issuesizeshares', 'sharesoffered', 'offeredreserved', 'noofsharesofferedreserved'),
                           securityType=get('securitytype', 'series'),
                           description=get('issuedescription', 'issuename', 'issuetype'), url=SOURCE))
    if rows and not result:
        raise ValueError('NSE IPO rows did not contain company names.')
    return result


def classify(rows, today=None):
    today = today or datetime.now(IST).date().isoformat()
    current, upcoming, pending = [], [], []
    seen = set()
    for row in rows:
        identity = (row['name'].casefold(), row['start'], row['end'])
        if identity in seen:
            continue
        seen.add(identity)
        if row['end'] and row['end'] < today:
            continue
        if row['start'] and row['start'] > today:
            upcoming.append(dict(row, status='Upcoming'))
        elif row['start'] and row['end'] and row['start'] <= today <= row['end']:
            current.append(dict(row, status='Current'))
        else:
            pending.append(dict(row, status='Dates unconfirmed'))
    current.sort(key=lambda row: (row['end'], row['name']))
    upcoming.sort(key=lambda row: (row['start'], row['name']))
    return dict(current=current, upcoming=upcoming, pending=pending, tradingDate=today)


def import_csv(text):
    rows = list(csv.DictReader(io.StringIO(text.lstrip('\ufeff'))))
    normalized = normalize(rows)
    if not normalized:
        raise ValueError('No IPOs found. Use the NSE CSV with Company Name, Issue Start Date and Issue End Date columns.')
    return dict(classify(normalized), source=SOURCE, imported=True,
                fetchedAt=datetime.now(IST).isoformat(), warnings=[], available=True)


def get_ipos():
    global LAST_RESULT, LAST_ATTEMPT
    with LOCK:
        if LAST_RESULT and time.monotonic() - LAST_ATTEMPT < 60:
            # Reclassify if the date changes while the process is open.
            return dict(LAST_RESULT, **classify(LAST_RESULT['_rows']), cached=True)
        LAST_ATTEMPT = time.monotonic()
        rows, warnings, retrieved, available = [], [], [], False
        DATA.mkdir(exist_ok=True)
        for kind, url in FEEDS.items():
            cache = DATA / f'ipo-{kind}.json'
            try:
                with urlopen(Request(url, headers={'Accept': 'application/json', 'User-Agent': 'NSE-Research-Local/1.0'}), timeout=12) as response:
                    payload = json.load(response)
                raw = payload if isinstance(payload, list) else payload.get('data')
                normalized = normalize(raw)
                saved = dict(rows=normalized, fetchedAt=datetime.now(IST).isoformat())
                temporary = cache.with_suffix('.tmp')
                temporary.write_text(json.dumps(saved), encoding='utf-8')
                temporary.replace(cache)
                available = True
            except (OSError, ValueError, AttributeError) as error:
                warnings.append(f'NSE {kind} feed unavailable ({getattr(error, "code", type(error).__name__)}).')
                try:
                    saved = json.loads(cache.read_text(encoding='utf-8'))
                    warnings.append(f'Showing saved {kind} feed from {saved["fetchedAt"]}.')
                    available = True
                except (OSError, ValueError, KeyError):
                    continue
            rows.extend(saved['rows'])
            retrieved.append(saved['fetchedAt'])
        LAST_RESULT = dict(classify(rows), _rows=rows, source=SOURCE, imported=False,
                           fetchedAt=min(retrieved) if retrieved else None,
                           warnings=warnings, available=available, cached=False)
        return LAST_RESULT
