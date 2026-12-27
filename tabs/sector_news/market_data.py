"""Join publication dates to locally indexed NSE trading sessions."""
import math
import sqlite3
from bisect import bisect_left, bisect_right
from collections import defaultdict
from contextlib import closing
from datetime import datetime, time, timedelta
from statistics import correlation, mean, stdev

from tabs.opportunities import opportunities
from tabs.sector_news.rules import DEFENCE_SYMBOLS


def compare(events, start, end, sector, industries, symbol=None):
    note = ('Descriptive comparison only. Sector return is the equal-weight average of matched NSE equities, '
            'using current classifications. Breadth is the share of matched stocks that rose. '
            'Volume change compares the same stocks with their prior saved session. '
            'After-close and non-trading-day publications are paired with the next available session. '
            'Gaps in saved history can span multiple trading days.')
    empty = {'observations': [], 'correlations': [], 'note': note}
    if not opportunities.DB.exists() or not events:
        return empty
    with closing(sqlite3.connect(opportunities.DB.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
        before = connection.execute('SELECT MAX(date) FROM prices WHERE series=? AND date < ?', ('EQ', start.isoformat())).fetchone()[0]
        rows = connection.execute('SELECT date,symbol,close,volume FROM prices WHERE series=? AND date BETWEEN ? AND ? ORDER BY date',
                                  ('EQ', before or start.isoformat(), (end + timedelta(days=7)).isoformat()))
        by_date = defaultdict(dict)
        for day, ticker, close, volume in rows:
            by_date[day][ticker] = (close, volume)
    dates = sorted(by_date)
    aligned = defaultdict(list)
    for event in events:
        published = event['publishedAt']
        if not published:
            continue
        moment = datetime.fromisoformat(published).astimezone(opportunities.IST)
        day = moment.date().isoformat()
        index = (bisect_right if moment.time() >= time(15, 30) else bisect_left)(dates, day)
        if 0 < index < len(dates) and dates[index] <= (moment.date() + timedelta(days=7)).isoformat():
            aligned[index].append(event)
    observations = []
    for index, group in sorted(aligned.items()):
        previous, current = by_date[dates[index-1]], by_date[dates[index]]
        tickers = set(previous) & current.keys()
        if sector == 'Defence':
            universe = tickers & DEFENCE_SYMBOLS
        elif sector:
            universe = {ticker for ticker in tickers if industries.get(ticker) == sector}
        else:
            universe = tickers
        returns = {ticker: (100*(current[ticker][0]/previous[ticker][0]-1)) for ticker in tickers
                   if previous[ticker][0] and current[ticker][0]}
        measures = [returns[ticker] for ticker in universe if ticker in returns]
        if not measures:
            continue
        paired = [ticker for ticker in universe if current[ticker][1] is not None and previous[ticker][1] is not None]
        previous_volume = sum(previous[ticker][1] for ticker in paired)
        mentions = {ticker for event in group for ticker in event['companies']}
        if symbol:
            mentions.add(symbol)
        counts = {label: sum(event['sentiment'] == label for event in group)
                  for label in ('Positive', 'Negative', 'Neutral', 'Mixed')}
        observations.append({
            'date': dates[index], 'previousDate': dates[index-1], 'events': len(group), 'constituents': len(measures),
            'sentimentBalance': (counts['Positive'] - counts['Negative']) / len(group),
            'return': round(mean(measures), 3),
            'breadth': round(100*sum(value > 0 for value in measures)/len(measures), 2),
            'volumeChange': round(100*(sum(current[ticker][1] for ticker in paired)/previous_volume-1), 2) if previous_volume else None,
            'stocks': [{'symbol': ticker, 'return': round(returns[ticker], 3),
                        'volume': current[ticker][1]} for ticker in sorted(mentions & returns.keys())],
        })
    correlations = []
    pairs_by_measure = defaultdict(list)
    for row in observations:
        for measure in ('return', 'breadth', 'volumeChange'):
            if row[measure] is not None:
                pairs_by_measure[measure].append((row['sentimentBalance'], row[measure]))
        for stock in row['stocks']:
            pairs_by_measure[stock['symbol'] + ' return'].append((row['sentimentBalance'], stock['return']))
    for measure, pairs in pairs_by_measure.items():
        if len(pairs) >= 5:
            x, y = zip(*pairs)
            if stdev(x) and stdev(y):
                score = correlation(x,y)
                if math.isfinite(score):
                    correlations.append({'metric': measure, 'r': round(score, 3), 'sessions': len(pairs)})
    return dict(empty, observations=observations, correlations=correlations)
