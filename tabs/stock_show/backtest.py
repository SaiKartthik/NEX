"""Chronological paper simulations with conservative daily-bar execution."""
from collections import defaultdict
from datetime import date
from statistics import fmean

from tabs.chart.indicators import ema
from tabs.stock_show.engine import CAPITAL, VERSION


def simulate(rows, evaluate, exchange_dates, *, after, until, minimum_score, hold_sessions, strategy,
             restricted, corporate_actions):
    # Signals happen at the close. The next exchange session is the only entry opportunity.
    exchange_index = {day: index for index, day in enumerate(exchange_dates)}
    costs = (CAPITAL['chargesBps'] + CAPITAL['slippageBps']) / 10000
    trades = []
    skipped = defaultdict(int)
    closes = [row['close'] for row in rows]
    fast, slow = ema(closes, 20), ema(closes, 50)
    index = 54
    while index + 1 < len(rows):
        today, tomorrow = rows[index:index + 2]
        index += 1
        if today['day'] < after or tomorrow['day'] > until:
            continue
        if not corporate_actions:
            recent = rows[index - 21:index - 1]
            if (today['close'] <= max(row['high'] for row in recent[-10:])
                    and today['volume'] < 1.5 * fmean(row['volume'] for row in recent)
                    and not (today['close'] > fast[index - 1] > slow[index - 1])):
                continue
        signal = evaluate(rows[:index])
        plan = signal['plan']
        matching = [item for item in signal['strategies'] if not strategy or item == strategy]
        if not matching or not plan.get('valid') or signal['score']['points'] < minimum_score:
            continue
        if exchange_index[today['day']] + 1 != exchange_index[tomorrow['day']]:
            skipped['Next session missing'] += 1
            continue
        if tomorrow['day'] in restricted or tomorrow['day'] in corporate_actions or tomorrow['volume'] <= 0:
            skipped['Reported execution constraint or corporate action'] += 1
            continue
        if tomorrow['open'] > plan['maxEntry'] or tomorrow['open'] <= plan['stop']:
            skipped['Opening gap outside entry rules'] += 1
            continue
        if tomorrow['high'] == tomorrow['low'] or tomorrow['high'] < plan['entry']:
            skipped['Trigger not executable'] += 1
            continue
        entry = max(tomorrow['open'], plan['entry'])
        risk = entry - plan['stop'] + 2 * entry * costs
        target = min(plan['target2'], plan['nextResistance'] or plan['target2'])
        if (target - entry - (target + entry) * costs) / risk < CAPITAL['minRewardRisk']:
            skipped['Reward/risk fell below threshold at fill'] += 1
            continue
        low, high = entry, entry
        end_index = index + hold_sessions - 1
        for exit_index in range(index, min(end_index + 1, len(rows))):
            bar = rows[exit_index]
            if bar['day'] > until:
                skipped['Incomplete holding window'] += 1
                index = exit_index
                break
            if (bar['day'] in corporate_actions or bar['day'] in restricted or bar['volume'] <= 0
                    or bar['low'] == bar['high'] or
                    (exit_index > index and exchange_index[bar['day']] != exchange_index[rows[exit_index - 1]['day']] + 1)):
                skipped['Fill path could not be validated'] += 1
                index = exit_index + 1
                break
            price = None
            reason = ''
            if exit_index > index and bar['open'] <= plan['stop']:
                price, reason = bar['open'], 'Gap below stop'
            elif exit_index > index and bar['open'] >= target:
                price, reason = target, 'Target reached at open'
            elif bar['low'] <= plan['stop']:
                price, reason = plan['stop'], 'Stop (stop-first on ambiguous bar)'
            elif bar['high'] >= target:
                price, reason = target, 'Target'
            elif exit_index == end_index:
                price, reason = bar['close'], 'Time exit'
            # Excursions are conservative bounds on the observed daily ranges, not tick order.
            low, high = min(low, bar['low']), max(high, bar['high'])
            if price is None:
                continue
            net = price - entry - (entry + price) * costs
            points = signal['score']['points']
            trades.append({'symbol': today['symbol'], 'entryDate': tomorrow['day'], 'exitDate': bar['day'],
                           'signalDate': today['day'], 'entry': entry, 'exit': price, 'reason': reason,
                           'return': 100 * net / entry, 'r': net / risk, 'pnlPerShare': net,
                           'sessions': exit_index - index + 1, 'maeR': (low - entry) / risk,
                           'mfeR': (high - entry) / risk, 'score': points, 'band': signal['score']['band'],
                           'strategy': matching[0],
                           'regime': 'Nifty rising' if (signal['niftyReturn'] or 0) > 0 else
                           'Nifty flat/falling' if signal['niftyReturn'] is not None else 'Unavailable'})
            index = exit_index + 1
            break
        else:
            skipped['Incomplete holding window'] += 1
            break
    return trades, dict(skipped)


def metrics(trades, *, portfolio_path=True):
    if not trades:
        return {'trades': 0, 'winRate': None, 'averageReturn': None, 'averageR': None,
                'profitFactor': None, 'drawdown': None, 'expectancy': None,
                'averageHold': None, 'mae': None, 'mfe': None}
    returns = [trade['return'] for trade in trades]
    multiples = [trade['r'] for trade in trades]
    wins = sum(value > 0 for value in multiples)
    gains = sum(max(value, 0) for value in multiples)
    losses = -sum(min(value, 0) for value in multiples)
    equity = peak = 1
    drawdown = 0
    for value in returns:
        equity *= 1 + value / 100
        peak = max(peak, equity)
        drawdown = max(drawdown, 100 * (1 - equity / peak))
    return {'trades': len(trades), 'winRate': 100 * wins / len(trades), 'averageReturn': fmean(returns),
            'averageR': fmean(multiples), 'profitFactor': gains / losses if losses else None,
            'drawdown': drawdown if portfolio_path else None, 'expectancy': fmean(multiples),
            'averageHold': fmean(trade['sessions'] for trade in trades),
            'mae': fmean(trade['maeR'] for trade in trades), 'mfe': fmean(trade['mfeR'] for trade in trades)}


def report(trades, dates, skipped, *, portfolio_path=True):
    def summarize(items):
        return metrics(items, portfolio_path=portfolio_path)

    def group(key):
        groups = defaultdict(list)
        for trade in trades:
            groups[trade[key]].append(trade)
        return {key: summarize(value) for key, value in groups.items()}

    # Report chronological segments with fixed rules; no thresholds are fitted to their outcomes.
    split = dates[max(0, int(len(dates) * .7) - 1)]
    training = [trade for trade in trades if trade['exitDate'] <= split]
    holdout = [trade for trade in trades if trade['signalDate'] > split]
    quarters = defaultdict(list)
    for trade in trades:
        session = date.fromisoformat(trade['signalDate'])
        quarters[f'{session.year} Q{(session.month - 1) // 3 + 1}'].append(trade)
    return {'version': VERSION, 'metrics': summarize(trades), 'byBand': group('band'),
            'byStrategy': group('strategy'), 'byRegime': group('regime'), 'splitDate': split,
            'development': summarize(training), 'holdout': summarize(holdout),
            'walkForward': {quarter: summarize(items) for quarter, items in sorted(quarters.items())},
            'trades': trades[-100:], 'skipped': skipped}
