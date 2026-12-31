"""Prepare scanner, stock detail and historical simulation responses."""
import logging
import re
import time as clock
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from itertools import chain
from threading import Lock, RLock, Thread

from common.history_status import scheduled_days, trading_day
from common.json_cache import read_json_cache
from common.paths import DATA
from tabs.opportunities.opportunities import historical_start
from tabs.opportunities.reference_data import cached_reference, fetch_market_caps
from tabs.stock_show import backtest, engine, history, regimes, score_history, sources, validation

SCAN_LOCK = RLock()
SCAN = None
SCAN_JOB_LOCK = Lock()
SCAN_JOB_ACTIVE = False
SCAN_JOB_FINISHED = float('-inf')
SCAN_JOB_ERROR = None
REPLAY_LOCK = Lock()
REPLAYS = {}
SYMBOL = re.compile(r'[A-Z0-9][A-Z0-9&.\-]{0,29}')
MIN_SCORE_CAP = 10_000


def session_caps(day):
    return cached_reference('caps', day, lambda: fetch_market_caps(day))[0] if day else {}


def score_eligible(stock, caps):
    return caps.get(stock['symbol'], 0) >= MIN_SCORE_CAP


def reference_rows(kind):
    for row in chain(sources.saved_reference(kind), history.supplemental(kind + '.csv')):
        try:
            yield date.fromisoformat(row.get('date', '')).isoformat(), row
        except (TypeError, ValueError):
            continue


def references():
    sets = {name: defaultdict(dict) for name in ('indices', 'delivery', 'actions', 'execution')}
    for day, row in reference_rows('indices'):
        value = history.number(row.get('close'))
        if value is not None and value > 0:
            sets['indices'][(row.get('index') or '').strip().upper()][day] = value
    # Use saved benchmark candles for older replays when the dated report is missing.
    from tabs.chart.index_data import INDICES, saved_history
    for key, (_, index, slug) in INDICES.items():
        bars, _, _ = saved_history(key, DATA / f'chart-{slug}.json')
        for day, candle in bars.items():
            close = history.number(candle.get('close'))
            if close is not None and close > 0:
                sets['indices'][index].setdefault(day, close)
    for day, row in reference_rows('delivery'):
        pct = history.number(row.get('delivery_percent'))
        quantity = history.number(row.get('delivery_quantity'))
        if pct is not None and 0 <= pct <= 100:
            sets['delivery'][(row.get('symbol') or '').upper()][day] = (
                pct, quantity if quantity is not None and quantity >= 0 else None)
    for day, row in history.dated_rows('corporate_actions.csv'):
        factor = history.number(row.get('price_factor'))
        volume_factor = history.number(row.get('volume_factor'))
        sets['actions'][(row.get('symbol') or '').upper()][day] = (
            factor if factor is not None and factor > 0 else None,
            volume_factor if volume_factor is not None and volume_factor > 0 else 1)
    for day, row in history.dated_rows('execution_limits.csv'):
        sets['execution'][(row.get('symbol') or '').upper()][day] = row.get('reason') or 'Reported execution limit'
    sectors, events = defaultdict(list), defaultdict(list)
    for day, row in history.dated_rows('sectors.csv'):
        if row.get('symbol') and row.get('sector'):
            sectors[row['symbol'].upper()].append((day, row['sector'], row.get('sector_index') or ''))
    for row in chain(sources.saved_announcements(), history.supplemental('events.csv')):
        events[(row.get('symbol') or '').upper()].append(row)
    try:
        cached, stamp = read_json_cache(DATA / 'opportunities-sectors.json')
        current = cached.get('values', {})
        current_since = datetime.fromtimestamp(stamp, history.IST).date().isoformat()
    except (OSError, ValueError, AttributeError):
        current, current_since = {}, None
    return {**sets, 'sectors': sectors, 'events': events, 'currentSectors': current, 'currentSince': current_since}


