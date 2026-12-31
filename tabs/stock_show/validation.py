"""Gate daily setup candidates and audit their next-session direction."""
from bisect import bisect_left
from collections import defaultdict
from datetime import date, timedelta
from statistics import fmean

from tabs.stock_show import engine

SETTINGS = engine.SETTINGS.get('validation', {})
MIN_SCORE = SETTINGS.get('minimum_signal_score', 65)
MIN_COVERAGE = SETTINGS.get('minimum_signal_coverage', 75)
MIN_TURNOVER = SETTINGS.get('minimum_turnover_rupees', 10_000_000)
MIN_OBSERVATIONS = SETTINGS.get('minimum_holdout_signals', 30)
COST_STRESS_MULTIPLIER = SETTINGS.get('cost_stress_multiplier', 2.0)


def candidates(stock):
    """Apply identical eligibility rules to the live scan and historical audit."""
    if (stock['abnormal'] or stock['missingRecentCandles'] or stock['sessions'] < 56
            or (stock['turnover'] or 0) < MIN_TURNOVER or stock['relativeNifty'] is None):
        return {}
    relative = stock['relativeNifty']
    found = {}
    bullish = [strategy for strategy in stock['strategies'] if strategy in engine.STRATEGIES[:4]]
    if relative > 0 and bullish and stock['plan']['valid']:
        found['long'] = (stock['score'], ' · '.join(bullish),
                         stock['plan']['entry'], stock['plan']['stop'])
    if (relative < 0 and stock['support'] is not None and stock['price'] < stock['support']
            and stock['change'] is not None and stock['change'] < 0):
        found['short'] = (engine.short_watch(stock)['score'], 'Closed below prior 10-session support',
                          stock['low'], stock['high'])
    return {side: setup for side, setup in found.items()
            if setup[0]['points'] >= MIN_SCORE and setup[0]['coverage'] >= MIN_COVERAGE}


def summarize(signals, baseline):
    count = len(signals)
    mean = fmean(signals) if signals else None
    baseline_mean = fmean(baseline) if baseline else None
    excess = mean - baseline_mean if mean is not None and baseline_mean is not None else None
    if count < MIN_OBSERVATIONS:
        rating = 'Insufficient evidence'
    elif mean > 0 and excess > 0:
        rating = 'Positive historical edge'
    else:
        rating = 'No measured edge'
    return {'rating': rating, 'signals': count, 'eligibleSessions': len(baseline),
            'winRate': 100 * sum(value > 0 for value in signals) / count if count else None,
            'averageNetReturn': mean, 'baselineNetReturn': baseline_mean, 'excessReturn': excess}


def directional_audit(rows, evaluate, sessions, *, split, until, restricted, corporate_actions, benchmark=None):
    """Test fixed selection rules on the final chronological segment, with a same-stock baseline."""
    dates = [row['day'] for row in rows]
    exchange_index = {day: index for index, day in enumerate(sessions)}
    costs = (engine.CAPITAL['chargesBps'] + engine.CAPITAL['slippageBps']) / 10000
    outcomes = defaultdict(list)
    baseline = defaultdict(list)
    stressed = defaultdict(list)
    groups = defaultdict(list)
    group_baselines = defaultdict(list)
    benchmark = benchmark or {}
    skipped = 0
    for index in range(max(55, bisect_left(dates, split)), len(rows) - 1):
        today, following = rows[index:index + 2]
        day, next_day = today['day'], following['day']
        if day <= split or next_day > until:
            continue
        if (exchange_index[next_day] != exchange_index[day] + 1 or following['volume'] <= 0
                or following['open'] <= 0 or following['high'] <= following['low']
                or next_day in restricted or next_day in corporate_actions
                or (today['isin'] and following['isin'] and today['isin'] != following['isin'])):
            skipped += 1
            continue
        first = (date.fromisoformat(day) - timedelta(days=450)).isoformat()
        context = rows[bisect_left(dates, first, 0, index):index + 1]
        signals = candidates(evaluate(context))
        market = benchmark.get(day, {})
        regime = market.get('trend', 'Unavailable')
        if market.get('elevatedVolatility'):
            regime += ' · Elevated volatility'
        move = (following['close'] - following['open']) / following['open']
        round_trip = (1 + following['close'] / following['open']) * costs
        for side, sign in (('long', 1), ('short', -1)):
            net = 100 * (sign * move - round_trip)
            baseline[side].append(net)
            group_baselines[regime, side].append(net)
            if side in signals:
                outcomes[side].append(net)
                groups[regime, side].append(net)
                stressed[side].append(100 * (sign * move - round_trip * COST_STRESS_MULTIPLIER))
    segments = [
        {'regime': regime, 'side': side, **summarize(groups[regime, side], values)}
        for (regime, side), values in sorted(group_baselines.items()) if groups[regime, side]
    ]
    return {'minimumSignals': MIN_OBSERVATIONS, 'skippedWindows': skipped,
            'costStressMultiplier': COST_STRESS_MULTIPLIER, 'byRegime': segments,
            **{side: {**summarize(outcomes[side], baseline[side]),
                      'stressedNetReturn': fmean(stressed[side]) if stressed[side] else None}
               for side in ('long', 'short')}}
