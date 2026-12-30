"""Compute point-in-time technical signals, explainable scores and paper trade plans."""
from datetime import date, timedelta
from statistics import fmean

from common.config import CONFIG
from tabs.chart.indicators import ema

SETTINGS = CONFIG.get('stock_show', {})
VERSION = 'daily-long-v1'
FACTORS = (
    ('Trend and price structure', 20), ('Relative strength', 15),
    ('Volume and delivery', 15), ('Breakout quality', 15), ('Sector strength', 10),
    ('Market regime', 10), ('News and catalysts', 10), ('Tradeability and risk quality', 5),
)
RATING_BANDS = ((85, 'Exceptional setup'), (75, 'Strong setup'),
                (65, 'Developing setup'), (50, 'Weak setup'), (0, 'Avoid'))
CAPITAL = {'capital': 50000, 'riskPerTrade': 250, 'maxOpenRisk': 750,
           'maxDeployment': 40000, 'maxAllocation': 15000, 'maxPositions': 3,
           'chargesBps': 12, 'slippageBps': 10, 'minRewardRisk': 1.5, 'maxEntryGapAtr': 0.5,
           **SETTINGS.get('portfolio', {})}
STRATEGIES = ('Breakout', 'Pullback', 'Consolidation breakout', 'Momentum continuation', 'Unusual volume')


def wilder(values, period=14):
    if len(values) < period:
        return []
    average = fmean(values[:period])
    result = [average]
    for value in values[period:]:
        average += (value - average) / period
        result.append(average)
    return result


def indicators(rows):
    closes = [row['close'] for row in rows]
    averages = {period: ema(closes, period) for period in (12, 20, 26, 50, 200)}
    macd = [fast - slow for fast, slow in zip(averages[12][25:], averages[26][25:])]
    signal = ema(macd, 9)[-1] if macd else None
    gain, loss, ranges, plus, minus = [], [], [], [], []
    for old, new in zip(rows, rows[1:]):
        delta = new['close'] - old['close']
        gain.append(max(delta, 0))
        loss.append(max(-delta, 0))
        ranges.append(max(new['high'] - new['low'], abs(new['high'] - old['close']), abs(new['low'] - old['close'])))
        up, down = new['high'] - old['high'], old['low'] - new['low']
        plus.append(up if up > down and up > 0 else 0)
        minus.append(down if down > up and down > 0 else 0)
    gains, losses = wilder(gain), wilder(loss)
    atr = wilder(ranges)
    # The common ATR divisor cancels when calculating directional movement strength.
    dx = [100 * abs(p - m) / (p + m) if p + m else 0 for p, m in zip(wilder(plus), wilder(minus))]
    adx = wilder(dx)
    rsi = None
    if gains:
        rsi = 100 * gains[-1] / (gains[-1] + losses[-1]) if gains[-1] + losses[-1] else 50
    return {
        'ema20': averages[20][-1], 'ema50': averages[50][-1], 'ema200': averages[200][-1],
        'ema20Past': averages[20][-6] if len(closes) > 5 else None,
        'rsi': rsi, 'macd': macd[-1] if macd else None, 'macdSignal': signal,
        'adx': adx[-1] if adx else None, 'atr': atr[-1] if atr else None,
    }


def benchmark_return(series, day, baseline):
    end, start = series.get(day), series.get(baseline)
    return 100 * (end / start - 1) if end and start else None


def score(checks, factors=FACTORS):
    """Represent absence separately from an observed failed condition."""
    breakdown, awarded, observed = [], 0, 0
    for (label, weight), rules in zip(factors, checks, strict=True):
        points = sum(value for _, value, state in rules if state is True)
        available = sum(value for _, value, state in rules if state is not None)
        if sum(value for _, value, _ in rules) != weight:
            raise ValueError('Invalid Stock Show factor weights.')
        breakdown.append({'name': label, 'points': points, 'weight': weight, 'available': available,
                        'rules': [{'reason': name, 'points': value,
                                   'state': 'passed' if state is True else 'failed' if state is False else 'missing'}
                                  for name, value, state in rules]})
        awarded += points
        observed += available
    band = next(name for floor, name in RATING_BANDS if awarded >= floor)
    return {'points': awarded, 'coverage': observed, 'band': band, 'factors': breakdown}


def test(value, check):
    return None if value is None else bool(check(value))