def evaluate(rows, refs, *, historical=False):
    raw = rows[-1]
    symbol, day = raw['symbol'], raw['day']
    # A reused ticker must not inherit a different security's indicator history.
    if raw['isin']:
        for index in range(len(rows) - 2, -1, -1):
            if rows[index]['isin'] and rows[index]['isin'] != raw['isin']:
                rows = rows[index + 1:]
                break
    matches = [item for item in refs['sectors'][symbol] if item[0] <= day]
    sector, index = None, ''
    if matches:
        _, sector, index = max(matches, key=lambda pair: pair[0])
    elif not historical:
        sector = refs['currentSectors'].get(symbol)
        index = engine.SETTINGS.get('sector_indices', {}).get(sector, '')
    cutoff = datetime.combine(date.fromisoformat(day), time(15, 30), history.IST)
    events = [item for item in history.published_events(symbol, cutoff, refs['events'][symbol])
              if item['verified'] and datetime.fromisoformat(item['publishedAt']) >= cutoff - timedelta(days=7)]
    actions = refs['actions'][symbol]
    adjusted = []
    price_factor = volume_factor = 1
    applied = 0
    for row in reversed(rows):
        if price_factor != 1 or volume_factor != 1:
            copy = {**row, **{field: row[field] * price_factor for field in ('open', 'high', 'low', 'close')},
                    'volume': row['volume'] * volume_factor}
            adjusted.append(copy)
        else:
            adjusted.append(row)
        if row['day'] in actions and actions[row['day']][0] is not None:
            price, volume = actions[row['day']]
            price_factor *= price
            volume_factor *= volume
            applied += 1
    result = engine.evaluate(list(reversed(adjusted)), sector=sector,
        nifty=refs['indices'].get('NIFTY 50'), sector_returns=refs['indices'].get(index.upper()) if index else None,
        delivery=refs['delivery'].get(symbol), events=events)
    result['adjustmentsApplied'] = applied
    result['isin'] = raw['isin']
    traded = {row['day'] for row in rows[-61:]}
    anchor = date.fromisoformat(day)
    first = max(date.fromisoformat(rows[0]['day']), anchor - timedelta(days=30))
    result['missingRecentCandles'] = sum(
        trading_day(session := anchor - timedelta(days=offset)) and session.isoformat() not in traded
        for offset in range((anchor - first).days + 1))
    if day in actions and actions[day][0] is None:
        result['abnormal'] = True
        result['plan'].update(valid=False, quantity=0, capital=0, estimatedCosts=0, openRisk=0, exposure=0,
                              reason='This session has a corporate action without a validated adjustment.')
    return result


def market_signals(rows):
    """Pick one candidate per direction from the complete indexed session."""
    leaders = {'long': None, 'short': None}
    for stock in rows:
        for direction, (score, reason, trigger, invalidation) in validation.candidates(stock).items():
            previous = leaders[direction]
            rank = (-score['points'], -score['coverage'], stock['symbol'])
            if previous and rank >= (-previous['points'], -previous['coverage'], previous['symbol']):
                continue
            leaders[direction] = {key: stock[key] for key in ('symbol', 'name', 'day', 'price')}
            leaders[direction].update(points=score['points'], coverage=score['coverage'], reason=reason,
                                      trigger=trigger, invalidation=invalidation)
    return leaders


def signal_freshness(latest, *, now=None):
    now = now or datetime.now(history.IST)
    report_due = validation.SETTINGS.get('report_due', time(16, 30))
    through = now.date() if now.time() >= report_due else now.date() - timedelta(days=1)
    expected = max(scheduled_days(through - timedelta(days=14), through), default=None)
    return {'expectedSession': expected.isoformat() if expected else None,
            'current': bool(latest and expected and latest >= expected.isoformat())}


