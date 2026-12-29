"""Causal studies for the Price Chart. Each array aligns with the supplied bars."""
from statistics import pstdev

from .indicators import ema, sma


def _wilder(values, period):
    """Seed with a simple mean, then apply Wilder's 1/period smoothing."""
    result = [None] * len(values)
    if len(values) >= period:
        result[period - 1] = sum(values[:period]) / period
        for i in range(period, len(values)):
            result[i] = (result[i - 1] * (period - 1) + values[i]) / period
    return result


def _momentum(close):
    changes = [b - a for a, b in zip(close, close[1:])]
    gains = _wilder([max(x, 0) for x in changes], 14)
    losses = _wilder([max(-x, 0) for x in changes], 14)
    rsi = [None] * len(close)
    for i in range(14, len(close)):
        gain, loss = gains[i - 1], losses[i - 1]
        rsi[i] = 100 * gain / (gain + loss) if gain + loss else 50

    fast, slow = ema(close, 12), ema(close, 26)
    macd = [a - b if b is not None else None for a, b in zip(fast, slow)]
    # The signal needs nine actual MACD observations. Never seed with zeros.
    signal = [None] * min(25, len(close)) + ema(macd[25:], 9)
    histogram = [a - b if b is not None else None for a, b in zip(macd, signal)]
    return dict(rsi=rsi, macd=macd, signal=signal, histogram=histogram)


def _directional(bars, atr):
    """Measure directional movement over 14 transitions, then smooth 14 DXs."""
    positive, negative = [], []
    for prev, bar in zip(bars, bars[1:]):
        up = bar['high'] - prev['high']
        down = prev['low'] - bar['low']
        positive.append(up if up > max(0, down) else 0)
        negative.append(down if down > max(0, up) else 0)
    plus, minus = _wilder(positive, 14), _wilder(negative, 14)
    plus_di, minus_di = [None] * len(bars), [None] * len(bars)
    dx = []
    # Movement starts on the second candle. Divide by the same bar's ATR(14).
    for i in range(14, len(bars)):
        a = plus_di[i] = 100 * plus[i - 1] / atr[i] if atr[i] else 0
        b = minus_di[i] = 100 * minus[i - 1] / atr[i] if atr[i] else 0
        dx.append(100 * abs(a - b) / (a + b) if a + b else 0)
    return dict(plusDI=plus_di, minusDI=minus_di,
                adx=[None] * min(len(bars), 14) + _wilder(dx, 14))


def _supertrend(bars, ranges):
    """TradingView Supertrend bands, ATR(10) with a multiplier of three."""
    atr = _wilder(ranges, 10)
    line, rising = [None] * len(bars), [None] * len(bars)
    upper = lower = None
    up = False
    for i in range(9, len(bars)):
        bar = bars[i]
        mid = (bar['high'] + bar['low']) / 2
        top, bottom = mid + 3 * atr[i], mid - 3 * atr[i]
        prev = bars[i - 1]['close']
        # Start on the first valid upper band so the chart never draws a zero seed.
        if upper is None or prev > upper or top < upper:
            upper = top
        if lower is None or prev < lower or bottom > lower:
            lower = bottom
        up = bar['close'] >= lower if up else bar['close'] > upper
        line[i], rising[i] = (lower if up else upper), up
    return dict(supertrend=line, rising=rising)


def _channels(bars, close, averages, timeframe):
    """Use inclusive windows for standard channels and lag both NEX boundaries."""
    fields = ('bbHigh', 'bbLow', 'dcHigh', 'dcMid', 'dcLow', 'nexHigh', 'nexLow', 'relativeVolume')
    series = {key: [None] * len(bars) for key in fields}
    volume_mean = sma([bar['volume'] for bar in bars], 20)
    events = []
    previous = None
    for i in range(19, len(bars)):
        window = bars[i - 19:i + 1]
        high = series['dcHigh'][i] = max(row['high'] for row in window)
        low = series['dcLow'][i] = min(row['low'] for row in window)
        series['dcMid'][i] = (high + low) / 2
        width = 2 * pstdev(close[i - 19:i + 1])
        series['bbHigh'][i] = averages['SMA20'][i] + width
        series['bbLow'][i] = averages['SMA20'][i] - width
        if i < 20:
            continue

        # Compare today's close and volume only with the preceding 20 bars.
        ceiling = series['nexHigh'][i] = series['dcHigh'][i - 1]
        floor = series['nexLow'][i] = series['dcLow'][i - 1]
        if volume_mean[i - 1] > 0:
            series['relativeVolume'][i] = bars[i]['volume'] / volume_mean[i - 1]
        fast, slow = averages['EMA20'][i], averages['EMA50'][i]
        direction = None
        if slow is not None and (series['relativeVolume'][i] or 0) >= 1.5:
            if close[i] > ceiling and fast > slow:
                direction = 'up'
            elif close[i] < floor and fast < slow:
                direction = 'down'
        # The last aggregate may still be forming. Wait for the next period.
        if direction and direction != previous and (timeframe == 'day' or i < len(bars) - 1):
            events.append({'index': i, 'direction': direction})
        previous = direction
    return series, events


def chart_studies(bars, timeframe):
    """Retain the dated moving-average API and send new studies as compact arrays."""
    close = [row['close'] for row in bars]
    averages = {f'{kind}{period}': calculate(close, period)
                for kind, calculate, periods in [('EMA', ema, (9, 20, 50, 100, 200)),
                                                  ('SMA', sma, (20, 50, 100, 200))]
                for period in periods}
    ranges = [max(bar['high'], close[i - 1] if i else bar['high'])
              - min(bar['low'], close[i - 1] if i else bar['low'])
              for i, bar in enumerate(bars)]
    studies, events = _channels(bars, close, averages, timeframe)
    studies.update(_momentum(close))
    studies['atr'] = _wilder(ranges, 14)
    studies.update(_directional(bars, studies['atr']))
    studies.update(_supertrend(bars, ranges))
    dated = {name: [{'time': bar['time'], 'value': value}
                    for bar, value in zip(bars, values) if value is not None]
             for name, values in averages.items()}
    return {'indicators': dated, 'studies': studies, 'breakouts': events}
