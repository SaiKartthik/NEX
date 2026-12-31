"""Describe market conditions using dated NSE benchmark closes and equity breadth."""
from collections import Counter, defaultdict, deque
from math import sqrt
from statistics import median, stdev

from common.config import CONFIG

SETTINGS = CONFIG.get('stock_show', {}).get('market_conditions', {})
TREND_THRESHOLD = SETTINGS.get('trend_threshold_percent', 2.0)
VOLATILITY_MULTIPLIER = SETTINGS.get('volatility_multiplier', 1.25)
MIN_SECTOR_SIZE = SETTINGS.get('minimum_sector_stocks', 10)


def benchmark_regimes(closes):
    """Compute each observation with the current close and earlier prices only."""
    observations = sorted((day, close) for day, close in closes.items() if close > 0)
    recent_returns = deque(maxlen=20)
    prior_volatilities = deque(maxlen=60)
    states = {}
    for index, (day, close) in enumerate(observations):
        trend, volatility, baseline = 'Unavailable', None, None
        day_return = None
        if index:
            day_return = close / observations[index - 1][1] - 1
            recent_returns.append(day_return)
        movement = None
        if len(recent_returns) == recent_returns.maxlen:
            movement = 100 * (close / observations[index - 20][1] - 1)
            trend = ('Falling' if movement <= -TREND_THRESHOLD else
                     'Rising' if movement >= TREND_THRESHOLD else 'Mixed')
            volatility = 100 * sqrt(252) * stdev(recent_returns)
            if len(prior_volatilities) == prior_volatilities.maxlen:
                baseline = median(prior_volatilities)
            prior_volatilities.append(volatility)
        elevated = volatility >= baseline * VOLATILITY_MULTIPLIER if baseline else None
        states[day] = {'niftyClose': close, 'niftyDay': day_return * 100 if day_return is not None else None,
                       'nifty20': movement, 'trend': trend, 'realizedVolatility': volatility,
                       'volatilityBaseline': baseline, 'elevatedVolatility': elevated}
    return states


def market_context(rows, series, latest):
    breadth = Counter()
    by_sector = defaultdict(Counter)
    for row in rows:
        change = row['change']
        if change is None:
            continue
        direction = 'advances' if change > 0 else 'declines' if change < 0 else 'flat'
        breadth[direction] += 1
        if row['sector'] and row['sector'] != 'Unclassified':
            by_sector[row['sector']][direction] += 1
    sectors = []
    for name, counts in by_sector.items():
        total = sum(counts.values())
        if total >= MIN_SECTOR_SIZE:
            sectors.append({'name': name, 'total': total, 'advanceShare': 100 * counts['advances'] / total,
                            'advances': counts['advances'], 'declines': counts['declines']})
    count = sum(breadth.values())
    benchmark = benchmark_regimes({day: close for day, close in series.items() if day <= latest}).get(latest, {})
    return {**benchmark, **{key: breadth[key] for key in ('advances', 'declines', 'flat')},
            'advanceShare': 100 * breadth['advances'] / count if count else None,
            'sectorMinimum': MIN_SECTOR_SIZE, 'trendThreshold': TREND_THRESHOLD,
            'volatilityMultiplier': VOLATILITY_MULTIPLIER,
            'sectors': sorted(sectors, key=lambda sector: (-sector['advanceShare'], sector['name']))}