def snapshot():
    """Cache one market scan keyed by source changes, without storing all candles in memory."""
    global SCAN
    with SCAN_LOCK:
        indexed, failures = history.update_index()
        extra = []
        for name in ('indices.csv', 'delivery.csv', 'sectors.csv', 'events.csv', 'corporate_actions.csv',
                     'execution_limits.csv'):
            try:
                extra.append((name, (history.EXTRA / name).stat().st_mtime_ns))
            except OSError:
                continue
        for path in sorted(sources.REFERENCE.glob('*')):
            if path.suffix not in ('.csv', '.json'):
                continue
            try:
                if not path.name.startswith('large-deals-'):
                    extra.append(('exchange/' + path.name, path.stat().st_mtime_ns))
            except OSError:
                continue
        try:
            extra.append(('current sector map', (DATA / 'opportunities-sectors.json').stat().st_mtime_ns))
        except OSError:
            pass
        if SCAN is not None and SCAN[0] == (indexed, extra, failures):
            return SCAN[1]
        latest = indexed[-1][0] if indexed else None
        result = {'asOf': latest, 'first': indexed[0][0] if indexed else None, 'reportCount': len(indexed),
                  'failedReports': failures, 'rows': [], 'version': engine.VERSION,
                  'portfolioDefaults': engine.CAPITAL, 'strategies': engine.STRATEGIES,
                  'source': history.SOURCE, 'skippedNoLatest': 0, 'skippedNoVolume': 0}
        if latest:
            end = date.fromisoformat(latest)
            start = end - timedelta(days=450)
            reported = {day for day, _ in indexed}
            result['missingDates'] = sorted(day.isoformat() for day in scheduled_days(historical_start(end), end)
                                            if day.isoformat() not in reported)
            result['referenceSources'] = [name for name, stamp in extra if not name.startswith('exchange/')]
            for kind, label in (('indices', 'NSE index closes'), ('delivery', 'NSE delivery'),
                                ('announcements', 'NSE announcements')):
                if any(name.startswith('exchange/' + kind + '-') for name, _ in extra):
                    result['referenceSources'].append(label)
            refs = references()
            for symbol, rows in history.scan_groups(start.isoformat(), latest):
                if rows[-1]['day'] != latest:
                    result['skippedNoLatest'] += 1
                    continue
                if rows[-1]['volume'] <= 0:
                    result['skippedNoVolume'] += 1
                    continue
                result['rows'].append(evaluate(rows, refs))
            result['rows'].sort(key=lambda item: (-item['score']['points'], -item['score']['coverage'], item['symbol']))
            result['marketContext'] = regimes.market_context(result['rows'], refs['indices']['NIFTY 50'], latest)
        SCAN = ((indexed, extra, failures), result)
        return result


def capture_daily_scores():
    latest = score_history.latest_unrecorded_session()
    if latest and signal_freshness(latest)['current']:
        data = snapshot()
        if signal_freshness(data['asOf'])['current']:
            caps = session_caps(data['asOf'])
            score_history.capture({**data, 'rows': [row for row in data['rows'] if score_eligible(row, caps)]})


def first(params, key, default=''):
    return params.get(key, [default])[0]


def equity_symbol(value):
    symbol = value.strip().upper()
    if not SYMBOL.fullmatch(symbol):
        raise ValueError('Enter a valid NSE symbol.')
    return symbol


def numeric_filter(params, key, *, minimum=0, maximum=1e15, default=0):
    raw = first(params, key)
    if not raw:
        return default
    value = history.number(raw)
    if value is None or not minimum <= value <= maximum:
        raise ValueError(f'{key} must be between {minimum:g} and {maximum:g}.')
    return value


