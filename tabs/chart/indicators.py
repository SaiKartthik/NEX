"""Technical indicators computed from chronological closing prices."""


def sma(values, period):
    if period < 1:
        raise ValueError('Period must be positive.')
    result = [None] * len(values)
    total = 0.0
    for index, value in enumerate(values):
        total += value
        if index >= period:
            total -= values[index-period]
        if index >= period-1:
            result[index] = total / period
    return result


def ema(values, period):
    if period < 1:
        raise ValueError('Period must be positive.')
    result = [None] * len(values)
    if len(values) < period:
        return result
    current = sum(values[:period]) / period
    result[period-1] = current
    multiplier = 2 / (period + 1)
    for index in range(period, len(values)):
        current += multiplier * (values[index] - current)
        result[index] = current
    return result