def short_watch(stock):
    """Score bearish daily evidence for reviewing the following trading session."""
    tech = stock['technical'] or {}
    close, low, high = stock['price'], stock['low'], stock['high']
    ema20, ema50 = tech.get('ema20'), tech.get('ema50')
    relative_volume = stock['relativeVolume']
    change = stock['change']
    support = stock['support']
    factors = (('Bearish trend', 30), ('Downside pressure', 30),
               ('Relative weakness', 25), ('Volume and liquidity', 15))
    checks = [
        [('Close below EMA20 and EMA20 below EMA50', 15,
          close < ema20 < ema50 if None not in (ema20, ema50) else None),
         ('RSI below 45', 8, test(tech.get('rsi'), lambda value: value < 45)),
         ('MACD below its signal line', 7,
          test(tech.get('macdSignal'), lambda value: tech['macd'] < value))],
        [('Close below prior 10-session support', 15, test(support, lambda value: close < value)),
         ('Close in the bottom quarter of the daily range', 10,
          (close - low) / (high - low) <= .25 if high > low else None),
         ('Daily price change below zero', 5, test(change, lambda value: value < 0))],
        [('20-session return trails Nifty 50', 15, test(stock['relativeNifty'], lambda value: value < 0)),
         ('20-session return trails its sector', 10, test(stock['relativeSector'], lambda value: value < 0))],
        [('Down day with at least 1.5× normal volume', 10,
          change < 0 and relative_volume >= 1.5 if None not in (change, relative_volume) else None),
         ('Daily traded value of at least ₹1 crore', 5, test(stock['turnover'], lambda value: value >= 10000000))],
    ]
    if stock['abnormal']:
        checks = [[(label, points, None) for label, points, _ in group] for group in checks]
    return {'score': score(checks, factors), 'session': stock['day'],
            'referenceLow': None if stock['abnormal'] else low,
            'referenceHigh': None if stock['abnormal'] else high,
            'support': None if stock['abnormal'] else support, 'abnormal': stock['abnormal']}


def lookback(rows, count, key, aggregate):
    return aggregate(row[key] for row in rows[-count-1:-1]) if len(rows) > count else None


def make_plan(row, technical, support, resistance, major):
    atr = technical['atr']
    if atr is None or atr <= 0 or resistance is None or support is None:
        return {'valid': False, 'reason': 'Needs ATR and dated support and resistance.'}
    entry = max(row['high'], resistance) + .1 * atr
    stop = support - .25 * atr
    risk = entry - stop
    round_trip = 2 * (CAPITAL['chargesBps'] + CAPITAL['slippageBps']) / 10000
    cost = entry * round_trip
    effective_risk = risk + cost
    quantity = min(int(CAPITAL['riskPerTrade'] / effective_risk),
                   int(CAPITAL['maxAllocation'] / (entry * (1 + round_trip / 2))),
                   int(CAPITAL['maxDeployment'] / (entry * (1 + round_trip / 2))),
                   int(CAPITAL['capital'] / (entry * (1 + round_trip / 2))))
    overhead = major if major is not None and major > entry else None
    reward = min(2.5 * risk, overhead - entry) if overhead else 2.5 * risk
    ratio = (reward - cost) / effective_risk
    valid = stop > 0 and quantity > 0 and ratio >= CAPITAL['minRewardRisk']
    return {'valid': valid, 'reason': 'Paper setup awaiting next-session confirmation.' if valid else
            'Invalid stop, insufficient position size, or poor reward after costs and resistance.',
            'entry': entry, 'stop': stop, 'target1': entry + 1.5 * risk, 'target2': entry + 2.5 * risk,
            'nextResistance': overhead, 'riskPerShare': risk, 'effectiveRisk': effective_risk,
            'potentialReward': reward, 'riskReward': ratio, 'quantity': quantity if valid else 0,
            'capital': quantity * entry if valid else 0, 'estimatedCosts': quantity * cost if valid else 0,
            'openRisk': quantity * effective_risk if valid else 0,
            'exposure': 100 * quantity * entry / CAPITAL['capital'] if valid else 0,
            'maxEntry': entry + CAPITAL['maxEntryGapAtr'] * atr}