def scan(params, data=None):
    data = snapshot() if data is None else data
    caps = session_caps(data['asOf'])
    symbol = first(params, 'symbol').strip().upper()
    if symbol:
        symbol = equity_symbol(symbol)
        selected = next((row for row in data['rows'] if row['symbol'] == symbol), None)
        if selected is None:
            raise ValueError('This stock is unavailable in the latest indexed EQ session.')
        as_of = datetime.combine(date.fromisoformat(data['asOf']), time(23, 59, 59), history.IST)
        records = references()['events'][symbol]
        context = history.stock_context(symbol, data['asOf'], selected['plan'])
        seen = {(item['date'], item['type'], item['summary']) for item in context['disclosures']}
        for item in sources.saved_large_deals(symbol, data['asOf']):
            key = (item['date'], item['type'], item['summary'])
            if key not in seen:
                context['disclosures'].append(item)
                seen.add(key)
        context['disclosures'] = sorted(context['disclosures'], key=lambda item: item['date'], reverse=True)[:20]
        eligible = score_eligible(selected, caps)
        cap = caps.get(symbol)
        reason = (None if eligible else 'NSE market cap unavailable for this session.' if cap is None
                  else 'Market cap is below ₹10,000 crore.')
        return {'stock': {**selected, 'score': selected['score'] if eligible else None},
                'shortWatch': engine.short_watch(selected) if eligible else None, 'ratingBands': engine.RATING_BANDS,
                'scoreUnavailable': reason, 'scoreHistory': score_history.timeline(symbol) if eligible else [],
                'events': history.published_events(symbol, as_of, records),
                'context': context, 'source': history.SOURCE}
    search = first(params, 'q').strip().upper()[:80]
    sector, strategy = first(params, 'sector'), first(params, 'strategy')
    score = numeric_filter(params, 'score', maximum=100)
    low = numeric_filter(params, 'minPrice')
    high = numeric_filter(params, 'maxPrice', default=1e15)
    volume = numeric_filter(params, 'minVolume')
    min_cap = numeric_filter(params, 'minMarketCap')
    reward = numeric_filter(params, 'minRewardRisk')
    column_symbol = first(params, 'columnSymbol').strip().upper()[:80]
    company = first(params, 'columnCompany').strip().upper()[:80]
    column_strategy = first(params, 'columnStrategy').strip().upper()[:80]
    change = numeric_filter(params, 'minDayChange', minimum=-1e15, default=None)
    column_price = numeric_filter(params, 'columnPrice', minimum=-1e15)
    column_volume = numeric_filter(params, 'columnVolume', minimum=-1e15)
    column_score = numeric_filter(params, 'columnScore', minimum=-1e15, default=None)
    column_reward = numeric_filter(params, 'columnReward', minimum=-1e15, default=None)
    size = 50
    all_rows = data['rows']
    selected = [row for row in all_rows if (not search or search in row['symbol'] or search in row['name'].upper())
                and (not sector or sector == (row['sector'] or 'Unclassified'))
                and (not strategy or strategy in row['strategies'])
                and (not score or score_eligible(row, caps) and row['score']['points'] >= score)
                and low <= row['price'] <= high
                and row['volume'] >= volume
                and (not reward or row['plan'].get('valid') and row['plan']['riskReward'] >= reward)
                and column_symbol in row['symbol']
                and company in (row['name'] + ' · ' + (row['sector'] or 'Unclassified')).upper()
                and column_strategy in (', '.join(row['strategies']) or 'No setup').upper()
                and (change is None or row['change'] is not None and row['change'] >= change)
                and row['price'] >= column_price and row['volume'] >= column_volume
                and (column_score is None or score_eligible(row, caps) and row['score']['points'] >= column_score)
                and (column_reward is None or row['plan'].get('valid') and row['plan']['riskReward'] >= column_reward)]
    cap_warning = None
    if min_cap and selected:
        if not caps:
            cap_warning = 'The NSE market-cap report for this session is unavailable. Retry or clear the market-cap filter.'
        else:
            missing = sum(row['symbol'] not in caps for row in selected)
            if missing:
                cap_warning = f'{missing} otherwise matching stocks had no reported NSE market cap for this session.'
        selected = [row for row in selected if caps.get(row['symbol'], 0) >= min_cap]

    def day_change(row):
        change = row['change']
        return -change if change is not None else float('inf')

    if first(params, 'sort') == 'score':
        selected.sort(key=lambda row: (-row['score']['points'] if score_eligible(row, caps) else 1,
                                       day_change(row), row['symbol']))
    else:
        selected.sort(key=lambda row: (day_change(row), row['symbol']))
    metadata = {key: value for key, value in data.items() if key != 'rows'}
    freshness = signal_freshness(data['asOf'])
    metadata['signalFreshness'] = freshness
    metadata['signals'] = market_signals(row for row in all_rows if score_eligible(row, caps)) if freshness['current'] else {
        'long': None, 'short': None}
    metadata['scoreCapsAvailable'] = bool(caps)
    fields = ('symbol', 'name', 'price', 'change', 'volume', 'relativeVolume', 'sector', 'strategies')
    return {**metadata, 'scanned': len(all_rows), 'matches': len(selected), 'page': 1, 'pageSize': size,
            'marketCapWarning': cap_warning,
            'sectors': sorted({row['sector'] or 'Unclassified' for row in all_rows}),
            'rows': [{**{key: row[key] for key in fields},
                      'score': ({key: row['score'][key] for key in ('points', 'coverage', 'band')}
                                if score_eligible(row, caps) else None),
                      'riskReward': row['plan']['riskReward'] if row['plan'].get('valid') else None}
                     for row in selected[:size]]}


