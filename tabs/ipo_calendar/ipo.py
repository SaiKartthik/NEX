"""NSE IPO data and date classification; no third-party dependencies."""
import csv
import io
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from common.json_cache import read_json_cache, write_json_cache
from common.paths import DATA

SOURCE = 'https://www.nseindia.in/market-data/all-upcoming-issues-ipo'
FEEDS = {'current': 'https://www.nseindia.com/api/ipo-current-issue',
         'upcoming': 'https://www.nseindia.in/api/all-upcoming-issues?category=ipo'}
IST = timezone(timedelta(hours=5, minutes=30))
LOCK = threading.Lock()
LAST_RESULT = None
LAST_ATTEMPT = 0
ASBA_SOURCE = 'https://ipoforms.nseindia.com/issueforms/html/index.jsp'
ASBA_ENDPOINT = 'https://ipoforms.nseindia.com/issueforms/ControllerServlet'
ASBA_LOCK = threading.Lock()
ASBA_CACHE = (float('-inf'), None)


def positive_integer(value):
    try:
        number = Decimal(str(value).strip().replace(',', ''))
        if number.is_finite() and 0 < number <= 10**14 and number == number.to_integral_value():
            return int(number)
    except InvalidOperation:
        pass
    return None


def bid_multiple(category, value):
    if str(category).strip().casefold() != 'total':
        return None
    try:
        number = Decimal(str(value))
        if number.is_finite() and 0 <= number <= 10**9:
            return float(number)
    except InvalidOperation:
        pass
    return None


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
                           description=get('issuedescription', 'issuename', 'issuetype'), url=SOURCE,
                           nseBidMultiple=bid_multiple(get('category'), get('nooftime'))))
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


def parse_asba_issues(text):
    """Read the public issue list used by NSE's ASBA forms page."""
    status, _, body = text.partition('|')
    if status != '0' or '~' not in body:
        raise ValueError('Unexpected NSE ASBA issue list.')
    issues = {}
    for record in body.split('~')[1:]:
        fields = record.split('|')
        if fields[0] != 'Issues' or len(fields) < 37 or fields[36] != 'IPO':
            continue
        symbol = fields[2].strip()
        start, end = (date_value(fields[index].split(' ')[0]) for index in (13, 14))
        if symbol and start and end:
            issues[(symbol, start, end)] = {
                'minimumShares': positive_integer(fields[7]),
                'marketLot': positive_integer(fields[8]),
            }
    return issues


def offer_terms(symbol, start, end):
    """Match symbol and offer dates exactly, so a reused ticker cannot inherit terms."""
    global ASBA_CACHE
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9&.\-]{0,29}', symbol) or not date_value(start) or not date_value(end):
        raise ValueError('An NSE symbol and offer dates are required.')
    with ASBA_LOCK:
        if time.monotonic() - ASBA_CACHE[0] >= 300:
            request = Request(ASBA_ENDPOINT, data=urlencode({
                'OPEN': 'Y', 'ACTIVE': 'Y', 'Cmd': 'ListIssues', 'LoginKey': '',
            }).encode(), headers={'User-Agent': 'Mozilla/5.0', 'Referer': ASBA_SOURCE,
                                  'Content-Type': 'application/x-www-form-urlencoded'})
            try:
                with urlopen(request, timeout=6) as response:
                    content = response.read(500_001)
                if len(content) > 500_000:
                    raise ValueError('NSE ASBA issue list exceeds the size limit.')
                issues = parse_asba_issues(content.decode('utf-8'))
            except (OSError, ValueError):
                issues = None
            ASBA_CACHE = (time.monotonic(), issues)
        issues = ASBA_CACHE[1]
    return {'terms': (issues or {}).get((symbol, date_value(start), date_value(end))),
            'available': issues is not None, 'source': ASBA_SOURCE}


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
                write_json_cache(cache, saved)
                available = True
            except (OSError, ValueError, AttributeError) as error:
                warnings.append(f'NSE {kind} feed unavailable ({getattr(error, "code", type(error).__name__)}).')
                try:
                    saved, _ = read_json_cache(cache)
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