def evaluate(rows, *, sector=None, nifty=None, sector_returns=None, delivery=None, events=None, detail=True):
    """Use only candles and supplemental values available by this signal date."""
    row = rows[-1]
    close = row['close']
    technical = indicators(rows)
    ema20, ema50, ema200 = (technical[key] for key in ('ema20', 'ema50', 'ema200'))
    resistance = lookback(rows, 20, 'high', max)
    major = lookback(rows, 55, 'high', max)
    support = lookback(rows, 10, 'low', min)
    average_vol = lookback(rows, 20, 'volume', fmean)
    relative_vol = row['volume'] / average_vol if average_vol else None
    previous = row['previous'] or (rows[-2]['close'] if len(rows) > 1 else None)
    change = 100 * (close / previous - 1) if previous and previous > 0 else None
    price_strength = (close - row['low']) / (row['high'] - row['low']) if row['high'] > row['low'] else None
    baseline = rows[-21]['day'] if len(rows) > 20 else None
    movement = 100 * (close / rows[-21]['close'] - 1) if baseline else None
    bench = benchmark_return(nifty or {}, row['day'], baseline) if baseline else None
    sector_move = benchmark_return(sector_returns or {}, row['day'], baseline) if baseline else None
    relative = movement - bench if bench is not None else None
    relative_sector = movement - sector_move if sector_move is not None else None
    span = 52 * 7
    cutoff = (date.fromisoformat(row['day']) - timedelta(days=span)).isoformat()
    full_year = rows[0]['day'] <= cutoff
    high52 = max(item['high'] for item in rows if item['day'] >= cutoff) if full_year else None
    abnormal = bool(change is not None and abs(change) >= 20 or relative_vol is not None and relative_vol > 10
                    or len(rows) > 1 and previous is not None and abs(previous / rows[-2]['close'] - 1) >= .15)
    breakout = test(resistance, lambda value: close > value)
    uptrend = ema20 is not None and ema50 is not None and close > ema20 > ema50
    consolidation = lookback(rows, 10, 'high', max)
    consolidation_low = lookback(rows, 10, 'low', min)
    strategies = []
    if breakout:
        strategies.append(STRATEGIES[0])
    if uptrend and technical['atr'] and row['low'] <= ema20 + technical['atr'] * .5:
        strategies.append(STRATEGIES[1])
    if consolidation is not None and consolidation_low and close > consolidation and consolidation / consolidation_low <= 1.08:
        strategies.append(STRATEGIES[2])
    if uptrend and (technical['rsi'] or 0) >= 55 and technical['macdSignal'] is not None and technical['macd'] > technical['macdSignal']:
        strategies.append(STRATEGIES[3])
    if relative_vol is not None and relative_vol >= 1.5:
        strategies.append(STRATEGIES[4])
    plan = make_plan(row, technical, support, resistance, major)
    if abnormal and plan['valid']:
        plan.update(valid=False, reason='Check the abnormal move or volume before using the setup.',
                    quantity=0, capital=0, estimatedCosts=0, openRisk=0, exposure=0)
    known_delivery = delivery.get(row['day']) if delivery is not None else None
    prior_delivery = ([delivery[d['day']][1] for d in rows[-6:-1] if d['day'] in delivery
                       and delivery[d['day']][1] is not None] if delivery is not None else [])
    turnover = row['turnover']
    checks = [
        [('Close > EMA20 > EMA50', 6, uptrend if ema50 is not None else None),
         ('EMA50 above EMA200', 5, test(ema200, lambda value: ema50 > value)),
         ('EMA20 rising over five sessions', 3, test(technical['ema20Past'], lambda value: ema20 > value)),
         ('RSI between 50 and 75', 3, test(technical['rsi'], lambda value: 50 <= value <= 75)),
         ('MACD above signal', 3, test(technical['macdSignal'], lambda value: technical['macd'] > value))],
        [('20-session return exceeds Nifty 50', 10, test(relative, lambda value: value > 0)),
         ('20-session Nifty excess return ≥ 3 pp', 5, test(relative, lambda value: value >= 3))],
        [('Volume ≥ 1.5× previous 20 sessions', 9, test(relative_vol, lambda value: value >= 1.5)),
         ('Delivery percentage ≥ 50%', 3, test(known_delivery[0] if known_delivery else None, lambda value: value >= 50)),
         ('Delivery quantity above prior five-session average', 3,
          known_delivery[1] > fmean(prior_delivery) if known_delivery and known_delivery[1] is not None and len(prior_delivery) == 5 else None)],
        [('Close above prior 20-day high', 6, breakout),
         ('Close above prior 55-day high', 5, test(major, lambda value: close > value)),
         ('Close in upper quarter of daily range', 4, test(price_strength, lambda value: value >= .75))],
        [('Stock outperforms its sector over 20 sessions', 6, test(relative_sector, lambda value: value > 0)),
         ('Sector outperforms Nifty 50', 4, sector_move > bench if None not in (sector_move, bench) else None)],
        [('Nifty 50 20-session return positive', 6, test(bench, lambda value: value > 0)),
         ('Nifty 50 20-session return ≥ 2%', 4, test(bench, lambda value: value >= 2))],
        [('Verified positive exchange disclosure in the prior seven days', 10,
          any(event['sentiment'] == 'bullish' for event in events) if events else None)],
        [('Daily traded value ≥ ₹1 crore', 2, test(turnover, lambda value: value >= 10000000)),
         ('Valid structure and reward/risk after costs', 3, plan['valid'] if 'entry' in plan else None)],
    ]
    if abnormal:
        for index in (0, 1, 2, 3, 4, 7):
            checks[index] = [(reason, points, None) for reason, points, _ in checks[index]]
    model = score(checks)
    return {'symbol': row['symbol'], 'name': row['name'], 'day': row['day'], 'sector': sector,
            'price': close, 'previous': previous, 'change': change, 'open': row['open'],
            'high': row['high'], 'low': row['low'], 'volume': row['volume'], 'turnover': turnover,
            'averageVolume': average_vol, 'relativeVolume': relative_vol,
            'delivery': known_delivery[0] if known_delivery else None, 'relativeNifty': relative,
            'relativeSector': relative_sector, 'niftyReturn': bench, 'sectorReturn': sector_move,
            'distance20': 100 * (close / resistance - 1) if resistance else None,
            'distance52': 100 * (close / high52 - 1) if high52 else None,
            'support': support, 'resistance': resistance, 'resistance55': major, 'high52': high52,
            'technical': technical if detail else None, 'score': model, 'strategies': strategies,
            'plan': plan, 'abnormal': abnormal, 'sessions': len(rows)}