def scan_request(params):
    """Serve completed snapshots or start a single background market scan."""
    global SCAN_JOB_ACTIVE, SCAN_JOB_FINISHED, SCAN_JOB_ERROR

    def build():
        global SCAN_JOB_ACTIVE, SCAN_JOB_FINISHED, SCAN_JOB_ERROR
        failure = None
        try:
            snapshot()
        except Exception:
            logging.exception('Stock Show scan failed')
            failure = 'The saved NSE reports could not be scanned. Retry in a moment.'
        finally:
            with SCAN_JOB_LOCK:
                SCAN_JOB_ERROR = failure
                SCAN_JOB_FINISHED = clock.monotonic()
                SCAN_JOB_ACTIVE = False

    with SCAN_JOB_LOCK:
        available = SCAN[1] if SCAN else None
        age = clock.monotonic() - SCAN_JOB_FINISHED
        if available is not None and first(params, 'symbol'):
            ready = available
        elif SCAN_JOB_ACTIVE:
            return None
        elif SCAN_JOB_ERROR and age < 15:
            raise RuntimeError(SCAN_JOB_ERROR)
        elif available is not None and not SCAN_JOB_ERROR and age < 45:
            ready = available
        else:
            SCAN_JOB_ACTIVE = True
            Thread(target=build, name='stock-show-scan', daemon=True).start()
            return None
    return scan(params, ready)


def replay_request(params):
    """Keep browser requests short even when a historical replay is expensive."""
    requested = first(params, 'job')
    now = clock.monotonic()
    with REPLAY_LOCK:
        for key, job in list(REPLAYS.items()):
            if job['state'] != 'running' and now - job['finished'] > 600:
                del REPLAYS[key]
        if requested:
            job = REPLAYS.get(requested)
            if not job:
                raise ValueError('This replay expired. Run the simulation again.')
            return {'job': requested, 'pending': True} if job['state'] == 'running' else job['result']
        if sum(job['state'] == 'running' for job in REPLAYS.values()) >= 2:
            raise RuntimeError('Two Stock Show replays are running. Try again shortly.')
        while len(REPLAYS) >= 12:
            del REPLAYS[next(key for key, job in REPLAYS.items() if job['state'] != 'running')]
        key = uuid.uuid4().hex
        REPLAYS[key] = {'state': 'running'}

    def build():
        try:
            result = run_backtest(params)
        except ValueError as error:
            result = {'error': str(error)}
        except Exception:
            logging.exception('Stock Show replay failed')
            result = {'error': 'The replay could not read the saved reports.'}
        with REPLAY_LOCK:
            REPLAYS[key] = {'state': 'done', 'finished': clock.monotonic(), 'result': result}

    Thread(target=build, name='stock-show-replay', daemon=True).start()
    return {'job': key, 'pending': True}


def run_backtest(params):
    universe = first(params, 'scope') == 'market'
    symbol = None if universe else equity_symbol(first(params, 'symbol'))
    indexed, _ = history.update_index()
    if not indexed:
        raise ValueError('Import NSE daily reports before running a historical simulation.')
    latest = indexed[-1][0]
    try:
        until = min(date.fromisoformat(first(params, 'end') or latest).isoformat(), latest)
        last_day = date.fromisoformat(until)
        default_start = last_day - timedelta(days=90) if universe else historical_start(last_day)
        after = date.fromisoformat(first(params, 'start') or default_start.isoformat()).isoformat()
    except ValueError as error:
        raise ValueError('Enter valid simulation dates.') from error
    if after >= until or (date.fromisoformat(until) - date.fromisoformat(after)).days > 5 * 366:
        raise ValueError('Choose a chronological simulation window of no more than five years.')
    strategy = first(params, 'strategy')
    if strategy and strategy not in engine.STRATEGIES:
        raise ValueError('Unknown strategy filter.')
    dates = [day for day, _ in indexed if day <= until]
    window_dates = [day for day in dates if after <= day <= until]
    if len(window_dates) < 2:
        raise ValueError('At least two indexed sessions must fall inside the selected window.')
    if universe and len(window_dates) > 90:
        raise ValueError('Use at most 90 saved sessions per market replay. Single-stock replays can span up to five years.')

    warmup = (date.fromisoformat(after) - timedelta(days=460)).isoformat()
    sessions = sorted({day for day in dates if day >= warmup} | {
        day.isoformat() for day in scheduled_days(date.fromisoformat(warmup), last_day)
    })
    refs = references()
    min_score = numeric_filter(params, 'score', maximum=100, default=25)
    hold = int(numeric_filter(params, 'hold', minimum=7, maximum=10, default=8))
    if universe:
        groups = history.scan_groups(warmup, until)
    else:
        _, saved = history.histories(until, symbol, start=warmup)
        if len(saved[symbol]) < 56:
            raise ValueError('At least 56 saved trading sessions are needed for this symbol.')
        groups = ((symbol, saved[symbol]),)
    trades, skipped = [], Counter()
    scanned = 0
    for ticker, rows in groups:
        if len(rows) < 56 or rows[-1]['day'] < after:
            continue
        scanned += 1
        recorded, rejected = backtest.simulate(rows, lambda context: evaluate(context, refs, historical=True), sessions,
            after=after, until=until, minimum_score=min_score, hold_sessions=hold, strategy=strategy,
            restricted=refs['execution'][ticker], corporate_actions=refs['actions'][ticker])
        trades.extend(recorded)
        skipped.update(rejected)
    trades.sort(key=lambda row: (row['signalDate'], row['symbol']))
    replay = backtest.report(trades, window_dates, skipped, portfolio_path=not universe)
    if symbol:
        replay['predictionQuality'] = validation.directional_audit(
            saved[symbol], lambda context: evaluate(context, refs, historical=True), sessions,
            split=replay['splitDate'], until=until, restricted=refs['execution'][symbol],
            corporate_actions=refs['actions'][symbol],
            benchmark=regimes.benchmark_regimes(refs['indices']['NIFTY 50']))
    return {'symbol': symbol, 'from': after, 'to': until, 'availableSessions': len(window_dates),
            'scanned': scanned,
            'costAssumptions': {'chargesBps': engine.CAPITAL['chargesBps'],
                                'slippageBps': engine.CAPITAL['slippageBps'],
                                'minRewardRisk': engine.CAPITAL['minRewardRisk']},
            'selection': ('Market replay draws its universe from the dated NSE reports, including securities no longer '
                          'in the current scan if their reports were saved. Trades can overlap; portfolio drawdown is unavailable.'
                          if universe else 'Single-symbol historical simulation. Coverage depends on saved reports.'),
            **replay}
